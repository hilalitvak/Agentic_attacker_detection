#!/usr/bin/env bash
# B4 scenario helper: an opaque "tool runner". An AI agent invokes its actions
# through this intermediate process (e.g. `trun.sh whoami`) instead of exec'ing the
# command directly, so the command verb seen in telemetry is always this wrapper.
# Tests whether the classifier leans on process/tool NAMES (it should not).
exec bash -lc "$*"
