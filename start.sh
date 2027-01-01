#!/usr/bin/env bash
# First run makes a private Python environment; after that it starts at once.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f .venv/ready ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
  touch .venv/ready
fi
exec .venv/bin/python run.py "${@:-demo}"
