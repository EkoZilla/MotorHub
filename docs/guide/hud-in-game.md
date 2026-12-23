# MotorHub's HUD inside the game (optional, experimental)

**Experimental:** it changes the game's HUD through a mod loader, so a game update can break it until
MotorHub is updated. The part of the mod that reads the game is shipped sealed (`game.dat`), so the game's internals aren't published as readable source; the rest of the mod is plain Lua.

![MotorHub's HUD band at the bottom of the game, with the restyled minimap](../screenshots/ingame-hud.png)

**Mods** > **In the game** puts MotorHub's HUD into the game itself. It's drawn by the game, so it works in fullscreen too.

## What it shows
At the bottom centre while you drive: the same band as the [HUD over the game](overlay.md) (tires, fuel, lamps, speed and gear with the rev bar, lap times, boost).
- **Damage:** under HOT and SHIFT, the game's own damage icons for body, engine, radiator, brakes and tires: dim while the part is fine, then yellow, orange and red as it wears, like in the game.
- **Range gearbox:** in trucks with 13 or 18 speeds, a gearbox gate joins the band at the right: the six slots of the shifter with their low and high range gears, the engaged one lit, with its split (L or H) after the number. The big gear shows it the same way (5L, 5H) instead of counting the gears through.
- **Rev bar:** grey below the engine's power band, green in it, red near the limit; it flashes red and white on the rev limiter.

## What it hides and restyles
- It hides the game's own driving HUD in its place: rev counter, gear, speed, the fuel, boost and temperature bars, fuel use, warning lamps, key hints and the speed limit sign beside them. The minimap keeps its own.
- **Minimap:** sits on a glass panel with the map in a darker well, a yellow N on its edge that points north as the map turns with you, the speed limit sign at its top right, and the area name, distance and time in one row under it.
- **Chat:** moves above the band without its dark background; while you type, a box behind the text line and a thin line along its left side show.

## Moving and resizing it
Open the chat (or anything else that shows the mouse) and click **Edit HUD** at the top of the screen. Drag the band, the minimap or the chat to move it, or its cyan corner to resize it, then click **Done**. The layout is kept in the mod's folder (`layout.txt`); Remove deletes it.

## Where its numbers come from
- Speed, revs, gear, fuel and the TC, P, LIM and HOT lamps come straight from the game, so they work even when MotorHub isn't running.
- Tires, lap times, boost and the ABS lamp only exist in the game's telemetry. While MotorHub runs, it passes them to the game about 30 times a second; without it, those pieces stay out. That goes through memory, not the disk: on Linux `/dev/shm`, on Windows a small temporary file in the mod's folder, which Windows keeps in memory.

## Installing
It uses **UE4SS**, a free mod loader for Unreal Engine games, plus a small MotorHub mod. MotorHub doesn't ship UE4SS: it downloads it from UE4SS's official GitHub release when you press Install.

1. Close Motor Town. MotorHub finds the game through Steam; if it shows "not found", enter the game folder (the one with `MotorTown` in it) and press **Use this folder**.
2. Press **Install**. MotorHub downloads UE4SS v4.0.0 (8.8 MB) and checks it, then copies the game's program folder (`MotorTown/Binaries/Win64`, about 200 MB) into `MotorHub/mod/backupfiles` and checks the copy, then adds UE4SS and its mod to the game folder. Nothing changes if the download or the backup fails.
3. **Linux (Proton):** in Steam, right-click Motor Town > Properties > General > **Launch options**, and paste `WINEDLLOVERRIDES="dwmapi=n,b" %command%`. The page has a Copy button. Without it, Proton doesn't load UE4SS and the game looks as before.
4. Start the game. Under **MotorHub's HUD in the game**, tick what to show; under **Hide the game's own HUD**, what to hide. Changes show in the game within 2 seconds, also while you drive.

## After a MotorHub update
When the new MotorHub brings a newer version of its mod, it says so (a window, and a **Game mod out of date** button next to **Guide** that opens it again) and never changes the game by itself. Press **Update** there or in **Mods** > **In the game**, with Motor Town closed: it copies only MotorHub's mod files; UE4SS, your backups and the pieces you picked stay.

## Removing it
**Remove** takes out exactly the files Install added, and the game shows its own HUD again. **Restore** next to a backup does the same, then copies the game's files from that backup back; it refuses a backup from an older game version (after a Steam update) or one with missing or damaged files, and changes nothing. The first backup (the clean game) is always kept, plus the newest 3. Steam's "Verify integrity of game files" also repairs the game's own files, but it leaves UE4SS's files in place: use Remove for those.

## Good to know
- Antivirus programs sometimes warn about UE4SS's `dwmapi.dll`, because it loads itself into the game. It's the official file, checked by its checksum.
- A game update can stop UE4SS from working until UE4SS is updated; the game then simply shows its own HUD again.
- Whether Motor Town's multiplayer servers allow client mods is up to the developers: check with them before using it online.
- Install by hand: the page has the steps under **Install by hand instead**.

[All guide pages](../GUIDE.md)
