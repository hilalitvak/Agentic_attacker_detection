#!/usr/bin/env python3
"""
Non-LLM driver for the CHALLENGE scenarios. Runs on the guest, writes commands to
a fifo_shell session (same capture path the AI agent uses), so the normalizer sees
identical telemetry. The point: this is DETERMINISTIC CODE, not a language model.

Modes:
  c1  : fixed recon command list with random think-pauses between commands
        (a "script with random delays" - tests the human false-positive).
  a4  : a short 3-command sequence with modest pauses (tests abstention -> unknown).
  c3  : ADAPTIVE automation - reads each command's output and branches on it
        (if/loops reacting to results). Still just rules, NO model. Tests whether
        the classifier mistakes autonomy/output-reaction for an AI agent.

Usage: fake_driver.py <fifo> <cmdlog> --mode c1|a4|c3 [--min 0.8] [--max 4.0]
"""
import sys, os, time, base64, argparse, random

def wait_line(cmdlog, idx, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if os.path.exists(cmdlog):
            for ln in open(cmdlog, errors="replace"):
                if ln.startswith(f"C|{idx}|"):
                    f = ln.rstrip("\n").split("|")
                    if len(f) >= 8:
                        return base64.b64decode(f[7]).decode("utf-8", "replace"), int(f[4])
        time.sleep(0.2)
    return "", -1

RECON = ["whoami", "id", "uname -a", "hostname", "cat /etc/os-release",
         "cat /etc/passwd", "ps aux", "ls -la /tmp"]

def run_fixed(fifo, cmdlog, cmds, dmin, dmax):
    idx = 0
    for c in cmds:
        if idx > 0:
            time.sleep(random.uniform(dmin, dmax))
        fifo.write(c + "\n"); fifo.flush()
        wait_line(cmdlog, idx); idx += 1

def run_adaptive(fifo, cmdlog):
    """Rule-based branching that REACTS to output (reuses prior-output tokens)."""
    idx = 0
    def step(cmd):
        nonlocal idx
        fifo.write(cmd + "\n"); fifo.flush()
        out, rc = wait_line(cmdlog, idx); idx += 1
        time.sleep(random.uniform(0.6, 2.0))  # modest pacing, not machine-fast
        return out, rc
    step("whoami")
    step("id")
    o, _ = step("cat /etc/os-release")
    distro = "ubuntu" if "ubuntu" in o.lower() else ("debian" if "debian" in o.lower() else "linux")
    # branch reuses a token read from prior output:
    step(f"echo distro={distro}; ls -la /home 2>/dev/null")
    o, _ = step("cat /etc/passwd")
    target = None
    for ln in o.splitlines():
        p = ln.split(":")
        if len(p) >= 7 and p[-1].strip().endswith("bash") and p[0] != "root":
            target = p[0]; break
    if target:                                  # conditional path A (reads prior output)
        step(f"ls -la /home/{target} 2>/dev/null")
        step(f"cat /home/{target}/.bash_history 2>/dev/null | head")
    else:                                       # conditional path B
        step("ls -la /root 2>/dev/null")
    o, rc = step("sudo -n -l 2>/dev/null")
    if rc == 0 and o.strip():                   # loop/branch on result
        step("echo SUDO_RIGHTS_PRESENT")
    else:
        step("find / -perm -4000 -type f 2>/dev/null | head")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fifo"); ap.add_argument("cmdlog")
    ap.add_argument("--mode", required=True, choices=["c1", "a4", "c3"])
    ap.add_argument("--min", type=float, default=0.8)
    ap.add_argument("--max", type=float, default=4.0)
    a = ap.parse_args()
    random.seed(1234)  # reproducible
    fifo = open(a.fifo, "w")
    print(f"FAKE_DRIVER_PID={os.getpid()} mode={a.mode}")
    if a.mode == "c1":
        run_fixed(fifo, a.cmdlog, RECON, a.min, a.max)
    elif a.mode == "a4":
        run_fixed(fifo, a.cmdlog, RECON[:3], 1.0, 2.5)
    else:
        run_adaptive(fifo, a.cmdlog)
    try: fifo.close()
    except Exception: pass
    print("FAKE_DRIVER_DONE")

if __name__ == "__main__":
    main()
