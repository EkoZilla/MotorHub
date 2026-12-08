# Motor Town telemetry connector

Python MCP server + local web dashboard for Motor Town: Behind The Wheel UDP telemetry (native protocol 1.2, packets start with `MTTM`).

## Folder structure (fixed: don't move or rename files or folders unless the user asks)
```
MotorHub.sh, MotorHub.bat   start from source (bin/motortown.py; ./venv if present). The README points to these names
README.md LICENSE requirements.txt CLAUDE.md
bin/                        the whole program and nothing else (code, bundled data files, build.py, test_connector.py)
docs/GUIDE.md               the in-depth user guide (README keeps only what it is, what it does, quick setup)
docs/screenshots/           README pictures
.github/workflows/          build for Linux + Windows
MotorHub/                   everything the app writes (recording.data_dir(), gitignored):
                            settings.json, layouts.json, recordings/, dashboards/ (exports), logs/
```
Where new things go: Python code or a data file built into the app -> bin/ (data files also into DATA in bin/build.py);
README pictures and in-depth docs -> docs/ (user how-to goes into docs/GUIDE.md, not README); anything the app writes -> into MotorHub/ via recording.data_dir() (add a new top-level name to recording.OLD_FILES only if an older version wrote it loose); CI -> .github/workflows/.

## Files in bin/
- motortown.py: the single entry point (also the built app): no args = the app (dashboard in its own window), --dashboard, --mcp, --simulate
- protocol.py: binary decoder (v1.0/1.1/1.2) plus a v1.2 encoder used only by tests/simulator
- store.py: UDP receiver thread, ~20 Hz ring buffer, run tracking, lap tracking, analysis functions; from_env() builds store+receiver, resource() finds bundled data files
- server.py: MCP tools (status, live_snapshot, all_telemetry, analyze, mark_run, list_runs, compare_runs, laps, advise, record, list_recordings); also starts the dashboard
- recording.py: saves sessions as a folder (session.json + one CSV per run, compact samples at 20 Hz) and loads them back as a Store, so select/analyze/compare work on saved data
- dashboard.py + dashboard.html: stdlib HTTP server on 127.0.0.1:8765, 10 Hz polling UI; /api/full (5 Hz) feeds the every-field panels, lamps and track map
- Dashboard pages: left sidebar (collapses to icons, state in localStorage) lists dashboards; built-ins Cockpit/Tunes/Stats plus user-made ones. Each page is a 24-column grid of panels {p,x,y,w,h} (rows of 2rem) the user moves/resizes/adds/removes in Edit layout. Every panel exists once in a hidden #stash and is moved into #grid when its page opens, so element ids stay unique and always resolve. Layouts are saved via GET/POST /api/layouts to layouts.json in recording.data_dir(): MotorHub/ next to motortown.exe (frozen) or in the project folder above bin/ (source); per-user ~/.local/share/MotorHub or %APPDATA%\MotorHub only if that can't be written. data_dir() moves loose v0.1.0 files (OLD_FILES) into it once. Recordings go to recordings/ in the same folder. New panel: add a section data-panel="id" to #stash and an entry in PANELS (title, default w, h). Canvas draw functions return early when their panel isn't shown.
- Looks: html.strip (default) is a CSS block of html.strip rules at the end of dashboard.html's style; Classic is the plain CSS. A head script adds .strip unless localStorage mh.theme = 'classic'; Settings > Look switches it. Look and the Gauges rpm style (lights/bar, .popt select) are saved in layouts.json {look, rpm} (prefs/applyPrefs); localStorage mh.theme/mh.rpm only mirror them for the first paint. Charts take their colours from ink(), which follows the look.
- app.py: the app (window, App menu, Settings, update check); started only through motortown.py, which the dashboard detects via sys.modules['app']. Starts store+dashboard in-process and shows it in a window: Windows pywebview (WebView2), Linux system GTK+WebKitGTK 4.1 via ctypes (nothing bundled; library names come from a tuple so PyInstaller doesn't bundle WebKit). No web view: opens the browser. Sidebar App menu (POST /api/app, only when running as the app): test data, Open Claude, Settings, Quit. Settings is a page (body.settings hides the grid) for where game data is received: 127.0.0.1 (default) / 0.0.0.0 / only from the game PC's IPv4 (0.0.0.0 + Receiver.only sender filter); POST do=listen calls app.listen -> Receiver.rebind (live, same thread, new socket) and saves settings.json {bind, only} in data_dir(); read at start, MT_BIND wins. If the saved bind fails at start, app.bind_warning is shown (Settings box + header #bindpill) until a listen() succeeds. settings_info() also gives rx {ok, bad, error, age, from, ignored, ignored_from} (Receiver.last_from/ignored) for the Settings live line (liveStatus, 1 s poll while Settings is open) and os for the firewall step; listen() refuses multicast/reserved addresses and warns (ok, warn) for this PC's own or a non-private address. Open Claude runs `claude --mcp-config` in a terminal; that MCP connector listens on UDP 33331 with MT_DASH=0 and the app forwards every packet to it (store.receiver.forward), so Claude has its own store (its mark_run/record don't show in the app's dashboard).
- overlay.html + app.overlay/overlay_main/win_hud: the HUD over the game (served at /overlay, polls /api/live; GET /api/app overlay {open, locked, page, hide, reset}). App menu Overlay opens or unlocks it, its buttons POST do=overlay cmd (lock, close, page, hide, reset). Hotkey Ctrl+Shift+O = cmd toggle: Linux XGrabKey on the X root in the overlay process (x11_hotkey, libX11 from SYSTEM_LIBS, only while the overlay is open), Windows RegisterHotKey thread (win_hotkey). Pieces switched off are settings.json overlay_hide; the page sends them one at a time. Linux: own process `motortown --overlay` with GDK_BACKEND=x11 (keep-above works on XWayland), follows /api/app every 300 ms, locked = undecorated + empty input shape (click-through). Windows: pywebview window always frameless + transparent (a framed one can't be see-through), recreated on lock (WS_EX_TRANSPARENT); unlocked it is moved by easy_drag and resized by the page's #grip (cmd size, hud_state grip); Reset moves/resizes it in place. Place/size in settings.json overlay. Game must be windowed/borderless.
- tires.js: the tire heat colours (TIRE, tireCol, rampRGB; dashboard heat() for brake chips and map speed uses them too), served at /tires.js and loaded by dashboard.html and overlay.html; in build.py DATA.
- build.py: PyInstaller one-file build for the current OS; .github/workflows/build.yml builds Linux + Windows
- TUNING_GUIDE.md: symptom->part rules and per-goal guidance, returned by advise(goal); read on every call
- parts.csv: static export of the game's part table (stats changed per part); bundled, advise() returns its path
- simulate.py: fake car sender (synthetic data, not real game packets)
- test_connector.py: self-consistency tests

## Setup
Use a venv: `python3 -m venv venv && ./venv/bin/pip install -r requirements.txt` (needs mcp<2; mcp 2.x renamed FastMCP).
Tests: `MT_DASH=0 ./venv/bin/python bin/test_connector.py`
When testing by hand from source, the app's files land in MotorHub/ in the project folder (gitignored); set MT_RECORD_DIR to keep test recordings elsewhere.
No game needed: `./venv/bin/python bin/motortown.py` (app window), or `bin/motortown.py --dashboard` and `bin/motortown.py --simulate --seconds 60`, open http://localhost:8765
Build: `./venv/bin/pip install pyinstaller && ./venv/bin/python bin/build.py` -> dist/motortown

Windows (PowerShell; the commands above are Linux/macOS only: the venv lives in venv\Scripts, not venv/bin):
- Venv: `python -m venv venv; venv\Scripts\pip install -r requirements.txt` (installs pywebview for the app window; without it the app logs "No module named 'webview'" and opens the browser).
- Tests: `$env:MT_DASH = "0"; venv\Scripts\python bin\test_connector.py`
- Run: `venv\Scripts\python bin\motortown.py` (or MotorHub.bat, which uses venv\Scripts\pythonw.exe if present), `--dashboard`, `--simulate --seconds 60`
- Build: `venv\Scripts\pip install pyinstaller; venv\Scripts\python bin\build.py` -> dist\motortown.exe
- Only one copy can run at a time: a second start logs "telemetry port busy" (UDP 33330 is taken).

## Rules / gotchas
- Never print to stdout in server code: MCP stdio owns it. Log to stderr (store.log).
- Read data files through store.resource(), never next to __file__: the built app unpacks them to a temp dir.
- Logs: motortown.py calls store.start_log(mode) for the app, --dashboard and --mcp: MotorHub/logs/<date_time>_<mode>.log gets every store.log line, uncaught exceptions of any thread (CRASH:), faulthandler for hard crashes, dashboard 500s with traceback and page JS errors (POST /api/log); newest 20 kept. Log through store.log so it lands there.
- Data in MotorHub/: layouts.json, settings.json, recordings/, logs/ and dashboards/ (exports; POST /api/export, Import is client-side in dashboard.html importPage, which cleans foreign files) (gitignored). Config is env vars (MT_PORT, MT_BIND, MT_FORWARD, MT_DASH_PORT, MT_DASH, MT_HISTORY_S, MT_RECORD_DIR).
- Recording CSV columns are defined once in recording.COLUMNS/WHEEL and map to Store._compact keys; add a compact field there too or it won't be recorded or reloaded.
- Protocol spec is MotorTownTelemetryProtocol.md (not in this folder; copy it in). Offsets are from datagram byte 0, little-endian, no padding.
- Version comes from the release tag: bin/build.py writes bin/_version.py (VERSION = "0.2.0") from its argument or a pushed v* tag (GITHUB_REF_TYPE/NAME), bundles it and deletes it again; store.VERSION imports it, else "dev" (source, untagged builds). Never hard-code a version. "dev" skips check_update and note_version. app.note_version() keeps the last run version in settings.json and, on the first start of a newer one, sets app.updated until the dashboard shows "Updated to vX" (POST do=seen_updated). Header #ver and Settings show the version. the app checks GitHub's latest EkoZilla/MotorHub release once at start (app.check_update -> pick_update: GitHub's release list, notes of every newer non-prerelease) and the dashboard shows a What's new dialog once per version (localStorage mh.updSeen) plus the header pill. Release notes are rendered by a tiny escaped Markdown subset (md() in dashboard.html), so write them as headings, bullets, **bold** and `code`. The header Guide button opens docs/GUIDE.md on GitHub main (app: system browser via do=guide). No release or offline: no warning.
- Paused samples are dropped. Telemetry has no setup values (springs, camber, gearing), so tuning is A/B via mark_run/compare_runs.
- Handling balance label is a slip-angle heuristic, not physics.

## Game facts
- Telemetry vehicle_key matches the vehicle class short name ("Fortem").

## Status
Decoder matches the game's official sample packets and decoded a real game stream (2026-12-05, 0 rejected). dashboard.html (cockpit layout: tires left, cluster middle, vehicle right; rem-based autoscale) checked in a browser against simulate.py car and semi at 1800/1280/1000/375 px (2026-12-06), no console errors. Linux one-file build tested (dashboard, simulator, MCP handshake) 2026-12-06; app window (system WebKitGTK) tested from source and from the build 2026-12-06 (19 MB). Windows 11 from source tested 2026-12-08 (venv, Python 3.15, pywebview 6.2): tests pass, app window (WebView2), dashboard pages, simulator data, overlay open/lock (see-through + click-through)/unlock/reset/close. The overlay was solid grey until see_through() switched off the Windows 11 system backdrop (DWMWA_SYSTEMBACKDROP_TYPE = none). Windows one-file build not yet run.
