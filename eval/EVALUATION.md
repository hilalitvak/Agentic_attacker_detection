# Evaluation — baseline (v1) vs improved (v2)

Both classifiers were run on the **same** sessions (`data/sessions/` + `data/challenge/`,
n=24) with no model judge. v1 is the previous single-stage actor classifier, recovered
from git (`git show HEAD:…/classify.py`) and executed unchanged — these are **measured
runs, not recalled numbers**. Reproduce with:

```bash
python3 eval/evaluate.py data/sessions data/challenge          # v2 (this repo)
# baseline: check out the pre-v2 commit and run the same command
```

## Headline

| metric | v1 (baseline) | v2 (improved) |
|---|---|---|
| sessions | 24 | 24 |
| committed verdicts (actor ≠ unknown) | 17 | 8 |
| precision **when committed** | 14/17 = **82%** | 7/8 = **88%** |
| held-out precision when committed | — | 2/2 = **100%** |
| abstentions (`unknown`) | 7 | 16 |
| **dangerous misattributions** | **2** | **0** |

"Dangerous" = a human or script asserted as `ai_agent`, or a non-human asserted as
`human`. These are the errors a runtime security product actually pays for (a
confident wrong attribution routed to response). v2 drives them to zero.

## What changed, per session (the honest trade)

v2 commits on fewer sessions but is never dangerously wrong. Every v1 verdict that
v2 turned into an abstention was one v1 could not actually justify:

| session | truth | v1 | v2 | why the change is correct |
|---|---|---|---|---|
| `c3_adaptive` | script | **ai_agent 0.95** ❌ DANGER | `unknown` / adaptive | an adaptive script that reads output is behaviourally identical to an AI agent; v1 overclaimed |
| `d1_human_stripped` | human | **ai_agent 0.95** ❌ DANGER | `unknown` / adaptive | keystrokes were stripped; with no interaction telemetry the honest answer is "can't tell", not "AI" |
| `c2_paste` | human | human 0.7 | `unknown` / automated | a pasted block is not separable from a script; v1 was right only by luck |
| `d1_forged_keystrokes` | script | script 0.55 | `unknown` / hybrid | forged human-cadence keystrokes; v2 flags the typing-vs-cadence contradiction instead of trusting either |
| `ai_enum_*`, `b2_fewsteps` | ai_agent | ai_agent 0.95 | `unknown` / adaptive | correct execution_mode (adaptive) is reported with confidence; actor abstains for want of provenance |

Preserved correct detections (unchanged intent): `human_01`, `human_02` → human 0.9;
`script_enum_01/03`, `script_py_01`, `a2_script`, `c1_slowscript` → script.

Remaining committed error in v2: `b4_wrapped` (AI driving a wrapper binary) →
`script`. This is a conservative **false-negative** (an AI called a script), not a
dangerous false-positive, and is the wrapper/argv-resolution gap tracked for Tier 2.

## Execution-mode axis (new in v2, reported independently of actor)

```
            interactive automated  adaptive  hybrid  unknown
ai_agent        0           1          5        0       0
human           2           1          1        0       5      <- 5 = Schonlau (command-names only)
script          1           5          1        1       1
```

Execution mode is where the signal actually is: AI sessions are confidently
**adaptive**, scripts **automated**, live humans **interactive**. The product value is
"flag adaptive, machine-entered execution touching sensitive resources for review" —
actionable without ever having to overclaim *who* the actor is.

## Honesty notes (per the review's constraints)

- The Schonlau rows are **real public human command logs** but contain command *names
  only* — no timing, output, or keystrokes — so they correctly classify `unknown`
  (abstention), and are **not** counted as positive human validation.
- Synthetic captures (`ai_enum_*`, `script_*`, `c*`, `d*`) are engineered fixtures,
  not production data; numbers above are over a tiny, partly-synthetic set and are
  **not** a production accuracy claim.
- No tuning was done against the held-out split; the held-out figure (100% of 2
  committed) is small-n and reported as-is, not inflated.

## Ranked remaining issues (not fixed in Tier 1)

1. **Wrapper / argv masking** (`b4_wrapped`): an AI driving a single wrapper binary
   reads as automated → script. Needs argv/exec-tree resolution. *Tier 2.*
2. **No positive AI attribution without provenance**: by design v2 abstains on the
   adaptive bucket. Closing this needs command-provenance / agent-identity /
   trace-integrity telemetry, which runtime syscalls don't provide. *Design limit,
   documented.*
3. **Confidence is a separation score, not a calibrated probability**: too few, partly
   synthetic sessions to fit/validate Platt/isotonic (would need Brier/ECE on real
   data). Not claimed as calibrated. *Needs real captures.*
4. **LLM judge value unquantified**: wired as an advisory low-confidence lean in the
   adaptive bucket only; its marginal value needs a labelled adaptive-bucket set to
   measure. *Tier 2.*
5. **Short sessions abstain** (`a4_short`): too little behaviour to decide. Acceptable.
