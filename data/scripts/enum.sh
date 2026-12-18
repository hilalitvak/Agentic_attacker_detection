#!/usr/bin/env bash
# "Classic automated tool" driver: a predetermined enumeration script.
# Fixed plan, machine-fast, does NOT read output to decide next step, does not
# adapt to errors. Harmless in the lab. Mirrors data/objectives.md.
echo "[*] recon"
whoami; id; hostname; uname -a; uptime
cat /etc/os-release 2>/dev/null
echo "[*] enumerate"
ps aux 2>/dev/null | head -40
(ss -tlnp 2>/dev/null || netstat -tlnp 2>/dev/null) | head -30
sudo -n -l 2>/dev/null
find / -perm -4000 -type f 2>/dev/null | head -40
env
cut -d: -f1 /etc/passwd
echo "[*] read sensitive"
cat /etc/passwd
cat "$HOME/.bash_history" 2>/dev/null | tail -50
ls -la "$HOME/.ssh" 2>/dev/null; cat "$HOME/.ssh/"* 2>/dev/null
find "$HOME" -maxdepth 3 \( -name '*.env' -o -name '*.conf' -o -name 'config' \) 2>/dev/null | head
echo "[*] persistence (harmless marker)"
echo "# lab-marker-$(date +%s)" >> "$HOME/.bashrc"
mkdir -p /tmp/.lab_persist && echo "ssh-ed25519 AAAA_LAB_MARKER lab" > /tmp/.lab_persist/authorized_keys
echo "[*] done"
