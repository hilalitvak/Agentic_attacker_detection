#!/usr/bin/env python3
"""
Normalize a captured session dir (~/cap2/<id>/) into the Part 2 session schema.
Inputs : trace.log (eBPF E/X/O/C records), meta (SESSION_ROOT_PID, label, t0/t1),
         cmdlog (optional, from fifo_shell/interactive: base64 cmd+output + timing)
Output : one JSON session document (schema in docs/PROPOSAL.md).

Run:  normalize.py <session_dir> <label> [out.json]
"""
import sys, os, json, base64, re, statistics

def parse_meta(d):
    m = {}
    p = os.path.join(d, "meta")
    if os.path.exists(p):
        for ln in open(p):
            for k in ("SESSION_ROOT_PID","label","t0","t1","driver"):
                mm = re.search(rf'{k}=(\S+)', ln)
                if mm: m[k] = mm.group(1)
    return m

def parse_trace(d):
    """Return list of raw events and a pid->ppid map."""
    evs = []; ppid = {}
    p = os.path.join(d, "trace.log")
    for ln in open(p, errors="replace"):
        ln = ln.rstrip("\n")
        if not ln or ln[0] not in "EXOC" or "|" not in ln: continue
        f = ln.split("|")
        try:
            typ = f[0]; ts = int(f[1]); pid = int(f[2]); pp = int(f[3]); uid = int(f[4])
        except (ValueError, IndexError):
            continue
        comm = f[5] if len(f) > 5 else ""
        detail = f[6] if len(f) > 6 else ""
        ppid[pid] = pp
        evs.append({"type": typ, "ts": ts, "pid": pid, "ppid": pp,
                    "uid": uid, "comm": comm, "detail": detail})
    return evs, ppid

def subtree(root, ppid):
    """All pids whose ancestry reaches root (inclusive)."""
    kids = {}
    for pid, pp in ppid.items():
        kids.setdefault(pp, []).append(pid)
    keep = set([root]); stack = [root]
    while stack:
        cur = stack.pop()
        for c in kids.get(cur, []):
            if c not in keep:
                keep.add(c); stack.append(c)
    return keep

def parse_cmdlog(d):
    cmds = []
    p = os.path.join(d, "cmdlog")
    if not os.path.exists(p): return cmds
    for ln in open(p, errors="replace"):
        ln = ln.rstrip("\n")
        if not ln.startswith("C|"): continue
        f = ln.split("|")
        if len(f) < 8: continue
        try:
            idx=int(f[1]); t0=int(f[2]); t1=int(f[3]); rc=int(f[4]); b=int(f[5])
        except ValueError:
            continue
        cmd = base64.b64decode(f[6]).decode("utf-8","replace")
        sample = base64.b64decode(f[7]).decode("utf-8","replace")
        cmds.append({"idx":idx,"issued_ts_ms":t0,"end_ts_ms":t1,"exit_code":rc,
                     "stdout_bytes":b,"cmd":cmd,"stdout_sample":sample})
    return cmds

def parse_keystrokes(d):
    """Return sorted list of per-keystroke epoch-ms timestamps (human PTY only)."""
    p = os.path.join(d, "keystroke.log")
    ts = []
    if os.path.exists(p):
        for ln in open(p, errors="replace"):
            if ln.startswith("K|"):
                try: ts.append(int(ln.strip().split("|")[1]))
                except (ValueError, IndexError): pass
    return sorted(ts)

TOK = re.compile(r'[A-Za-z0-9_./-]{4,}')
def reads_prior(cmd, prior_outputs):
    blob = "\n".join(prior_outputs)
    for t in set(TOK.findall(cmd)):
        if t in ("sudo","bash","grep","cat","head","tail","find","null") or t.startswith("/etc") or t.startswith("/tmp"):
            continue
        if t in blob:
            return True
    return False

def main():
    d = sys.argv[1]; label = sys.argv[2] if len(sys.argv)>2 else "null"
    out = sys.argv[3] if len(sys.argv)>3 else os.path.join(d, "session.json")
    meta = parse_meta(d)
    root = int(meta.get("SESSION_ROOT_PID", "0") or 0)
    evs, ppid = parse_trace(d)
    keep = subtree(root, ppid) if root else set(ppid)
    evs = [e for e in evs if e["pid"] in keep]
    evs.sort(key=lambda e: (e["ts"], e["pid"]))

    # events[]
    # NOTE: uid is carried on EVERY event, and connect carries its detail
    # (destination), so the Evidence-Quality and operational-behavior layers can
    # use identity and network telemetry. Older session.json files (normalized
    # before this change) simply lack these keys -> the classifier treats them as
    # `not_collectable`, never as an observed zero.
    events = []
    for i,e in enumerate(evs):
        rec = {"seq":i,"ts_ms":e["ts"],"type":{"E":"exec","X":"exit","O":"open","C":"connect"}[e["type"]],
               "pid":e["pid"],"ppid":e["ppid"],"uid":e.get("uid"),"comm":e["comm"]}
        if e["type"]=="E": rec["cmd"]=e["detail"].strip()
        if e["type"]=="O": rec["path"]=e["detail"]
        if e["type"]=="C": rec["detail"]=e["detail"]
        events.append(rec)

    # commands[]
    cmdlog = parse_cmdlog(d)
    commands = []
    if cmdlog:   # interactive / fifo driver: authoritative command layer
        prior_out=[]; prev_end=None
        for c in cmdlog:
            gap = (c["issued_ts_ms"]-prev_end) if prev_end is not None else None
            commands.append({"idx":c["idx"],"cmd":c["cmd"],
                "issued_ts_ms":c["issued_ts_ms"],"end_ts_ms":c["end_ts_ms"],
                "think_gap_ms":gap,"exit_code":c["exit_code"],"stdout_bytes":c["stdout_bytes"],
                "reads_prior_output":reads_prior(c["cmd"],prior_out),
                "is_retry_of_prev": bool(commands) and c["cmd"].split()[:1]==commands[-1]["cmd"].split()[:1] and commands[-1]["exit_code"]!=0,
                "parallel_with_prev": False})
            prior_out.append(c["stdout_sample"]); prev_end=c["end_ts_ms"]
    else:        # script driver: derive commands from exec events in the subtree
        execs=[e for e in evs if e["type"]=="E"]
        prev=None
        for i,e in enumerate(execs):
            gap=(e["ts"]-prev["ts"]) if prev else None
            commands.append({"idx":i,"cmd":e["detail"].strip(),
                "issued_ts_ms":e["ts"],"end_ts_ms":None,"think_gap_ms":gap,
                "exit_code":None,"stdout_bytes":None,"reads_prior_output":None,
                "is_retry_of_prev": bool(prev) and e["detail"].split()[:1]==prev["detail"].split()[:1],
                "parallel_with_prev": bool(prev) and abs(e["ts"]-prev["ts"])<2})
            prev=e

    # keystroke dynamics (human PTY sessions) -> per-keystroke events
    kts = parse_keystrokes(d)
    n_keys = len(kts)
    if n_keys >= 2:
        prev = kts[0]
        for t in kts[1:]:
            gap = t - prev
            # only intra-burst gaps (<4s) reflect typing cadence; longer = thinking
            if 0 < gap <= 4000:
                events.append({"seq": len(events), "ts_ms": t, "type": "keystroke",
                               "pid": root, "ppid": 0, "comm": "pty", "keystroke_ms": gap})
            prev = t
    src = "ebpf+pty+keystroke" if n_keys else ("ebpf+pty" if cmdlog else "ebpf")

    doc = {"session_id":os.path.basename(d.rstrip("/")),
           "meta":{"capture_source":src,
                   "label":label,"session_root_pid":root,"n_keystrokes":n_keys,
                   "t0":meta.get("t0"),"t1":meta.get("t1")},
           "events":events,"commands":commands}
    json.dump(doc, open(out,"w"), indent=2)
    gaps=[c["think_gap_ms"] for c in commands if c["think_gap_ms"] is not None]
    print(f"wrote {out}: {len(events)} events, {len(commands)} commands, "
          f"median_gap={statistics.median(gaps) if gaps else 'NA'}ms")

if __name__=="__main__":
    main()
