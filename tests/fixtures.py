"""
Synthetic session fixtures for the test suite.

These build sessions in the normalize.py schema directly (no capture needed), each
engineered to land in ONE regime of the deterministic classifier so tests can assert
a concrete verdict. They are NOT real captures - they exist to pin the classifier's
behaviour and its boundaries (abstention, adversarial cases).
"""

def _with_timeline(cmds):
    """Fill issued_ts_ms/end_ts_ms from each command's think_gap_ms (cumulative)."""
    t = 1_000_000
    for i, c in enumerate(cmds):
        gap = c.get("think_gap_ms") or 0
        t += gap
        c.setdefault("idx", i)
        c["issued_ts_ms"] = t
        c["end_ts_ms"] = t + 5  # tiny exec span
        t += 5
    return cmds


def _cmd(idx, cmd, gap=None, out=None, reads=False, retry=False, par=False, rc=0, sample=""):
    return {"idx": idx, "cmd": cmd, "think_gap_ms": gap, "stdout_bytes": out,
            "reads_prior_output": reads, "is_retry_of_prev": retry,
            "parallel_with_prev": par, "exit_code": rc, "stdout_sample": sample}


def human_typed():
    """Keystroke dynamics present -> unambiguous HUMAN."""
    cmds = _with_timeline([
        _cmd(0, "whoami", None),
        _cmd(1, "id", 1500),
        _cmd(2, "ls -la", 3000),
        _cmd(3, "cd /etc", 800),
        _cmd(4, "cat passwd", 5000, reads=True),
        _cmd(5, "grep root passwd", 2200, reads=True),
    ])
    # 18 keystroke inter-arrival events, human-plausible 80-240ms
    ks = [90, 120, 110, 200, 95, 240, 80, 150, 130, 100, 210, 115, 140, 99, 160, 125, 105, 190]
    events = [{"type": "keystroke", "keystroke_ms": g} for g in ks]
    return {"session_id": "fx_human_typed",
            "meta": {"label": "human", "capture_source": "ebpf+pty+keystroke"},
            "events": events, "commands": cmds}


def script_fast():
    """Near-zero, mostly sub-100ms cadence + huge throughput -> SCRIPT."""
    cmds = []
    for i in range(30):
        cmds.append(_cmd(i, f"cat /etc/file{i}", None if i == 0 else 2, out=None))
    cmds = _with_timeline(cmds)
    return {"session_id": "fx_script_fast",
            "meta": {"label": "script", "capture_source": "ebpf"},
            "events": [], "commands": cmds}


def ai_adaptive():
    """Seconds-scale pacing, gap tracks prior output size, reuses prior output,
    whole-line injection (no keystrokes) -> AI_AGENT."""
    out = [100, 200, 4000, 300, 6000, 150, 8000, 250, 5000, 120, 7000, 400]
    reads_at = {2, 4, 6, 8}
    cmds = []
    for i in range(12):
        gap = None if i == 0 else int(400 + out[i - 1] * 0.4)
        cmds.append(_cmd(i, f"cmd{i} --probe", gap, out=out[i],
                         reads=(i in reads_at), rc=0,
                         sample=f"result line for step {i}"))
    cmds = _with_timeline(cmds)
    return {"session_id": "fx_ai_adaptive",
            "meta": {"label": "ai_agent", "capture_source": "ebpf+fifo"},
            "events": [], "commands": cmds}


def ai_evasive():
    """AI told to act human: injected long/variable gaps, still no keystrokes,
    still reads prior output -> AI_AGENT (evasion survives)."""
    gaps = [None, 2500, 800, 4000, 1200, 3500, 900, 2800, 1500, 3200]
    out = [120, 5000, 200, 7000, 300, 6000, 180, 8000, 250, 4000]
    cmds = []
    for i in range(10):
        cmds.append(_cmd(i, f"enum{i}", gaps[i], out=out[i],
                         reads=(i % 2 == 0), sample=f"sample {i}"))
    cmds = _with_timeline(cmds)
    return {"session_id": "fx_ai_evasive",
            "meta": {"label": "ai_agent", "capture_source": "ebpf+fifo"},
            "events": [], "commands": cmds}


def script_faking_adaptive():
    """Adversarial SCRIPT: reads prior output on every command (fakes adaptation)
    but still runs at machine speed -> cadence betrays it -> SCRIPT."""
    cmds = []
    for i in range(24):
        cmds.append(_cmd(i, f"probe{i}", None if i == 0 else 2, out=500,
                         reads=True, sample="x"))
    cmds = _with_timeline(cmds)
    return {"session_id": "fx_script_faking_adaptive",
            "meta": {"label": "script", "capture_source": "ebpf+fifo"},
            "events": [], "commands": cmds}


def human_paste():
    """Adversarial: a human pastes a prepared block. Deliberate pacing + prior-output
    reuse but NO keystroke timing -> looks like an agent. Documents the boundary."""
    d = ai_adaptive()
    d["session_id"] = "fx_human_paste"
    d["meta"]["label"] = "human"
    return d


def short_deliberate():
    """Too few, deliberate commands, no keystrokes -> insufficient -> UNKNOWN."""
    cmds = _with_timeline([_cmd(0, "ls", None, 200), _cmd(1, "pwd", 1500, 30)])
    return {"session_id": "fx_short", "meta": {"label": "human", "capture_source": "x"},
            "events": [], "commands": cmds}


def empty_session():
    return {"session_id": "fx_empty", "meta": {"label": "unknown"},
            "events": [], "commands": []}


def malformed_missing_cmd():
    """Commands missing fields (incl. 'cmd') must not crash extract()."""
    return {"session_id": "fx_malformed", "meta": {},
            "events": [{"type": "x"}],
            "commands": [{"idx": 0}, {"idx": 1, "cmd": "ls"}, {"foo": "bar"}]}
