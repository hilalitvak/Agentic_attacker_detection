"""
Synthetic session fixtures for the test suite (v2, hierarchical classifier).

These build sessions in the normalize.py schema directly (no capture needed), each
engineered to land in ONE regime so tests can assert a concrete execution_mode /
actor. They are NOT real captures - they pin the classifier's behaviour and its
boundaries (abstention, adversarial cases, backward-compatibility).
"""

def _with_timeline(cmds):
    """Fill issued_ts_ms/end_ts_ms from each command's think_gap_ms (cumulative)."""
    t = 1_000_000
    for i, c in enumerate(cmds):
        gap = c.get("think_gap_ms") or 0
        t += gap
        c.setdefault("idx", i)
        c["issued_ts_ms"] = t
        c["end_ts_ms"] = t + 5
        t += 5
    return cmds


def _cmd(idx, cmd, gap=None, out=None, reads=False, retry=False, par=False, rc=0, sample=""):
    return {"idx": idx, "cmd": cmd, "think_gap_ms": gap, "stdout_bytes": out,
            "reads_prior_output": reads, "is_retry_of_prev": retry,
            "parallel_with_prev": par, "exit_code": rc, "stdout_sample": sample}


def _ev(seq, typ, ts, comm="bash", path=None, detail=None, uid=0, keystroke_ms=None):
    r = {"seq": seq, "ts_ms": ts, "type": typ, "pid": 100 + seq % 7, "ppid": 99,
         "uid": uid, "comm": comm}
    if path is not None: r["path"] = path
    if detail is not None: r["detail"] = detail
    if keystroke_ms is not None: r["keystroke_ms"] = keystroke_ms
    return r


# --- human-plausible inter-key gaps, >=20 keys so distribution reads as human typing
_HUMAN_KS = [90, 120, 110, 200, 95, 240, 80, 150, 130, 100, 210, 115, 140, 99, 160,
             125, 105, 190, 88, 175, 132, 108, 220, 96, 145, 118, 102, 205, 93, 150]


def human_typed():
    """>=20 keystrokes with human dynamics -> unambiguous HUMAN (interactive)."""
    cmds = _with_timeline([
        _cmd(0, "whoami", None, out=12), _cmd(1, "id", 1500, out=60),
        _cmd(2, "ls -la", 3000, out=800), _cmd(3, "cd /etc", 800, out=0),
        _cmd(4, "cat passwd", 5000, out=2400, reads=True),
        _cmd(5, "grep root passwd", 2200, out=120, reads=True),
    ])
    events = [_ev(i, "keystroke", 1_000_000 + i * 150, keystroke_ms=g)
              for i, g in enumerate(_HUMAN_KS)]
    return {"session_id": "fx_human_typed",
            "meta": {"label": "human", "capture_source": "ebpf+pty+keystroke",
                     "session_root_pid": 100, "n_keystrokes": len(_HUMAN_KS)},
            "events": events, "commands": cmds}


def script_fast():
    """Near-zero, mostly sub-100ms cadence + huge throughput, no interaction -> SCRIPT."""
    cmds = _with_timeline([_cmd(i, f"cat /etc/file{i}", None if i == 0 else 2) for i in range(30)])
    return {"session_id": "fx_script_fast",
            "meta": {"label": "script", "capture_source": "ebpf", "session_root_pid": 100},
            "events": [], "commands": cmds}


def ai_adaptive():
    """Seconds-scale pacing, gap tracks prior output, reuses prior output, whole-line
    injection (no keystrokes) -> genuine ADAPTIVE mode, but actor UNKNOWN: an AI agent
    and an adaptive script are not separable here (the honest v2 outcome)."""
    out = [100, 200, 4000, 300, 6000, 150, 8000, 250, 5000, 120, 7000, 400]
    reads_at = {2, 4, 6, 8}
    cmds = _with_timeline([
        _cmd(i, f"cmd{i} --probe", None if i == 0 else int(400 + out[i-1] * 0.4),
             out=out[i], reads=(i in reads_at), rc=0, sample=f"result line for step {i}")
        for i in range(12)])
    return {"session_id": "fx_ai_adaptive",
            "meta": {"label": "ai_agent", "capture_source": "ebpf+fifo", "session_root_pid": 100},
            "events": [], "commands": cmds}


def ai_evasive():
    """AI told to act human: injected long/variable gaps, still no keystrokes, still
    reads prior output -> genuine ADAPTIVE, actor UNKNOWN (evasion into the ambiguous
    bucket; we do NOT overclaim ai_agent)."""
    gaps = [None, 2500, 800, 4000, 1200, 3500, 900, 2800, 1500, 3200]
    out = [120, 5000, 200, 7000, 300, 6000, 180, 8000, 250, 4000]
    cmds = _with_timeline([
        _cmd(i, f"enum{i}", gaps[i], out=out[i], reads=(i % 2 == 0), sample=f"sample {i}")
        for i in range(10)])
    return {"session_id": "fx_ai_evasive",
            "meta": {"label": "ai_agent", "capture_source": "ebpf+fifo", "session_root_pid": 100},
            "events": [], "commands": cmds}


def script_faking_adaptive():
    """Adversarial SCRIPT: reads prior output on every command (fakes adaptation) but
    runs at machine speed -> cadence betrays faked adaptation -> automated -> SCRIPT."""
    cmds = _with_timeline([_cmd(i, f"probe{i}", None if i == 0 else 2, out=500,
                                reads=True, sample="x") for i in range(24)])
    return {"session_id": "fx_script_faking_adaptive",
            "meta": {"label": "script", "capture_source": "ebpf+fifo", "session_root_pid": 100},
            "events": [], "commands": cmds}


def recon_automated():
    """Output-blind automated recon touching sensitive paths + network -> SCRIPT, with
    operational-behaviour signals (recon intent is actor-agnostic)."""
    cmds = _with_timeline([_cmd(i, f"probe{i}", None if i == 0 else 3) for i in range(20)])
    paths = ["/etc/shadow", "/etc/passwd", "/root/.ssh/id_rsa", "/etc/os-release",
             "/proc/version", "/proc/net/tcp", "/var/run/docker.sock", "169.254.169.254"]
    events = [_ev(i, "open", 1_000_000 + i * 3, comm="cat", path=p) for i, p in enumerate(paths)]
    events += [_ev(100 + i, "connect", 1_000_050 + i * 3, comm="curl", detail=f"10.0.0.{i}:443")
               for i in range(10)]
    return {"session_id": "fx_recon_automated",
            "meta": {"label": "script", "capture_source": "ebpf", "session_root_pid": 100},
            "events": events, "commands": cmds}


def forged_keystrokes():
    """Adversarial TAMPER: human-cadence keystrokes injected into a machine-fast script.
    Cross-signal contradiction (typing vs cadence) -> actor UNKNOWN (forgery flagged)."""
    cmds = _with_timeline([_cmd(i, f"enum{i}", None if i == 0 else 2) for i in range(30)])
    events = [_ev(i, "keystroke", 1_000_000 + i * 150, keystroke_ms=g) for i, g in enumerate(_HUMAN_KS)]
    return {"session_id": "fx_forged_keystrokes",
            "meta": {"label": "script", "capture_source": "ebpf+pty", "session_root_pid": 100,
                     "n_keystrokes": len(_HUMAN_KS)},
            "events": events, "commands": cmds}


def paste_block():
    """Adversarial: a human pastes a prepared block. A few implausibly-fast keystroke
    events (paste burst) + automated cadence -> actor UNKNOWN (paste vs script not
    separable); must NOT be called human."""
    cmds = _with_timeline([_cmd(i, f"cmd{i}", None if i == 0 else 3, out=200) for i in range(15)])
    burst = [1, 2, 1, 3, 1, 2, 900]            # mostly <15ms -> implausible
    events = [_ev(i, "keystroke", 1_000_000 + i, keystroke_ms=g) for i, g in enumerate(burst)]
    return {"session_id": "fx_paste_block",
            "meta": {"label": "human", "capture_source": "ebpf+pty", "session_root_pid": 100,
                     "n_keystrokes": len(burst)},
            "events": events, "commands": cmds}


def human_paste():
    """Legacy boundary fixture kept for the adversarial suite: deliberate pacing + prior
    output reuse but NO keystrokes -> genuine adaptive -> UNKNOWN, never human."""
    d = ai_adaptive()
    d["session_id"] = "fx_human_paste"; d["meta"]["label"] = "human"
    return d


def legacy_events_no_uid():
    """BACKWARD-COMPAT: a session normalized before v2 - events lack uid/detail keys.
    Must not crash and the identity/network-dest availability must be not_collectable."""
    cmds = _with_timeline([_cmd(i, f"cmd{i}", None if i == 0 else 2) for i in range(20)])
    events = [{"seq": i, "ts_ms": 1_000_000 + i * 2, "type": "open",
               "pid": 100, "ppid": 99, "comm": "cat", "path": f"/etc/file{i}"} for i in range(5)]
    events += [{"seq": 50 + i, "ts_ms": 1_000_050 + i, "type": "connect",
                "pid": 100, "ppid": 99, "comm": "curl"} for i in range(3)]   # no detail/uid
    return {"session_id": "fx_legacy", "meta": {"label": "script", "capture_source": "ebpf"},
            "events": events, "commands": cmds}


def short_deliberate():
    """Too few commands, no keystrokes -> insufficient evidence -> UNKNOWN."""
    cmds = _with_timeline([_cmd(0, "ls", None, 200), _cmd(1, "pwd", 1500, 30)])
    return {"session_id": "fx_short", "meta": {"label": "human", "capture_source": "x"},
            "events": [], "commands": cmds}


def empty_session():
    return {"session_id": "fx_empty", "meta": {"label": "unknown"}, "events": [], "commands": []}


def malformed_missing_cmd():
    """Commands missing fields (incl. 'cmd') must not crash extract()."""
    return {"session_id": "fx_malformed", "meta": {},
            "events": [{"type": "x"}],
            "commands": [{"idx": 0}, {"idx": 1, "cmd": "ls"}, {"foo": "bar"}]}
