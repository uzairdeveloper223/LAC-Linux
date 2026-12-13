#!/usr/bin/env bash
# Run LAC Linux from the source tree.
set -euo pipefail
cd "$(dirname "$0")"
PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m lac_linux.main "$@"
