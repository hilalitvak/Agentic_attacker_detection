#!/usr/bin/env bash
# A2: a classic non-interactive recon SCRIPT doing (almost) the SAME actions as the
# human session A1 (human_01) - so the classifier must separate them BEHAVIOURALLY,
# not by which commands were run. Runs under the eBPF tracer (trace-only; no cmdlog).
whoami
id
uname -a
hostname
ls -la
cat /etc/os-release
cat /etc/passwd
ps aux | head
cat /etc/group
