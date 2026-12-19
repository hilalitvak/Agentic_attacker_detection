"""Adversarial tests (v2): evasion and tamper land in the honest bucket, not a
confident wrong verdict. These pin the documented behaviour so the boundaries are
tracked, never silently broken."""
import _bootstrap  # noqa: F401
from classify import classify
import fixtures as fx


def test_evasive_ai_abstains_not_overclaimed():
    # AI told to act human (injected delays, no keystrokes) is genuinely adaptive but
    # NOT separable from an adaptive script -> unknown, never a confident ai_agent.
    r = classify(fx.ai_evasive())
    assert r["execution_mode"] == "adaptive"
    assert r["actor"] == "unknown", (r["actor"], r["basis"])


def test_script_faking_adaptation_still_script():
    # A script that reads prior output on every command but runs at machine speed:
    # the fast cadence betrays the faked adaptation -> automated -> script.
    r = classify(fx.script_faking_adaptive())
    assert r["actor"] == "script", (r["actor"], r["execution_mode"])
    assert r["execution_mode"] == "automated"


def test_forged_keystrokes_caught_by_contradiction():
    # Human-cadence keystrokes injected into a machine-fast script must NOT read as
    # human: the cross-signal contradiction forces abstention.
    r = classify(fx.forged_keystrokes())
    assert r["actor"] == "unknown", (r["actor"], r["basis"])
    assert any("forgery" in c or "machine-fast" in c for c in r["contradictory_evidence"])


def test_human_paste_abstains_never_human():
    # A pasted block (sparse/implausible keystrokes + automated cadence) is a human,
    # but is not separable from a script here -> unknown, and crucially not "human".
    r = classify(fx.paste_block())
    assert r["actor"] == "unknown", r["actor"]
    assert r["actor"] != "human"


def test_adaptive_no_keystrokes_boundary_documented():
    r = classify(fx.human_paste())
    assert r["actor"] == "unknown" and r["actor"] != "human"
