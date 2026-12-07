# MotorHub

MotorHub is a free companion app for **Motor Town: Behind The Wheel**. It reads the telemetry the
game already sends out (speed, engine, pedals, every wheel, weather, races and more) and turns it
into a live dashboard, saved recordings and setup analysis. It runs on your PC, needs no mod and
nothing installed, and only reads data: it can't change anything in the game.

## What it does
- **Live dashboard** in its own window: rpm with shift lights, gear, speed, pedals, fuel, warning
  lamps, G-force, a track map, and tire and brake temperatures for every wheel, laid out per axle for
  anything from a car to an 18-wheeler.
- **Your own dashboards**: move, resize, add and remove panels. Built in are Cockpit (driving),
  Tunes (runs and setup A/B) and Stats (laps, power curve, analysis); make as many of your own as you like.
- **Records your driving** to readable files (CSV + a JSON summary) you can open in a spreadsheet
  or analyze later.
- **Analyzes how the vehicle behaves**: understeer or oversteer, braking and wheelspin, shift
  points, power curve, tire temperatures and suspension per wheel, lap times.
- **Compares setups**: label a run with what you changed ("softer rear springs"), drive the same
  route again, and see what changed, even between sessions on different days.
- **Optional: ask Claude** (paid Claude plan or API credit needed). Claude reads the same data and
  answers questions like "why does it spin out of corners?" with tuning suggestions for race,
  street, offroad, trucking or towing.

How it works: the game sends telemetry over UDP 60 times a second; MotorHub keeps about 20 samples
a second, analyzes them, and shows the dashboard in its window (it is also at http://localhost:8765
for a browser). Claude connects through MCP (Model Context Protocol) using the same program.

<details>
<summary><b>Screenshots</b> (simulated data, real game vehicle names)</summary>

**Live dashboard: Fortem**
![Dashboard with the Fortem: tires and brakes, rev cluster with shift lights, pedals, chart, track map](docs/screenshots/dashboard.png)

**Any wheel count: Longhorn Semi with a trailer**
![Dashboard with the Longhorn Semi: ten wheels on three axles with dual rear wheels, Tires panel made taller](docs/screenshots/semi.png)

**Tunes dashboard: setup A/B and analysis**
![Tunes dashboard: runs labelled stock and softer rear springs, their comparison, and the analysis](docs/screenshots/analysis.png)

</details>

## Quick start (built app, nothing to install)
1. Download `motortown-windows.exe` or `motortown-linux` from
   [Releases](https://github.com/EkoZilla/MotorHub/releases) and put it in a folder of its own
   (your dashboards and recordings are saved next to it).
   On Linux, make it runnable once first: `chmod +x motortown-linux`.
2. Run it. A **MotorHub** window opens with the dashboard.
   - Windows 10/11 have everything it needs.
   - Linux uses WebKitGTK 4.1 (`libwebkit2gtk-4.1`), which most desktops already have. Without it,
     the dashboard opens in your browser instead and works the same; press **Quit** in its menu to stop.
3. Set up the game once (below), then drive. Closing the window stops MotorHub.

No game at hand? **Send test data** in the sidebar's **App** menu drives a fake car for 60 seconds.

### In-game settings
No mod is needed. In Motor Town, open **Options > Gameplay** and set:

| Setting | Set it to | Why |
|---|---|---|
| Enable Telemetry Output | **On** | Turns the data stream on. |
| Telemetry Output Format | **Motor Town v1** | Not the Forza option: MotorHub can't read that one. |
| Telemetry Target Address | **127.0.0.1** | Means "this PC". Right when the game and MotorHub run on the same computer. |
| Telemetry Port | **33330** | The port MotorHub listens on. |

Then **get in the driver's seat**. The game only sends data while you are driving a vehicle. Walking,
sitting as a passenger, menus and pause send nothing, so the dashboard shows "waiting for game" or
"stream stopped" until you drive again. That is normal, not an error.

<details>
<summary>MotorHub on a different PC than the game</summary>

- On the MotorHub PC, open **App > Settings** and set **Receive game data on** to **Any network**,
  or to **Only from one game PC** with that PC's address, then **Save**. It works right away and is
  kept for next time. The page then shows the address to type into the game.
- In the game, set **Telemetry Target Address** to that address (for example `192.168.1.20`).
- Allow UDP port 33330 through the MotorHub PC's firewall (Windows asks the first time).
- The dashboard itself is still only shown on the MotorHub PC.
- To use another port, change it in the game and start MotorHub with `MT_PORT=<port>`. Both must match.
</details>

### Without the window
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

Layouts are saved in `layouts.json` (and App > Settings in `settings.json`) next to the app, so they survive browser changes and move with the folder.
On a phone-sized screen the panels stack in one column and editing is off.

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

Saved in the `recordings` folder next to the app. If that folder can't be written to (for example
under Program Files), they go to `~/.local/share/MotorHub/recordings` (Linux) or
`%APPDATA%\MotorHub\recordings` (Windows); set `MT_RECORD_DIR` to use another folder. Roughly
15-35 MB per hour of driving, depending on the number of wheels. Paused time is not recorded.

To look at one later, pick it under **Show runs, laps and analysis from** (the Data source panel):
runs, laps and analysis then come from the file. **Compare** can pair any two runs, live or saved,
e.g. yesterday vs today. Claude can do the same with `list_recordings`, `analyze(recording=...)` and
`compare_runs(...)`.

## Updates
At start the app asks GitHub once whether a newer MotorHub release exists. If so, the header shows
"MotorHub vX.Y is out"; click it to open the download page. Offline it simply skips the check. This
one request is the only thing MotorHub sends to the internet on its own.

## From source
Python 3.10+ with a venv: `python3 -m venv venv && ./venv/bin/pip install -r requirements.txt`.
Then start the app with `./MotorHub.sh` (Linux) or `MotorHub.bat` (Windows), or
`./venv/bin/python bin/motortown.py` with the same arguments as the app.
Tests: `./venv/bin/python bin/test_connector.py`. The code and its data files are in `bin/`.

## Build
`pip install pyinstaller` in the venv, then `python bin/build.py` makes `dist/motortown` (or
`dist/motortown.exe`) for the OS it runs on. The GitHub Actions workflow `build` makes both: run it
from the Actions tab or push a `v*` tag, then download the artifacts. Keep `VERSION` in `bin/store.py`
equal to the release tag (`v0.2.0` -> `"0.2.0"`), or the update notice is wrong.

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

## License
GPL-3.0, see `LICENSE`.
