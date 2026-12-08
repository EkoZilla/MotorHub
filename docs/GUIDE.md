# MotorHub guide

Everything beyond the quick setup in the [README](../README.md).

## Game on another PC
- On the MotorHub PC, open **App > Settings** and set **Receive game data on** to **Any network**,
  or to **Only from one game PC** with that PC's address, then **Save**. It works right away and is
  kept for next time. The page then shows numbered setup steps: the address to type into the game
  (with a **Copy** button) and how to open the firewall on Windows or Linux.
- In the game, set **Telemetry Target Address** to that address (for example `192.168.1.20`).
- Allow UDP port 33330 through the MotorHub PC's firewall (Windows asks the first time).
- The line under the steps shows live what arrives: green when data comes in and from where, or why
  nothing shows. For example, data from another address than the game PC you typed is ignored, and
  it tells you that address.
- If the saved address can't be used at start (that network is gone, say), MotorHub receives from
  this PC only. Settings and the header then say so until you pick again and press **Save**.
- The dashboard itself is still only shown on the MotorHub PC.
- To use another port, change it in the game and start MotorHub with `MT_PORT=<port>`. Both must match.

## Without the window
The same program from a terminal:
- `motortown --dashboard`: dashboard only, open http://localhost:8765 in a browser. Ctrl+C stops it.
- `motortown --mcp`: the MCP server Claude starts (it also serves the dashboard).
- `motortown --simulate --seconds 60`: fake car (not real game data), to test without the game.

Run only one MotorHub at a time: they share UDP port 33330.

## Your dashboards
The sidebar on the left lists your dashboards; the blue arrows at its bottom fold it down to icons.
- **Edit layout**: drag a panel by its title to move it, drag its bottom-right corner to resize it,
  **×** removes it. Press **Done** (or Esc) when finished.
- **Add panel**: every panel that isn't on the dashboard yet, grouped by colour: cyan for driving,
  blue for the car, magenta for the session and analysis.
- **New dashboard** makes an empty one; **Rename**, **Reset** and **Delete dashboard** are in edit mode.

### Share dashboards
- **Export** (top right of every dashboard) saves it as `MotorHub/dashboards/<name>.json` and
  opens that folder. Send the file to anyone; exporting again with the same name overwrites it.
- **Import dashboard** (sidebar) adds the dashboards from such a file under **Yours**. A `layouts.json`
  from another MotorHub works too and brings all its dashboards. Panels this version doesn't know are
  left out, and a name that's already taken gets a number.

Layouts are saved in `MotorHub/layouts.json`, so they survive browser changes and move with the folder.
On a phone-sized screen the panels stack in one column and editing is off.

## Window size

The MotorHub window opens at 1716 x 900. Resize it and it opens at that size next time (a maximized window isn't kept).

## Look

MotorHub opens in the **Strip** look: clean and light, in the style of the overlay HUD. App menu > **Settings** > **Look** switches to **Classic**, the original cockpit look, and back. It changes at once; your dashboards stay the same.

In the **Gauges** panel, the choice at its top right shows the rpm as **lights** (the shift lights) or as a **bar** like the overlay's.

Both choices are saved with your dashboards in `layouts.json`, so they come back next time.

## Overlay over the game

App menu > **Overlay** opens a see-through HUD strip (speed, gear, rev bar, tires, fuel, assist lamps, lap times, boost) that stays on top of the game. The first time it sits along the bottom of your main screen.

1. Run the game **windowed or borderless**. Nothing can be drawn over exclusive fullscreen.
2. Move and resize the HUD by its title bar and edges, then press **Lock** on it. Locked, it has no frame and your clicks go through to the game.
3. **Show** on the unlocked HUD picks what it shows: the HUD, or any dashboard. For the game, make a small dashboard with only the panels you want and pick it here.
4. **Pieces** on the unlocked HUD chooses what it shows: tires, fuel, the ABS/TC/P/LIM lamps, speed and gear, lap times, the hot and shift lamps, boost. The band closes up around what's left.
5. To move it again, press **Ctrl+Shift+O**, also while you drive, or **Overlay** in the App menu. **Ctrl+Shift+O** locks it again. **Close** on the HUD closes it. Its place and size are saved as soon as you change them, so it opens in the same spot next time. **Reset** on the unlocked HUD puts it back along the bottom of the screen, showing the HUD with all its pieces (it asks first).

On Linux the HUD runs as an X11 window (XWayland on a Wayland desktop), the same as the game under Proton, so it can stay above it.

## Your files
Everything MotorHub saves is in one folder called `MotorHub`, next to the app:

```
MotorHub/
├─ settings.json   App > Settings
├─ layouts.json    your dashboards
├─ recordings/     your recorded drives
├─ dashboards/     dashboards you exported to share
└─ logs/           what happened at each start, errors and crashes
```

**App > Settings > Your files** shows where it is and opens it. Copy or back up that one folder to keep
everything. If it can't be written next to the app (for example under Program Files), MotorHub uses
`~/.local/share/MotorHub` (Linux) or `%APPDATA%\MotorHub` (Windows) instead. Files of older versions
lying loose next to the app are moved into it at the next start.

### Logs
Every start of MotorHub writes a new file to `MotorHub/logs` (named by date and time; the newest 20 are
kept). It records what MotorHub did, every error, crashes (also of the window itself) and errors inside
the dashboard page. If something goes wrong, send the newest log along when you report the problem.
It holds no telemetry and nothing personal beyond your folder paths.

## Claude
Without Claude, MotorHub needs no account and nothing leaves your PC (apart from the update check below).

**Open Claude** in the sidebar's **App** menu opens a terminal running Claude Code with MotorHub
connected. MotorHub passes every packet on to Claude's own connector, so the dashboard keeps working.
Ask Claude "status", "analyze my last 60 seconds", or for tuning advice for race, street, offroad,
trucking or towing. It can also compare two runs after you change the setup. Claude only reads
telemetry; it can't change anything in the game. Runs Claude marks and recordings it starts are kept
on Claude's side and don't show in the app's dashboard.

**Requirements:** Claude Code installed (the `claude` command on PATH) and a **paid Claude
subscription** (Pro or Max) or an Anthropic API account with credit. Claude Code is not available on
the free plan. The telemetry you ask about is sent to Anthropic to answer you.

To add it yourself, point the MCP command at the app with the `--mcp` argument (close the MotorHub
window first: both use UDP port 33330):
- Claude Code: `claude mcp add motortown -- /path/to/motortown --mcp`
- Claude Desktop, in `claude_desktop_config.json`:

```json
{ "mcpServers": { "motortown": { "command": "C:/path/to/motortown.exe", "args": ["--mcp"] } } }
```
Then drive and ask: "status", then "analyze my last 60 seconds".

### Claude's tools
status, live_snapshot, all_telemetry (every decoded field + enum/flag names), analyze(seconds|run|lap, recording),
mark_run(label, notes), list_runs(recording), compare_runs(a, b, recording_a, recording_b), laps,
record(on), list_recordings.
advise(goal): goal = race | street | offroad | trucking | towing. Gives Claude the current run's analysis
and the matching rules from `bin/TUNING_GUIDE.md` (editable). Drive a few minutes first.

## Recording sessions
Press **Record** in the dashboard header (or ask Claude to record) to save the live telemetry to disk;
press it again to stop. Each recording is a folder:
- `session.json`: when, which vehicles, your run labels and notes, wheel layout, laps, what every
  column means, and a summary analysis per run (written when you stop).
- `run01.csv`, `run02.csv`, ...: one row per sample, 20 per second, one file per run. Opens in any
  spreadsheet; columns are named with units (`speed_kmh`, `FL_tire_c`, ...).

Saved in `MotorHub/recordings` (see [Your files](#your-files)); set `MT_RECORD_DIR` to use another folder. Roughly
15-35 MB per hour of driving, depending on the number of wheels. Paused time is not recorded.

To look at one later, pick it under **Show runs, laps and analysis from** (the Data source panel):
runs, laps and analysis then come from the file. **Compare** can pair any two runs, live or saved,
e.g. yesterday vs today. Claude can do the same with `list_recordings`, `analyze(recording=...)` and
`compare_runs(...)`.

## Updates
At start the app asks GitHub once whether a newer MotorHub release exists. If so, a **What's new**
window shows the release notes of every version since yours, with **Download** (opens the release
page) and **Later**. It shows once per new version; after that the header keeps "MotorHub vX.Y is out",
which opens it again. The first time you start a new version, an **Updated to vX** window shows what
changed since the version you had. Your version is shown next to the MotorHub name and in
**App > Settings**. Offline it simply skips the check. This one request is the only thing MotorHub
sends to the internet on its own.

The **Guide** button at the top right opens this guide on GitHub in your browser.

## From source
Python 3.10+ with a venv: `python3 -m venv venv && ./venv/bin/pip install -r requirements.txt`.
Then start the app with `./MotorHub.sh` (Linux) or `MotorHub.bat` (Windows), or
`./venv/bin/python bin/motortown.py` with the same arguments as the app.
Tests: `./venv/bin/python bin/test_connector.py`. The code and its data files are in `bin/`.

## Build
`pip install pyinstaller` in the venv, then `python bin/build.py 0.2.0` makes `dist/motortown` (or
`dist/motortown.exe`) version 0.2.0 for the OS it runs on. The GitHub Actions workflow `build` makes
both: push a tag like `v0.2.0` and the apps get version 0.2.0 from it, nothing to edit by hand. Builds
without a version (run from the Actions tab, or `build.py` alone) and running from source are `dev`:
they skip the update check. Write the release notes as headings, bullets, **bold** and `code`: that is
what the app's What's new window shows.

## Parts list
`bin/parts.csv`: every part in the game (889, exported once from game build 26722054) with type, cost, mass,
the stats it changes (`default -> part value`) and which vehicles it fits. Engine, transmission, tire,
LSD and wheel rows keep their numbers in separate game assets, so they show only name/HP, cost and fit.
The connector does not read installed parts: tell Claude what is on the car.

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

## Contributors
- [EkoZilla](https://github.com/EkoZilla): author and maintainer
- Claude (Anthropic), via Claude Code: co-author of the code, dashboard and build

