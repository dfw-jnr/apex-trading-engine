#!/usr/bin/env sh
# One-command start for Mac/Linux: creates a virtual environment on first run, then starts APEX.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "First run: setting up, this takes a minute..."
  python3 -m venv .venv
  .venv/bin/pip install -q -e .
fi
echo "APEX running at http://127.0.0.1:8000"
exec .venv/bin/apex serve
