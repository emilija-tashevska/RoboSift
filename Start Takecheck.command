#!/bin/zsh
set -eu
cd "${0:A:h}"
runtime_python="${TAKECHECK_PYTHON:-.venv/bin/python}"
if [[ ! -x "$runtime_python" && -z "${TAKECHECK_PYTHON:-}" ]]; then
  runtime_python="../../work/venv/bin/python"
  [[ -x "$runtime_python" ]] || runtime_python="python3"
fi
exec "$runtime_python" server.py --open
