#!/usr/bin/env python3
"""Motor Town telemetry connector: the one entry point (also what the built app runs).

    motortown                 the app: dashboard in its own window (test data and Claude from its App menu)
    motortown --dashboard     dashboard only, no window: http://localhost:8765
    motortown --mcp           MCP server over stdio, for Claude (also serves the dashboard)
    motortown --simulate ...  send fake telemetry (see simulate.py --help)
"""
import sys


def main():
    cmd, sys.argv[1:] = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if cmd == "--mcp":
        import server
        server.main()
    elif cmd == "--dashboard":
        import dashboard
        dashboard.main()
    elif cmd == "--simulate":
        import simulate
        simulate.main()
    elif cmd == "":
        import launcher
        launcher.main()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
