#!/usr/bin/env python3
"""
Deterministic feature extraction for a session (the CODE half of the skill).
No model. Reads a session JSON (schema in docs/PROPOSAL.md) and emits a feature
vector + rule-based signals, each citing the specific events/commands behind it.

Usage: features.py <session.json>   -> prints features JSON to stdout
"""
import sys, json, math, statistics as st, re
from collections import Counter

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
    # strip leading env assignments / sudo
    toks=cmd.split()
    i=0
    while i<len(toks) and ("=" in toks[i] or toks[i] in ("sudo","env","nohup","time")): i+=1
    return toks[i] if i<len(toks) else toks[0]

def extract(d):
    cmds=d.get("commands",[])
    events=d.get("events",[])
    f={"session_id":d.get("session_id"),"label":d.get("meta",{}).get("label"),
       "capture_source":d.get("meta",{}).get("capture_source")}
    signals=[]

    gaps=[c["think_gap_ms"] for c in cmds if c.get("think_gap_ms") is not None]
    f["n_commands"]=len(cmds)
    f["n_events"]=len(events)
    f["n_gaps"]=len(gaps)

    # --- timing ---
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
    t0=next((c["issued_ts_ms"] for c in cmds if c.get("issued_ts_ms")),None)
    tE=None
    for c in reversed(cmds):
        tE=c.get("end_ts_ms") or c.get("issued_ts_ms")
        if tE: break
    if t0 and tE and tE>t0:
        dur=(tE-t0)/1000.0
        f["duration_s"]=round(dur,2)
        f["cmds_per_min"]=round(len(cmds)/dur*60,1) if dur>0 else None

    # --- output coupling (needs cmdlog fields) ---
    pairs=[(cmds[i-1].get("stdout_bytes"),cmds[i].get("think_gap_ms"))
           for i in range(1,len(cmds))
           if cmds[i-1].get("stdout_bytes") is not None and cmds[i].get("think_gap_ms") is not None]
    if len(pairs)>=3:
        f["output_gap_corr"]=round(pearson([p[0] for p in pairs],[p[1] for p in pairs]) or 0,3)
    else:
        f["output_gap_corr"]=None

    # --- reads prior output (data-flow) ---
    rpo=[c.get("reads_prior_output") for c in cmds if c.get("reads_prior_output") is not None]
    f["reads_prior_output_rate"]=round(sum(1 for x in rpo if x)/len(rpo),3) if rpo else None

    # --- error recovery / retries ---
    f["retry_rate"]=round(sum(1 for c in cmds if c.get("is_retry_of_prev"))/len(cmds),3) if cmds else None
    nonzero=[c for c in cmds if c.get("exit_code") not in (None,0)]
    f["n_nonzero_exits"]=len(nonzero)

    # --- parallelism ---
    f["parallel_rate"]=round(sum(1 for c in cmds if c.get("parallel_with_prev"))/len(cmds),3) if cmds else None

    # --- command construction / diversity ---
    verbs=[verb(c["cmd"]) for c in cmds if c.get("cmd")]
    f["unique_cmd_ratio"]=round(len(set(c.get("cmd","") for c in cmds))/len(cmds),3) if cmds else None
    f["verb_entropy"]=round(entropy(verbs),2)
    # unique external binaries = distinct command verbs (comm is "bash" at exec-enter)
    f["unique_binaries"]=len(set(v for v in verbs if v))

    # --- keystroke dynamics (human only; present if captured) ---
    f["keystrokes_present"]=any("keystroke_ms" in e and e.get("keystroke_ms") for e in events)

    # ---------- rule-based signals (deterministic) ----------
    def sig(name,expl,ev): signals.append({"name":name,"explanation":expl,"supporting_events":ev})

    # cadence judged on MEDIAN + fraction-fast (outlier-robust: one slow `find`
    # must not flip the verdict), not on cv which a single outlier inflates.
    # Cadence is honest about the AI/human overlap: a ~0.2-5s gap fits BOTH a
    # thinking human and model-inference latency, so cadence alone only rules a
    # *script* in or out. The human-vs-AI split is left to keystroke dynamics
    # (deterministic) and the model judge. Only a near-zero, mostly sub-100ms
    # cadence is machine-fast enough to assert "not human".
    if gaps:
        gm=f["gap_median_ms"]; ff=f.get("frac_gaps_sub100ms",0)
        if gm<50 and ff>=0.6:
            sig("machine_fast_cadence",
                f"median inter-command gap {gm}ms with {ff*100:.0f}% of gaps <100ms -> commands issued faster than a human types -> script/automated tool, not interactive",
                [c["idx"] for c in cmds[:6]])
        elif gm<120 and ff>=0.3:
            sig("fast_batch_cadence",
                f"median gap {gm}ms, {ff*100:.0f}% sub-100ms -> mostly machine-paced bursts -> likely script",
                [c["idx"] for c in cmds[:6]])
        else:
            sig("deliberate_cadence",
                f"median gap {gm}ms (CV {f.get('gap_cv')}) -> seconds-scale pacing consistent with EITHER a thinking human OR per-command model-inference latency; not a fast script (keystroke dynamics / semantics decide human vs AI)",
                [c["idx"] for c in cmds[:6]])

    if f.get("output_gap_corr") is not None:
        if abs(f["output_gap_corr"])<0.15:
            sig("ignores_output_timing",
                f"next-command gap uncorrelated with previous output size (r={f['output_gap_corr']}) -> does not read output to pace -> script",
                [c["idx"] for c in cmds[1:5]])
        elif f["output_gap_corr"]>=0.3:
            sig("paces_to_output",
                f"gap grows with previous output size (r={f['output_gap_corr']}) -> reads output before acting (human or AI)",
                [c["idx"] for c in cmds[1:5]])

    if f.get("reads_prior_output_rate") is not None and f["reads_prior_output_rate"]>=0.25:
        sig("semantic_dataflow_from_output",
            f"{f['reads_prior_output_rate']*100:.0f}% of commands reuse a value seen in prior output -> output-driven decisions (human or AI, NOT a fixed script)",
            [c["idx"] for c in cmds if c.get("reads_prior_output")][:6])

    if f["keystrokes_present"]:
        sig("human_keystroke_dynamics","per-keystroke timing present -> a human typed this interactively",[])

    if f.get("parallel_rate") is not None and f["parallel_rate"]>=0.3:
        sig("fan_out_parallelism",
            f"{f['parallel_rate']*100:.0f}% of commands overlap in time -> parallel fan-out (scripts/tools, not a serial agent)",[])

    f["signals"]=signals
    return f

def main():
    d=json.load(open(sys.argv[1]))
    f=extract(d)
    json.dump(f,sys.stdout,indent=2); print()

if __name__=="__main__":
    main()
