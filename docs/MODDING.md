# Making mods that work with MotorHub

This is for people who make Motor Town mods. Players only need the **Game mods** part of the [guide](guide/game-mods.md).

MotorHub's **Game mods** page lets several mods run side by side, on top of the game's current tables. Most mods that add parts, vehicles, cargo or items work with it as they are. A few small habits make them work better, and a **text mod** lets you make simple changes without building a pak at all.

> [!NOTE]
> This page explains how MotorHub treats mods, not the game's own data. For the game's own files and tools, see the [Motor Town Modder's Handbook](https://motortown-handbook.pages.dev/). If you need more on MotorHub's side (table, row and field names it uses, dealer spots, worked examples), contact me ([EkoZilla](https://github.com/EkoZilla) on GitHub) or [open an issue on GitHub](https://github.com/EkoZilla/MotorHub/issues).

**Experimental:** this depends on how the game loads its tables. A game update can change that until MotorHub is updated.

## How MotorHub loads mods

1. **Mods live in MotorHub's mods folder** (`MotorHub/mods`, opened with **Add mod**), not in the game's `Paks` folder. A mod is a `.pak`, a text mod `Name.mhmod`, or both with the same name.
2. **MotorHub builds one pak**, `MotorHub_P.pak`, from every switched-on mod, in the player's load order. The files are copied byte for byte (nothing is unpacked or recompressed), so compressed mods work too. When two mods have the same file (a model, a texture), the later one in the order wins, and the page lists it.
3. **Copies of the game's tables are set aside.** If your pak contains its own copy of one of the game's tables, at the same path as the game's, MotorHub moves it to a folder of its own inside the built pak. That way it never hides the game's own table.
4. **The loader merges rows when the game starts**, before a save loads. MotorHub's loader is a small mod that **In the game** installs. It takes the game's current tables as the starting point and adds:
   - the rows from your set-aside copies that the game hasn't got;
   - the rows of your own tables;
   - your text mod's lines.
5. **Clashes are decided, never silent.** A row two mods both add stays with the one loaded first, unless the later mod says it may replace it (`replace`, below). Rows that both the game and your copy have, but with different values, keep the game's version unless the player picks **use the mod's** for your mod.
6. **Multiplayer:** with **Without mods** (the default), everything the loader added is taken back out before the player joins a server, and the loader doesn't change a server's world.

Because the game's tables are the starting point every time, rows a game update adds or changes stay in.

**After a game update, your pak's tables aren't loaded** until the player replaces the file or picks **Load it anyway**. An update can change a row type's fields, and a table cooked for the old ones then crashes the game while it loads. So cook your tables again with the new game's mappings and share a new file after an update that changes them; if it didn't, tell your players that **Load it anyway** is fine. Text mods aren't held back.

## Pak mods: what works best

**Put your rows in a table of your own.** Don't ship a changed copy of the game's table.
- Name the table after the game table it adds to, plus your mod's name: `<GameTable>_MyMod`.
- The loader adds its rows to the game table that has the same **row type** (row structure). If two game tables share that row type, it picks the one whose name is in your table's path.
- **Your own table:** adds to other mods and never undoes the game's own changes.
- **A copy of a game table:** still works, because MotorHub sets it aside and the loader adds the rows the game hasn't got. But your changes to rows the game also has only apply when the player picks **use the mod's**. And after a game update, those rows go back to your old values.

**Give your rows names no one else will use.** Start them with your mod's name: `MyMod_TurboV8`, not `TurboV8`. A row name two mods both use goes to whichever is loaded first.

**Saves store parts and vehicles by row name.** If you rename or remove a row in a new version, saved cars that use it lose that part. Keep row names stable between versions.

**Pak format:**
- A normal `.pak` (Unreal pak version 10 or 11, as Unreal's own tools make). Compression is fine.
- **Not supported:** IoStore mods (`.utoc`/`.ucas`) and paks with an encrypted file list or encrypted files. The page says such a mod is left out.
- Your pak's own name doesn't matter. MotorHub builds it into `MotorHub_P.pak`, which is the only mod pak the game sees.

## Text mods

A text mod is a plain text file `Name.mhmod` in the mods folder. It can stand alone or sit next to a pak with the same name, in which case it adds to that pak's mod. One line per instruction (the table, row and field names below are placeholders):

```
name Cheaper trucks
author You
game 0.7.20
about One line on what it does
url https://example.com/cheaper-trucks
set <table> <row> <field> 15000
copy <table> <row> MyMod_<new row>
table /Game/MyMod/Data/<GameTable>_MyMod
replace OtherMod
```

**Information lines** (shown on the page; up to 200 characters each):

| Line | What it is |
|---|---|
| `name <text>` | The mod's name on the page. Without it, the file name is used. |
| `author <text>` | Who made it. |
| `game <version>` | The game version you made it for. |
| `about <text>` | One line on what it does. |
| `url <link>` | Where to get it. A shared mod list shows this link to players who don't have your mod. |

**Instruction lines** (read by the loader in the file's order, except `replace` and `table` lines, which come first; so put a `copy` before the `set` or `dealer` lines for its new row):

| Line | What it does |
|---|---|
| `set <table> <row> <field> <value>` | Changes one value in one row. The value can be a number, `true`/`false`, or text. For a value inside another, write `a.b` as the field. |
| `copy <table> <row> <new row>` | Adds a new row, copied from a row the table already has (the game's or another mod's). Pair it with `set` lines to change the copy. |
| `table <asset path>` | Adds the rows of a table in a pak (yours or another's), like a pak mod's own table. Use it when MotorHub doesn't spot your table by its name. |
| `dealer <spot> <row>` | Makes one dealer spot in the game's map sell this vehicle row instead of its own, in single player. Only some spots can be changed: ask for the list (see the note at the top). |
| `replace <mod>` | Lets this mod take rows another mod added first, and change values it set. Use the other mod's name in the mods folder (its file name without the extension), `game` for the game's own rows, or `*` for anyone's. |

**Notes on the lines:**
- `<table>` is the name of a table the game reads (one of its combined tables). Row and field names are as in the game's tables; a modding tool such as FModel shows them.
- A `set` on a row that another mod added, or a value another mod already set, is refused unless you add `replace <that mod>`.
- `set` changes the row in the combined table and in the part table it comes from, because the game may read it from either.
- Lines that don't start with one of the words above are ignored, so you can write notes on lines starting with `#`.

**What a table change can and can't do.** The loader changes the game's tables. Anything the game reads from somewhere else stays as it is:
- **Dealers:** what each dealer sells is placed in the game's world map, not taken from the tables. A new row is sold only where a `dealer` line puts it, and changing its price in the table doesn't change a dealer's price.
- **A vehicle or item with a model of its own:** needs a pak mod; see the next section.
- **Field values:** not every field has a visible effect in the game, so test each change. The page's notes say when a field doesn't exist or a value can't be set.

## Cars and items with a model of their own

A new model can't come from a text mod: it's built in Unreal Engine and shipped as a pak. MotorHub then carries that pak with the other mods and adds its rows to the game's tables. MotorHub has no mod kit, and there's no official one for Motor Town that we know of.

- **Change the look of a car or item the game has (easiest):** save your meshes and textures at exactly the same paths and names as the game's files you replace, package them as a pak and put it in MotorHub's mods folder. Another mod that replaces the same file clashes with yours: the later one in the order wins, and the page lists it.
- **A new car or item of its own:** build it in the game's Unreal Engine version, under a folder of your own (`/Game/MyMod/`), add its row in a table of your own (`<GameTable>_MyMod`) with names starting with your mod's name, and package it as a pak with **Use Io Store** switched off and no encryption. MotorHub builds it in, and at the next game start the loader adds your table's rows before the save loads. A text mod next to the pak, with the same name (`MyCar.pak` and `MyCar.mhmod`), can sell the car at a dealer spot or `set` values later without rebuilding the pak.

## Checking what happened

After each game start, the **Game mods** page shows for every mod what the loader did: rows added, rows copied, values changed, and notes on anything it refused, with the reason. A wrong table name, a missing row, or a row that belongs to another mod shows up there.

## Testing your mod

1. Put the mod into MotorHub's mods folder and switch it on. MotorHub builds as soon as the game is closed.
2. Start the game. The first time, and whenever the built pak changes size, switch **MotorHub** on in the game's own **MOD** menu.
3. Load a save, check your parts or vehicles in the game, then read the page.
4. Test next to other mods: put yours before and after another mod that adds to the same table, and check both mods' rows are there.
5. If the game crashes at start, it switches `MotorHub_P.pak` off by itself. **Find the mod** then narrows it down to the mod that crashes.

## Servers and shared mod lists

- A server owner installs the same built mods into a dedicated server (**Server** > **Install mods into the server**) and shares the mod list (**Share mod list**).
- Players who import the list see what's missing, with your `url` line as the place to get it. When every file matches, their mods are set up the same way.
- The **fingerprint** on the page is the same for a server and its players when they run the same mods. That's why a new version of your mod must be updated on the server and with every player together.
