"""Backward-compatibility tests: v2 must read session.json produced before v2.

Older normalizer output lacks the new per-event `uid` and connect `detail` keys.
The classifier must not crash, must mark those sub-signals `not_collectable` (never
an observed zero), and must still produce a verdict from what IS present.
"""
import _bootstrap  # noqa: F401
from features import extract
from classify import classify
import fixtures as fx


def test_legacy_events_do_not_crash():
    f = extract(fx.legacy_events_no_uid())            # must not raise
    r = classify(fx.legacy_events_no_uid())           # must not raise
    assert "actor" in r and "execution_mode" in r


def test_missing_uid_is_not_collectable_not_zero():
    f = extract(fx.legacy_events_no_uid())
    assert f["availability"]["identity_uid"] == "not_collectable"
    assert f["uid_distinct"] is None                  # absence, not an observed 0
    assert f["availability"]["network_dest"] == "not_collectable"


def test_filesystem_still_read_from_legacy_opens():
    # open paths WERE present in old captures -> filesystem signals still work
    f = extract(fx.legacy_events_no_uid())
    assert f["availability"]["filesystem"] == "observed"
    assert f["fs_total_opens"] == 5


def test_legacy_automated_still_classifies_script():
    r = classify(fx.legacy_events_no_uid())
    assert r["actor"] == "script", (r["actor"], r["execution_mode"])
