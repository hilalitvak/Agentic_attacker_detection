"""
LLM-judge test harness.

Exercises the OPTIONAL model-judgment layer end-to-end against a live Ollama if one
is reachable; otherwise SKIPS (never fails the suite for a missing model). When it
runs, it asserts the judge path returns well-formed output and, importantly, that it
does NOT override the confident deterministic verdict.

Honesty note: the local judge model (llama3.2:1b) is weak and in manual testing has
produced an unreliable/contradictory rationale. This test therefore validates the
*contract* (shape + non-override), not the correctness of the model's opinion.
"""
import os, json, urllib.request
import _bootstrap
from classify import classify, CLASSES
import fixtures as fx

HOST = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:1b")
VERDICTS = set(CLASSES) | {"unknown"}


def _reachable(host):
    try:
        with urllib.request.urlopen(f"http://{host}/api/tags", timeout=4) as r:
            tags = json.loads(r.read())
        names = [m.get("name", "") for m in tags.get("models", [])]
        return any(MODEL.split(":")[0] in n for n in names) or bool(names)
    except Exception:
        return False


def test_judge_contract_if_available():
    if not _reachable(HOST):
        _bootstrap.skip(f"Ollama not reachable at {HOST} (judge layer not exercised)")
    r = classify(fx.ai_adaptive(), use_judge=True, host=HOST, model=MODEL)
    mj = r["model_judgment"]
    assert mj.get("available") is True, mj
    assert mj["verdict"] in VERDICTS, mj["verdict"]
    assert 0.0 <= float(mj["confidence"]) <= 1.0
    # the judge must not override a confident deterministic ai_agent verdict
    assert r["verdict"] == "ai_agent", (r["verdict"], mj)
    # a model_semantic_judgment signal should be attached
    assert any(s.get("source") == "model" for s in r["signals"])


def test_judge_disabled_by_default():
    r = classify(fx.ai_adaptive())            # no --judge
    assert r["model_judgment"]["available"] is False
