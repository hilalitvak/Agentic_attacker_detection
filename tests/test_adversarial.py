"""Adversarial tests: evasion and the known boundaries (documented, not hidden)."""
import _bootstrap  # noqa: F401
from classify import classify
import fixtures as fx


def test_evasive_ai_still_detected():
    # AI told to act human (injected delays, no keystrokes) is still an agent,
    # because it injects whole command lines -> no keystroke dynamics.
    r = classify(fx.ai_evasive())
    assert r["verdict"] == "ai_agent", (r["verdict"], r["deterministic"]["scores"])


def test_script_faking_adaptation_still_script():
    # A script that reads prior output on every command (faking adaptation) is
    # still caught by machine-fast cadence -> script.
    r = classify(fx.script_faking_adaptive())
    assert r["verdict"] == "script", (r["verdict"], r["deterministic"]["scores"])


def test_human_paste_is_a_known_false_positive():
    # KNOWN LIMITATION: a human pasting a prepared block has no keystroke timing and
    # looks output-driven -> classified ai_agent (or unknown), NOT human. We assert
    # the documented behaviour so the boundary is tracked, not silently broken.
    r = classify(fx.human_paste())
    assert r["verdict"] in ("ai_agent", "unknown"), r["verdict"]
    assert r["verdict"] != "human"
