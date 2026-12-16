# Other people's mods side by side (optional, experimental)

Mods that add parts, vehicles, cargo or items usually ship their own copy of the game's tables, and only one copy can count: with two such mods, the one loaded last wins and the other one's parts or vehicles go missing, and every game update breaks them. **Mods** > **Game mods** fixes that. It needs MotorHub's mod loader, a second small UE4SS mod that **In the game** installs (press **Install again** there if you installed before it existed).

- Put your mods into **MotorHub's** mods folder, not the game's: **Open mods folder** opens it (`MotorHub/mods`). A mod is its `.pak` file, a text mod (below), or both with the same name. Mods still in the game's `Paks` folder are listed with a **Move into MotorHub** button.
- MotorHub builds all switched-on mods into one mod, `MotorHub_P.pak`, in the game's `Paks` folder. A mod's copies of the game's tables are set aside in it, so they never hide the game's own; when the game starts, the loader adds the rows the game hasn't got to the game's tables, before your save loads. The game's tables are the starting point every time, so a game update needs no new version of the mods.
- The first time, and when the game asks again after the mods changed, switch **MotorHub** on in the game's own **MOD** menu. The page says when that is needed.
- MotorHub builds by itself whenever the mods, their order or a switch changes, as soon as the game is closed. Changes apply when the game starts next.
- The list shows each mod in load order, with what the loader did at the last game start (rows added, copied, values changed) and its notes. Arrows change the order. When two mods have the same file (a texture, a model), the later one wins; the page lists those files.
- A row two mods both add stays with the one loaded first, unless the later mod says it may replace it. Where a mod's copy of a game table changes rows the game also has, you choose per mod: **keep the game's** (the default: survives updates) or **use the mod's** (a later game update's changes to those rows are undone).
- Switching off a mod whose parts or vehicles your saved cars use can lose them from those cars: the page asks first.
- **In multiplayer:** **Without mods** (the default) takes everything back out before you join a server and puts it back in single player. **With mods** keeps it, for servers that allow mods or run the same mod list.
- **Share mod list** saves a file with your mods, their order and their files' checksums. Whoever imports it (**Import mod list**) is told which files are missing or different and where to get them; when all match, their mods are set the same way and switched on for multiplayer. The **fingerprint** on the page is the same on a server and its players when they have the same mods.
- **Find the mod that crashes the game:** if the game switched MotorHub off after a crash at start, **Find the mod** backs up your saves (in `MotorHub/mods`), switches half of the mods off, and asks after each game start whether it crashed, until one mod is left; that one is switched off.
- Mods packed for UE5's IoStore (`.utoc`/`.ucas`) and mods with an encrypted file list can't be built in; the page says so.

## Adding a mod

There's no download button: get the mod where its maker shares it, then:

1. Once: **Mods** > **In the game** > **Install** (UE4SS, MotorHub's HUD and the mod loader).
2. **Mods** > **Game mods** > **Open mods folder** (`MotorHub/mods`), and put the mod's files in. Unpack a `.zip` or `.7z` first: MotorHub doesn't open archives.
3. The mod shows in the list, switched on, at the end of the load order. Change the order with the arrows if its maker asks for one.
4. Close the game if it's open: MotorHub builds as soon as it is (or press **Build now**).
5. Start the game. If the page says so, switch **MotorHub** on in the game's own **MOD** menu (the first time, and when the built pak's size changes).
6. Load your save. After the start, the page shows what each mod did and any notes.

To update a mod, replace its files; to remove one, switch it off or delete its files. Both apply at the next game start.

### Folders and packs with several paks

MotorHub looks through the mods folder and every folder in it, however deep, so a pack can stay in its own folder:

- **Every `.pak` is a mod of its own.** `BigPack/Trucks_P.pak` and `BigPack/Trailers_P.pak` show as two mods, `BigPack/Trailers_P` and `BigPack/Trucks_P`, each with its own switch, place in the order and notes.
- **New mods go to the end, by name**, folder first, so a pack's paks stay together in alphabetical order. If the pack's maker gives an order, set it once with the arrows; MotorHub keeps it.
- **Files belong together when they have the same name in the same folder**: `Trucks_P.pak` with its `.sig` and a `Trucks_P.mhmod`. The same name in another folder is another mod.
- Everything else in the folder (readmes, pictures) is ignored.
- A shared mod list names each file with its folder, so whoever imports it needs the same folders; the import says which files are missing or in another place.
- A pack built for UE5's IoStore (`.utoc`/`.ucas` next to each pak) can't be built in; the page says so for each one.

## Making a mod for it

A pak mod keeps its rows in a table of its own (for example `VehicleParts_MyMod`), not in a copy of the game's tables, and names its rows so no other mod uses the same names (`MyMod_TurboV8`). A text mod is a file `Name.mhmod` in the mods folder, one line each; next to a pak with the same name, it adds to that pak's mod:

```
name Cheaper trucks
author You
game 0.7.20
about One line on what it does
set Vehicles SomeTruck Price 15000
copy Vehicles SomeTruck SomeTruck_Red
replace OtherMod
```

`set <table> <row> <field> <value>` changes one value (a number, `true`/`false` or text; `a.b` for a value inside another), `copy <table> <row> <new row>` adds a row copied from another, `table <asset path>` adds the rows of a table in a pak, `dealer <spot> <row>` makes a dealer spot sell a vehicle row once its own vehicle is bought, and `replace <mod>` lets this mod take that mod's rows (`game` for the game's own, `*` for anyone's). Tables are named as the game names its combined tables (`Vehicles`, `VehicleParts` and so on); rows and fields as the game's tables have them, which a modding tool such as FModel shows; the community's [Motor Town Modder's Handbook](https://motortown-handbook.pages.dev/) (unofficial) explains the tools. The names above are examples. For mod makers, [MODDING.md](../MODDING.md) explains all of it in detail: how the build and the loader treat a mod, what works best, and how to check what happened.

[All guide pages](../GUIDE.md)
