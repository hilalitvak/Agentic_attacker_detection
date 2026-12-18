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

Output is structured JSON: `{verdict, confidence (0..1), signals[]}` where every
signal cites the specific events/commands behind it.

## When to use
- You have a session JSON in the schema produced by `collector/normalize.py`
  (see `../docs/PROPOSAL.md` for the schema and telemetry rationale).
- You want an explainable verdict, not a black box: each signal names the events
  that triggered it, and the deterministic and model-judgment contributions are
  reported separately.

## How it works (two explicitly separated layers)

**1. Deterministic layer — `scripts/features.py` + `scripts/classify.py` (no model).**
Pure code over the telemetry. Reproducible, cheap, fully explainable. It computes
behavioral features and fires rule-based signals, then scores the three classes.
This decides the easy cases outright and produces a pre-verdict for the hard ones.
Key features and the intuition behind each:

- **Inter-command cadence** (`gap_median_ms`, `frac_gaps_sub100ms`, `gap_cv`):
  a script issues commands faster than a human can type (sub-100 ms, hundreds/min);
  a human and an AI agent both pause for ~0.2–5 s. So cadence cleanly rules a
  *script* in or out, but **cannot by itself separate human from AI** — they
  overlap in the seconds range. This overlap is the crux of the problem.
- **Output coupling** (`output_gap_corr`): does the pause before command *n+1*
  grow with the size of command *n*'s output? A human/agent reads output before
  acting; a script does not look at output at all.
- **Semantic data-flow** (`reads_prior_output_rate`): does a command reuse a value
  (pid, path, user, IP) that appeared in earlier output? Output-driven decisions
  indicate human or AI, never a fixed script.
- **Keystroke dynamics** (`keystrokes_present`): per-keystroke inter-key timing on
  the PTY. **This is the decisive human-vs-AI signal**: a human types character by
  character; scripts and AI agents inject whole command lines at once. Present ⇒
  human; absent (with interactive/adaptive behaviour) ⇒ agent-leaning.
- **Error recovery / retries** (`retry_rate`), **parallel fan-out**
  (`parallel_rate`), **command diversity** (`verb_entropy`, `unique_binaries`).

**2. Model-judgment layer — the LLM judge in `classify.py` (optional, `--judge`).**
Only invoked for the genuinely ambiguous human-vs-AI case (overlapping cadence, no
keystrokes). The model reads the command sequence + output samples and judges
**semantics**: goal-directed reasoning and output-driven next steps (AI) vs typos,
muscle-memory, personal paths and tangents (human) vs a fixed uniform plan (script).
It **breaks ties and tunes confidence; it never overrides a high-confidence
deterministic verdict** and never flips a `script` call. This keeps the system
mostly deterministic and auditable, using the model only where code genuinely
cannot decide.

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
  "verdict": "ai_agent|human|script|unknown",
  "confidence": 0.0,
  "signals": [
    {"name": "...", "explanation": "...", "supporting_events": [<idx>...],
     "source": "deterministic|model", "favors": "ai_agent|human|script|interactive"}
  ],
  "deterministic": {"scores": {...}, "margin": 0.0, "ranked": [...]},
  "model_judgment": {"available": true, "verdict": "...", "confidence": 0.0, "rationale": "..."}
}
```
`confidence` rises with the separation (margin) between the top two class scores
and with agreement between the deterministic and model layers.

## Decision summary
1. Real keystroke timing present → **human** (high confidence).
2. Else machine-fast cadence + output-blind pacing + fan-out → **script**.
3. Else deliberate, output-driven, whole-line-injected activity → **ai_agent**
   (confirmed/tie-broken by the model judge).
4. Insufficient or conflicting evidence → **unknown**.

## Limitations & evasion
- Cadence alone cannot separate human from AI; the system leans on keystroke
  dynamics and semantics instead. An agent that is NOT fed per-keystroke timing
  (whole-line injection) therefore stays detectable even when it is told to "act
  human" and inserts random delays — see `../eval/evasion.md`.
- A human who *pastes* whole commands produces no keystroke dynamics and can look
  agent-like; the model judge and semantic/tangent cues mitigate this.
- Very short sessions (< ~4 commands) often return `unknown` by design.
- The model-judgment layer needs a reachable LLM endpoint; without it the skill
  still returns a deterministic verdict (lower confidence on ambiguous sessions).

See `../README.md` for architecture, dataset, evaluation and where AI assistance
was used versus where design decisions were made by hand.
