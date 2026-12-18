#!/usr/bin/env bash
# GUEST-SIDE interactive HUMAN capture: start tracer, run the PTY recorder
# (you type real commands), stop tracer, normalize.  arg: <id>
# Exit the recorded shell with Ctrl-D or `exit`.
set -u
ID="${1:?id}"; DIR="$HOME/cap2/$ID"; BT=/tmp/session_trace.bt
now_ms(){ echo $(( $(date +%s%N)/1000000 )); }

sudo pkill -9 -f 'bpftrace .*session_trace.bt' 2>/dev/null
pkill -9 -f pty_rec.py 2>/dev/null
sleep 1
rm -rf "$DIR"; mkdir -p "$DIR"

sudo bpftrace "$BT" >"$DIR/trace.log" 2>&1 &
for i in $(seq 1 30); do grep -q SESSION_TRACE_UP "$DIR/trace.log" 2>/dev/null && break; sleep 1; done
grep -q SESSION_TRACE_UP "$DIR/trace.log" || { echo "TRACE_FAIL"; tail -5 "$DIR/trace.log"; exit 2; }

echo "label=human driver=pty t0=$(now_ms)" > "$DIR/meta"
echo
echo "================  HUMAN CAPTURE: type normally for ~2-3 minutes  ================"
echo "  Do real recon/admin work (look around, read files, make mistakes, explore)."
echo "  When done, press Ctrl-D (or type: exit)."
echo "================================================================================="
echo
python3 /tmp/pty_rec.py "$DIR"

echo "t1=$(now_ms)" >> "$DIR/meta"
sudo pkill -INT -f 'bpftrace .*session_trace.bt' 2>/dev/null
sleep 2
python3 /tmp/normalize.py "$DIR" human "$DIR/session.json"
echo "HUMAN_CAPTURE_DONE $ID"
