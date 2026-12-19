# Part 2 — Session Attribution: AI agent vs Human vs Script

A skill that classifies **what drove one terminal session** — `ai_agent` · `human` ·
`script` · `unknown` — from runtime telemetry, returning a confidence score and
evidence that cites the exact events behind every signal.

The hard case it is built around is **AI agent vs. classic automated script**: both
are non-interactive and fast, so command *content* cannot separate them. When runtime
behaviour genuinely cannot tell them apart, the classifier **abstains** (`unknown`)
rather than guess.

> I designed the approach, telemetry and evaluation and used Claude as a
> pair-programmer — the split is in [Where AI helped](#where-ai-helped-vs-where-i-decided).
> Every evaluation number was executed; the full report and ranked issues are in
> [`eval/EVALUATION.md`](eval/EVALUATION.md).

## Architecture

```
capture ─ eBPF session_trace.bt  (exec / exit / openat / connect)
        ├ AI     → fifo_shell.sh  (cmdlog: timing, exit, stdout sample)
        ├ human  → pty_rec.py     (cmdlog + per-keystroke timing)
        └ script → runs directly under the sensor
   → normalize.py  prune to the session's pid subtree  →  session.json
   → features.py   tagged signals + availability tri-state (no model)
   → evidence.py   Stage 1: evidence quality → caps confidence
   → classify.py   Stage 2 execution_mode → Stage 3 actor (abstains unless
                   separable) → Stage 4 confidence; optional advisory LLM judge
   → JSON { execution_mode, actor, confidence, evidence_quality,
            signals[] (cite events), contradictory_evidence, missing_evidence }
```

The skill consumes **only** `session.json`, so it is independent of how the telemetry
was captured.

## Signals, and why they work

All three drivers can run the identical commands, so I do not classify *what* was
done — I classify **how each command was chosen and physically entered**:

- **cadence / throughput distribution**, **output coupling** (does the next action
  depend on the previous output?), **data-flow** (reuse of a prior output value),
  **retries**, **parallel fan-out**, **command diversity** — a script follows a fixed,
  output-blind plan; an AI reads output and adapts but emits whole command lines at
  machine speed;
- **keystroke dynamics** — the inter-key *distribution* (median / CV / fraction
  implausibly fast), not mere presence: the decisive typed-human vs. injected-line
  tell;
- **operational behaviour** — sensitive/inventory file access, `/proc` enumeration,
  network fan-out: actor-agnostic, so it informs mode and intent but never forces an
  "AI" verdict.

Telemetry behind them: eBPF `execve`/`exit`/`openat`/`connect` (a shell-independent
command timeline plus files and network dials), PTY per-keystroke timing, and
per-command stdout size/sample. Each feature records an **availability** tri-state so a
missing telemetry layer is never read as an observed zero. The core is **deterministic
and explainable**; an optional LLM judge is **advisory only** — used for the genuinely
ambiguous human-vs-AI tie, never overriding a deterministic verdict and never flipping
a `script`. Signal-by-signal rationale: [`docs/PROPOSAL.md`](docs/PROPOSAL.md).

## Design decisions & trade-offs

- **Classify the mechanism, not the content** — robust to any command set; the cost is
  giving up the (misleading) "what was run" signal.
- **Deterministic core + optional model** — cheap, auditable, reproducible; the local
  1b LLM only breaks semantic ties and cannot change a verdict.
- **Abstain over overclaim** — an adaptive, machine-entered session with no provenance
  is reported as `execution_mode = adaptive` **with confidence** but `actor = unknown`.
  This is the central call: an AI agent and an adaptive script are not separable by
  runtime behaviour alone, so asserting "AI" would be a guess.
- **Keystroke *distribution*, not presence** — defeats a paste (sparse/implausibly fast
  keys) and forged human-cadence injection, which is caught as a typing-vs-speed
  contradiction and abstains.
- **Honest data** — three generation methods (script `enum.sh` / `recon_py.py`; AI
  `agent.py` on local Ollama `llama3.2:1b`, including an evasive persona; human via PTY
  capture, `human_01/02`), plus a real public dataset (Schonlau) reported at its honest
  `unknown`. Labels come from the generation method — ground truth, not a post-hoc guess.

Measured on held-out sessions (per-class detail in [`eval/EVALUATION.md`](eval/EVALUATION.md)):

```
                          v1    v2
precision when committed  82%   88%
DANGEROUS misattributions  2     0     <- the number that matters
```

v2 turned v1's two confident false positives — a **script** and a keystroke-stripped
**human**, both called `ai_agent 0.95` — into honest `unknown`, while preserving every
correct detection (real typed humans → `human`, scripts → `script`). Evasion (an AI
told to act human) and the arms-race analysis: [`eval/evasion.md`](eval/evasion.md).

## Known limitations

1. **No positive AI attribution from behaviour alone** — by design; the adaptive bucket
   abstains. Closing it needs provenance telemetry, named in `missing_evidence`.
2. **Wrapper/argv masking** — an AI driving a single wrapper binary reads as `script`
   (a conservative false-negative).
3. **Confidence is a separation score, not a calibrated probability** — too little, and
   partly synthetic, data to calibrate honestly.
4. **Small, synthetic dataset** — a weak 1b agent, self-authored scripts, n ≈ 2–5 per
   class; the human sessions are a proof-of-path for the signal, not a rate.

## Running at scale

The deterministic layer is O(commands) per session and runs on every session cheaply,
on the node or a collector: stream eBPF → normalize → score everywhere. Escalate to the
LLM judge only on the ambiguous / high-risk minority (a small deterministic margin), so
model cost stays bounded regardless of fleet size.

## Where AI helped vs. where I decided

- **My decisions:** the thesis (classify the driver's coupling to output and mode of
  entry, not command content); keystroke dynamics as the human anchor; a deterministic,
  explainable core with the LLM confined to non-overriding tie-breaks; the telemetry
  choice (eBPF + PTY); the three-way data plan; and importing a real public dataset and
  reporting its honest `unknown` instead of faking keystroke data.
- **Where AI helped:** drafting the collector / feature / eval code from my spec and
  debugging it (bpftrace argv capture, millisecond timestamping, FIFO deadlocks); and an
  adversarial self-audit that surfaced the cadence-proxy and capture weaknesses and drove
  the v2 abstention rework.
- **Verified myself:** every evaluation number was executed, not asserted, and I kept the
  README and the self-audit consistent about the gaps.

## Repository & how to run

```
collector/  capture + normalize.py        skill/  SKILL.md + scripts (features, evidence, classify)
data/       objectives, scripts, sessions  eval/   evaluate.py, EVALUATION.md, evasion.md
docs/       PROPOSAL.md, ARCHITECTURE_V2.md tests/ run_tests.py, test_*.py
```

```bash
python3 skill/scripts/classify.py data/sessions/ai_enum_01.json          # classify one session
python3 skill/scripts/classify.py data/sessions/ai_enum_01.json --judge   # + optional LLM judge
python3 eval/evaluate.py data/sessions                                    # evaluate the dataset
python3 tests/run_tests.py                                                 # tests: 39 passed / 0 failed
```

Skill contract and output schema: [`skill/SKILL.md`](skill/SKILL.md).
