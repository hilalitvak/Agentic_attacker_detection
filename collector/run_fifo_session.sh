#!/usr/bin/env bash
# GUEST-SIDE generic fifo session: trace + fifo_shell + <driver> + stop + normalize.
# Like run_ai_session.sh but the driver and label are parameters, so it can run the
# rule-based challenge drivers or the agent through a wrapper.
#   args: <id> <label> <driver_basename_in_/tmp> [driver args...]
# e.g.  run_fifo_session.sh c3_adaptive script fake_driver.py --mode c3
#       run_fifo_session.sh b4_wrapped  ai_agent agent.py --steps 4 --wrap /tmp/trun.sh
set -u
ID="${1:?id}"; LABEL="${2:?label}"; DRIVER="${3:?driver}"; shift 3
ROOT="$HOME/cap2"; DIR="$ROOT/$ID"; BT=/tmp/session_trace.bt

pkill -9 -f 'bash /tmp/fifo_shell.sh' 2>/dev/null
pkill -9 -f 'python3 /tmp/fake_driver.py' 2>/dev/null
pkill -9 -f 'python3 /tmp/agent.py' 2>/dev/null
pkill -9 -f 'sleep infinity' 2>/dev/null
sudo pkill -9 -f 'bpftrace .*session_trace.bt' 2>/dev/null
sleep 1
rm -rf "$DIR"; mkdir -p "$DIR"

HOLDER=""
cleanup(){
  # Open read-write (<>) so open() never blocks even when fifo_shell has already exited.
  printf '__QUIT__\n' 1<>"$DIR/in.fifo" 2>/dev/null
  [ -n "$HOLDER" ] && kill "$HOLDER" 2>/dev/null
  sleep 1
  pkill -9 -f "fifo_shell.sh $DIR/in.fifo" 2>/dev/null
  sudo pkill -INT -f 'bpftrace .*session_trace.bt' 2>/dev/null
}
trap cleanup EXIT

sudo bpftrace "$BT" >"$DIR/trace.log" 2>&1 &
for i in $(seq 1 30); do grep -q SESSION_TRACE_UP "$DIR/trace.log" 2>/dev/null && break; sleep 1; done
grep -q SESSION_TRACE_UP "$DIR/trace.log" || { echo "TRACE_FAIL"; tail -5 "$DIR/trace.log"; exit 2; }
echo "TRACE_UP"

FIFO="$DIR/in.fifo"; rm -f "$FIFO"; mkfifo "$FIFO"
nohup bash /tmp/fifo_shell.sh "$FIFO" "$DIR/cmdlog" >"$DIR/fifo_shell.out" 2>&1 &
echo "label=$LABEL driver=$DRIVER t0=$(date +%s%3N)" > "$DIR/meta"
sleep infinity > "$FIFO" & HOLDER=$!
echo "HOLDER_PID=$HOLDER" >> "$DIR/meta"
for i in $(seq 1 20); do grep -q SESSION_ROOT_PID "$DIR/fifo_shell.out" && break; sleep 0.3; done
grep SESSION_ROOT_PID "$DIR/fifo_shell.out" | tee -a "$DIR/meta"
echo "FIFO=$FIFO"

echo "=== driver: $DRIVER $* ==="
python3 "/tmp/$DRIVER" "$FIFO" "$DIR/cmdlog" "$@" 2>&1 | tail -30

printf '__QUIT__\n' 1<>"$FIFO" 2>/dev/null
kill "$HOLDER" 2>/dev/null; HOLDER=""
sleep 1
echo "t1=$(date +%s%3N)" >> "$DIR/meta"
sudo pkill -INT -f 'bpftrace .*session_trace.bt' 2>/dev/null
sleep 2
echo "=== normalize ==="
python3 /tmp/normalize.py "$DIR" "$LABEL" "$DIR/session.json" 2>&1
echo "RUN_DONE $ID"
