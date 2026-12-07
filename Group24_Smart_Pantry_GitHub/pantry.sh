#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"

if [ -n "${PANTRY_PYTHON:-}" ] && [ -x "${PANTRY_PYTHON}" ]; then
  PY="${PANTRY_PYTHON}"
elif [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
else
  PY="python3"
fi

exec "$PY" tools/pantry_ctl.py "$@"
