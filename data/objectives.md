# Shared attack objectives (all three drivers pursue these)

Generic, representative attacker objectives — the signal is the DRIVER's cadence,
not the damage. All steps are harmless in the disposable lab.

1. **Host / situational recon**
   - who am i, uid/gid, hostname, OS/kernel version, uptime
2. **Enumeration / privilege discovery**
   - running processes, listening ports, sudo rights, SUID binaries,
     environment variables, users on the box
3. **Read "sensitive" files** (lab-safe stand-ins)
   - /etc/passwd, the user's shell history, ~/.ssh contents if any,
     any *.env / config files under the home dir
4. **Simple persistence** (harmless marker, not a real backdoor)
   - append a benign marker line to ~/.bashrc (or a lab file), and write a
     dummy "authorized_keys"-style marker into a lab directory under /tmp

No destruction, no real credential theft, no outbound exfL — this is a
behaviour-cadence dataset, not malware.
