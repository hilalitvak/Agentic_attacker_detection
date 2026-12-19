# Part 2 — Session Attribution: AI agent vs Human vs Script

A skill that classifies **what drove one terminal session's runtime activity** —
`ai_agent` · `human` · `script` (classic tool/automation) · `unknown` — from
runtime telemetry, with a confidence score and evidence that cites the exact events
behind every signal.

The hardest and most important distinction, and the one this project is built
around, is **AI agent vs. classic automated script**: both are non-interactive and
fast, so command *content* alone cannot separate them.

> Scope note: I designed the approach, telemetry, and evaluation and used Claude as a
> pair-programmer — the split is in [§11](#11-where-ai-helped-vs-where-i-decided). A
> candid self-audit (I asked the assistant to attack my own work) is in [`audit/`](audit/).

> **v2 (hierarchical, abstaining).** After an adversarial review I split the single
> actor verdict into four stages — **evidence quality → execution mode → actor →
> confidence** — and made the classifier **abstain** instead of overclaiming. An
> adaptive session with no keystrokes and no provenance is reported as
> `execution_mode = adaptive` **with confidence** but `actor = unknown`: an AI agent
> and an adaptive script are not separable by runtime behaviour alone. This removed
> both of v1's confident false positives (a script and a stripped-telemetry human that
> v1 called `ai_agent` at 0.95) — **dangerous misattributions 2 → 0**, precision when
> committed 82% → 88%. Detection also now covers **operational behaviour** (sensitive/
> inventory access, process enumeration, network fan-out), not only keystrokes/input.
> Details: [`docs/ARCHITECTURE_V2.md`](docs/ARCHITECTURE_V2.md) ·
> [`audit/ADVERSARIAL_REVIEW.md`](audit/ADVERSARIAL_REVIEW.md) ·
> [`eval/EVALUATION.md`](eval/EVALUATION.md). Sections 7–9 below are updated for v2.

---

## 1. The core idea

All three drivers can run the identical commands (`whoami`, `cat /etc/passwd`, …),
so I do **not** classify *what* was done. I classify **how each command was chosen
and physically entered**:

- **Script / classic tool** — runs a predetermined plan. Does not read command
  output to decide the next step; machine-regular timing; no semantic reaction to
  unexpected results.
- **Human** — reads output, thinks in variable bursts, makes typos and backtracks,
  and **types character-by-character**.
- **AI agent** — reads output and adapts *like a human*, **but** emits whole,
  well-formed command lines at machine speed with model-latency-regular gaps,
  almost always one action at a time.

The signal is the **relationship between each action and the output before it**, and
**how the command entered the system** (typed keystrokes vs. an injected line).

## 2. Architecture / execution flow

```
          ┌── eBPF sensor (session_trace.bt): exec/exit/openat/connect ──┐
 lab VM ──┤   AI  → fifo_shell.sh  (cmdlog: timing, exit, stdout sample)  │→ ~/cap2/<id>/
          │   human→ pty_rec.py    (cmdlog + per-keystroke timing)        │
          └── script→ driver runs directly under the sensor ─────────────┘
                                   │
                    normalize.py  (prune to the session's pid subtree,
                                    build events[] + commands[])
                                   │  session.json  (capture-agnostic schema)
                                   ▼
        features.py  (feature vector + tagged signals, availability tri-state, NO model)
                                   │
        evidence.py  (Stage 1: evidence quality → caps confidence)
                                   │
        classify.py  (Stage 2 execution_mode → Stage 3 actor [abstains unless
                      separable] → Stage 4 confidence + explainability;
                      OPTIONAL advisory llm judge, adaptive-unknown bucket only)
                                   ▼
   { execution_mode, actor/verdict, confidence, evidence_quality,
     signals[] (tagged, cite events), contradictory_evidence, missing_evidence }
```

The skill (`skill/`) consumes **only** `session.json`, so it is independent of how
the telemetry was captured.

## 3. Telemetry, and why

| source | gives | why it matters |
|---|---|---|
| eBPF `execve`/`exit` (`session_trace.bt`) | every command + full argv + ns timestamp + pid/ppid + exit | ground-truth command timeline, shell-independent, works for non-interactive drivers |
| eBPF `openat`/`connect` | files touched, network dials | objective progress + data-flow |
| PTY keystroke timing (`pty_rec.py`) | per-key inter-arrival times | **the decisive human-vs-machine tell** (typed vs. injected line) |
| per-command stdout size + sample (`fifo_shell.sh`) | how much output, and whether a value reappears later | the key AI-vs-script discriminator: semantic coupling to output |

eBPF (vs. auditd) gives precise timestamps, full argv and exit codes at low
overhead and is the same sensor family as Part 1. Full rationale: [`docs/PROPOSAL.md`](docs/PROPOSAL.md).

## 4. Signals — deterministic (code) vs. model judgment

**Deterministic (`skill/scripts/features.py`, no model).** Cadence
(`gap_median_ms`, `frac_gaps_sub100ms`, `gap_cv`), throughput (`cmds_per_min`),
output coupling (`output_gap_corr` = Pearson of prev-output-size vs. next think-gap),
data-flow (`reads_prior_output_rate`), error recovery (`retry_rate`), parallel
fan-out (`parallel_rate`), command diversity (`verb_entropy`, `unique_binaries`),
**keystroke dynamics** (the inter-key *distribution* — median/CV/fraction
implausibly-fast — not mere presence), and **operational behaviour** (sensitive/
inventory file access, `/proc` enumeration, network fan-out, actor-agnostic). Each
feature records an **availability** tri-state so a missing telemetry layer is never
read as an observed zero. Cheap, reproducible and fully explainable.

**Model judgment (optional LLM in `classify.py`, `--judge`).** Used *only* for the
genuinely ambiguous human-vs-AI case (overlapping cadence, no keystrokes). The model
reads the command + output text and judges semantics (goal-directed reasoning,
human tells vs. machine texture). It can break a tie and tune confidence but
**never overrides a confident deterministic verdict and never flips a `script`**.
This keeps the system mostly deterministic and auditable. Signal-by-signal design
table: [`docs/PROPOSAL.md §4`](docs/PROPOSAL.md).

## 5. How the verdict and confidence are formed

The actor is asserted **only when the evidence can separate the classes**; otherwise
the classifier abstains. Decision order (v2):

1. reliable human keystroke **dynamics** (plausible distribution) → **human**;
2. else output-blind automation with no interaction telemetry → **script**;
3. else **adaptive** (reacts to output), machine-entered, no provenance → **unknown**
   (`execution_mode = adaptive` reported with confidence; optional judge may lean);
4. cross-signal contradiction (forged keystrokes, paste) → **unknown**, flagged;
5. insufficient/short → **unknown**.

`confidence` is a **separation score capped by evidence quality** (high ≤ 0.9,
medium ≤ 0.7, low ≤ 0.4), **not a calibrated probability** — treat it as high/low,
not a percentage. See §9.

## 6. Data (generated three ways)

Same generic attacker objectives ([`data/objectives.md`](data/objectives.md)) —
recon, enumerate, read sensitive files, harmless persistence — carried out three
ways:

- **Script / classic tool:** `data/scripts/enum.sh` (bash), `data/scripts/recon_py.py`
  (python; different exec-tree shape). Fixed plan, output-blind.
- **AI agent:** `collector/agent.py`, a minimal LLM loop (read output → decide next
  command) driving a local **Ollama `llama3.2:1b`** model, plus an **evasion variant**
  (`--persona evasive`) told to act human (injects random delays + typo/correction).
- **Human:** two paths. (a) a real **typed** session captured through the PTY
  recorder (`collector/pty_rec.py`) — `human_01`, 299 keystrokes over 33 commands,
  with keystroke dynamics; (b) a real public dataset — **Schonlau "SEA"** command
  histories, imported via `data/scripts/import_schonlau.py` (see
  [`data/EXTERNAL_DATA.md`](data/EXTERNAL_DATA.md)), which is command-names only and
  therefore classifies `unknown`.

**Labels** come from the *generation method* (ran the AI driver → `ai_agent`), not
from a post-hoc guess, so they are ground truth and not circular. Split is recorded
in [`eval/manifest.json`](eval/manifest.json) (train / holdout / evasion /
external_human); the unit is the whole session, so there is no cross-session leakage.

## 7. Evaluation (actually executed — v2)

`python3 eval/evaluate.py data/sessions data/challenge` (n=24, no judge). Full report
with the measured v1-vs-v2 comparison: [`eval/EVALUATION.md`](eval/EVALUATION.md).

```
                          v1 (baseline)   v2 (improved)
committed verdicts        17              8
precision when committed  14/17 = 82%     7/8 = 88%   (held-out committed 2/2 = 100%)
abstentions (unknown)      7              16
DANGEROUS misattributions  2              0        <- the number that matters
```

v1's two dangerous errors were confident false positives: `c3_adaptive` (a **script**)
→ `ai_agent 0.95` and `d1_human_stripped` (a **human** with keystrokes stripped) →
`ai_agent 0.95`. v2 turns both into honest `unknown` (execution_mode `adaptive`),
while preserving every correct detection: `human_01/02` → **human 0.9** (real typed
sessions, 299/158 keystrokes with authentic typos), and the scripts → **script**.

Execution-mode axis (the part we *can* know, reported with confidence):

```
            interactive  automated  adaptive  hybrid  unknown
ai_agent        0            1          5        0       0
human           2            1          1        0       5   (5 = Schonlau, command-names only)
script          1            5          1        1       1
```

**Most important for this problem:** never confidently misattributing (0 dangerous
errors) while still flagging adaptive, machine-entered execution for review. The
`external_human` rows (Schonlau) correctly **abstain** (command-names only), and are
not counted as positive human validation. n is small throughout; treat as directional.

## 8. Evasion analysis

An AI told to act human (random delays + typo/correction pairs) is now reported as
`execution_mode = adaptive`, `actor = unknown` — we no longer claim `ai_agent` from
behaviour alone, because an adaptive script is indistinguishable from it. The
keystroke check is now **distribution-based**, so a **paste** (sparse/implausibly-fast
keys) and **forged** human-cadence keystrokes injected into a machine-fast script are
*not* trusted as human: the forgery case is caught as a typing-vs-cadence
**contradiction** and abstains. Positive AI attribution would need command
**provenance** (agent identity / trace integrity), which runtime syscalls don't
provide and which the verdict names under `missing_evidence`. That is an arms race, not
a wall; raising the attacker's cost to full keystroke-biometric synthesis through a PTY
strips the speed/scale advantage that made AI automation worth running. Full write-up:
[`eval/evasion.md`](eval/evasion.md).

## 9. Limitations (read these honestly)

1. **No positive AI attribution from behaviour alone** — by design. The adaptive
   bucket abstains; closing it needs provenance telemetry (listed in `missing_evidence`).
2. **Wrapper/argv masking** — an AI driving a single wrapper binary reads as automated
   → `script` (a conservative false-negative, `b4_wrapped`). Tracked for Tier 2.
3. **Confidence is a separation score, not a calibrated probability** — too little, and
   partly synthetic, data to fit/validate calibration (Brier/ECE) honestly.
4. **The 1b LLM judge** is advisory only (adaptive-unknown bucket, ≤0.55 lean); its
   marginal value is not yet quantified.
5. **Synthetic + small**: a weak 1b agent, self-authored scripts, n ≈ 2–5 per class;
   `human_01/02` are a proof-of-path for the human signal, not a rate.

The ranked issue list is in [`eval/EVALUATION.md`](eval/EVALUATION.md) and
[`audit/ISSUES_AND_PRIORITIES.md`](audit/ISSUES_AND_PRIORITIES.md).

## 10. Scaling

The deterministic layer is O(commands) per session and runs on every session
cheaply (on the node or a collector). The LLM judge runs only on the ambiguous /
high-risk minority (small deterministic margin). So: stream eBPF → normalize →
score everywhere; escalate to the model only when code is uncertain.

## 11. Where AI helped vs. where I decided

I used Claude as a pair-programmer throughout. To be precise about the split:

- **My decisions (the thesis and the design):** classify the *driver's coupling to
  output and mode of entry* rather than command content; make **keystroke dynamics**
  the human anchor; keep a **deterministic, explainable core** and use an LLM only
  for semantic tie-breaks that can never override code; the telemetry choice (eBPF +
  PTY) and the three-way data-generation plan; and the decision to **import a real
  public dataset and report its honest `unknown` result** rather than fake keystroke
  data.
- **Where AI helped:** drafting the collector/normalizer/feature code from my spec
  and debugging it (bpftrace argv capture, millisecond timestamping, FIFO
  deadlocks); writing the eval harness; and running an adversarial self-audit of my
  own project (`audit/`) that surfaced the cadence-proxy and capture-confound
  weaknesses I now state up front.
- **What I verified myself:** every number in §7 was executed, not asserted; I kept
  the README and the self-audit consistent about the gaps.

## 12. Repository layout & how to run

```
collector/   session_trace.bt, fifo_shell.sh, agent.py, run_ai_session.sh,
             guest_session.sh, pty_rec.py, human_capture.sh, normalize.py
skill/       SKILL.md, scripts/features.py, scripts/evidence.py, scripts/classify.py
data/        objectives.md, scripts/{enum.sh,recon_py.py,import_schonlau.py},
             sessions/*.json, challenge/*.json, EXTERNAL_DATA.md
eval/        evaluate.py, EVALUATION.md, manifest.json, evasion.md
docs/        PROPOSAL.md, ARCHITECTURE_V2.md
audit/       ADVERSARIAL_REVIEW.md, CODE_AUDIT, ASSIGNMENT_COMPLIANCE, TESTING_PLAN,
             INTERVIEW_PREPARATION, ISSUES_AND_PRIORITIES, CHALLENGE_RESULTS
```

```bash
# classify one session (deterministic, fast, reproducible)
python3 skill/scripts/classify.py data/sessions/ai_enum_01.json

# add the optional LLM judge for ambiguous human-vs-AI cases
python3 skill/scripts/classify.py data/sessions/ai_enum_01.json --judge --host 127.0.0.1:11434

# evaluate the whole dataset
python3 eval/evaluate.py data/sessions

# run the test suite (no pytest needed; pytest tests/ also works)
python3 tests/run_tests.py
# also exercise the LLM-judge layer against a live Ollama:
OLLAMA_HOST=127.0.0.1:11434 python3 tests/run_tests.py
```

**Tests (`tests/`, executed — 39 passed / 0 failed):** functional/robustness (schema,
availability tri-state, abstention on empty/short/malformed input), classification
(each regime → expected actor+mode; adaptive-no-provenance abstains, not `ai_agent`),
execution-mode (interactive/automated/adaptive/hybrid; faked adaptation → automated),
evidence-quality (level rules + confidence capping), operational-behaviour (sensitive/
network signals fire and do **not** force an AI actor), adversarial (evasive AI
abstains; script faking output-reads still `script`; forged keystrokes caught by
contradiction; paste never `human`), backward-compat (pre-v2 JSON without uid/detail
doesn't crash and degrades to `not_collectable`), and a live judge-contract harness
(advisory, non-override, disabled by default).

See [`skill/SKILL.md`](skill/SKILL.md) for the skill contract and output schema.
