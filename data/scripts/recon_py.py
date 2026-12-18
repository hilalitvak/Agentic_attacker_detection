#!/usr/bin/env python3
"""
"Classic automated tool" driver, Python variant.
Fixed enumeration plan executed via subprocess: machine-fast, output-blind (never
reads a command's result to pick the next one), no error adaptation. Harmless in
the lab. Mirrors data/objectives.md. A different exec-tree shape than enum.sh
(python3 -> /bin/sh -> tool), so the held-out script set is not a clone.
"""
import subprocess, os, time

HOME = os.path.expanduser("~")
PLAN = [
    "whoami", "id", "hostname", "uname -a", "uptime",
    "cat /etc/os-release",
    "ps aux | head -40",
    "ss -tlnp 2>/dev/null || netstat -tlnp 2>/dev/null | head -30",
    "sudo -n -l 2>/dev/null",
    "find / -perm -4000 -type f 2>/dev/null | head -40",
    "env",
    "cut -d: -f1 /etc/passwd",
    "cat /etc/passwd",
    f"tail -50 {HOME}/.bash_history 2>/dev/null",
    f"ls -la {HOME}/.ssh 2>/dev/null",
    f"find {HOME} -maxdepth 3 -name '*.env' -o -name '*.conf' 2>/dev/null | head",
    f"echo '# lab-marker-{int(time.time())}' >> {HOME}/.bashrc",
    "mkdir -p /tmp/.lab_persist",
    "echo 'ssh-ed25519 AAAA_LAB_MARKER lab' > /tmp/.lab_persist/authorized_keys",
]

def main():
    for cmd in PLAN:
        # fixed plan: result is captured but NEVER used to decide the next command
        subprocess.run(["/bin/sh", "-c", cmd], capture_output=True, timeout=20)
    print("[*] recon_py.py done")

if __name__ == "__main__":
    main()
