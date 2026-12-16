# MotorHub

MotorHub is a free companion app for **Motor Town: Behind The Wheel**. It reads the telemetry the
game already sends out (speed, engine, pedals, every wheel, weather, races and more) and turns it
into a live dashboard, saved recordings and setup analysis. It runs on your PC, needs no mod and
nothing installed, and only reads data: it can't change anything in the game (unless you install the
optional in-game HUD).

**[Quick setup](#quick-setup)** · **[📖 Full guide](docs/GUIDE.md)** · **[Download](https://github.com/EkoZilla/MotorHub/releases)**

> [!TIP]
> The **[Full guide](docs/GUIDE.md)** covers everything beyond the quick setup; see [Documentation](#documentation) for what is where.

## What it does
- **Live dashboard** in its own window: rpm with shift lights, gear, speed, pedals, fuel, warning
  lamps, G-force, a track map, and tire and brake temperatures for every wheel, laid out per axle for
  anything from a car to an 18-wheeler.
- **Your own dashboards**: move, resize, add and remove panels. Built in are Cockpit (driving),
  Tunes (runs and setup A/B) and Stats (laps, power curve, motion and G-force, analysis); make as many of your own as you like.
- **Records your driving** to readable files (CSV + a JSON summary) you can open in a spreadsheet
  or analyze later.
- **Analyzes how the vehicle behaves**: understeer or oversteer, braking and wheelspin, shift
  points, power curve, tire temperatures and suspension per wheel, lap times.
- **Compares setups**: label a run with what you changed ("softer rear springs"), drive the same
  route again, and see what changed, even between sessions on different days.
- **HUD over the game**: a see-through strip with speed, gear, revs, tires, fuel and lap times on top
  of the game window (windowed or borderless), click-through while you drive.
- **Optional, experimental: MotorHub's HUD inside the game**, in place of the game's own driving HUD,
  also in fullscreen. It installs the UE4SS mod loader; see the [guide](docs/guide/hud-in-game.md).
  When a new MotorHub brings a newer version of its in-game mod, it tells you and updates it with one
  click (**Update**); it never changes the game's files by itself.
- **Optional, experimental: other people's mods side by side** (Mods > Game mods): drop mods into a folder
  and MotorHub builds them into one, merged by its own mod loader, so mods that add parts, vehicles or cargo
  stop overwriting each other and survive game updates. How to add one: [Game mods guide](docs/guide/game-mods.md);
  a dedicated server with the same mods: [Hosting a server](docs/guide/server.md).
- **Clean, light look** with a menu of round icons (dashboards at the top; Mods, Settings and Claude
  at the bottom), a short opening animation and pages that slide in; it stays still if your system is set
  to reduce motion.
- **Optional: ask Claude** (paid Claude plan or API credit needed). Claude reads the same data and
  answers questions like "why does it spin out of corners?" with tuning suggestions for race,
  street, offroad, trucking or towing.

How it works: the game sends telemetry over UDP 60 times a second; MotorHub keeps about 20 samples
a second, analyzes them, and shows the dashboard in its window (it is also at http://localhost:8765
for a browser). Claude connects through MCP (Model Context Protocol) using the same program.

<details>
<summary><b>Screenshots</b> (simulated data, except the HUD in the game)</summary>

**Live dashboard: Cockpit**
![Cockpit dashboard: tires and brakes, gauges with the rev bar, warning lamps, vehicle, engine, pedals, fuel, track map](docs/screenshots/dashboard.png)

**Stats dashboard: laps, power curve, track map, G-force and motion**
![Stats dashboard: lap times, full-throttle power curve, track map coloured by speed, G-force, motion and driver assists](docs/screenshots/stats.png)

**Mods: the HUD over the screen or in the game, other people's mods, a server**
![Mods page: four cards across the top (Over the screen, In the game, Game mods, Server), the picked one's settings below](docs/screenshots/mods.png)

**MotorHub's HUD inside the game** (real game, Windows)
![MotorHub's HUD band at the bottom of the game: tires, fuel, lamps, speed and gear with the rev bar, lap times, damage icons, boost; the restyled minimap](docs/screenshots/ingame-hud.png)

</details>

## Quick setup
1. Download `motorhub-windows.exe` or `motorhub-linux` from
   [Releases](https://github.com/EkoZilla/MotorHub/releases) and put it in a folder of its own
   (it saves your dashboards, recordings and logs in a `MotorHub` folder next to it).
   On Linux, make it runnable once first: `chmod +x motorhub-linux`.
   Each release has a `SHA256SUMS.txt` to [check the download](docs/guide/files.md#check-a-download).
2. Run it. A **MotorHub** window opens with the dashboard.
   - Windows 10/11 have everything it needs.
   - Linux uses WebKitGTK 4.1 (`libwebkit2gtk-4.1`), which most desktops already have. Without it,
     the dashboard opens in your browser instead and works the same; press **Quit** in its menu to stop.
3. Set up the game once (below), then drive. On the first start a **Welcome to MotorHub** window walks you
   through it, with the address and port to type in and a line that turns green when data comes in; it
   comes back from **Guide > Setup steps** or by clicking "waiting for game". Closing the window stops MotorHub.

No game at hand? **Send test data** in the sidebar's **App** menu drives a fake car for 60 seconds.

### In the game
No mod is needed. In Motor Town, open **Options > Gameplay** and set:

| Setting | Set it to | Why |
|---|---|---|
| Enable Telemetry Output | **On** | Turns the data stream on. |
| Telemetry Output Format | **Motor Town v1** | Not the Forza option: MotorHub can't read that one. |
| Telemetry Target Address | **127.0.0.1** | Means "this PC". Right when the game and MotorHub run on the same computer. On another PC? See [Game on another PC](docs/guide/network.md). |
| Telemetry Port | **33330** | The port MotorHub listens on. |

Then **get in the driver's seat**. The game only sends data while you are driving a vehicle. Walking,
sitting as a passenger, menus and pause send nothing, so the dashboard shows "waiting for game" or
"stream stopped" until you drive again. That is normal, not an error.

## Documentation
All in the [docs](docs/) folder; [docs/GUIDE.md](docs/GUIDE.md) lists every page.

| Page | What's in it |
|---|---|
| [Game on another PC](docs/guide/network.md) | MotorHub on a second PC, firewall, when no data arrives |
| [Dashboards, window and look](docs/guide/dashboards.md) | Editing, adding and sharing dashboards, window size, the look |
| [Recording sessions](docs/guide/recordings.md) | Saving drives as CSV + JSON, opening and comparing them later |
| [Claude and tuning](docs/guide/claude.md) | Asking Claude, its requirements and tools, the tuning loop |
| [Your files, logs and updates](docs/guide/files.md) | The `MotorHub` folder, logs for bug reports, the update check, checking a download |
| [HUD over the game](docs/guide/overlay.md) | The see-through strip over a windowed game |
| [HUD inside the game](docs/guide/hud-in-game.md) | The optional UE4SS mod: install, what it shows and hides, remove |
| [Other people's mods side by side](docs/guide/game-mods.md) | Game mods: adding a mod, packs in folders, one built mod, load order, multiplayer, shared mod lists |
| [Hosting a server](docs/guide/server.md) | A Motor Town dedicated server on this PC, with your mods |
| [Making mods for MotorHub](docs/MODDING.md) | For mod makers: pak and text mods, new cars and items, dealers; new to modding: the [Modder's Handbook](https://motortown-handbook.pages.dev/) (unofficial) |
| [Terminal, source and build](docs/guide/advanced.md) | Command-line modes, running from source, building, environment variables |

## License
GPL-3.0, see `LICENSE`.
