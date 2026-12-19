#!/usr/bin/env python3
"""
Evaluation harness (v2). Classifies every session and scores the HIERARCHICAL output
against ground-truth labels, with metrics that fit an abstaining classifier:

  - precision-when-committed : of the sessions where we asserted an actor (not
                               `unknown`), how many were right. This is the number
                               that matters for a detector that is allowed to abstain.
  - abstention rate          : how often we returned `unknown` (abstaining on the
                               genuinely ambiguous adaptive bucket is CORRECT, not a
                               miss, so it is reported separately, never as an error).
  - dangerous misattributions: a human or script asserted as ai_agent, or a non-human
                               asserted as human. These are the costly errors; target 0.
  - execution-mode distribution per truth class (the behavioural axis).

Which sessions are held-out is in eval/manifest.json; train vs held-out is reported
separately so the held-out number is the honest one.

Usage: evaluate.py <sessions_dir> [more_dirs...] [--judge] [--model m] [--host h]
"""
import sys, os, json, glob, argparse
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skill", "scripts"))
from classify import classify, CLASSES

def load_manifest():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest.json")
    return json.load(open(p)) if os.path.exists(p) else {}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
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
    for d in a.dirs:
        for fp in sorted(glob.glob(os.path.join(d, "*.json"))):
            sess = json.load(open(fp))
            sid = sess.get("session_id", os.path.basename(fp)[:-5])
            r = classify(sess, use_judge=a.judge, host=a.host, model=a.model)
            rows.append({"sid": sid, "split": split_of(sid), "truth": r.get("ground_truth_label"),
                         "actor": r["actor"], "mode": r["execution_mode"], "conf": r["confidence"]})

    print(f"{'session':<24}{'split':<14}{'truth':<10}{'actor':<10}{'mode':<12}{'conf':<6}{'result'}")
    print("-" * 88)
    for r in rows:
        if r["actor"] == "unknown":
            res = "abstain"
        elif r["actor"] == r["truth"]:
            res = "OK"
        else:
            res = "WRONG" + (" (DANGER)" if (r["actor"] == "ai_agent" and r["truth"] in ("human", "script"))
                             or (r["actor"] == "human" and r["truth"] != "human") else "")
        print(f"{r['sid']:<24}{r['split']:<14}{str(r['truth']):<10}{r['actor']:<10}{r['mode']:<12}{r['conf']:<6}{res}")

    committed = [r for r in rows if r["actor"] != "unknown"]
    correct = sum(1 for r in committed if r["actor"] == r["truth"])
    danger = [r for r in committed if (r["actor"] == "ai_agent" and r["truth"] in ("human", "script"))
              or (r["actor"] == "human" and r["truth"] != "human")]
    print("\n" + "=" * 60)
    print(f"  sessions                 : {len(rows)}")
    print(f"  committed (actor != unknown): {len(committed)}")
    print(f"  precision when committed : {correct}/{len(committed)}"
          f" = {100*correct/len(committed):.0f}%" if committed else "  n/a")
    print(f"  abstentions (unknown)    : {len(rows)-len(committed)}")
    print(f"  DANGEROUS misattributions: {len(danger)}  (target 0)")
    for r in danger:
        print(f"      {r['sid']}: {r['truth']} -> {r['actor']} ({r['conf']})")
    print("=" * 60)

    print("\nExecution-mode distribution per truth class:")
    truths = sorted(set(r["truth"] for r in rows if r["truth"]))
    modes = ["interactive", "automated", "adaptive", "hybrid", "unknown"]
    print(" " * 12 + "".join(f"{m:<12}" for m in modes))
    for t in truths:
        line = f"{t:<12}"
        for m in modes:
            line += f"{sum(1 for r in rows if r['truth']==t and r['mode']==m):<12}"
        print(line)

    print("\nPrecision-when-committed by split (held-out is the honest number):")
    for sp in ("train", "holdout", "evasion", "external_human", "unlisted"):
        g = [r for r in committed if r["split"] == sp]
        if not g: continue
        c = sum(1 for r in g if r["actor"] == r["truth"])
        print(f"  {sp:<16} {c}/{len(g)} = {100*c/len(g):.0f}%")

if __name__ == "__main__":
    main()
