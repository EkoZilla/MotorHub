#!/bin/sh
# Start MotorHub from source (Linux): the app window with the dashboard. Uses ./venv if there is one.
cd "$(dirname "$0")" || exit 1
PY=python3; [ -x venv/bin/python ] && PY=venv/bin/python
exec "$PY" bin/motortown.py "$@"
