"""Functional / robustness tests (v2): schema, abstention, bad input (no model)."""
import _bootstrap  # noqa: F401
from features import extract
from classify import classify, CLASSES
import fixtures as fx

VERDICTS = set(CLASSES) | {"unknown"}
MODES = {"interactive", "automated", "adaptive", "hybrid", "unknown"}


def test_empty_session_is_unknown():
    r = classify(fx.empty_session())
    assert r["actor"] == "unknown"
    assert r["confidence"] == 0.3
    assert r["evidence_quality"]["level"] == "low"


def test_malformed_input_does_not_crash():
    f = extract(fx.malformed_missing_cmd())          # must not raise
    assert isinstance(f, dict) and "signals" in f and "availability" in f
    r = classify(fx.malformed_missing_cmd())         # must not raise
    assert r["actor"] == "unknown"


def test_short_session_abstains():
    r = classify(fx.short_deliberate())
    assert r["actor"] == "unknown"


def test_output_schema_complete():
    r = classify(fx.ai_adaptive())
    for k in ("session_id", "verdict", "actor", "execution_mode", "confidence",
              "score_type", "evidence_quality", "signals", "contradictory_evidence",
              "missing_evidence", "reason_for_abstention", "model_judgment",
              "ground_truth_label"):
        assert k in r, f"missing key {k}"
    assert r["actor"] in VERDICTS
    assert r["execution_mode"] in MODES
    assert 0.0 <= r["confidence"] <= 1.0
    for dim in ("telemetry_completeness", "timestamp_consistency", "process_tree",
                "command_output_correlation", "interaction_telemetry"):
        assert dim in r["evidence_quality"]["dimensions"]


def test_every_signal_is_tagged_and_cites_events():
    r = classify(fx.ai_adaptive())
    det = [s for s in r["signals"] if s.get("source") == "deterministic"]
    assert det, "expected deterministic signals"
    for s in det:
        assert "name" in s and "explanation" in s
        assert "supporting_events" in s and isinstance(s["supporting_events"], list)
        assert s.get("kind") in ("observation", "derived", "inference")


def test_feature_availability_tristate():
    f = extract(fx.script_fast())        # no keystrokes, no events
    av = f["availability"]
    assert av["keystrokes"] == "not_collectable"
    assert av["filesystem"] == "not_collectable"
    for v in av.values():
        assert v in ("observed", "not_collectable", "not_applicable")


def test_feature_keys_present():
    f = extract(fx.ai_adaptive())
    for k in ("n_commands", "gap_median_ms", "output_gap_corr",
              "reads_prior_output_rate", "typing_quality", "verb_entropy",
              "availability", "fs_sensitive_hits"):
        assert k in f, f"missing feature {k}"
