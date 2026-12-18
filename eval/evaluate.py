#!/usr/bin/env python3
"""
Evaluation harness: classify every session in data/sessions/ and score the
verdicts against ground-truth labels. Prints a per-session table, per-class
accuracy, and a confusion matrix. Optionally uses the model-judgment layer.

Which sessions are "held-out" (never looked at while tuning signals/thresholds)
is recorded in eval/manifest.json; this script reports train vs held-out
accuracy separately so the held-out number is the honest one.

Usage: evaluate.py <sessions_dir> [--judge] [--model m] [--host h]
"""
import sys, os, json, glob, argparse
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skill", "scripts"))
from classify import classify, CLASSES

def load_manifest():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest.json")
    if os.path.exists(p): return json.load(open(p))
    return {"train": [], "holdout": [], "evasion": []}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sessions_dir")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--model", default="llama3.2:1b")
    ap.add_argument("--host", default="10.0.2.2:11434")
    a = ap.parse_args()
    man = load_manifest()

    def split_of(sid):
        for s in ("train", "holdout", "evasion", "external_human"):
            if sid in man.get(s, []): return s
        return "unlisted"

    rows = []
    for fp in sorted(glob.glob(os.path.join(a.sessions_dir, "*.json"))):
        d = json.load(open(fp))
        sid = d.get("session_id", os.path.basename(fp)[:-5])
        r = classify(d, use_judge=a.judge, host=a.host, model=a.model)
        truth = r.get("ground_truth_label")
        # evasion sessions are AI agents whose ground truth is ai_agent
        rows.append({"sid": sid, "split": split_of(sid), "truth": truth,
                     "verdict": r["verdict"], "conf": r["confidence"],
                     "mj": r["model_judgment"].get("verdict") if r["model_judgment"].get("available") else "-"})

    print(f"{'session':<26}{'split':<16}{'truth':<10}{'verdict':<10}{'conf':<6}{'judge':<9}{'ok'}")
    print("-"*84)
    for r in rows:
        ok = "OK" if r["verdict"] == r["truth"] else "XX"
        print(f"{r['sid']:<26}{r['split']:<16}{str(r['truth']):<10}{r['verdict']:<10}"
              f"{r['conf']:<6}{str(r['mj']):<9}{ok}")

    # accuracy by split
    print("\nAccuracy by split:")
    for sp in ("train", "holdout", "evasion", "external_human", "unlisted"):
        g = [r for r in rows if r["split"] == sp]
        if not g: continue
        acc = sum(1 for r in g if r["verdict"] == r["truth"]) / len(g)
        print(f"  {sp:<10} {acc*100:5.1f}%  ({sum(1 for r in g if r['verdict']==r['truth'])}/{len(g)})")

    # confusion matrix (all labeled sessions)
    labs = list(CLASSES) + ["unknown"]
    print("\nConfusion matrix (rows=truth, cols=verdict):")
    print(" "*12 + "".join(f"{c:<10}" for c in labs))
    for t in CLASSES:
        line = f"{t:<12}"
        for v in labs:
            n = sum(1 for r in rows if r["truth"] == t and r["verdict"] == v)
            line += f"{n:<10}"
        print(line)

if __name__ == "__main__":
    main()
