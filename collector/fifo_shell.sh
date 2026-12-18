#!/usr/bin/env bash
# Persistent "session shell" for non-human drivers (AI agent, replayed scripts).
# Reads one command per line from a FIFO, executes it IN THIS SHELL (so cd/env
# persist like a real session), and logs precise per-command telemetry.
#
# Log line (base64 avoids delimiter/newline problems):
#   C|idx|issue_ms|end_ms|exit|stdout_bytes|<b64 cmd>|<b64 stdout_sample>
#
# Usage: fifo_shell.sh <fifo_path> <log_path>
set -u
FIFO="${1:?fifo}"; LOG="${2:?log}"
# epoch milliseconds, robust across GNU and uutils coreutils (avoids %3N quirks)
now_ms(){ echo $(( $(date +%s%N) / 1000000 )); }
: > "$LOG"
echo "SESSION_ROOT_PID=$$"            # the normalizer roots the subtree here
idx=0
exec 3<"$FIFO"
while IFS= read -r cmd <&3; do
  [ "$cmd" = "__QUIT__" ] && break
  [ -z "$cmd" ] && continue
  t0=$(now_ms)
  tmp="$(mktemp)"
  # run with no stdin and a hard timeout so an interactive/blocking command
  # (bash, cat, less, su...) can't deadlock the session shell.
  timeout 15 bash -lc "$cmd" >"$tmp" 2>&1 </dev/null
  rc=$?
  t1=$(now_ms)
  bytes=$(wc -c <"$tmp" | tr -d ' ')
  cmd_b64=$(printf '%s' "$cmd" | base64 -w0)
  sample_b64=$(head -c 400 "$tmp" | base64 -w0)
  printf 'C|%d|%s|%s|%d|%s|%s|%s\n' "$idx" "$t0" "$t1" "$rc" "$bytes" "$cmd_b64" "$sample_b64" >>"$LOG"
  rm -f "$tmp"
  idx=$((idx+1))
done
echo "FIFO_SHELL_DONE idx=$idx"
