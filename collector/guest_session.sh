#!/usr/bin/env bash
# Guest-side session orchestration for Part 2 capture.
# Subcommands:
#   trace_start <dir>            start the eBPF session tracer into <dir>/trace.log
#   trace_stop  <dir>           stop it (flushes)
#   script  <id> <driver> <f>   run a non-interactive driver (bash/python <f>) under trace
#   fifo_start <id>             start trace + fifo_shell; prints FIFO + SESSION_ROOT_PID
#   fifo_stop  <id>             send __QUIT__, stop trace
# Sessions live under ~/cap2/<id>/ : trace.log, cmdlog, meta
set -u
BT=/tmp/session_trace.bt
ROOT="$HOME/cap2"
cmd="${1:?subcommand}"; shift || true

trace_start(){ local dir="$1"; mkdir -p "$dir"
  sudo pkill -f 'bpftrace .*session_trace.bt' 2>/dev/null || true
  sudo bpftrace "$BT" >"$dir/trace.log" 2>&1 &
  echo $! | sudo tee "$dir/trace.pid" >/dev/null
  for i in $(seq 1 30); do grep -q SESSION_TRACE_UP "$dir/trace.log" 2>/dev/null && break; sleep 1; done
  grep -q SESSION_TRACE_UP "$dir/trace.log" || { echo "TRACE_FAIL"; tail -5 "$dir/trace.log"; return 2; }
  echo "TRACE_UP"; }

trace_stop(){ local dir="$1"; local p; p=$(cat "$dir/trace.pid" 2>/dev/null)
  sudo kill -INT "$p" 2>/dev/null; for i in $(seq 1 10); do kill -0 "$p" 2>/dev/null || break; sleep 1; done
  echo "TRACE_STOPPED lines=$(wc -l <"$dir/trace.log")"; }

case "$cmd" in
  trace_start) trace_start "$1" ;;
  trace_stop)  trace_stop  "$1" ;;

  script)
    id="$1"; driver="$2"; f="$3"; dir="$ROOT/$id"; mkdir -p "$dir"
    trace_start "$dir" || exit 2
    echo "label=script driver=$driver file=$f t0=$(date +%s%3N)" > "$dir/meta"
    # the driver process is the session root; record its pid
    if [ "$driver" = "python" ]; then python3 "$f" >"$dir/driver_stdout.log" 2>&1 & else bash "$f" >"$dir/driver_stdout.log" 2>&1 & fi
    rpid=$!; echo "SESSION_ROOT_PID=$rpid" >> "$dir/meta"
    wait "$rpid"; echo "t1=$(date +%s%3N) rc=$?" >> "$dir/meta"
    sleep 1; trace_stop "$dir"
    echo "DONE $dir" ;;

  fifo_start)
    id="$1"; dir="$ROOT/$id"; mkdir -p "$dir"
    trace_start "$dir" || exit 2
    FIFO="$dir/in.fifo"; rm -f "$FIFO"; mkfifo "$FIFO"
    nohup bash /tmp/fifo_shell.sh "$FIFO" "$dir/cmdlog" >"$dir/fifo_shell.out" 2>&1 &
    echo "label=? driver=fifo t0=$(date +%s%3N)" > "$dir/meta"
    # keep the fifo open for writing so the shell doesn't EOF between commands
    sleep infinity > "$FIFO" &
    echo "HOLDER_PID=$!" >> "$dir/meta"
    for i in $(seq 1 20); do grep -q SESSION_ROOT_PID "$dir/fifo_shell.out" && break; sleep 0.3; done
    cat "$dir/fifo_shell.out" | grep SESSION_ROOT_PID | tee -a "$dir/meta"
    echo "FIFO=$FIFO" ;;

  fifo_stop)
    id="$1"; dir="$ROOT/$id"
    printf '__QUIT__\n' > "$dir/in.fifo"
    h=$(grep -oP 'HOLDER_PID=\K[0-9]+' "$dir/meta" 2>/dev/null); kill "$h" 2>/dev/null || true
    sleep 1; echo "t1=$(date +%s%3N)" >> "$dir/meta"; trace_stop "$dir"
    echo "DONE $dir" ;;

  *) echo "unknown subcommand: $cmd"; exit 1 ;;
esac
