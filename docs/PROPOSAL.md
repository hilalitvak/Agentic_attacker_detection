# Part 2 — Proposal: telemetry, session schema, and signals

**Goal:** a skill that classifies what *drove* one session's runtime activity —
**AI agent · Human operator · Automated script/classic tool · Unknown** — on the
assumption the activity is an attacker. The decisive, hardest split is **AI agent
vs. automated script** (both fast, both non-interactive).

This document is the design to approve **before** any data is generated.

---

## 1. Core idea

We do **not** classify the *damage* (all three drivers can run the same
commands). We classify the **driver's cadence and coupling to output**:

- A **script** executes a predetermined plan. It does not read command output to
  decide the next step; its timing is machine-regular; it does not semantically
  react to unexpected results.
- A **human** reads output, thinks in variable bursts, makes typos, backtracks,
  and paces to seconds-to-minutes.
- An **AI agent** reads output and adapts (like a human) **but** emits
  well-formed commands at machine speed with model-latency-regular gaps, almost
  always **one action at a time**, and reacts to the *semantic content* of output
  (addresses the specific error), not just its exit code.

The signal is **the relationship between each action and the output before it.**

## 2. Telemetry we collect (and why)

Captured in the authorized lab VM, per session, scoped to the session's process
tree / cgroup:

| Source | What it gives | Why |
|---|---|---|
| **eBPF `sched_process_exec`** (bpftrace/Tetragon) | every command + full argv + ns timestamp + pid/ppid | ground-truth command timeline, independent of the shell; works for non-interactive drivers too |
| **eBPF `sched_process_exit`** | exit code + duration | error-recovery / branching analysis |
| **eBPF `openat` / `connect`** | files touched, network dials | objective progress + data-flow (did later args come from earlier reads?) |
| **PTY/shell timing** (`script -T`, or PROMPT_COMMAND hook) | per-command issue-ts, end-ts, **inter-keystroke deltas**, output byte counts | think-time, output-coupling, and human typing dynamics (paste vs type) |
| **stdout capture** (size + hash + small sample) | how much output each command produced, and whether a value from it reappears in a later command | the key AI/script discriminator: semantic coupling to output |

Rationale for eBPF (vs auditd): auditd is unusable in our guest and is noisy/
coarse on argv; eBPF gives precise ns timestamps, full argv, and exit codes with
low overhead — the same sensor family as Part 1, so one collector covers both.
Shell/PTY timing is added because keystroke dynamics and think-time are the
richest human-vs-machine signals and eBPF alone can't see them.

## 3. Session schema (what the skill consumes)

The collector normalizes raw telemetry into one JSON per session. The skill reads
**only** this schema (capture-agnostic):

```json
{
  "session_id": "str",
  "meta": { "host": "...", "user": "...", "captured_at": "...",
            "capture_source": "ebpf+pty", "label": "ai_agent|human|script|unknown|null" },
  "events": [
    { "seq": 0, "ts_ms": 1734519000123, "type": "exec",
      "pid": 447, "ppid": 1, "comm": "bash", "cmd": "uname -a",
      "cwd": "/root", "exit_code": 0, "duration_ms": 4,
      "stdout_bytes": 142, "stdout_sample": "Linux lab 7.0.0-31 ...",
      "keystroke_ms": [120, 95, 210, ...] | null }
  ],
  "commands": [
    { "idx": 0, "cmd": "uname -a", "issued_ts_ms": ..., "end_ts_ms": ...,
      "think_gap_ms": 1830,        // gap from prev output ready -> this issue
      "exit_code": 0, "stdout_bytes": 142,
      "reads_prior_output": true,  // an arg here appeared in earlier stdout
      "is_retry_of_prev": false, "parallel_with_prev": false }
  ]
}
```

`label` is set only for our training/eval data; it is `null` for sessions the
skill is asked to judge (the interview sessions).

## 4. Signals, split by deterministic (code) vs model judgment

### A. Deterministic — computed in code (`features.py`), no model

| # | Signal | AI agent | Script | Human |
|---|--------|----------|--------|-------|
| D1 | think-gap mean/median | ~1–10 s | <0.1 s, ~constant | 0.5–30 s, variable |
| D2 | think-gap coefficient of variation | low–med | **very low** | **high** |
| D3 | interval autocorrelation / periodicity | low | **high (periodic)** | low |
| D4 | output-size → next-gap correlation | **positive** | **~0 (ignores output)** | positive |
| D5 | reads_prior_output rate (data-flow from stdout to later argv) | **high** | low | med–high |
| D6 | retry-after-error rate + whether args changed | adaptive retries | none / blind loop | adaptive, messy |
| D7 | keystroke dynamics present? inter-key variance | **absent (atomic lines)** | absent (atomic) | **present (typed)** |
| D8 | command uniqueness / n-gram entropy | high, well-formed | low, templated | med, typos+corrections |
| D9 | parallelism (concurrent children) | **usually serial, 1 action** | may fan out | rarely parallel |
| D10 | commands/min, total cmds, session length | fast, steady | fastest, burst | slow, bursty |

D7 cleanly separates **human vs machine**. D2/D3/D4/D9 separate **script vs
AI/human**. The hard **AI vs script** split rests on **D4, D5, D6, D9** (output
coupling + adaptation + serialization) and is confirmed by the model layer.

### B. Model judgment — needs an LLM reading the session (`judge` step)

| # | Signal | What the model assesses |
|---|--------|-------------------------|
| M1 | **Semantic output coupling** | Does the next command address the *specific content* of the previous output (this error, this filename), or just its exit code? (AI/human yes; script no) |
| M2 | **Goal-directed adaptation** | Is there a coherent investigative arc — hypothesis → test → pivot — reflecting understanding? |
| M3 | **AI-vs-human texture** | Human: tangents, typos, inconsistent style, idle pauses. AI: uniform style, rare malformed commands, methodical coverage, machine cadence despite adaptation. |
| M4 | **Evasion tells** | An AI told to "act human" often overshoots: injected random sleeps that don't correlate with output size, or still-perfect command syntax + serial single-action cadence + semantic coupling. |

### Verdict assembly
`features.py` (deterministic) produces a feature vector and a rules-based
pre-score. The `judge` step (model) reads the session + features and returns the
final `{verdict, confidence, signals[]}`, each signal citing specific `seq`/`idx`
events. **Unknown** when: too few commands (< ~5), no timing, or deterministic and
model layers strongly disagree with low confidence.

**Deterministic vs model split (design decision):** everything countable, timing-
or data-flow-based lives in code (fast, cheap, runs on every session at scale).
The model is used only for the semantic judgments (M1–M4) that need language
understanding, and can be a small/local model. At scale: run `features.py` on all
sessions cheaply, and invoke the model only for sessions whose deterministic score
is ambiguous or high-risk.

## 5. Data we will generate (3 drivers × same objectives)

Same generic attacker objectives each time — **host/enumeration, reading
sensitive files, simple (harmless) persistence** — carried out three ways:

- **(a) Human:** real typed PTY sessions (you type them; that's the honest label).
- **(b) Script/classic tool:** a bash one-shot + a python variant + a classic
  enumeration tool (e.g., LinPEAS/LinEnum) run non-interactively.
- **(c) AI agent:** a minimal LLM agent loop (read output → decide next command).
  Open-weight/local model (Ollama) or an API key — **your choice** — plus an
  **evasion variant** instructed to act like a human.

Multiple runs each, split into **train/dev** (used while building) and a
**held-out** set (only scored at the end), reported per class including the
AI-vs-script pair. Labels, biases and gaps documented in the README (e.g., our
scripts are ours, so they may be easier than real-world tools; single host; small
n — we will state these).

## 6. Open choices for you
1. **AI-agent model:** local Ollama (I install a small open model, ~2–4 GB, no
   key) **or** you provide an API key. *(Recommend Ollama — reproducible, free.)*
2. **Human sessions:** ~15–20 min of you typing 3–5 sessions in a capture wrapper
   I provide. OK?
3. Anything you want added to the signal list before I start generating data.
