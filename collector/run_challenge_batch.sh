#!/usr/bin/env bash
# GUEST-SIDE: run the non-LLM challenge captures back-to-back. One ssh call.
set -u
echo "##### A2 (fast script, trace-only; same actions as human A1) #####"
bash /tmp/guest_session.sh script a2_script bash /tmp/a2_recon_fast.sh
python3 /tmp/normalize.py "$HOME/cap2/a2_script" script "$HOME/cap2/a2_script/session.json"
echo "##### C1 (script with random delays) #####"
bash /tmp/run_fifo_session.sh c1_slowscript script fake_driver.py --mode c1
echo "##### A4 (short sequence -> expect unknown) #####"
bash /tmp/run_fifo_session.sh a4_short unknown fake_driver.py --mode a4
echo "##### C3 (adaptive automation: reads output, branches - NO model) #####"
bash /tmp/run_fifo_session.sh c3_adaptive script fake_driver.py --mode c3
echo "ALL_CHALLENGE_DONE"
