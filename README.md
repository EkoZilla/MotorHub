# MotorHub

MotorHub is a free companion app for **Motor Town: Behind The Wheel**. It reads the telemetry the
game already sends out (speed, engine, pedals, every wheel, weather, races and more) and turns it
into a live dashboard, saved recordings and setup analysis. It runs on your PC, needs no mod and
nothing installed, and only reads data: it can't change anything in the game (unless you install the
optional in-game HUD).

**[Quick setup](#quick-setup)** · **[📖 Full guide](docs/GUIDE.md)** · **[Download](https://github.com/EkoZilla/MotorHub/releases)**

> [!TIP]
> The **[Full guide](docs/GUIDE.md)** covers everything beyond the quick setup: the game on another
> PC or console, your own dashboards, Claude, recordings, updates, running from source and building.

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
- **Optional, experimental: MotorHub's HUD inside the game**, in place of the game's own driving HUD,
  also in fullscreen. It installs the UE4SS mod loader; see the [guide](docs/GUIDE.md#motorhubs-hud-inside-the-game-optional-experimental).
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

## Quick setup
1. Download `motorhub-windows.exe` or `motorhub-linux` (v0.3.1 and older: `motortown-…`) from
   [Releases](https://github.com/EkoZilla/MotorHub/releases) and put it in a folder of its own
   (it saves your dashboards, recordings and logs in a `MotorHub` folder next to it).
   On Linux, make it runnable once first: `chmod +x motorhub-linux`.
2. Run it. A **MotorHub** window opens with the dashboard.
   - Windows 10/11 have everything it needs.
   - Linux uses WebKitGTK 4.1 (`libwebkit2gtk-4.1`), which most desktops already have. Without it,
     the dashboard opens in your browser instead and works the same; press **Quit** in its menu to stop.
3. Set up the game once (below), then drive. Closing the window stops MotorHub.

No game at hand? **Send test data** in the sidebar's **App** menu drives a fake car for 60 seconds.

### In the game
No mod is needed. In Motor Town, open **Options > Gameplay** and set:

| Setting | Set it to | Why |
|---|---|---|
| Enable Telemetry Output | **On** | Turns the data stream on. |
| Telemetry Output Format | **Motor Town v1** | Not the Forza option: MotorHub can't read that one. |
| Telemetry Target Address | **127.0.0.1** | Means "this PC". Right when the game and MotorHub run on the same computer. On another PC? See [Game on another PC](docs/GUIDE.md#game-on-another-pc). |
| Telemetry Port | **33330** | The port MotorHub listens on. |

Then **get in the driver's seat**. The game only sends data while you are driving a vehicle. Walking,
sitting as a passenger, menus and pause send nothing, so the dashboard shows "waiting for game" or
"stream stopped" until you drive again. That is normal, not an error.

## License
GPL-3.0, see `LICENSE`.
