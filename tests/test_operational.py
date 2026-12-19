"""Operational-behaviour tests: recon/inventory/network signals from events[].

These describe EXECUTION MODE and INTENT (what the activity does to the host), and
are explicitly actor-agnostic - a human pentester, an AI agent and a script all scan.
So they must NOT, by themselves, move the actor verdict toward ai_agent.
"""
import _bootstrap  # noqa: F401
from features import extract
from classify import classify
import fixtures as fx


def test_sensitive_path_access_detected():
    f = extract(fx.recon_automated())
    assert f["fs_sensitive_categories"] >= 3
    hits = f["fs_sensitive_hits"]
    assert "credential_access" in hits and "cloud_metadata" in hits
    names = {s["name"] for s in f["signals"]}
    assert "sensitive_resource_access" in names


def test_network_fanout_detected():
    f = extract(fx.recon_automated())
    assert f["net_connects"] >= 8
    assert "network_fan_out" in {s["name"] for s in f["signals"]}


def test_operational_signals_do_not_force_ai_actor():
    # output-blind automated recon with heavy sensitive access is still SCRIPT,
    # never promoted to ai_agent by the recon intent.
    r = classify(fx.recon_automated())
    assert r["actor"] == "script", (r["actor"], r["execution_mode"])


def test_operational_signals_are_observations_or_inferences():
    f = extract(fx.recon_automated())
    for s in f["signals"]:
        if s["name"] in ("sensitive_resource_access", "network_fan_out", "process_enumeration"):
            assert s["kind"] in ("observation", "inference")
