#!/bin/zsh
set -eu
cd "${0:A:h}"
configured_python="${ROBOSIFT_PYTHON:-${TAKECHECK_PYTHON:-}}"
runtime_python="${configured_python:-.venv/bin/python}"
if [[ ! -x "$runtime_python" && -z "$configured_python" ]]; then
  runtime_python="../../work/venv/bin/python"
  [[ -x "$runtime_python" ]] || runtime_python="python3"
fi
exec "$runtime_python" server.py --open
