# Other people's mods side by side (optional, experimental)

Mods that add parts, vehicles, cargo or items usually ship their own copy of the game's tables, and only one copy can count: with two such mods, the one loaded last wins and the other one's parts or vehicles go missing, and every game update breaks them. **Mods** > **Game mods** fixes that. It needs MotorHub's mod loader, a second small UE4SS mod that **In the game** installs.

- A mod is its `.pak` file, a text mod (below), or both with the same name, in **MotorHub's** mods folder (`MotorHub/mods`), not the game's. Mods still in the game's `Paks` folder are listed with a **Move into MotorHub** button.
- MotorHub builds all switched-on mods into one mod, `MotorHub_P.pak`, in the game's `Paks` folder. A mod's copies of the game's tables are set aside in it, so they never hide the game's own; when the game starts, the loader adds the rows the game hasn't got to the game's tables, before your save loads. The game's tables are the starting point every time, so the rows a game update adds or changes stay in.
- Your mods are listed in the **Mods** menu under **Game mods**, in load order. Click one to see it on the page: its files, what the loader did at the last game start (rows added, copied, values changed) and its notes, its switch, and **Load earlier** / **Load later** to change the order. When two mods have the same file (a texture, a model), the later one wins; the page lists those files.
- A row two mods both add stays with the one loaded first, unless the later mod says it may replace it. Where a mod's copy of a game table changes rows the game also has, you choose per mod: **keep the game's** (the default: survives updates) or **use the mod's** (a later game update's changes to those rows are undone).
- **After a game update**, a mod with a `.pak` isn't loaded until you replace its file with a version for the new game: an update can change how the game stores its tables, and reading an old one crashes the game. The page marks those mods and says why; text mods still work. **Load it anyway** (on the mod) tries the old file, for updates that didn't change the tables. While a mod is held back, cars in your saves that use its parts or vehicles can lose them, so wait with those saves. When MotorHub sees the update (this page open, the game closed) it copies your saves to `MotorHub/mods`. This covers a game installed by Steam, not a dedicated server, and a mod's other files (models, textures) stay in the built pak.
- Switching off a mod whose parts or vehicles your saved cars use can lose them from those cars: the page asks first.
- **In multiplayer:** **Without mods** (the default) takes everything back out before you join a server and puts it back in single player. **With mods** keeps it, for servers that allow mods or run the same mod list.
- **Share mod list** saves a file with your mods, their order and their files' checksums. Whoever imports it (**Import mod list**) is told which files are missing or different and where to get them; when all match, their mods are set the same way and switched on for multiplayer. The **fingerprint** on the page is the same on a server and its players when they have the same mods.
- **Find the mod that crashes the game:** if the game switched MotorHub off after a crash at start, **Find the mod** backs up your saves (in `MotorHub/mods`), switches half of the mods off, and asks after each game start whether it crashed, until one mod is left; that one is switched off.
- Mods packed for UE5's IoStore (`.utoc`/`.ucas`) and mods with an encrypted file list can't be built in; the page says so.

## Adding a mod

There's no download button: get the mod where its maker shares it, then:

1. Once: **Mods** > **In the game** > **Install** (UE4SS, MotorHub's HUD and the mod loader).
2. **Mods** > **Game mods** > **Add mod** (opens `MotorHub/mods`), and put the mod's files in. Unpack a `.zip` or `.7z` first: MotorHub doesn't open archives.
3. The mod shows in the list, switched on, at the end of the load order. If its maker asks for an order, click it and use **Load earlier** / **Load later**.
4. Close the game if it's open: MotorHub builds as soon as it is (or press **Build now**), and again whenever the mods, their order or a switch changes.
5. Start the game. If the page says so, switch **MotorHub** on in the game's own **MOD** menu (the first time, and when the built pak's size changes).
6. Load your save. After the start, the page shows what each mod did and any notes.

To update a mod, replace its files; to remove one, switch it off or delete its files. Both apply at the next game start.

### Folders and packs with several paks

MotorHub looks through the mods folder and every folder in it, however deep, so a pack can stay in its own folder:

- **Every `.pak` is a mod of its own.** `BigPack/Trucks_P.pak` and `BigPack/Trailers_P.pak` show as two mods, `BigPack/Trailers_P` and `BigPack/Trucks_P`, each with its own switch, place in the order and notes.
- **New mods go to the end, by name**, folder first, so a pack's paks stay together in alphabetical order. If the pack's maker gives an order, set it once with **Load earlier** / **Load later**; MotorHub keeps it.
- **Files belong together when they have the same name in the same folder**: `Trucks_P.pak` with its `.sig` and a `Trucks_P.mhmod`. The same name in another folder is another mod.
- Everything else in the folder (readmes, pictures) is ignored.
- A shared mod list names each file with its folder, so whoever imports it needs the same folders; the import says which files are missing or in another place.

## Making a mod for it

A **pak mod** keeps its rows in a table of its own, not in a copy of the game's tables. A **text mod** is a text file `Name.mhmod` in the mods folder that changes values or adds rows without building a pak. How to make both, with every line a text mod can have and examples, is in [MODDING.md](../MODDING.md).

[All guide pages](../GUIDE.md)
