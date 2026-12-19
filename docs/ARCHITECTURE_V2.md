# Architecture (v2) — hierarchical, abstaining session attribution

v2 replaces the single-stage actor scorer with four explicitly separated stages, so
that *what we can observe* (execution behaviour) is never silently fused with *what we
must infer* (the actor), and so a verdict can always say what evidence was missing.

```
 session.json (collector/normalize.py)
   commands[]  (timing, output coupling, retries, parallelism, construction)
   events[]    (exec/exit + open PATHS, connect, uid)   <- operational behaviour
   meta        (capture_source, session_root_pid, n_keystrokes)
        |
        v
 ┌─────────────────────────────────────────────────────────────────────┐
 │ features.py  — deterministic feature vector + tagged signals          │
 │   • availability tri-state: observed | not_collectable | not_applicable│
 │   • keystroke DISTRIBUTION (median/CV/implausible-fast) not presence   │
 │   • operational behaviour: sensitive-path access, /proc recon,        │
 │     network fan-out  (INTENT / mode — actor-agnostic)                 │
 │   • each signal tagged kind = observation | derived | inference       │
 └─────────────────────────────────────────────────────────────────────┘
        |
        v
 ┌── Stage 1 ────────────────────────────────────────────────────────────┐
 │ evidence.py  EVIDENCE QUALITY  (explicit rules, not an average)         │
 │   completeness · timestamp consistency · process-tree rooted ·         │
 │   output-coupling available · interaction telemetry reliable           │
 │   -> level high | medium | low   (caps downstream confidence)          │
 └────────────────────────────────────────────────────────────────────────┘
        |
        v
 ┌── Stage 2 ────────────────────────────────────────────────────────────┐
 │ EXECUTION MODE  (behavioural axis — reported with confidence)          │
 │   interactive | automated | adaptive | hybrid | unknown                │
 │   genuine adaptive REQUIRES plausibly-consumable pacing: output reuse   │
 │   at machine-fast cadence = faked adaptation -> automated               │
 └────────────────────────────────────────────────────────────────────────┘
        |
        v
 ┌── Stage 3 ────────────────────────────────────────────────────────────┐
 │ ACTOR  (inferred — asserted ONLY when evidence separates the actors)   │
 │   reliable human keystroke dynamics ............... human              │
 │   output-blind automation, no interaction telemetry  script            │
 │   adaptive + machine-entered + no provenance ...... UNKNOWN (abstain)  │
 │   cross-signal contradiction (forged keys / paste)  UNKNOWN (abstain)  │
 └────────────────────────────────────────────────────────────────────────┘
        |
        v
 ┌── Stage 4 ────────────────────────────────────────────────────────────┐
 │ CONFIDENCE + EXPLAINABILITY                                            │
 │   separation_score (NOT a probability), capped by evidence quality     │
 │   signals (tagged) · contradictory_evidence · missing_evidence ·       │
 │   reason_for_abstention · behavioral_lean (informational)              │
 │   optional LLM judge: advisory low-confidence lean in adaptive bucket  │
 └────────────────────────────────────────────────────────────────────────┘
```

## The core honesty rule

> An **adaptive** execution mode (the process reacts to command output) does **not**
> by itself prove an **AI agent**. An adaptive script that reads output is
> behaviourally indistinguishable from an AI agent without command-provenance /
> agent-identity / trace-integrity evidence, which runtime telemetry does not provide.

So the adaptive, machine-entered bucket reports `execution_mode = adaptive` **with
confidence** but abstains on the actor (`actor = unknown`) and lists the provenance it
would need under `missing_evidence`. This is what removes v1's dangerous false
positives (see `eval/EVALUATION.md`).

## Operational-behaviour signals (the "not only keystrokes" requirement)

Detection is not limited to keystrokes/input interaction. From `events[]` the feature
layer derives, actor-agnostically:

- **sensitive / inventory access** — opens of `/etc/shadow`, `/etc/passwd`, `~/.ssh`,
  cloud-metadata `169.254.169.254`, `/var/run/docker.sock`, host-inventory files;
- **process / host enumeration** — scanning `/proc/<pid>/…` across many PIDs;
- **network fan-out** — many `connect()` across tools.

These feed **execution mode** and an **intent** flag for triage; they never push the
actor toward `ai_agent`, because a human pentester, an AI agent and a script all scan.
An `open` is recorded as an *observation that a path was opened*, not proof its content
was read.

## Output schema (v2)

```jsonc
{
  "session_id": "…",
  "verdict": "human|ai_agent|script|unknown",   // backward-compat alias of actor
  "actor":   "human|ai_agent|script|unknown",
  "execution_mode": "interactive|automated|adaptive|hybrid|unknown",
  "confidence": 0.0-0.95,
  "score_type": "separation_score_not_probability",
  "evidence_quality": { "level": "high|medium|low", "dimensions": {…}, "reasons": [...] },
  "basis": "…|null",
  "reason_for_abstention": "…|null",
  "behavioral_lean": { "lean": "ai_agent|script|none", "margin": 0.0, "notes": [...] },
  "contradictory_evidence": [ "…" ],
  "missing_evidence": [ "…" ],
  "signals": [ { "name","explanation","supporting_events",
                 "kind":"observation|derived|inference","source":"deterministic|model","favors" } ],
  "execution_mode_scores": {…},
  "model_judgment": { "available": false, … },
  "ground_truth_label": "…|null"
}
```

## Backward compatibility

`normalize.py` now also records per-event `uid` and connect `detail`. Session JSON
produced before v2 simply lacks those keys; the feature layer marks the corresponding
sub-signals `not_collectable` (never an observed zero) and still classifies from what
is present (`tests/test_backward_compat.py`). `verdict` is retained as an alias of
`actor`.

## Implemented vs proposed

- **Implemented (this change, pure-code, tested):** evidence-quality layer,
  execution-mode/actor split, keystroke distribution, operational-behaviour signals,
  explainability (tagged signals + contradictory/missing), separation-score capping,
  advisory judge gating, backward-compat.
- **Proposed / future (NOT implemented):** wrapper/argv resolution for masked AI;
  confidence calibration (Platt/isotonic + Brier/ECE) once real captures exist;
  provenance/agent-identity telemetry to enable positive AI attribution; a live
  20-scenario adversarial capture suite with grouped anti-leakage splits.
