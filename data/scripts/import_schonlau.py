#!/usr/bin/env python3
"""
Import real human command data from the Schonlau "SEA" masquerade dataset into the
Part-2 session schema, so the human class contains a genuine public dataset rather
than only self-authored captures.

SOURCE: Schonlau et al., "Computer Intrusion: Detecting Masquerades", Statistical
Science 16(1), 2001. Data: schonlau.net/masquerade (retrieved via the Internet
Archive mirror of masquerade-data.zip). 50 users x 15,000 truncated UNIX command
*names* (one per line). The first 5,000 commands per user are the genuine user
with NO masqueraders (per masquerade_summary.txt), so they are clean human labels.

IMPORTANT / HONEST LIMITATION: this dataset has **command names only** - no
arguments, no timestamps, no command output, and no keystroke timing. Therefore the
behavioral signals this classifier relies on (inter-command cadence, output
coupling, reads-prior-output, and above all keystroke dynamics / clicks-per-action)
CANNOT be computed from it. These sessions are expected to classify as `unknown`:
the correct, honest outcome for command-name-only telemetry. They test the system's
*abstention* and expose the paste/no-timing boundary; they do NOT validate positive
human detection (that needs the typed-PTY capture path).

Usage: import_schonlau.py <extracted_dir> <out_sessions_dir>
"""
import sys, os, json

BLOCK = 100          # SEA's own block size
GENUINE_PREFIX = 5000  # first 5000 commands/user are masquerader-free
# a small, fixed selection (reproducible); all within the genuine prefix
SELECT = [("User1", [0, 1]), ("User2", [0]), ("User3", [0]), ("User5", [0])]

def build(user, b, cmds):
    commands = []
    for i, c in enumerate(cmds):
        commands.append({
            "idx": i, "cmd": c,
            "issued_ts_ms": None, "end_ts_ms": None, "think_gap_ms": None,
            "exit_code": None, "stdout_bytes": None,
            "reads_prior_output": None,       # unknowable: no output captured
            "is_retry_of_prev": False,        # unknowable: no exit codes
            "parallel_with_prev": False})
    return {
        "session_id": f"human_schonlau_{user.lower()}_b{b}",
        "meta": {
            "label": "human",
            "capture_source": "public-dataset:schonlau-sea",
            "n_keystrokes": 0,
            "source": "Schonlau et al. 2001, SEA masquerade dataset (truncated command NAMES only)",
            "provenance": "web.archive.org mirror of schonlau.net/masquerade/masquerade-data.zip",
            "missing_telemetry": ["args", "timestamps", "stdout", "keystroke_timing"],
            "note": "command-names-only; behavioral signals cannot be computed; expected verdict = unknown"},
        "events": [],
        "commands": commands}

def main():
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    made = []
    for user, blocks in SELECT:
        path = os.path.join(src, user)
        toks = [ln.strip() for ln in open(path) if ln.strip()]
        for b in blocks:
            s, e = b * BLOCK, (b + 1) * BLOCK
            if e > GENUINE_PREFIX:   # safety: stay in the genuine region
                continue
            doc = build(user, b, toks[s:e])
            fp = os.path.join(out, doc["session_id"] + ".json")
            json.dump(doc, open(fp, "w"), indent=2)
            made.append(doc["session_id"])
    print("wrote:", ", ".join(made))

if __name__ == "__main__":
    main()
