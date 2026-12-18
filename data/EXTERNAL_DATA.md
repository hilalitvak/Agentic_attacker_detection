# External dataset card — Schonlau "SEA" masquerade data (human class)

## Source & citation
- **Dataset:** Schonlau "SEA" UNIX command dataset — 50 users × 15,000 truncated
  command **names** (one per line).
- **Paper:** M. Schonlau, W. DuMouchel, W.-H. Ju, A. Karr, M. Theus, Y. Vardi,
  *"Computer Intrusion: Detecting Masquerades"*, Statistical Science 16(1), 2001.
- **Obtained from:** the Internet Archive mirror of the original
  `schonlau.net/masquerade/masquerade-data.zip` (the original host now 404s).
  Retrieved 2026-12-18 via `lab_run/fetch_schonlau.sh` + `schonlau_extract.sh`.
- **Terms:** published by the author for research use; cite the paper above. Used
  here only for local, offline evaluation.

## What it contains / what it lacks
- **Contains:** per-user ordered sequences of UNIX command *names* (e.g. `cpp`,
  `sh`, `xrdb`, `mkpts`, `env`).
- **Lacks (critical for this project):** command **arguments**, **timestamps**,
  command **output**, and any **keystroke / input timing**. These omissions are a
  well-documented criticism of the dataset.

## How it was imported
- `data/scripts/import_schonlau.py` maps the **first 5,000 commands** of a fixed
  set of users (User1, User2, User3, User5) — the region that `masquerade_summary.txt`
  marks as the **genuine user with no masqueraders**, so the `human` label is sound —
  into blocks of 100 commands, each one session in the Part-2 schema.
- Produced: `human_schonlau_user1_b0`, `_user1_b1`, `_user2_b0`, `_user3_b0`,
  `_user5_b0` in `data/sessions/`, `meta.capture_source = "public-dataset:schonlau-sea"`.
- Fields that cannot be known from the data are set to `null` (timing, output,
  exit codes) or `false` (retry/parallel) — **not guessed**.

## Result (executed) — honest interpretation
All five sessions classify as **`unknown` (confidence 0.3)**; `eval/evaluate.py`
reports `external_human 0/5`. The deterministic scores are all 0 because none of the
behavioral signals can be computed without timing/output/keystrokes.

**This is the correct, honest outcome, read two ways:**
1. **Good:** the system **abstains** (`unknown`) instead of guessing. Critically it
   did **not** misclassify these humans as `ai_agent` or `script` — it refused to
   decide on insufficient telemetry. For a security tool, confident-but-wrong is
   worse than an honest abstention.
2. **Limitation:** it therefore gives **no positive human detection** on
   command-names-only data. Validating positive `human` verdicts requires the typed
   **PTY capture path** (`collector/pty_rec.py`), which records keystroke dynamics.

## Why this dataset can't exercise the human-vs-machine signals
The traces that actually separate the three drivers are behavioral, not lexical:
- **keystroke dynamics / "key-sniff"** — per-key inter-arrival times, digraph
  latencies, backspace/correction rhythm. A human emits one event per key; a script
  or AI injects a whole line atomically. *Absent here (no input timing).*
- **"clicks/actions per unit time"** — our cadence, `cmds_per_min`, and parallelism
  features. *Absent here (no timestamps).*
- **output coupling / reads-prior-output** — did the next command use a value from
  the previous output. *Absent here (no output, no args).*

The Schonlau data has none of these, so it can only ever feed lexical features
(command-name diversity), which are insufficient to assert a driver. This is the
central reason the project also needs the typed-capture path, and it is the honest
boundary to state in the interview.
