#!/bin/zsh
# Market Notch: one command to set up (first run) and start.
cd "$(dirname "$0")"
# On Apple silicon always run natively: the installed libraries are arm64, and a launcher or a Rosetta terminal
# would otherwise start Python as x86_64, which cannot load them.
RUN=()
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then RUN=(arch -arm64); fi
if [ ! -x .venv/bin/python ]; then
  # Python 3.12 or newer (python.org installer). Newest found first.
  PY=""
  for c in python3.14 python3.13 python3.12 python3; do
    if command -v $c >/dev/null 2>&1 && $c -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
      PY=$c; break
    fi
  done
  if [ -z "$PY" ]; then
    echo "Market Notch needs Python 3.12 or newer. Install it from https://www.python.org/downloads/macos/ and run zsh start.sh again."
    exit 1
  fi
  echo "First run: setting up (about a minute)..."
  "${RUN[@]}" $PY -m venv .venv && "${RUN[@]}" .venv/bin/pip install -q -r requirements.txt || exit 1
fi
exec "${RUN[@]}" .venv/bin/python -m marketnotch "$@"
