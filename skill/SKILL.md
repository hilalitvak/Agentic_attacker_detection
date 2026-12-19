---
name: session-attribution
description: >
  Classify what drove ONE terminal/session's runtime activity: an AI agent, a
  human operator, or an automated script / classic tool. Use when you have a
  captured session (eBPF exec/exit/open/connect telemetry, optional PTY keystroke
  and per-command output timing) and need a labeled verdict with confidence and
  cited evidence. The hardest and most important distinction is AI agent vs
  classic automated script; this skill is built around that boundary.
---

# Session Attribution Skill

Given one captured session, decide **who or what was at the keyboard**:

| verdict    | meaning                                                             |
|------------|---------------------------------------------------------------------|
| `human`    | a person typing interactively at a terminal                         |
| `script`   | a non-interactive program / classic tool running a fixed plan       |
| `ai_agent` | an LLM-driven agent deciding each command from the previous output  |
| `unknown`  | not enough evidence to separate the classes                         |

The classifier is **hierarchical and abstaining**: it reports an `execution_mode`
(the behavioural axis) with confidence, and asserts an `actor` **only when the
evidence can actually separate the classes**. An adaptive, machine-entered session
with no provenance returns `actor = unknown` on purpose — an AI agent and an adaptive
script are not separable by runtime behaviour alone. Output is structured JSON with
`execution_mode`, `actor`/`verdict`, a `confidence` **separation score** (not a
probability), `evidence_quality`, and tagged `signals[]`, `contradictory_evidence`,
`missing_evidence`. See `../docs/ARCHITECTURE_V2.md`.

## When to use
- You have a session JSON in the schema produced by `collector/normalize.py`
  (see `../docs/PROPOSAL.md` for the schema and telemetry rationale).
- You want an explainable verdict, not a black box: each signal names the events
  that triggered it, and the deterministic and model-judgment contributions are
  reported separately.

## How it works (four explicitly separated stages)

Pure code over the telemetry (`scripts/features.py`, `scripts/evidence.py`,
`scripts/classify.py`); the LLM judge is optional and advisory. Full diagram and
schema in `../docs/ARCHITECTURE_V2.md`.

**Stage 1 — Evidence Quality (`evidence.py`).** Explicit rules over telemetry
completeness, timestamp consistency, process-tree rooting, output-coupling
availability, and interaction reliability → `high | medium | low`, which **caps** the
final confidence. Feature **availability** is a tri-state (`observed |
not_collectable | not_applicable`) so a missing telemetry layer is never read as an
observed zero.

**Stage 2 — Execution mode.** `interactive | automated | adaptive | hybrid |
unknown`, from:
- **Cadence** (`gap_median_ms`, `frac_gaps_sub100ms`): sub-human cadence ⇒ automated.
- **Output coupling / data-flow** (`output_gap_corr`, `reads_prior_output_rate`):
  reacting to output ⇒ adaptive — **but only if the pacing could plausibly consume
  the output**; output reuse at machine-fast cadence is *faked* adaptation ⇒ automated.
- **Keystroke dynamics** (distribution, below) ⇒ interactive.

**Stage 3 — Actor**, asserted only where evidence separates the classes:
- **Keystroke dynamics** — not mere presence but the *distribution* (median, CV,
  fraction implausibly fast <15 ms). A plausible human distribution ⇒ `human`. A
  paste or forged stream does **not** qualify.
- **Output-blind automation** with no interaction telemetry ⇒ `script`.
- **Adaptive + machine-entered + no provenance** ⇒ `unknown` (abstain): an AI agent
  and an adaptive script are behaviourally identical here.
- **Cross-signal contradictions** (human-cadence keystrokes on machine-fast commands →
  possible forgery; automated cadence with sparse keystrokes → possible human paste)
  ⇒ `unknown`, flagged — never a confident guess.

Operational-behaviour features (sensitive/inventory access, `/proc` enumeration,
network fan-out from `events[]`) feed execution mode and an **intent** flag for
triage. They are **actor-agnostic** (humans, agents and scripts all scan) and never
push the actor toward `ai_agent`.

**Stage 4 — Confidence + explainability.** A `separation_score` (not a probability)
capped by evidence quality, plus `signals[]` tagged `observation | derived |
inference`, `contradictory_evidence`, `missing_evidence`, and `reason_for_abstention`.

**Optional LLM judge (`--judge`).** Advisory only, invoked **only** in the ambiguous
adaptive-`unknown` bucket (evidence not low). It may add a low-confidence lean
(≤0.55); it never overrides a confident deterministic verdict and never fires for a
`human`/`script` call.

## Usage

```bash
# deterministic only (fast, no model):
python3 scripts/classify.py <session.json>

# add the model-judgment layer for ambiguous human-vs-AI cases:
python3 scripts/classify.py <session.json> --judge --model llama3.2:1b --host 10.0.2.2:11434

# just the raw feature vector + signals:
python3 scripts/features.py <session.json>
```

## Output schema
```json
{
  "session_id": "...",
  "verdict": "ai_agent|human|script|unknown",      // backward-compat alias of actor
  "actor":   "ai_agent|human|script|unknown",
  "execution_mode": "interactive|automated|adaptive|hybrid|unknown",
  "confidence": 0.0,
  "score_type": "separation_score_not_probability",
  "evidence_quality": {"level": "high|medium|low", "dimensions": {...}, "reasons": [...]},
  "reason_for_abstention": "...|null",
  "contradictory_evidence": ["..."],
  "missing_evidence": ["..."],
  "behavioral_lean": {"lean": "ai_agent|script|none", "margin": 0.0, "notes": [...]},
  "signals": [
    {"name": "...", "explanation": "...", "supporting_events": [<idx>...],
     "kind": "observation|derived|inference", "source": "deterministic|model", "favors": "..."}
  ],
  "model_judgment": {"available": false, "...": "..."}
}
```
`confidence` is a separation score capped by `evidence_quality.level`
(high≤0.9, medium≤0.7, low≤0.4); it is **not** a calibrated probability.

## Decision summary
1. Reliable human keystroke **dynamics** (plausible distribution) → **human**.
2. Output-blind automation, no interaction telemetry → **script**.
3. Adaptive (reacts to output), machine-entered, no provenance → **unknown**
   (`execution_mode = adaptive` reported with confidence; optional judge may lean).
4. Cross-signal contradiction (forged keystrokes, paste) → **unknown**, flagged.
5. Insufficient evidence / very short session → **unknown**.

## Limitations & evasion
- **No positive AI attribution from behaviour alone** — by design. An AI agent and an
  adaptive script are indistinguishable without command-provenance / agent-identity /
  trace-integrity, which runtime syscalls don't provide; the verdict lists this under
  `missing_evidence`. See `../audit/ADVERSARIAL_REVIEW.md` and `../eval/evasion.md`.
- **Wrapper/argv masking**: an AI driving a single wrapper binary reads as automated →
  `script` (a conservative false-negative, e.g. `b4_wrapped`). Tracked for future work.
- A **paste** or **forged keystrokes** are not trusted as human; they abstain and are
  flagged, rather than classified.
- Very short sessions (< ~3–4 commands) return `unknown` by design.
- The judge needs a reachable LLM endpoint; without it the deterministic verdict stands
  (the judge only ever affects the adaptive-`unknown` bucket).

See `../README.md` for architecture, dataset, evaluation and where AI assistance
was used versus where design decisions were made by hand.
