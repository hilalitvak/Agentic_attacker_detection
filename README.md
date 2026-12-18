# Part 2 — Session Attribution: AI agent vs Human vs Script

A skill that classifies **what drove one terminal session's runtime activity** —
`ai_agent` · `human` · `script` (classic tool/automation) · `unknown` — from
runtime telemetry, with a confidence score and evidence that cites the exact events
behind every signal.

The hardest and most important distinction, and the one this project is built
around, is **AI agent vs. classic automated script**: both are non-interactive and
fast, so command *content* alone cannot separate them.

> Scope note: I built the capture pipeline, the deterministic classifier, the data
> generators, and the evaluation; I used an AI assistant (Claude) heavily as a pair
> — see [§11, Where AI helped vs. where I decided](#11-where-ai-helped-vs-where-i-decided).
> A candid self-audit of this project lives in [`audit/`](audit/) (I asked the
> assistant to attack my own work); the README and the audit are intentionally
> consistent about the weaknesses.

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
        features.py  (deterministic feature vector + rule signals, NO model)
                                   │
        classify.py  (deterministic class scores  ──►  verdict + confidence
                      + OPTIONAL llm judge, only for ambiguous human-vs-AI)
                                   ▼
               { verdict, confidence, signals[] (each cites events) }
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
and **`keystrokes_present`**. These decide the easy cases and pre-score the hard
ones; they are cheap, reproducible and fully explainable.

**Model judgment (optional LLM in `classify.py`, `--judge`).** Used *only* for the
genuinely ambiguous human-vs-AI case (overlapping cadence, no keystrokes). The model
reads the command + output text and judges semantics (goal-directed reasoning,
human tells vs. machine texture). It can break a tie and tune confidence but
**never overrides a confident deterministic verdict and never flips a `script`**.
This keeps the system mostly deterministic and auditable. Signal-by-signal design
table: [`docs/PROPOSAL.md §4`](docs/PROPOSAL.md).

## 5. How the verdict and confidence are formed

`deterministic()` adds weighted evidence per class (keystrokes → `human` strongly;
fast/output-blind/fan-out → `script`; deliberate + output-driven + whole-line
injection → `ai_agent`). `confidence = min(0.95, 0.45 + margin)` where `margin` is
the normalized gap between the top two classes; **`unknown`** when the top score is
too low (too few/weak signals). Decision order:

1. real keystroke timing → **human**;
2. else machine-fast + output-blind + fan-out → **script**;
3. else deliberate, output-driven, whole-line-injected → **ai_agent** (model judge
   confirms/tie-breaks);
4. insufficient/conflicting evidence → **unknown**.

> **Honesty about confidence:** it is a heuristic separation score, **not a
> calibrated probability** — in practice it saturates near 0.95 on confident cases.
> Treat it as high/low. Calibrating it needs a larger held-out set than I have.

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

## 7. Evaluation (actually executed)

`python3 eval/evaluate.py data/sessions`:

```
split            result
train            2/2   (ai_enum_01 → ai_agent, script_enum_03 → script)
holdout          3/3   (ai_enum_02 → ai_agent, script_py_01 → script, human_01 → human)
evasion          2/2   (both evasive AIs → ai_agent)
external_human   0/5   (all Schonlau sessions → unknown  ← see below)

Confusion (rows=truth):   ai_agent  human  script  unknown
   ai_agent                  4        0       0        0
   human                     1        -       0        5   (1 typed session → human; 5 Schonlau → unknown)
   script                    0        0       3        1   (1 = a broken 0-event capture)
```
`human_01` and `human_02` are real typed sessions (299 and 158 keystrokes, with
authentic typos/corrections): `human_keystroke_dynamics` scores +3 → **`human` at
0.95 / 0.9**, with zero humans misclassified as AI/script. This is the positive human
validation; `n=2` typed, so treat it as a proof-of-path, not a rate. See
`audit/CHALLENGE_RESULTS.md` for the full adversarial stress test, including the paste
case (C2) that exposes the presence-vs-dynamics limit of the keystroke check.

**Most important metric for this problem** is AI-agent-vs-script precision/recall
(the core ask) and the false-"human" rate on machine sessions — not overall
accuracy. On the captured AI/script sessions the AI-vs-script separation is clean
(4/4 vs 3/3 valid), **including both evasion sessions**.

**Reading the `external_human 0/5`:** the public human data is command-names only
(no timing/output/keystrokes), so the classifier **abstains (`unknown`)** rather than
guessing — and crucially does **not** mislabel humans as AI/script. That abstention
is the correct, safe behavior; it is *not* positive human validation (which needs
the typed-PTY path). n is small — treat percentages as directional.

## 8. Evasion analysis

An AI told to act human (random 0.8–4 s delays + typo/correction pairs) is still
classified `ai_agent` (0.95) on both evasion sessions, because it injects **whole
lines → no keystroke dynamics**, and its "corrections" land in ~80 ms (faster than
human retyping). It survives *this* evasion; it would not survive an adversary that
synthesizes realistic per-keystroke timing through a real PTY. That is an arms race,
not a wall: (a) *naive* synthetic timing betrays itself — uniform distributions, no
digraph-specific structure, no finger-travel correlation — which a next-gen detector
can flag as synthetic; and (b) forcing the agent to emulate per-user keystroke
biometrics through a PTY strips exactly the speed/scale advantage that made detecting
AI agents worthwhile. For a security control, raising the attacker's cost that far is
usually the win. Full write-up: [`eval/evasion.md`](eval/evasion.md).

## 9. Limitations (read these honestly)

1. **Human validation is thin (`n=2`)** — positive human detection is proven on two
   real typed sessions (`human_01` → 0.95, `human_02` → 0.9, via keystroke dynamics),
   which closes the "never recorded" gap; but two sessions are a proof-of-path, not a
   rate. The public Schonlau data still only yields `unknown` (command-names only).
   The keystroke signal is also *presence*-based, not *distribution*-based — a paste
   can trip it (see `audit/CHALLENGE_RESULTS.md`, C2).
2. **AI-vs-script currently leans on cadence/throughput** for script sessions,
   because output-coupling features are captured only for AI/human (cmdlog), not for
   trace-only scripts. Feature availability is confounded with class. The intended
   coupling-based separation needs a script captured through the same cmdlog harness
   to be *proven* rather than designed-for.
3. **Confidence is heuristic, not calibrated.**
4. **The 1b LLM judge is unreliable** (it mislabeled a known AI session in testing);
   it is gated so it cannot override a confident deterministic verdict.
5. **Synthetic + small**: a weak 1b agent, self-authored scripts (no third-party
   tool like LinPEAS), n ≈ 2–4 per class.

The ranked issue list with fixes is in [`audit/ISSUES_AND_PRIORITIES.md`](audit/ISSUES_AND_PRIORITIES.md).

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
skill/       SKILL.md, scripts/features.py, scripts/classify.py
data/        objectives.md, scripts/{enum.sh,recon_py.py,import_schonlau.py},
             sessions/*.json, EXTERNAL_DATA.md
eval/        evaluate.py, manifest.json, evasion.md
docs/        PROPOSAL.md
audit/       CODE_AUDIT, ASSIGNMENT_COMPLIANCE, TESTING_PLAN,
             INTERVIEW_PREPARATION, ISSUES_AND_PRIORITIES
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

**Tests (`tests/`, executed — 16 passed / 0 failed):** functional/robustness
(schema completeness, abstention on empty/short/malformed input, no-crash on missing
fields), classification (each behavioural regime → expected verdict via engineered
fixtures), adversarial (evasive AI still `ai_agent`; a script faking output-reads
still `script`; the human-paste false-positive asserted as a tracked boundary), and a
judge harness that exercises the LLM layer end-to-end when Ollama is reachable (and
skips otherwise) — asserting the judge returns well-formed output and does **not**
override a confident deterministic verdict.

See [`skill/SKILL.md`](skill/SKILL.md) for the skill contract and output schema.
