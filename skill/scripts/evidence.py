#!/usr/bin/env python3
"""
Evidence Quality Layer (Stage 1 of the hierarchical classifier).

Evaluates whether the available telemetry is sufficient and trustworthy, BEFORE
any actor/execution-mode decision. Uses EXPLICIT rules (not an averaged score),
each with a stated rationale, so a verdict can always answer "what was missing
and why did that cap confidence".

Levels:
  high   - complete command + event telemetry, consistent timestamps, rooted
           process tree, per-command output captured.
  medium - execution timeline intact but a layer is missing (e.g. trace-only
           script with no per-command stdout, or no/weak interaction telemetry).
  low    - incomplete telemetry, too few commands, or inconsistent timestamps:
           not enough to attribute reliably -> bias toward `unknown`.
"""

def assess(f, d):
    meta = d.get("meta", {})
    events = d.get("events", [])
    avail = f.get("availability", {})
    dims, reasons = {}, []

    nc = f.get("n_commands", 0); ne = f.get("n_events", 0)
    if nc == 0 and ne == 0:
        dims["telemetry_completeness"] = "missing"; reasons.append("no command or event layer captured")
    elif nc < 3:
        dims["telemetry_completeness"] = "thin"; reasons.append(f"only {nc} command(s) - too few for session-level statistics")
    else:
        dims["telemetry_completeness"] = "ok"

    ts = [e.get("ts_ms") for e in events if e.get("ts_ms") is not None]
    mono = all(ts[i] <= ts[i+1] for i in range(len(ts)-1)) if len(ts) > 1 else True
    dims["timestamp_consistency"] = "ok" if mono else "inconsistent"
    if not mono: reasons.append("event timestamps are not monotonic (clock/merge problem)")

    dims["process_tree"] = "rooted" if (int(meta.get("session_root_pid") or 0)) else "unrooted"
    if dims["process_tree"] == "unrooted":
        reasons.append("no session_root_pid: subtree pruning not anchored, tree may be partial")

    dims["command_output_correlation"] = avail.get("output_coupling", "not_collectable")
    if avail.get("output_coupling") != "observed":
        reasons.append("per-command stdout not captured (trace-only) -> output-coupling unavailable; do NOT read as output-blind")

    tq = f.get("typing_quality", "none")
    dims["interaction_telemetry"] = {"human_typing": "reliable",
                                     "sparse_or_implausible": "unreliable",
                                     "none": "absent"}[tq]
    if tq == "sparse_or_implausible":
        reasons.append("keystroke stream sparse or implausibly fast (paste / synthetic) -> unreliable as human evidence")

    # ---- explicit level rules ----
    if dims["telemetry_completeness"] in ("missing", "thin") or dims["timestamp_consistency"] == "inconsistent":
        level = "low"
    elif dims["command_output_correlation"] == "observed" and dims["process_tree"] == "rooted":
        level = "high"
    else:
        level = "medium"

    return {"level": level, "dimensions": dims, "reasons": reasons}


# what each level permits the downstream classifier to claim
CONF_CAP = {"high": 0.9, "medium": 0.7, "low": 0.4}
