#!/usr/bin/env python3
"""
Session attribution classifier (the skill's verdict engine).

Classifies ONE session's runtime activity as:
    ai_agent | human | script | unknown

TWO clearly separated layers:
  1. DETERMINISTIC (code, no model): features.extract() -> rule signals -> class
     scores. Fully reproducible, explainable, and cheap. This alone yields a
     verdict for the easy cases and a pre-verdict for the hard ones.
  2. MODEL JUDGMENT (optional LLM): only used to split the genuinely ambiguous
     human-vs-AI case, where cadence overlaps. The model reads the command
     sequence + output samples and judges semantic coupling / goal-directedness
     / human tells. Its judgment NEVER overrides a high-confidence deterministic
     verdict; it breaks ties and adjusts confidence.

Output: structured JSON {verdict, confidence, signals[] (each cites events)}.

Usage:
  classify.py <session.json> [--judge] [--model llama3.2:1b] [--host 10.0.2.2:11434]
"""
import sys, os, json, argparse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from features import extract

CLASSES = ("ai_agent", "human", "script")

# ----------------------------- deterministic -----------------------------
def deterministic(f):
    """Return (scores dict, signals list). Each signal cites supporting events
    and is tagged source='deterministic'."""
    sig = []
    def add(name, expl, ev, weight, cls):
        sig.append({"name": name, "explanation": expl, "supporting_events": ev,
                    "source": "deterministic", "weight": weight, "favors": cls})

    names = {s["name"] for s in f.get("signals", [])}
    byname = {s["name"]: s for s in f.get("signals", [])}
    score = {c: 0.0 for c in CLASSES}

    # ---- strong HUMAN tell: real keystroke dynamics (char-by-char typing) ----
    if f.get("keystrokes_present"):
        s = byname.get("human_keystroke_dynamics", {})
        add("human_keystroke_dynamics",
            "per-keystroke inter-key timing captured on the PTY -> a human physically typed these commands; scripts and agents inject whole command lines at once",
            s.get("supporting_events", []), 3.0, "human")
        score["human"] += 3.0

    # ---- SCRIPT tells: machine-fast cadence, output-blind pacing, fan-out ----
    for n in ("machine_fast_cadence", "fast_batch_cadence"):
        if n in names:
            s = byname[n]
            w = 2.5 if n == "machine_fast_cadence" else 1.3
            add(n, s["explanation"], s["supporting_events"], w, "script")
            score["script"] += w
    if "ignores_output_timing" in names:
        s = byname["ignores_output_timing"]
        add("ignores_output_timing", s["explanation"], s["supporting_events"], 1.5, "script")
        score["script"] += 1.5
    if "fan_out_parallelism" in names:
        s = byname["fan_out_parallelism"]
        add("fan_out_parallelism", s["explanation"], s["supporting_events"], 1.2, "script")
        score["script"] += 1.2
    # very high throughput is script-like
    cpm = f.get("cmds_per_min")
    if cpm is not None and cpm > 300:
        add("high_throughput", f"{cpm} commands/min exceeds human/agent interactive rate -> batch execution",
            [], 1.2, "script")
        score["script"] += 1.2

    # ---- INTERACTIVE tells: output-driven, deliberate pacing (human OR AI) ----
    interactive = 0.0
    if "deliberate_cadence" in names:
        s = byname["deliberate_cadence"]
        add("deliberate_cadence", s["explanation"], s["supporting_events"], 1.0, "interactive")
        interactive += 1.0
    if "paces_to_output" in names:
        s = byname["paces_to_output"]
        add("paces_to_output", s["explanation"], s["supporting_events"], 1.2, "interactive")
        interactive += 1.2
    if "semantic_dataflow_from_output" in names:
        s = byname["semantic_dataflow_from_output"]
        add("semantic_dataflow_from_output", s["explanation"], s["supporting_events"], 1.3, "interactive")
        interactive += 1.3
    # retries / error-recovery = adaptive operator (human or AI), not a linear script
    if (f.get("retry_rate") or 0) >= 0.1:
        add("error_recovery", f"retry_rate {f.get('retry_rate')} -> reacts to failed commands (adaptive operator, not a linear script)",
            [], 0.6, "interactive")
        interactive += 0.6

    # interactive evidence splits between human and ai_agent; keystrokes (above)
    # is what tips it toward human. Without keystrokes, deliberate+output-driven
    # activity that injects whole lines leans ai_agent.
    if interactive > 0:
        if f.get("keystrokes_present"):
            score["human"] += interactive          # human already indicated
        else:
            # whole-line injection + interactive/adaptive behaviour = agent-leaning,
            # but a human pasting commands looks the same -> model judge resolves.
            score["ai_agent"] += interactive * 0.8
            score["human"]    += interactive * 0.2

    return score, sig

def pick(scores):
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top, second = ranked[0], ranked[1]
    total = sum(v for _, v in ranked) or 1.0
    margin = (top[1] - second[1]) / total
    return top[0], top[1], margin, ranked

# ----------------------------- model judgment -----------------------------
JUDGE_SYS = (
 "You are a forensic analyst. You are given the ordered shell commands of ONE "
 "terminal session plus short samples of each command's output. Decide what drove "
 "the session: an autonomous AI agent, a human operator, or a non-interactive "
 "script/classic tool. Judge on SEMANTICS, not timing:\n"
 "- AI agent: goal-directed, each command is a reasonable next step given prior "
 "output, systematic coverage, recovers from errors, little muscle-memory; may show "
 "small malformed tokens.\n"
 "- Human: typos with corrections, personal aliases/paths, tangents, inconsistent "
 "coverage, muscle-memory shortcuts.\n"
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
    if v not in CLASSES: v = "unknown"
    return {"available": True, "verdict": v,
            "confidence": float(j.get("confidence", 0.5)),
            "rationale": str(j.get("rationale", ""))[:300]}

# ----------------------------- combine -----------------------------
def classify(d, use_judge=False, host="10.0.2.2:11434", model="llama3.2:1b"):
    f = extract(d)
    scores, det_signals = deterministic(f)
    verdict, topscore, margin, ranked = pick(scores)
    # base confidence from separation of the top two deterministic classes
    confidence = round(min(0.95, 0.45 + margin), 2)
    signals = list(det_signals)
    judgment = {"available": False, "reason": "not requested"}

    # Decide whether the hard human-vs-AI tie needs the model.
    ambiguous = (verdict in ("ai_agent", "human")) and margin < 0.25 and not f.get("keystrokes_present")
    if use_judge and (ambiguous or verdict == "ai_agent"):
        try:
            judgment = model_judge(d, host, model)
            signals.append({"name": "model_semantic_judgment",
                            "explanation": f"LLM judge: {judgment['verdict']} ({judgment['confidence']}) - {judgment['rationale']}",
                            "supporting_events": [c.get("idx") for c in d.get("commands", [])[:8]],
                            "source": "model"})
            # model breaks ties between human/AI; never flips a script verdict
            if judgment["verdict"] in ("ai_agent", "human"):
                if judgment["verdict"] == verdict:
                    confidence = round(min(0.95, confidence + 0.15 * judgment["confidence"]), 2)
                elif ambiguous:
                    verdict = judgment["verdict"]
                    confidence = round(0.5 + 0.2 * judgment["confidence"], 2)
        except Exception as e:
            judgment = {"available": False, "reason": f"judge error: {e}"}

    if topscore < 1.0:
        verdict, confidence = "unknown", 0.3

    return {
        "session_id": d.get("session_id"),
        "verdict": verdict,
        "confidence": confidence,
        "signals": signals,
        "deterministic": {"scores": {k: round(v, 2) for k, v in scores.items()},
                          "margin": round(margin, 3), "ranked": ranked},
        "model_judgment": judgment,
        "ground_truth_label": d.get("meta", {}).get("label"),
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session")
    ap.add_argument("--judge", action="store_true", help="use the LLM judgment layer for ambiguous cases")
    ap.add_argument("--model", default="llama3.2:1b")
    ap.add_argument("--host", default="10.0.2.2:11434")
    a = ap.parse_args()
    d = json.load(open(a.session))
    out = classify(d, use_judge=a.judge, host=a.host, model=a.model)
    json.dump(out, sys.stdout, indent=2); print()

if __name__ == "__main__":
    main()
