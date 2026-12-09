# How the in-game HUD works

This page is for developers who want to build something like **Overlay > In the game**: a HUD drawn by an Unreal Engine 5 game itself, fed with data from an app outside the game, in place of the game's own HUD. It describes what MotorHub does and why. The user's side is in [GUIDE.md](GUIDE.md#motorhubs-hud-inside-the-game-optional).

The code is in two files:
- `app/src/ingame.py`: installs, removes and restores the mod, and writes the live data for it.
- `app/src/ingame/MotorHubHUD/Scripts/main.lua`: the mod. It hides the game's HUD parts and draws MotorHub's band.

Experimental. Tested with Motor Town on UE 5.5, UE4SS v4.0.0, on Linux through Proton and on Windows.

## The big picture

```
the driven car (in the game) ──getters, ~30 Hz──────────────────────────▶ Lua mod ──▶ widgets in the game's HUD
game ──UDP telemetry──▶ MotorHub ──live.txt, ~30 Hz (tires, laps, boost, ABS)──▶
                                 ──hide.txt, show.txt (the switches)───────────▶
```

- The mod runs inside the game through [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS), a mod loader for Unreal Engine games, and draws widgets into the game's own driving HUD.
- **Game first:** it reads speed, revs, gear, fuel and the lamps from the car itself (see [The sealed part](#the-sealed-part-what-the-mod-reads-from-the-game)). That part works without MotorHub, with no delay, and even with telemetry off.
- **MotorHub for the rest:** tire temperature and tread, lap times, boost and ABS were not found in the game's readable data; they only exist in its telemetry. The game sends its telemetry to MotorHub as usual, and a MotorHub thread (`ingame.feed`) writes them to a small text file, `live.txt`, about 30 times a second. Pieces that need them drop out of the band while MotorHub isn't running.
- `hide.txt` lists the game's HUD parts to hide, one name per line; `show.txt` lists the band's pieces to draw. MotorHub keeps both in step with its switches, and the mod rereads them every 2 seconds, so they also apply while MotorHub is closed.

There is no socket and no shared memory API: a file is the simplest thing both a Python app and a UE4SS Lua mod can use, on Linux and Windows.

## The data file

`live.txt` is plain `key=value` lines, easy to parse in Lua with one `gmatch`:

```
on=1
t=1733740800.125
show=tires,fuelg,lampsL,mid,laps,lampsR,boostg
speed=123
gear=3
rev=0.97
...
t1=0.9,0.7,0.1,97
```

- `on=0` means no data or the game is paused: the mod hides its band.
- `t` is the time it was written. The mod hides the band when the data is more than 3 seconds old, so the band disappears if MotorHub closes.
- `show` lists the pieces to draw. Switching a piece off in MotorHub takes effect within one read.
- Values are already prepared for drawing: fractions from 0 to 1 for the bars, finished strings for lap times, and RGB plus tread % for each tire. The mod does no maths on telemetry.

**Writing it safely:** the last line, `end=`, repeats `t`. The mod only takes `on=1` data when the two match, so it never draws a file it caught halfway through a write. MotorHub doesn't write again if nothing changed within the same second.

**Keeping it off the disk:** 30 writes a second would wear an SSD.
- **On Linux,** the file lives in RAM, in `/dev/shm/motorhub`. Wine and Proton show the Linux root as drive `Z:`, so the mod reads `Z:/dev/shm/motorhub/live.txt`. The mod only tries that path when `STEAM_COMPAT_DATA_PATH` or `WINEPREFIX` is set, so it never probes a real `Z:` drive on Windows.
- **On Windows,** the file sits in the mod's folder, but it's created as a *temporary* file (Python's `os.O_SHORT_LIVED`, `FILE_ATTRIBUTE_TEMPORARY` in the Windows API). Windows then keeps it in its memory cache and only writes it to the disk if memory runs short. MotorHub keeps it open and overwrites it in place at a fixed size (1 KB, padded with spaces), so no new file, rename or size change reaches the disk either. Because it's overwritten in place, the mod can catch it halfway through a write: that's what the `end=` check is for. Windows can't delete a file that's held open, so Remove first makes MotorHub let go of it (one lock shared by the writer and Remove).
- **On Linux,** a new file is written in RAM and renamed over the old one, so a half-written file is never seen there.

## The sealed part: what the mod reads from the game

What the mod reads from the game itself (the driven car's speed, revs, gear, fuel and lamps, and the game's damage icons) is a small Lua chunk that isn't published as source, so the game's internals aren't published in readable form. The repo carries it sealed, as `app/src/ingame/MotorHubHUD/game.dat`, and `unseal()` in `main.lua` opens it in the game:

- **What the chunk gives `main.lua`:** `DAMAGE` (the names of the game's damage icons, copied into the band), `damage(icon)` (0 fine, 1 to 3 yellow, orange, red), `find_car()` (once a second) and `game_data()` (live.txt's keys from the car, or nil). It gets `main.lua`'s `find`, `valid`, `path_of`, `once` and `pawn` (the driven car, checked before use).
- **Only getters:** it calls only `Get…`/`Is…` functions without arguments and reads plain values, never anything that changes the game, and it keeps no game object between calls (see [Timing](#timing)).
- **Without it** (no `game.dat`, it can't be opened, or a game update renamed something): the band runs on MotorHub's numbers alone, without damage icons, and the log says why once.
- **Tests** play the sealed part with a stand-in, `app/tests/game_stub.lua`.

## Finding the game's HUD

Motor Town's driving HUD is a UMG widget blueprint. The mod finds it with `FindAllOf("<its class name>")`, skipping the class default object (`Default__...`).

Its parts are not reached through the HUD's fields: in UE 5.5, UE4SS can't read or write the engine's object pointer properties (`FObjectPtrProperty`). Instead, every widget is found **by its object path**:

```
<HUD path>.WidgetTree_<n>.<widget name>
```

The mod finds the HUD's `WidgetTree` once with `FindAllOf("WidgetTree")`, then looks up each part with `StaticFindObject(path)`, and caches the result.

**Learning the names:** the game's assets are packed, so the widget names can't be read from its files. They were found at runtime by a temporary "scout": one pass over every object with `ForEachUObject`, logging the HUD's widgets whose names matched a word. It then logged their visibility and colour every 2 seconds while driving, to see how the game uses them. Do it once, read `UE4SS.log`, then remove the scout, because the full object pass causes a short hitch.

## Hiding the game's parts

Each part named in `hide.txt` gets `SetRenderOpacity(0)`.

**Render opacity, not visibility:** the game sets the visibility of some of its parts itself, every frame or on events. It never touches render opacity.

## Drawing

All drawing is done with UFUNCTIONs (`AddChildToCanvas`, `SetPosition`, `SetBrush` and others). Writing properties directly doesn't work, for the pointer reason above.

**Where it goes:** the driving HUD has a full-screen `CanvasPanel`. The mod adds one `CanvasPanel` of its own to it, anchored at the bottom centre: the band. Each piece (tires, fuel gauge, lamps, speed and gear, lap times, boost) gets its own sub-canvas inside the band. Switching a piece off hides its canvas, and the others close up.

**Creating widgets:** `StaticConstructObject(class, outer, name)`, with the HUD's `WidgetTree` as outer. Names are `MotorHub_<n>`, so they never clash with the game's.

**Text in the game's font:** a `TextBlock` created from scratch gets UMG's default font. The mod passes one of the game's own TextBlocks as the **template** (the last argument of `StaticConstructObject`), so the copy gets all its properties, font included:

```lua
StaticConstructObject(tmpl:GetClass(), outer, FName("MotorHub_" .. seq), 0, 0, false, false, tmpl)
```

The game's speed and unit texts serve as templates. Sizes are set with `SetRenderScale`, around a pivot, because the font size lives inside a struct that can't be written.

**Copying the game's icons:** the same trick copies an `Image` together with its brush, and so with its picture. The damage icons (body, engine, radiator, brakes, tires) are copies of the game's own, named by the sealed part. Each update, the sealed part reads the game's original icon: dim while the part is fine, lit yellow, orange or red as it wears.

The copy needs `SetVisibility` and `SetRenderOpacity` of its own, because it starts out with the original's values.

**Colours:** struct parameters can be passed to UFUNCTIONs as Lua tables:
- Text: `SetColorAndOpacity({ SpecifiedColor = { R=, G=, B=, A= }, ColorUseRule = 0 })`, an `FSlateColor`.
- Images: `SetColorAndOpacity({ R=, G=, B=, A= })`, an `FLinearColor`.

**Rounded boxes:** UE 5's `RoundedBox` brush draws anti-aliased round corners and outlines. Pass the whole `FSlateBrush` as a table: `DrawAs = 4` and `OutlineSettings` with `CornerRadii`, `Width`, `Color` and `RoundingType` (1 = half the height, a pill). If `SetBrush` refuses the table, the mod falls back to square boxes.

> **Watch out:** a rounded *outline* is drawn in the brush's own outline colour. It ignores the Image's `ColorAndOpacity` and its render opacity. To recolour an outline, set the brush again with the new colour. To hide anything that has outlines, use visibility, not opacity.

**Arcs:** UMG has no arc widget. Each gauge is 36 short bars turned with `SetRenderTransformAngle` along a half ring, with a round cap at each end. Lighting the first *n* bars shows the value.

## Timing: everything on the game thread

UMG widgets may only be touched on the game thread. The mod uses UE4SS's two game-thread loops and nothing else:

- `LoopInGameThreadWithDelay(33, ...)`: about 30 times a second, it reads `live.txt` and sets the numbers, texts and lamps.
- `LoopInGameThreadAfterFrames(1, ...)`: every frame, it moves the bars and arcs a step towards their new values.

The step is time-based, so the bars move at the same speed whatever the frame rate:

```lua
K = 1 - math.exp(-0.033 / frames_per_read / 0.04)   -- reach the new value in about 40 ms
```

**Touch widgets only on change:** the mod remembers what each widget shows and calls a UFUNCTION only when it changes. With steady data, a read costs almost nothing.

**Rules:**
- Everything runs in UE4SS's own game-thread loops; nothing is queued from another thread.
- The mod starts 15 seconds after loading: UE4SS v4 needs time to set up its object search.
- No game object is kept between calls: the game deletes them when it leaves a world (main menu, map change). The mod keeps only **paths** and looks each object up again every time it uses it (`StaticFindObject`, a quick hash lookup): a deleted object is then simply not found. This goes for the car and its parts, the game's widgets it reads, and its own band (which dies with the game's HUD and is drawn again into the next one).

Measured in the game: 45 frames/s, 18 reads/s, data about 22 ms old when drawn.

## Installing

`ingame.install` doesn't ship UE4SS. It downloads a pinned release, checks its SHA-256 and checks every path in the zip before anything is written.

It then backs up the game's `Binaries/Win64` folder, unpacks UE4SS, copies the mod, adds it to `mods.txt`, and records every file it added. Remove deletes exactly those files, and Restore puts a backup back. Install refuses while the game runs, because Windows locks its files.

Under Proton, UE4SS loads only with the Steam launch option `WINEDLLOVERRIDES="dwmapi=n,b" %command%`. Keyboard input doesn't reach UE4SS there, so the mod has no hotkeys: everything is controlled from MotorHub through the two files.

## Testing without the game

`app/tests/test_mod.lua` runs the real `main.lua` in plain LuaJIT, against stand-ins for UE4SS and the game's widgets:
- fake loops, which the test steps by hand;
- a fake HUD with the parts to hide;
- template TextBlocks;
- fake damage icons and a fake car, read by a stand-in for the sealed part (`game_stub.lua`, sealed by the test with a stand-in key);
- widget methods that count their calls.

It checks that the parts are hidden and the band is drawn, and that widgets aren't touched while the data is steady. It checks that the sealed part opens, that the band is drawn again with damage icons once it does, that the game's numbers win over MotorHub's while both are there, that the band carries on without MotorHub (minus tires, laps and boost), and that it falls back to MotorHub's numbers when the car can't be read. It also checks that switched-off pieces close up, old data hides the band, damage icons light in the right colours, and the band is still drawn when rounded brushes are refused (`nobrush`). `test_connector.py` runs it when `luajit` or `lua` is installed; where the private source of the sealed part is, it also runs it with the real one and checks that `game.dat` is sealed from it.

The stand-ins only prove the logic. What the game accepts, how it looks and how it performs can only be checked in the game: read the `[MotorHubHUD]` lines in `ue4ss/UE4SS.log`. The mod logs the HUDs it found, the parts it hid, any part not found, and once a minute its timing (reads/s, frames/s, data age).
