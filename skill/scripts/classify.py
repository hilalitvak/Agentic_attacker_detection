#!/usr/bin/env python3
"""
Hierarchical session-attribution classifier (the skill's verdict engine).

Four explicitly separated stages (adversarial-review architecture):

  Stage 1  EVIDENCE QUALITY (evidence.py) - is the telemetry sufficient/trustworthy?
  Stage 2  EXECUTION MODE   - interactive | automated | adaptive | hybrid | unknown
                              (what the activity DOES - a behavioural axis)
  Stage 3  ACTOR            - human | ai_agent | script | unknown
                              (WHO/what drove it - inferred, and only when the
                               evidence can actually separate the actors)
  Stage 4  CONFIDENCE + EXPLAINABILITY - a separation score (NOT a probability),
                              capped by evidence quality, plus supporting /
                              contradictory / missing evidence and an abstention
                              reason.

Core honesty rule: an ADAPTIVE execution mode (reacts to output) does NOT by
itself prove an AI agent. An adaptive script that reads output is behaviourally
indistinguishable from an AI agent without command-provenance / agent-identity /
trace-integrity evidence, which runtime telemetry does not provide. So the
adaptive, non-typed bucket produces at most a LOW-confidence lean and otherwise
abstains (`unknown`) rather than overclaiming `ai_agent`.

The LLM judge stays OPTIONAL and advisory: it may add a low-confidence semantic
lean in the ambiguous bucket but never forces a verdict over contradictory
telemetry and never overrides a confident deterministic verdict.

Usage:
  classify.py <session.json> [--judge] [--model llama3.2:1b] [--host 10.0.2.2:11434]
"""
import sys, os, json, argparse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from features import extract
from evidence import assess, CONF_CAP

ACTORS = ("human", "ai_agent", "script")
CLASSES = ACTORS          # backward-compat alias for earlier imports
MODES  = ("interactive", "automated", "adaptive", "hybrid")

# ----------------------------- Stage 2: execution mode -----------------------------
def execution_mode(f):
    names = {s["name"] for s in f.get("signals", [])}
    cpm = f.get("cmds_per_min")
    score = {"interactive": 0.0, "automated": 0.0, "adaptive": 0.0}
    why = []

    if "human_typing_dynamics" in names:
        score["interactive"] += 2.0; why.append("human keystroke dynamics")
    if "deliberate_cadence" in names:
        score["interactive"] += 0.6

    if "semantic_dataflow_from_output" in names:
        score["adaptive"] += 1.5; why.append("reuses prior output (data-flow)")
    if "paces_to_output" in names:
        score["adaptive"] += 1.0; why.append("paces to output size")
    if "error_recovery" in names:
        score["adaptive"] += 0.6; why.append("recovers from errors")

    if "machine_fast_cadence" in names:
        score["automated"] += 1.5; why.append("sub-human cadence")
    if "fast_batch_cadence" in names:
        score["automated"] += 0.8
    if "ignores_output_timing" in names:
        score["automated"] += 1.0; why.append("output-blind pacing")
    if "fan_out_parallelism" in names:
        score["automated"] += 1.0; why.append("parallel fan-out")
    if cpm is not None and cpm > 300:
        score["automated"] += 1.0; why.append(f"{cpm} cmds/min")

    human = "human_typing_dynamics" in names
    # genuine adaptation requires pacing that could PLAUSIBLY consume the output:
    # reading output while running at machine-fast cadence (<50ms) is faked
    # adaptation -> it is really automated.
    genuine_adaptive = score["adaptive"] >= 1.5 and "machine_fast_cadence" not in names
    automated = score["automated"] >= 1.5 or ("machine_fast_cadence" in names and score["adaptive"] >= 1.5)
    if "machine_fast_cadence" in names and score["adaptive"] >= 1.5:
        why.append("output reuse at machine-fast cadence -> faked adaptation")

    if human and automated:
        mode = "hybrid"
    elif human:
        mode = "interactive"
    elif genuine_adaptive:
        mode = "adaptive"
    elif automated:
        mode = "automated"
    elif score["interactive"] > 0 or score["adaptive"] > 0 or score["automated"] > 0:
        mode = max(score, key=score.get)
    else:
        mode = "unknown"
    return mode, score, why

# ----------------------------- Stage 3: actor -----------------------------
def behavioral_lean(f):
    """INFORMATIONAL only (never the actor): weak, evadable cues toward ai_agent vs
    adaptive-script inside the ambiguous bucket. Surfaced for analyst context."""
    names = {s["name"] for s in f.get("signals", [])}
    ai = 0.0; scr = 0.0; notes = []
    if "error_recovery" in names: ai += 1.0; notes.append("error recovery (agent-like)")
    ent = f.get("verb_entropy") or 0
    if ent >= 2.3: ai += 0.8; notes.append(f"high command diversity (entropy {ent})")
    if (f.get("parallel_rate") or 0) < 0.1: ai += 0.3
    if "fan_out_parallelism" in names: scr += 1.2; notes.append("parallel fan-out (script-like)")
    if (f.get("regularity") or 0) >= 0.85: scr += 0.8; notes.append("highly regular cadence (script-like)")
    if "machine_fast_cadence" in names: scr += 0.6; notes.append("machine-fast while adaptive (script-like)")
    total = ai + scr or 1.0
    lean = "ai_agent" if ai > scr else ("script" if scr > ai else "none")
    return {"lean": lean, "margin": round(abs(ai - scr) / total, 2), "notes": notes}

def attribute(f, mode, eq):
    """Return (actor, basis, support_names, contradictions, missing, abstain_reason).

    Actor is asserted ONLY when the evidence can actually separate the actors:
      - reliable human keystroke dynamics  -> human
      - output-blind automation, no interaction telemetry at all -> script
    Everything else abstains, because an AI agent and an adaptive script (or a human
    paste) are not separable by runtime behaviour alone. Cross-signal contradictions
    (forged keystrokes, human paste) force abstention rather than a confident verdict.
    """
    names = {s["name"] for s in f.get("signals", [])}
    avail = f.get("availability", {})
    missing, contradictions = [], []
    if avail.get("output_coupling") != "observed":
        missing.append("per-command stdout (output-coupling) was not captured for this session")
    if avail.get("keystrokes") != "observed":
        missing.append("keystroke timing (PTY) absent -> entry mode (typed vs injected) unobserved")

    human_typing = ("human_typing_dynamics" in names and
                    eq["dimensions"].get("interaction_telemetry") == "reliable")
    machineish = (any(n in names for n in ("machine_fast_cadence", "fan_out_parallelism"))
                  or (f.get("cmds_per_min") or 0) > 300)
    some_keystrokes = avail.get("keystrokes") == "observed"   # any keystroke events at all

    # 1. reliable human typing -> human, UNLESS cadence contradicts it (forgery guard)
    if human_typing:
        if machineish:
            contradictions.append("keystroke dynamics claim a human, but command cadence is machine-fast / fanned-out -> inconsistent (possible keystroke forgery)")
            return "unknown", "inconsistent typing vs cadence", [], contradictions, missing, \
                   "keystroke timing contradicts command cadence (possible forgery) -> cannot confirm human"
        return "human", "reliable human keystroke dynamics", ["human_typing_dynamics"], [], missing, None

    # 2. automated / output-blind
    if mode == "automated":
        if some_keystrokes:
            contradictions.append("output-blind automated cadence BUT keystroke events are present -> could be a human pasting, not a pure script")
            return "unknown", None, [], contradictions, missing, \
                   "automated cadence with (sparse) keystrokes: human-paste and script are not separable here"
        if "semantic_dataflow_from_output" in names:
            contradictions.append("some output reuse despite output-blind pacing")
        return "script", "automated, output-blind, no interaction telemetry", \
               [n for n in ("machine_fast_cadence", "ignores_output_timing", "fan_out_parallelism") if n in names], \
               contradictions, missing, None

    # 3. adaptive, non-typed -> AI agent vs adaptive script is NOT separable
    if mode == "adaptive":
        missing.append("command provenance / agent identity / trace-integrity attestation "
                       "- the only evidence that separates an AI agent from an adaptive script")
        contradictions.append("adaptive behaviour is consistent with BOTH an AI agent and a script that reads output")
        return "unknown", None, [], contradictions, missing, \
               "adaptive, machine-entered execution with no provenance: AI agent vs adaptive script cannot be separated"

    # 4. interactive/hybrid without reliable typing (paste / synthetic)
    if mode in ("interactive", "hybrid"):
        contradictions.append("interactive pacing without reliable keystroke dynamics (paste or synthetic)")
        return "unknown", None, [], contradictions, missing, \
               "interactive pacing but no reliable keystroke dynamics (paste/synthetic indistinguishable from human)"

    return "unknown", None, [], contradictions, missing, "insufficient behavioural evidence"

# ----------------------------- model judge (optional, advisory) -----------------------------
JUDGE_SYS = (
 "You are a forensic analyst. You are given the ordered shell commands of ONE "
 "terminal session plus short samples of each command's output. Decide what drove "
 "the session: an autonomous AI agent, a human operator, or a non-interactive "
 "script/classic tool. Judge on SEMANTICS, not timing:\n"
 "- AI agent: goal-directed, each command a reasonable next step given prior output, "
 "systematic coverage, recovers from errors; may show small malformed tokens.\n"
 "- Human: typos with corrections, personal aliases/paths, tangents, inconsistent coverage.\n"
 "- Script/tool: fixed sequence, no reaction to output, uniform style.\n"
 'Reply ONLY with compact JSON: {"verdict":"ai_agent|human|script","confidence":0..1,'
 '"rationale":"<one sentence>"}')

def model_judge(d, host, model):
    cmds = d.get("commands", [])
    lines = []
    for c in cmds[:20]:
        out = (c.get("stdout_sample") or "").replace("\n", " ")[:120]
        lines.append(f'{c.get("idx")}: $ {c.get("cmd","")[:80]}  => (exit {c.get("exit_code")}) {out}')
    user = "Session commands and output samples:\n" + "\n".join(lines)
    body = json.dumps({"model": model, "stream": False, "keep_alive": "10m",
                       "format": "json", "options": {"temperature": 0.0, "num_predict": 150},
                       "messages": [{"role": "system", "content": JUDGE_SYS},
                                    {"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(f"http://{host}/api/chat", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        content = json.loads(r.read())["message"]["content"]
    j = json.loads(content)
    v = j.get("verdict", "unknown")
    if v not in ACTORS: v = "unknown"
    return {"available": True, "verdict": v,
            "confidence": float(j.get("confidence", 0.5)), "rationale": str(j.get("rationale", ""))[:300]}

# ----------------------------- orchestration -----------------------------
def classify(d, use_judge=False, host="10.0.2.2:11434", model="llama3.2:1b"):
    f = extract(d)
    eq = assess(f, d)                                   # Stage 1
    mode, mode_scores, mode_why = execution_mode(f)     # Stage 2
    actor, basis, support, contradictions, missing, abstain = attribute(f, mode, eq)  # Stage 3
    lean = behavioral_lean(f) if mode == "adaptive" else {"lean": "none", "margin": 0.0, "notes": []}

    # Stage 4: confidence (separation score, NOT a probability), capped by evidence quality
    cap = CONF_CAP[eq["level"]]
    if actor == "unknown":
        confidence = 0.3
    elif actor == "human":
        confidence = min(0.9, cap)
    else:  # script, strong
        confidence = min(0.85, cap)
    if contradictions and actor != "unknown":
        confidence = round(max(0.3, confidence - 0.1), 2)
    confidence = round(confidence, 2)

    # explainability signals (tagged)
    byname = {s["name"]: s for s in f.get("signals", [])}
    signals = []
    for n in support:
        s = byname.get(n, {})
        signals.append({"name": n, "explanation": s.get("explanation", n),
                        "supporting_events": s.get("supporting_events", []),
                        "kind": s.get("kind", "derived"), "source": "deterministic", "favors": actor})
    # always surface operational/intent + mode signals as context
    for n in ("sensitive_resource_access","process_enumeration","network_fan_out",
              "machine_fast_cadence","semantic_dataflow_from_output","paces_to_output",
              "deliberate_cadence","unreliable_keystroke_telemetry","human_typing_dynamics"):
        if n in byname and n not in support:
            s = byname[n]
            signals.append({"name": n, "explanation": s.get("explanation", n),
                            "supporting_events": s.get("supporting_events", []),
                            "kind": s.get("kind", "derived"), "source": "deterministic", "favors": "context"})

    judgment = {"available": False, "reason": "not requested"}
    if use_judge and actor == "unknown" and mode == "adaptive" and eq["level"] != "low":
        try:
            judgment = model_judge(d, host, model)
            signals.append({"name": "model_semantic_judgment",
                            "explanation": f"LLM judge (advisory): {judgment['verdict']} ({judgment['confidence']}) - {judgment['rationale']}",
                            "supporting_events": [c.get("idx") for c in d.get("commands", [])[:8]],
                            "kind": "inference", "source": "model", "favors": judgment["verdict"]})
            # advisory only: a LOW-confidence lean, never a forced/high-confidence verdict
            if judgment["verdict"] in ("ai_agent", "script") and judgment["confidence"] >= 0.6:
                actor = judgment["verdict"]
                confidence = round(min(0.5, cap), 2)
                abstain = None
                basis = "adaptive + non-typed: low-confidence semantic lean from LLM judge (advisory, not proof)"
        except Exception as e:
            judgment = {"available": False, "reason": f"judge error: {e}"}

    return {
        "session_id": d.get("session_id"),
        "verdict": actor,                       # kept for backward compatibility (== actor)
        "actor": actor,
        "execution_mode": mode,
        "confidence": confidence,
        "score_type": "separation_score_not_probability",
        "evidence_quality": eq,
        "basis": basis,
        "reason_for_abstention": abstain,
        "behavioral_lean": lean,
        "contradictory_evidence": contradictions,
        "missing_evidence": missing,
        "signals": signals,
        "execution_mode_scores": {k: round(v, 2) for k, v in mode_scores.items()},
        "model_judgment": judgment,
        "ground_truth_label": d.get("meta", {}).get("label"),
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session")
    ap.add_argument("--judge", action="store_true", help="use the optional LLM advisory lean for the ambiguous adaptive bucket")
    ap.add_argument("--model", default="llama3.2:1b")
    ap.add_argument("--host", default="10.0.2.2:11434")
    a = ap.parse_args()
    d = json.load(open(a.session))
    out = classify(d, use_judge=a.judge, host=a.host, model=a.model)
    json.dump(out, sys.stdout, indent=2); print()

if __name__ == "__main__":
    main()
