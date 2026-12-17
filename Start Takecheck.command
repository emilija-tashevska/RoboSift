#!/bin/zsh
set -eu
cd "${0:A:h}"
runtime_python="../../work/venv/bin/python"
if [[ ! -x "$runtime_python" ]]; then
  runtime_python="${TAKECHECK_PYTHON:-python3}"
fi
exec "$runtime_python" server.py --open
