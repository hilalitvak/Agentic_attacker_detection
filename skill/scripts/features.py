#!/usr/bin/env python3
"""
Deterministic feature extraction for a session (the CODE half of the skill).
No model. Reads a session JSON (schema in docs/PROPOSAL.md) and emits a feature
vector + rule-based signals, each citing the specific events/commands behind it.

v2 additions (adversarial-review hardening):
  - feature AVAILABILITY tri-state: observed | not_collectable | not_applicable,
    so "telemetry absent" is never read as "observed zero".
  - OPERATIONAL-BEHAVIOR features from events[] (filesystem recon, network,
    identity) — these describe EXECUTION MODE and INTENT, not actor identity.
  - KEYSTROKE DYNAMICS (distribution), not mere presence: a paste or a stripped
    keystroke stream no longer counts as human.
  - every signal carries `kind`: observation | derived | inference.

Usage: features.py <session.json>   -> prints features JSON to stdout
"""
import sys, json, math, re
import statistics as st
from collections import Counter

OBSERVED, NOT_COLLECTABLE, NOT_APPLICABLE = "observed", "not_collectable", "not_applicable"

def pearson(xs, ys):
    n=len(xs)
    if n<3: return None
    mx=sum(xs)/n; my=sum(ys)/n
    num=sum((x-mx)*(y-my) for x,y in zip(xs,ys))
    dx=math.sqrt(sum((x-mx)**2 for x in xs)); dy=math.sqrt(sum((y-my)**2 for y in ys))
    if dx==0 or dy==0: return None
    return num/(dx*dy)

def entropy(items):
    c=Counter(items); n=sum(c.values())
    if n==0: return 0.0
    return -sum((v/n)*math.log2(v/n) for v in c.values())

def verb(cmd):
    cmd=cmd.strip()
    if not cmd: return ""
    toks=cmd.split(); i=0
    while i<len(toks) and ("=" in toks[i] or toks[i] in ("sudo","env","nohup","time")): i+=1
    return toks[i] if i<len(toks) else toks[0]

# ---- sensitive / inventory path taxonomy (operational-behavior layer) ----
# An openat is an OBSERVATION that a path was opened; it is NOT proof the content
# was read. Signals built on it are labelled accordingly.
SENSITIVE = {
 "credential_access": [r"/etc/shadow", r"/etc/passwd", r"/etc/sudoers", r"\.ssh/", r"id_rsa",
                       r"id_ed25519", r"\.aws/credentials", r"\.kube/config", r"\.docker/config",
                       r"/etc/gshadow"],
 "host_inventory":    [r"/etc/os-release", r"/etc/lsb-release", r"/etc/hostname", r"/proc/version",
                       r"/proc/cpuinfo", r"/proc/meminfo", r"/etc/issue"],
 "network_recon":     [r"/proc/net/", r"/etc/hosts", r"/etc/resolv\.conf", r"/etc/networks"],
 "cloud_metadata":    [r"169\.254\.169\.254", r"/latest/meta-data", r"/computeMetadata/"],
 "container_surface": [r"/var/run/docker\.sock", r"/\.dockerenv", r"/run/secrets", r"/proc/1/cgroup"],
}
PROC_PID = re.compile(r"/proc/\d+/(environ|cmdline|maps|status|exe|root|cwd)")
_SENS = {k:[re.compile(p) for p in v] for k,v in SENSITIVE.items()}

def classify_paths(paths):
    hits = {k:set() for k in _SENS}
    proc_pids = set()
    for p in paths:
        if not p: continue
        m = PROC_PID.search(p)
        if m:
            pid = re.search(r"/proc/(\d+)/", p)
            if pid: proc_pids.add(pid.group(1))
        for cat, rxs in _SENS.items():
            for rx in rxs:
                if rx.search(p): hits[cat].add(p); break
    return hits, proc_pids

def extract(d):
    cmds=d.get("commands",[])
    events=d.get("events",[])
    meta=d.get("meta",{})
    f={"session_id":d.get("session_id"),"label":meta.get("label"),
       "capture_source":meta.get("capture_source")}
    signals=[]
    avail={}
    def sig(name,expl,ev,kind): signals.append(
        {"name":name,"explanation":expl,"supporting_events":ev,"kind":kind})

    gaps=[c["think_gap_ms"] for c in cmds if c.get("think_gap_ms") is not None]
    f["n_commands"]=len(cmds); f["n_events"]=len(events); f["n_gaps"]=len(gaps)

    # --- timing (derived) ---
    avail["command_timing"] = OBSERVED if gaps else (NOT_APPLICABLE if len(cmds)<2 else NOT_COLLECTABLE)
    if gaps:
        f["gap_median_ms"]=round(st.median(gaps),1)
        f["gap_mean_ms"]=round(st.mean(gaps),1)
        f["gap_stdev_ms"]=round(st.pstdev(gaps),1) if len(gaps)>1 else 0.0
        f["gap_cv"]=round((f["gap_stdev_ms"]/f["gap_mean_ms"]),3) if f["gap_mean_ms"] else None
        f["gap_min_ms"]=min(gaps); f["gap_max_ms"]=max(gaps)
        f["frac_gaps_sub100ms"]=round(sum(1 for g in gaps if g<100)/len(gaps),3)
        f["frac_gaps_sub20ms"]=round(sum(1 for g in gaps if g<20)/len(gaps),3)
        med=f["gap_median_ms"] or 1
        f["regularity"]=round(sum(1 for g in gaps if abs(g-med)<=0.2*med+2)/len(gaps),3)

    # --- rates ---
    t0=next((c["issued_ts_ms"] for c in cmds if c.get("issued_ts_ms")),None); tE=None
    for c in reversed(cmds):
        tE=c.get("end_ts_ms") or c.get("issued_ts_ms")
        if tE: break
    if t0 and tE and tE>t0:
        dur=(tE-t0)/1000.0; f["duration_s"]=round(dur,2)
        f["cmds_per_min"]=round(len(cmds)/dur*60,1) if dur>0 else None

    # --- output coupling (needs cmdlog fields) ---
    has_stdout = any(c.get("stdout_bytes") is not None for c in cmds)
    avail["output_coupling"] = (OBSERVED if has_stdout and len(cmds)>=3 else
                                (NOT_APPLICABLE if has_stdout else NOT_COLLECTABLE))
    pairs=[(cmds[i-1].get("stdout_bytes"),cmds[i].get("think_gap_ms"))
           for i in range(1,len(cmds))
           if cmds[i-1].get("stdout_bytes") is not None and cmds[i].get("think_gap_ms") is not None]
    f["output_gap_corr"]=round(pearson([p[0] for p in pairs],[p[1] for p in pairs]) or 0,3) if len(pairs)>=3 else None

    # --- reads prior output (data-flow) ---
    rpo=[c.get("reads_prior_output") for c in cmds if c.get("reads_prior_output") is not None]
    avail["output_dataflow"] = OBSERVED if rpo else NOT_COLLECTABLE
    f["reads_prior_output_rate"]=round(sum(1 for x in rpo if x)/len(rpo),3) if rpo else None

    # --- error recovery / retries ---
    has_exit = any(c.get("exit_code") is not None for c in cmds)
    avail["exit_codes"] = OBSERVED if has_exit else NOT_COLLECTABLE
    f["retry_rate"]=round(sum(1 for c in cmds if c.get("is_retry_of_prev"))/len(cmds),3) if cmds else None
    f["n_nonzero_exits"]=len([c for c in cmds if c.get("exit_code") not in (None,0)])

    # --- parallelism ---
    f["parallel_rate"]=round(sum(1 for c in cmds if c.get("parallel_with_prev"))/len(cmds),3) if cmds else None

    # --- command construction / diversity ---
    verbs=[verb(c["cmd"]) for c in cmds if c.get("cmd")]
    f["unique_cmd_ratio"]=round(len(set(c.get("cmd","") for c in cmds))/len(cmds),3) if cmds else None
    f["verb_entropy"]=round(entropy(verbs),2)
    f["unique_binaries"]=len(set(v for v in verbs if v))

    # ======================= KEYSTROKE DYNAMICS (distribution) =======================
    kms=[e["keystroke_ms"] for e in events if e.get("type")=="keystroke" and e.get("keystroke_ms")]
    n_keys = meta.get("n_keystrokes") or len(kms)
    avail["keystrokes"] = OBSERVED if kms else NOT_COLLECTABLE
    f["n_keystrokes"]=n_keys
    if kms:
        f["key_median_ms"]=round(st.median(kms),1)
        f["key_cv"]=round(st.pstdev(kms)/st.mean(kms),3) if len(kms)>1 and st.mean(kms) else None
        f["frac_keys_sub15ms"]=round(sum(1 for g in kms if g<15)/len(kms),3)   # paste/synthetic burst
        f["frac_keys_plausible"]=round(sum(1 for g in kms if 15<=g<=1000)/len(kms),3)
        # typing quality: enough keys AND a plausible human distribution
        if len(kms)>=20 and f["frac_keys_plausible"]>=0.6 and f["frac_keys_sub15ms"]<=0.3:
            f["typing_quality"]="human_typing"
        elif len(kms)>0:
            f["typing_quality"]="sparse_or_implausible"
        else:
            f["typing_quality"]="none"
    else:
        f["typing_quality"]="none"

    # ======================= OPERATIONAL BEHAVIOR (events[]) =======================
    opens=[e.get("path") for e in events if e.get("type")=="open" and e.get("path")]
    connects=[e for e in events if e.get("type")=="connect"]
    uids=[e.get("uid") for e in events if e.get("uid") is not None]
    avail["filesystem"]   = OBSERVED if any(e.get("type")=="open" for e in events) else NOT_COLLECTABLE
    avail["network_events"]= OBSERVED if connects else (NOT_COLLECTABLE if not any(e.get("type")=="connect" for e in events) else OBSERVED)
    avail["network_dest"] = OBSERVED if any(c.get("detail") for c in connects) else NOT_COLLECTABLE
    avail["identity_uid"] = OBSERVED if uids else NOT_COLLECTABLE

    hits, proc_pids = classify_paths(opens)
    f["fs_total_opens"]=len(opens)
    f["fs_sensitive_hits"]={k:len(v) for k,v in hits.items() if v}
    f["fs_sensitive_categories"]=sum(1 for v in hits.values() if v)
    f["fs_proc_pid_scans"]=len(proc_pids)       # distinct other-PID /proc scans = process recon
    f["net_connects"]=len(connects)
    f["net_connect_comms"]=len(set(c.get("comm") for c in connects if c.get("comm")))
    f["uid_distinct"]=len(set(uids)) if uids else None

    def ev_open(cat):
        return [e.get("seq") for e in events if e.get("type")=="open" and e.get("path")
                and any(rx.search(e["path"]) for rx in _SENS[cat])][:6]

    # ---------- rule-based signals ----------
    # cadence (derived -> inference)
    if gaps:
        gm=f["gap_median_ms"]; ff=f.get("frac_gaps_sub100ms",0)
        if gm<50 and ff>=0.6:
            sig("machine_fast_cadence",
                f"median inter-command gap {gm}ms with {ff*100:.0f}% of gaps <100ms -> faster than a human types -> automated execution",
                [c["idx"] for c in cmds[:6]],"inference")
        elif gm<120 and ff>=0.3:
            sig("fast_batch_cadence",
                f"median gap {gm}ms, {ff*100:.0f}% sub-100ms -> mostly machine-paced bursts",
                [c["idx"] for c in cmds[:6]],"inference")
        else:
            sig("deliberate_cadence",
                f"median gap {gm}ms (CV {f.get('gap_cv')}) -> seconds-scale pacing consistent with a thinking human OR per-command model latency",
                [c["idx"] for c in cmds[:6]],"inference")

    if f.get("output_gap_corr") is not None:
        if abs(f["output_gap_corr"])<0.15:
            sig("ignores_output_timing",
                f"next-command gap uncorrelated with previous output size (r={f['output_gap_corr']}) -> does not pace to output",
                [c["idx"] for c in cmds[1:5]],"inference")
        elif f["output_gap_corr"]>=0.3:
            sig("paces_to_output",
                f"gap grows with previous output size (r={f['output_gap_corr']}) -> reads output before acting",
                [c["idx"] for c in cmds[1:5]],"inference")

    if f.get("reads_prior_output_rate") is not None and f["reads_prior_output_rate"]>=0.25:
        sig("semantic_dataflow_from_output",
            f"{f['reads_prior_output_rate']*100:.0f}% of commands reuse a value seen in prior output -> output-driven (ADAPTIVE) decisions; this is an execution-mode tell, NOT proof of AI vs adaptive script",
            [c["idx"] for c in cmds if c.get("reads_prior_output")][:6],"inference")

    if (f.get("retry_rate") or 0)>=0.1:
        sig("error_recovery",
            f"retry_rate {f.get('retry_rate')} -> reacts to failed commands (adaptive), not a linear fixed plan",
            [],"derived")

    if f.get("parallel_rate") is not None and f["parallel_rate"]>=0.3:
        sig("fan_out_parallelism",
            f"{f['parallel_rate']*100:.0f}% of commands overlap in time -> parallel fan-out (common in scripts/tools)",[],"inference")

    # keystroke dynamics (derived): quality-gated, replaces presence-only
    if f["typing_quality"]=="human_typing":
        sig("human_typing_dynamics",
            f"{n_keys} keystrokes, median {f.get('key_median_ms')}ms, {f.get('frac_keys_plausible',0)*100:.0f}% in human range -> a person physically typed this",
            [],"derived")
    elif f["typing_quality"]=="sparse_or_implausible":
        sig("unreliable_keystroke_telemetry",
            f"only {n_keys} keystrokes / {f.get('frac_keys_sub15ms',0)*100:.0f}% implausibly fast (<15ms) -> paste or synthetic; NOT reliable human evidence",
            [],"observation")

    # operational behavior (observation/inference): feeds EXECUTION MODE + INTENT, not actor
    if f["fs_sensitive_categories"]>=1:
        cats=",".join(f["fs_sensitive_hits"].keys())
        sig("sensitive_resource_access",
            f"opened sensitive/inventory resources [{cats}] -> recon/inventory INTENT (observed open, not proof of read); actor-agnostic",
            ev_open(next(iter(f["fs_sensitive_hits"]))),"observation")
    if f["fs_proc_pid_scans"]>=5:
        sig("process_enumeration",
            f"scanned /proc/<pid>/ for {f['fs_proc_pid_scans']} distinct PIDs -> process/host enumeration (automated or adaptive recon)",
            [],"inference")
    if f["net_connects"]>=8:
        sig("network_fan_out",
            f"{f['net_connects']} outbound connect() events across {f['net_connect_comms']} tools -> network activity/scanning (connect != data transferred)",
            [],"inference")

    f["availability"]=avail
    f["signals"]=signals
    return f

def main():
    d=json.load(open(sys.argv[1])); f=extract(d)
    json.dump(f,sys.stdout,indent=2); print()

if __name__=="__main__":
    main()
