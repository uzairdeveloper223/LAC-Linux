#!/usr/bin/env bash
# Run LAC Linux from the source tree.
#
# The app is single-instance: a second start asks the first one to show its
# window. If that first one is stuck (for example its display went away), a
# plain start looks like nothing happened, so say what is happening and offer
# --restart, which stops the old instance first.
set -euo pipefail
cd "$(dirname "$0")"

if [[ "${1:-}" == "--restart" ]]; then
  shift
  echo "Stopping the running instance…"
  pkill -f '^python3 -m lac_linux\.main' || true
  sleep 1
elif pgrep -f '^python3 -m lac_linux\.main' >/dev/null; then
  echo "LAC Linux is already running; asking it to show its window."
  echo "If no window appears, run ./run.sh --restart"
fi

PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m lac_linux.main "$@"
