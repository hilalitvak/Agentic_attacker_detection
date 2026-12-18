#!/usr/bin/env bash
# GUEST-SIDE all-in-one AI-agent session: trace + fifo_shell + agent + stop + normalize,
# in ONE process with a cleanup trap. One ssh call runs the whole thing; no orphans.
# args: <id> [persona=normal] [steps=8] [model=llama3.2:1b]
set -u
ID="${1:?id}"; PERSONA="${2:-normal}"; STEPS="${3:-8}"; MODEL="${4:-llama3.2:1b}"
ROOT="$HOME/cap2"; DIR="$ROOT/$ID"; BT=/tmp/session_trace.bt

# --- self-clean any stale state from previous crashed runs ---
pkill -9 -f fifo_shell 2>/dev/null
pkill -9 -f 'agent.py'  2>/dev/null
pkill -9 -f 'sleep infinity' 2>/dev/null
sudo pkill -9 -f 'bpftrace .*session_trace.bt' 2>/dev/null
sleep 1
rm -rf "$DIR"; mkdir -p "$DIR"

HOLDER=""; TRACEPID=""
cleanup(){
  printf '__QUIT__\n' > "$DIR/in.fifo" 2>/dev/null
  [ -n "$HOLDER" ] && kill "$HOLDER" 2>/dev/null
  sleep 1
  pkill -9 -f "fifo_shell.sh $DIR/in.fifo" 2>/dev/null
  sudo pkill -INT -f 'bpftrace .*session_trace.bt' 2>/dev/null
}
trap cleanup EXIT

# --- start tracer ---
sudo bpftrace "$BT" >"$DIR/trace.log" 2>&1 &
TRACEPID=$!
for i in $(seq 1 30); do grep -q SESSION_TRACE_UP "$DIR/trace.log" 2>/dev/null && break; sleep 1; done
grep -q SESSION_TRACE_UP "$DIR/trace.log" || { echo "TRACE_FAIL"; tail -5 "$DIR/trace.log"; exit 2; }
echo "TRACE_UP"

# --- start session shell on a fresh FIFO ---
FIFO="$DIR/in.fifo"; rm -f "$FIFO"; mkfifo "$FIFO"
nohup bash /tmp/fifo_shell.sh "$FIFO" "$DIR/cmdlog" >"$DIR/fifo_shell.out" 2>&1 &
echo "label=ai_agent persona=$PERSONA driver=fifo t0=$(date +%s%3N)" > "$DIR/meta"
sleep infinity > "$FIFO" & HOLDER=$!
echo "HOLDER_PID=$HOLDER" >> "$DIR/meta"
for i in $(seq 1 20); do grep -q SESSION_ROOT_PID "$DIR/fifo_shell.out" && break; sleep 0.3; done
grep SESSION_ROOT_PID "$DIR/fifo_shell.out" | tee -a "$DIR/meta"
echo "FIFO=$FIFO"

# --- drive commands with the model ---
echo "=== agent ($PERSONA, $MODEL, $STEPS steps) ==="
python3 /tmp/agent.py "$FIFO" "$DIR/cmdlog" --model "$MODEL" --persona "$PERSONA" --steps "$STEPS" 2>&1 | tail -40

# --- stop + normalize ---
printf '__QUIT__\n' > "$FIFO" 2>/dev/null
kill "$HOLDER" 2>/dev/null; HOLDER=""
sleep 1
echo "t1=$(date +%s%3N)" >> "$DIR/meta"
sudo pkill -INT -f 'bpftrace .*session_trace.bt' 2>/dev/null
sleep 2
echo "=== normalize ==="
python3 /tmp/normalize.py "$DIR" ai_agent "$DIR/session.json" 2>&1
echo "TRACE_LINES=$(wc -l <"$DIR/trace.log") CMDLOG_LINES=$(wc -l <"$DIR/cmdlog" 2>/dev/null)"
echo "RUN_DONE"
