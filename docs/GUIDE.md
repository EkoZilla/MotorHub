# MotorHub guide

Everything beyond the quick setup in the [README](../README.md).

## Game on another PC
MotorHub can run on a second PC (or a laptop) while the game runs on your gaming PC. The game sends
its data over your home network. Both PCs must be on the same network: the same router, wired or
Wi-Fi. A guest Wi-Fi or a VPN on either PC usually blocks this.

**On the MotorHub PC**
1. Start MotorHub and open **App > Settings**.
2. Under **Receive game data on**, pick one:
   - **Any network**: the simplest. Anything on your network that sends to the port gets in.
   - **Only from one game PC**: safer. Type the game PC's address (see "Finding the game PC's
     address" below). Data from anything else is ignored.
3. Press **Save**. It works right away and is kept for next time.
4. The **Setup** box under it now shows **this PC's address**, for example `192.168.1.20`. Press
   **Copy** or write it down: the game needs it.
5. Let the data through the firewall:
   - **Windows** asks the first time data comes in: allow MotorHub on **Private networks**. Missed it?
     Windows Security > Firewall & network protection > Allow an app through firewall, tick MotorHub.
     If your network is set to **Public**, switch it to **Private** in Windows network settings.
   - **Linux**: if a firewall runs, the Setup box shows the command to open the port (firewalld or ufw).

**On the game PC**, in Motor Town, open **Options > Gameplay** and set:

| Setting | Set it to |
|---|---|
| Enable Telemetry Output | **On** |
| Telemetry Output Format | **Motor Town v1** |
| Telemetry Target Address | **the MotorHub PC's address** from step 4, not `127.0.0.1` |
| Telemetry Port | **33330** |

Nothing needs installing on the game PC.

**Check it:** get in the driver's seat and drive. The line under the Setup box on the MotorHub PC
turns green and says where the data comes from.

**Finding the game PC's address** (only for **Only from one game PC**)
- Windows: press Win+R, type `cmd`, press Enter, type `ipconfig` and look for **IPv4 Address**.
- Linux: run `ip -4 addr` and take the address after `inet` that isn't `127.0.0.1`.
- Easier: pick **Any network** first and drive. The green line shows the address the data comes
  from. Type that into **Only from one game PC** and press **Save**.

**If the line doesn't turn green**
- **Nothing received yet**: the game sends to a wrong address or port, the firewall blocks it, or
  the two PCs aren't on the same network. Check the address in the game against step 4 again, then
  the firewall.
- **Data arrives from X, but only Y is let in**: the game PC's address you typed is wrong. Type the
  address it shows (X), or pick **Any network**.
- **Packets arrive but can't be read**: set Telemetry Output Format to **Motor Town v1**, and update
  the game.
- Home router addresses can change after a restart. If it stops working one day, check step 4 again.

Also good to know:
- The dashboard itself is still only shown on the MotorHub PC.
- To use another port, change it in the game and start MotorHub with `MT_PORT=<port>`. Both must match.

## Without the window
The same program from a terminal:
- `motorhub --dashboard`: dashboard only, open http://localhost:8765 in a browser. Ctrl+C stops it.
- `motorhub --mcp`: the MCP server Claude starts (it also serves the dashboard).
- `motorhub --simulate --seconds 60`: fake car (not real game data), to test without the game.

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

**Overlay** in the side menu, right under Stats, opens the Overlay page. Under **Over the screen**, **Open** shows a see-through HUD strip (speed, gear, rev bar, tires, fuel, assist lamps, lap times, boost) that stays on top of the game. The first time it sits along the bottom of your main screen. Everything for it is set on that page; the HUD itself has no buttons.

1. Run the game **windowed or borderless**. Nothing can be drawn over exclusive fullscreen.
2. Move and resize the HUD, then press **Lock** on the Overlay page or **Ctrl+Shift+O**. On Linux use its title bar and edges. On Windows it has no frame, so it stays see-through: drag it to move it, and drag the small grip in its bottom-right corner to resize it. Locked, it has no frame and your clicks go through to the game.
3. **Shows** picks what it shows: the HUD, or any dashboard. For the game, make a small dashboard with only the panels you want and pick it here.
4. **Pieces of the HUD** chooses what the HUD shows: tires, fuel, the ABS/TC/P/LIM lamps, speed and gear, lap times, the hot and shift lamps, boost. The band closes up around what's left.
5. To move it again, press **Ctrl+Shift+O**, also while you drive, or **Unlock** on the Overlay page. **Ctrl+Shift+O** locks it again. **Close** closes it. Its place and size are saved as soon as you change them, so it opens in the same spot next time. **Reset place and size** puts it back along the bottom of the screen, showing the HUD with all its pieces (it asks first).

On Linux the HUD runs as an X11 window (XWayland on a Wayland desktop), the same as the game under Proton, so it can stay above it.

## MotorHub's HUD inside the game (optional, experimental)
**Experimental:** it changes the game's HUD through a mod loader, so a game update can break it until
MotorHub is updated. The part of the mod that reads the game is shipped sealed (`game.dat`), so the game's internals aren't published as readable source; the rest of the mod is plain Lua.

**Overlay** > **In the game** puts MotorHub's HUD into the game itself, at the bottom centre while you drive: the same band as the over-the-screen overlay (tires, fuel, lamps, speed and gear with the rev bar, lap times, boost). Under HOT and SHIFT it shows the game's own damage icons for body, engine, radiator, brakes and tires: dim while the part is fine, then yellow, orange and red as it wears, like in the game. It hides the game's own driving HUD in its place (rev counter, gear, speed, the fuel, boost and temperature bars, fuel use, warning lamps and key hints). It's drawn by the game, so it works in fullscreen too. Speed, revs, gear, fuel and the TC, P, LIM and HOT lamps come straight from the game, so they work even when MotorHub isn't running. Tires, lap times, boost and the ABS lamp only exist in the game's telemetry: while MotorHub runs, it passes them to the game about 30 times a second, and without it those pieces stay out. That goes through memory, not the disk: on Linux `/dev/shm`, on Windows a small temporary file in the mod's folder, which Windows keeps in memory. It uses **UE4SS**, a free mod loader for Unreal Engine games, plus a small MotorHub mod. MotorHub doesn't ship UE4SS: it downloads it from UE4SS's official GitHub release when you press Install.

1. Close Motor Town. MotorHub finds the game through Steam; if it shows "not found", enter the game folder (the one with `MotorTown` in it) and press **Use this folder**.
2. Press **Install**. MotorHub downloads UE4SS v4.0.0 (8.8 MB) and checks it, then copies the game's program folder (`MotorTown/Binaries/Win64`, about 200 MB) into `MotorHub/mod/backupfiles` and checks the copy, then adds UE4SS and its mod to the game folder. Nothing changes if the download or the backup fails.
3. **Linux (Proton):** in Steam, right-click Motor Town > Properties > General > **Launch options**, and paste `WINEDLLOVERRIDES="dwmapi=n,b" %command%`. The page has a Copy button. Without it, Proton doesn't load UE4SS and the game looks as before.
4. Start the game. Under **MotorHub's HUD in the game**, tick what to show; under **Hide the game's own HUD**, what to hide. Changes show in the game within 2 seconds, also while you drive.

**Remove** takes out exactly the files Install added, and the game shows its own HUD again. **Restore** next to a backup does the same, then copies the game's files from that backup back. The first backup (the clean game) is always kept, plus the newest 3. Steam's "Verify integrity of game files" also repairs the game's own files, but it leaves UE4SS's files in place: use Remove for those.

Good to know:
- Antivirus programs sometimes warn about UE4SS's `dwmapi.dll`, because it loads itself into the game. It's the official file, checked by its checksum.
- A game update can stop UE4SS from working until UE4SS is updated; the game then simply shows its own HUD again.
- Whether Motor Town's multiplayer servers allow client mods is up to the developers: check with them before using it online.
- Install by hand: the page has the steps under **Install by hand instead**.
- How it works inside, for developers who want to build something similar: [INGAME-HUD.md](INGAME-HUD.md).

## Your files
Everything MotorHub saves is in one folder called `MotorHub`, next to the app:

```
MotorHub/
├─ settings.json   App > Settings
├─ layouts.json    your dashboards
├─ chats.json      App > Claude: your past chats
├─ motorhub-mcp.json  Linux: how Claude starts MotorHub's connector (rewritten each time)
├─ recordings/     your recorded drives
├─ dashboards/     dashboards you exported to share
├─ mod/            Overlay > In the game: what it installed, and backups of the game folder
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
- Claude Code: `claude mcp add motorhub -- /path/to/motorhub --mcp`
- Claude Desktop, in `claude_desktop_config.json`:

```json
{ "mcpServers": { "motorhub": { "command": "C:/path/to/motorhub.exe", "args": ["--mcp"] } } }
```
Up to v0.3.1 the program was called `motortown` (`motortown.exe`): after updating, change that path in your Claude
config to the new file.
Then drive and ask: "status", then "analyze my last 60 seconds".

### Claude's tools
status, live_snapshot, all_telemetry (every decoded field + enum/flag names), analyze(seconds|run|lap, recording),
mark_run(label, notes), list_runs(recording), compare_runs(a, b, recording_a, recording_b), laps,
record(on), list_recordings.
advise(goal): goal = race | street | offroad | trucking | towing. Gives Claude the current run's analysis
and the matching rules from `app/src/TUNING_GUIDE.md` (editable). Drive a few minutes first.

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
Python 3.10+ with a venv in the project folder: `python3 -m venv venv && ./venv/bin/pip install -r app/requirements.txt`
(Windows: `python -m venv venv; venv\Scripts\pip install -r app\requirements.txt`).
Then start it with `motorhub.pyw`, the same on Linux and Windows: `python3 motorhub.pyw` (Windows: double-click it, or
`python motorhub.pyw`), with the same arguments as the app. It uses the `venv` by itself.
Tests: `./venv/bin/python app/tests/test_connector.py`. The Python app is in `app/` (code and its data files in `app/src/`),
the Rust HUD prototype in `hud/`.

## Build
`pip install pyinstaller` in the venv, then `python app/build.py 0.2.0` makes `dist/motorhub` (or
`dist/motorhub.exe`) version 0.2.0 for the OS it runs on. The GitHub Actions workflow `build` makes
both: push a tag like `v0.2.0` and the apps get version 0.2.0 from it, nothing to edit by hand (a suffix such as
`v0.2.0-t`, for a test build, is kept; it never counts as newer than 0.2.0). Builds
without a version (run from the Actions tab, or `build.py` alone) and running from source are `dev`:
they skip the update check. Write the release notes as headings, bullets, **bold** and `code`: that is
what the app's What's new window shows.

## Parts list
`app/src/parts.csv`: every part in the game (889, exported once from game build 26722054) with type, cost, mass,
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

