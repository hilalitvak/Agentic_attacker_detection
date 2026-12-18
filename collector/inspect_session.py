#!/usr/bin/env python3
# Quick human-readable dump of a session JSON: per-command timing + verdict-relevant fields.
import sys, json
d=json.load(open(sys.argv[1]))
m=d.get("meta",{})
print(f"session={d.get('session_id')} label={m.get('label')} source={m.get('capture_source')}")
print(f"events={len(d.get('events',[]))} commands={len(d.get('commands',[]))}")
print("idx  gap_ms   dur_ms  rc  out_B  reads?  retry?  cmd")
for c in d.get("commands",[]):
    g=c.get("think_gap_ms"); dur=None
    if c.get("issued_ts_ms") and c.get("end_ts_ms"): dur=c["end_ts_ms"]-c["issued_ts_ms"]
    print(f"{c.get('idx'):>3}  {str(g):>7}  {str(dur):>6}  {str(c.get('exit_code')):>2}  "
          f"{str(c.get('stdout_bytes')):>5}  {str(c.get('reads_prior_output')):>5}  "
          f"{str(c.get('is_retry_of_prev')):>5}  {c.get('cmd','')[:50]}")
