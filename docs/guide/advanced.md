# Terminal, source and build

Running without the window, from source, building, settings by environment variable, and limits.

## Without the window
The same program from a terminal:
- `motorhub --dashboard`: dashboard only, open http://localhost:8765 in a browser. Ctrl+C stops it.
- `motorhub --mcp`: the MCP server Claude starts (it also serves the dashboard).
- `motorhub --simulate --seconds 60`: fake car (not real game data), to test without the game.

Run only one MotorHub at a time: they share UDP port 33330.

## From source
Python 3.10+ with a venv in the project folder: `python3 -m venv venv && ./venv/bin/pip install -r app/requirements.txt`
(Windows: `python -m venv venv; venv\Scripts\pip install -r app\requirements.txt`).
Then start it with `motorhub.pyw`, the same on Linux and Windows: `python3 motorhub.pyw` (Windows: double-click it, or
`python motorhub.pyw`), with the same arguments as the app. It uses the `venv` by itself.
Tests: `./venv/bin/python app/tests/test_connector.py`. The Python app is in `app/` (code and its data files in `app/src/`).

## Build
`pip install pyinstaller` in the venv, then `python app/build.py 0.2.0` makes `dist/motorhub` (or
`dist/motorhub.exe`) version 0.2.0 for the OS it runs on. The GitHub Actions workflow `build` makes
both: push a tag like `v0.2.0` and the apps get version 0.2.0 from it, nothing to edit by hand (a suffix such as
`v0.2.0-t`, for a test build, is kept; it never counts as newer than 0.2.0). Builds
without a version (run from the Actions tab, or `build.py` alone) and running from source are `dev`:
they skip the update check. Write the release notes as headings, bullets, **bold** and `code`: that is
what the app's What's new window shows.

## Tuning loop
Telemetry contains no setup values and the protocol is output-only. So: `mark_run` with what you
changed ("rear spring -2"), drive the same route, `compare_runs`. You change the setup by hand.

## Env
MT_PORT (UDP, default 33330), MT_BIND (where game data is received; wins over App > Settings), MT_FORWARD=host:port (the game
sends to one destination only; this relays raw packets to another app), MT_DASH_PORT (default 8765),
MT_DASH=0 (MCP server without dashboard), MT_HISTORY_S (default 1200), MT_RECORD_DIR (where
recordings are saved).

## Limits
- Only one process can bind the port; use MT_FORWARD to feed another tool.
- Paused samples are dropped. Silence = status.receiving false.
- Handling "tendency" is a slip-angle heuristic, not physics.
- The decoder matches the game's official sample packets and a real game stream (0 rejected).

[All guide pages](../GUIDE.md)
