"""
LLM-judge test harness (v2).

Exercises the OPTIONAL model-judgment layer end-to-end against a live Ollama if one
is reachable; otherwise SKIPS (never fails the suite for a missing model).

In v2 the judge is ADVISORY only, and runs only in the ambiguous bucket (adaptive
mode, actor currently unknown, evidence not low). When it runs, this asserts the
contract: well-formed output, a model signal attached, and - importantly - it may at
most supply a LOW-confidence lean (<=0.55), never a high-confidence or contradictory
verdict. The weak local model's opinion correctness is explicitly NOT asserted.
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
    # advisory only: the judge may lean but never asserts a high-confidence actor
    assert r["confidence"] <= 0.55, (r["confidence"], mj)
    assert any(s.get("source") == "model" for s in r["signals"])


def test_judge_disabled_by_default():
    r = classify(fx.ai_adaptive())                 # no --judge
    assert r["model_judgment"]["available"] is False


def test_judge_not_invoked_for_confident_verdict():
    # a confident deterministic human verdict must never call the judge
    r = classify(fx.human_typed(), use_judge=True, host=HOST, model=MODEL)
    assert r["actor"] == "human"
    assert r["model_judgment"]["available"] is False
