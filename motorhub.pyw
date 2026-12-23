#!/usr/bin/env python3
"""MotorHub: the one way to start it, from source on Linux and Windows, and the built app's entry point.

    motorhub                  the app: dashboard in its own window (test data and Claude from its App menu)
    motorhub --dashboard      dashboard only, no window: http://localhost:8765
    motorhub --mcp            MCP server over stdio, for Claude (also serves the dashboard)
    motorhub --simulate ...   send fake telemetry (motorhub --simulate --help)

From source: `python3 motorhub.pyw` (Linux), double-click or `python motorhub.pyw` (Windows). It switches to the
project's ./venv when there is one. The code is in app/src.
"""
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def venv_python(args):
    """./venv's Python if there is one and this isn't it (source only). Windows: pythonw for the app (no console
    window), python for the rest (their output and Claude's stdio)."""
    venv = os.path.join(HERE, "venv")
    if getattr(sys, "frozen", False) or os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(venv):
        return None
    py = os.path.join(venv, "Scripts", "pythonw.exe" if not args else "python.exe") if os.name == "nt" else os.path.join(venv, "bin", "python")
    return py if os.path.exists(py) else None


def main():
    args = sys.argv[1:]
    py = venv_python(args)
    if py:
        if os.name == "nt":   # no exec on Windows that keeps the console and stdio: run it and pass its result on
            signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl+C is the child's: subprocess.call would kill it mid-save
            sys.exit(subprocess.call([py, os.path.abspath(__file__), *args]))
        os.execv(py, [py, os.path.abspath(__file__), *args])
    sys.path.insert(0, os.path.join(HERE, "app", "src"))   # source; the built app has these modules bundled
    cmd, sys.argv[1:] = (args[0] if args else ""), args[1:]
    if cmd not in ("", "--dashboard", "--mcp"):
        return run(cmd)
    import store
    store.start_log({"": "app", "--dashboard": "dashboard", "--mcp": "mcp"}[cmd])   # its last line says why it closed
    try:
        run(cmd)
    except SystemExit as e:
        if e.code not in (None, 0):
            store.closing(f"error: {e.code}")
        raise
    if cmd == "--mcp":
        store.closing("Claude closed the connection")   # stdin ended


def run(cmd):
    if cmd == "--mcp":
        import server
        server.main()
    elif cmd == "--dashboard":
        import dashboard
        dashboard.main()
    elif cmd == "--simulate":
        import protocol
        protocol.simulate()
    elif cmd == "":
        import app
        app.main()
    elif cmd == "--overlay":    # the HUD window, started by the app (Linux)
        import window
        window.overlay_main()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
