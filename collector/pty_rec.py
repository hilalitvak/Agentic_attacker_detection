#!/usr/bin/env python3
"""
Interactive PTY recorder for HUMAN sessions. Runs on the guest.

Spawns an interactive bash inside a pseudo-terminal, forwards the user's typing
and the shell's output transparently, and records two things the other drivers
cannot fake cheaply:
  * keystroke.log : one `K|<epoch_ms>` per input byte -> per-keystroke timing
                    (humans type char-by-char; scripts/agents inject whole lines)
  * cmdlog        : same format fifo_shell uses -> C|idx|issue_ms|end_ms|rc|bytes|
                    b64cmd|b64sample, one per command the user submits, with output
                    captured by idle detection.

The eBPF tracer runs alongside (started by human_capture.sh) and records the exec
subtree rooted at this process, exactly like every other session.

Usage: pty_rec.py <session_dir>
Exit with Ctrl-D or `exit`.
"""
import os, sys, pty, select, time, base64, fcntl, termios, struct, signal

def now_ms(): return int(time.time()*1000)

def main():
    d = sys.argv[1]; os.makedirs(d, exist_ok=True)
    ks = open(os.path.join(d,"keystroke.log"),"w",buffering=1)
    cl = open(os.path.join(d,"cmdlog"),"w",buffering=1)
    # record the session root for the tracer subtree + normalizer
    with open(os.path.join(d,"meta"),"a") as mf:
        mf.write(f"SESSION_ROOT_PID={os.getpid()}\n")
    print(f"SESSION_ROOT_PID={os.getpid()}", flush=True)

    pid, fd = pty.fork()
    if pid == 0:                         # child: the real shell
        os.environ["PS1"] = r"\u@\h:\w$ "
        os.execvp("bash", ["bash","--norc","-i"])
        os._exit(127)

    # match the pty window size to ours
    try:
        sz = fcntl.ioctl(sys.stdin.fileno(), termios.TIOCGWINSZ, b"\0"*8)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, sz)
    except Exception: pass

    # put our stdin in raw mode so keystrokes arrive one at a time
    import tty
    old = termios.tcgetattr(sys.stdin)
    tty.setraw(sys.stdin.fileno())

    idx = 0
    line = bytearray()
    capturing = False
    cur_cmd = ""
    out_buf = bytearray()
    issue_ms = None
    last_out = None
    IDLE = 0.4                           # seconds of output silence => command done

    def flush_cmd():
        nonlocal idx, capturing, cur_cmd, out_buf, issue_ms
        if cur_cmd.strip():
            sample = bytes(out_buf[:400])
            cl.write("C|%d|%d|%d|%d|%d|%s|%s\n" % (
                idx, issue_ms or now_ms(), now_ms(), 0, len(out_buf),
                base64.b64encode(cur_cmd.encode()).decode(),
                base64.b64encode(sample).decode()))
            idx += 1
        capturing = False; cur_cmd = ""; out_buf = bytearray(); issue_ms = None

    try:
        while True:
            timeout = IDLE if capturing else 1.0
            r,_,_ = select.select([sys.stdin, fd], [], [], timeout)
            if sys.stdin in r:
                try: data = os.read(sys.stdin.fileno(), 1024)
                except OSError: data = b""
                if not data: break                     # Ctrl-D at our side
                for b in data:
                    ks.write("K|%d\n" % now_ms())
                    if b in (13,10):                   # Enter -> command submitted
                        if capturing: flush_cmd()
                        cur_cmd = line.decode("utf-8","replace").strip()
                        line = bytearray()
                        issue_ms = now_ms(); capturing = True
                        out_buf = bytearray(); last_out = time.time()
                    elif b in (127,8):                 # backspace
                        if line: line.pop()
                    else:
                        line.append(b)
                os.write(fd, data)
            if fd in r:
                try: data = os.read(fd, 4096)
                except OSError: data = b""
                if not data: break                     # shell exited
                os.write(sys.stdout.fileno(), data)
                if capturing:
                    out_buf.extend(data); last_out = time.time()
            # idle-based end of command
            if capturing and last_out and (time.time()-last_out) > IDLE:
                flush_cmd()
    finally:
        if capturing: flush_cmd()
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        ks.close(); cl.close()
        try: os.waitpid(pid, 0)
        except Exception: pass
        print("\nPTY_REC_DONE idx=%d" % idx)

if __name__ == "__main__":
    main()
