"""Mods > Game mods: other people's mods for Motor Town, side by side, through MotorHub's mod loader (ingame/MotorHubMods).

Mods live in MotorHub/mods/: a .pak, a text mod (<name>.mhmod), or both with the same name. MotorHub builds one pak,
MotorHub_P.pak in the game's Paks, from the switched-on paks in load order (pak.py: stored bytes copied, nothing
unpacked): a file two mods have comes from the later one, and a mod's copy of one of the game's tables (a list the game
reads, or one of its part tables) is moved to /Game/MotorHub/<mod>/..., so it never hides the game's own. load.txt tells
the loader which moved copies, own tables and text lines to merge into the game's tables when the game starts; it writes
result.txt (shown here) and known.txt (the game's tables). The build runs by itself when the set changes and the game is
closed; the game's MOD menu decides whether MotorHub_P.pak loads. Changes apply at the next game start.
"""
import functools
import hashlib
import json
import os
import re
import shutil
import struct
import time

import ingame
import pak
import recording
import store as S

EXT = ".mhmod"
LOADER = ingame.LOADER
PAK = "MotorHub_P.pak"
FILES = (".pak", ".utoc", ".ucas", ".sig", EXT)   # a mod's files
TABLE_HINTS = (bytes(b ^ 90 for b in bytes.fromhex("0c3f323339363f29")).decode(), bytes(b ^ 90 for b in bytes.fromhex("0c3f323339363f0a3b282e29")).decode(), bytes(b ^ 90 for b in bytes.fromhex("0a3b282e29")).decode(), bytes(b ^ 90 for b in bytes.fromhex("132e3f3729")).decode(), bytes(b ^ 90 for b in bytes.fromhex("193b283d3529")).decode())   # until the loader has written known.txt
OPS = ("table", "copy", "set", "replace", "dealer")         # text mod lines the loader reads; name, author, game, about, url: for here
INFO = ("name", "author", "game", "about", "url")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")           # in a mod's id it would break load.txt's lines


def store_dir():
    return os.path.join(recording.data_dir(), "mods")


def game_root(w):
    return os.path.dirname(os.path.dirname(os.path.dirname(w)))   # .../Motor Town (w: MotorTown/Binaries/Win64)


def paks_dir(w):
    return os.path.join(game_root(w), "MotorTown", "Content", "Paks")


def built_pak(w):
    return os.path.join(paks_dir(w), PAK)


def loader_dir(w):
    return os.path.join(w, ingame.MODS, LOADER)


def asset_path(p):
    """MotorTown/Content/X/DT_Y.uasset -> /Game/X/DT_Y (the game's name for it); None for anything else."""
    head = "MotorTown/Content/"
    if not p.startswith(head) or not p.endswith(".uasset"):
        return None
    return "/Game/" + p[len(head):-len(".uasset")]


# ---- the loader's files ----

def known(w):
    """known.txt from the loader: {name: path} of the game's tables, and {path: name} of the tables they are made of."""
    games, parts = {}, {}
    try:
        with open(os.path.join(loader_dir(w), "known.txt"), encoding="utf-8") as f:
            for line in f:
                k = line.split()
                if len(k) >= 3 and k[0] == "game":
                    games[k[1]] = k[2].split(".")[0]
                elif len(k) >= 3 and k[0] == "part":
                    parts[k[2].split(".")[0]] = k[1]
    except OSError:
        pass
    return games, parts


def result(w):
    """result.txt from the loader's last merge: when, how long, and per mod rows added, copied, values changed, notes."""
    p = os.path.join(loader_dir(w), "result.txt")
    out = {"when": "", "ms": None, "at": None, "mods": {}}
    try:
        with open(p, encoding="utf-8") as f:
            lines = f.read().splitlines()
        out["at"] = os.path.getmtime(p)
    except OSError:
        return out
    for line in lines:
        k = line.split("\t")
        if k[0] == "when" and len(k) > 1:
            out["when"] = k[1]
        elif k[0] == "took" and len(k) > 1:
            out["ms"] = int(k[1]) if k[1].isdigit() else None
        elif k[0] == "mod" and len(k) == 5 and all(n.isdigit() for n in k[2:]):   # else caught half written: next time
            out["mods"].setdefault(k[1], {"notes": []}).update(added=int(k[2]), copied=int(k[3]), changed=int(k[4]))
        elif k[0] == "note" and len(k) >= 3:
            out["mods"].setdefault(k[1], {"notes": []})["notes"].append("\t".join(k[2:]))
    return out


@functools.lru_cache(maxsize=256)
def _pak_files(path, mtime, size):   # the page asks every second: a pak is read again only when it changes
    return pak.pak_files(path)


@functools.lru_cache(maxsize=256)
def _classify(path, mtime, size, games, parts, hints, guess):
    """A pak's copies of game tables and its own tables, as tuples: (copies, tables). Cached like _pak_files: worked out
    again only when the pak, or what the loader knows of the game's tables (games, parts: sorted item tuples), changes."""
    games, parts = dict(games), dict(parts)
    paths = set(games.values())
    prefixes = tuple(h.lower() + "_" for h in hints)
    hint_re = re.compile("(%s)\\d+" % "|".join(TABLE_HINTS))
    copies, tables = [], []
    for p in filter(None, map(asset_path, _pak_files(path, mtime, size))):
        name = p.rsplit("/", 1)[1]
        if p in paths:
            copies.append(("from", next(g for g, q in games.items() if q == p), p))
        elif p in parts:
            copies.append(("whole", p, p))
        elif guess and name in TABLE_HINTS:                       # Items: a copy of the game's list
            copies.append(("from", name, p))
        elif guess and hint_re.fullmatch(name):                   # VehicleParts0: a game part table
            copies.append(("whole", p, p))
        elif name.startswith("DT_") or name.lower().startswith(prefixes):   # Items_MyMod, not Horns-Diesel
            tables.append(p)
    return tuple(copies), tuple(tables)


# ---- the mods ----

def _text(path):
    """A text mod: its info lines (name, author, game, about) and the lines for the loader."""
    info, ops = {}, []
    with open(path, encoding="utf-8-sig", errors="replace") as f:   # -sig: Notepad's BOM isn't part of the first line
        for line in f:
            k = line.strip().split(None, 1)
            if len(k) == 2 and k[0] in INFO:
                info[k[0]] = k[1][:200]
            elif len(k) == 2 and k[0] in OPS:
                ops.append(f"{k[0]} {k[1]}")
    return info, ops


def _move_old(w, settings, save):
    """Mods from before MotorHub built its own pak (the game's Paks/~mods, MotorHub/mod/off) move into MotorHub/mods."""
    off = list(settings.get("mods_off") or [])
    for root, is_off in ((os.path.join(paks_dir(w), "~mods"), False), (os.path.join(ingame.mod_dir(), "off"), True)):
        for dirpath, _, names in os.walk(root):
            for n in names:
                base, ext = os.path.splitext(n)
                if ext.lower() not in FILES:
                    continue
                to = os.path.join(store_dir(), os.path.relpath(os.path.join(dirpath, n), root))
                if os.path.exists(to):
                    continue
                os.makedirs(os.path.dirname(to), exist_ok=True)
                shutil.move(os.path.join(dirpath, n), to)
                mid = os.path.relpath(os.path.join(dirpath, base), root).replace(os.sep, "/")
                if is_off and mid not in off:
                    off.append(mid)
    if off != list(settings.get("mods_off") or []):
        save(mods_off=off)
        settings["mods_off"] = off


def scan(w, settings):
    """Every mod in MotorHub/mods in load order (the saved order, then new ones by name)."""
    games, parts = known(w)
    hints = [*games, *(p.rsplit("/", 1)[1] for p in parts)] or list(TABLE_HINTS)
    guess = not games and not parts   # the loader hasn't run yet: the game's tables are known by name only
    off, prefer = set(settings.get("mods_off") or ()), set(settings.get("mods_prefer") or ())
    now, builds = ingame.game_build(w), settings.get("mods_builds") or {}   # (note_builds)
    mods, root = {}, store_dir()
    for dirpath, _, names in os.walk(root):
        for n in names:
            base, ext = os.path.splitext(n)
            if ext.lower() not in FILES:
                continue
            mid = os.path.relpath(os.path.join(dirpath, base), root).replace(os.sep, "/")
            m = mods.setdefault(mid, {"id": mid, "on": mid not in off, "prefer": mid in prefer, "files": [], "pak": None,
                                      "text": None, "tables": [], "copies": [], "warn": [], "info": {}, "ops": []})
            m["files"].append(os.path.join(dirpath, n))
            if ext.lower() == ".pak":
                m["pak"] = os.path.join(dirpath, n)
            elif ext.lower() == EXT:
                m["text"] = os.path.join(dirpath, n)
            elif ext.lower() in (".utoc", ".ucas"):
                m["io"] = True
    for m in mods.values():
        if CONTROL.search(m["id"]):
            m["left"] = "its file name has a line break or control character: rename it"
            m["warn"].append(m["left"])
            m["pak"] = m["text"] = None
        if m["text"]:
            try:
                m["info"], m["ops"] = _text(m["text"])
            except OSError as e:
                m["warn"].append(f"Can't read {os.path.basename(m['text'])} ({e.strerror}). Check the file is there and can be opened.")
        if m.get("io"):
            m["left"] = "it is an IoStore mod (.utoc/.ucas): MotorHub can't build those in, so it's left out. Get the pak version of this mod."
            m["warn"].append(m["left"])
            m["pak"] = None
        if m["pak"]:
            try:
                st = os.stat(m["pak"])
                copies, tables = _classify(m["pak"], st.st_mtime_ns, st.st_size, tuple(sorted(games.items())),
                                           tuple(sorted(parts.items())), tuple(hints), guess)
            except (OSError, ValueError, struct.error, UnicodeDecodeError) as e:
                m["left"] = f"its file list can't be read ({e}), so it's left out. Get a fresh copy of the mod's .pak file."
                m["warn"].append(m["left"])
                m["pak"], copies, tables = None, (), ()
            m["copies"] += copies
            m["tables"] += tables
        m["name"] = m["info"].get("name") or m["id"]
        m["built"] = builds.get(m["id"], ("", ""))[1] if m["pak"] else ""
        m["held"] = bool(m["built"] and now and m["built"] != now)
    rank = {i: n for n, i in enumerate(settings.get("mods_order") or ())}
    return sorted(mods.values(), key=lambda m: (rank.get(m["id"], len(rank)), m["id"].lower()))


@functools.lru_cache(maxsize=256)
def _pak_bad(path, mtime, size):   # cached like _pak_files, a broken file list too: read once per file change
    try:
        _pak_files(path, mtime, size)
        return False
    except (ValueError, struct.error, UnicodeDecodeError):
        return True


def _pak_ok(path, mtime, size):
    try:
        return not _pak_bad(path, mtime, size)
    except OSError:   # can't be opened just now (locked, permissions): tried again next time, as the page does
        return False


def count(settings):
    """(switched on, all) mods in MotorHub/mods, for the Mods menu's card: the same mods scan() lists; on counts as the
    Game mods page does: switched on, not left out by its file names (left()) and its .pak's file list readable (each
    pak read once per file change)."""
    off, exts, paks, root = set(settings.get("mods_off") or ()), {}, {}, store_dir()
    for dirpath, _, names in os.walk(root):
        for n in names:
            base, ext = os.path.splitext(n)
            if ext.lower() in FILES:
                mid = os.path.relpath(os.path.join(dirpath, base), root).replace(os.sep, "/")
                exts.setdefault(mid, set()).add(ext.lower())
                if ext.lower() == ".pak":
                    paks[mid] = os.path.join(dirpath, n)

    def readable(mid):
        try:
            st = os.stat(paks[mid])
        except OSError:
            return False
        return _pak_ok(paks[mid], st.st_mtime_ns, st.st_size)
    return sum(1 for mid, e in exts.items() if mid not in off and not left(mid, e) and (mid not in paks or readable(mid))), len(exts)


def left(mid, exts):
    """Is a mod left out by its id and file extensions alone? scan()'s first two reasons (it also finds unreadable paks)."""
    return bool(CONTROL.search(mid) or exts & {".utoc", ".ucas"})


# ---- the build ----

def _slug(mid):
    s = re.sub(r"[^A-Za-z0-9_-]", "_", mid)
    return s if s == mid else s + "-" + hashlib.sha1(mid.encode()).hexdigest()[:8]   # "A B" and "A_B" apart


def moved(mid, path):
    """Where a mod's copy of a game table goes in MotorHub's pak: /Game/X/Y -> /Game/MotorHub/<mod>/X/Y."""
    return "/Game/MotorHub/" + _slug(mid) + path[len("/Game"):]


HELD = ("The game was updated after this mod was put in, so its pak's tables aren't loaded: old ones can crash the game. Get "
        "the mod's version for the new game and replace its file.")


def note_builds(w, mods, settings, keep):
    """Remembers the game build each pak was put in under (mods_builds: id -> [file stamp, build]; a replaced file counts
    as new). Under another build the loader leaves its tables alone (scan's "held") until the file is replaced or the
    player allows it. The saves are copied when an update holds mods back: without their rows, cars can lose parts."""
    now, have = ingame.game_build(w), settings.get("mods_builds")
    if not now:
        return mods
    first = now
    if have is None:   # none kept yet: paks built in before the game's last update are from before it
        at = built().get("at")
        first = "?" if at and at < float(ingame.game_build(w, "LastUpdated") or 0) else now
    out = {}
    for m in mods:
        old = (have or {}).get(m["id"])
        if old:
            out[m["id"]] = old   # (kept when its pak can't be read just now)
        try:
            st = os.stat(m["pak"]) if m["pak"] else None
        except OSError:
            continue
        if st and not (old and old[0] == f"{st.st_size}:{st.st_mtime_ns}"):
            out[m["id"]] = [f"{st.st_size}:{st.st_mtime_ns}", first]
    if out != have or settings.get("mods_game") != now:
        updated = settings.get("mods_game") != now
        keep(mods_builds=out, mods_game=now)
        mods = scan(w, settings)
        if updated and any(m["held"] and m["on"] for m in mods):
            try:
                S.log(f"mods: the game was updated, paks from before it are held back; saves copied to {_backup_saves(w)}")
            except OSError as e:
                S.log(f"mods: the game was updated; the saves couldn't be copied: {e}")
    return mods


def plan(mods):
    """The files of MotorHub's pak: [(pak file entry, path in the pak)], notes and refused mods. A file (with its .uexp
    and .ubulk) two mods have comes from the later one; copies of the game's tables are moved aside."""
    owner, notes = {}, []
    refused = [f"{m['name']}: {m['left']}" for m in mods if m["on"] and m.get("left")]
    for m in mods:
        if not (m["on"] and m["pak"]):
            continue
        try:
            files = pak.read(m["pak"])["files"]
        except (OSError, ValueError, struct.error) as e:
            refused.append(f"{m['name']}: left out ({e}). Get a fresh copy of the mod.")
            continue
        move = {p for _, _, p in m["copies"]}
        for f in files:
            stem, ext = os.path.splitext(f["path"])
            ap = asset_path(stem + ".uasset")
            path = f["path"]
            if ap in move:
                path = "MotorTown/Content/" + moved(m["id"], ap)[len("/Game/"):] + ext
                stem = os.path.splitext(path)[0]
            key = stem.lower()
            if key in owner and owner[key][0] != m["id"]:
                notes.append(f"{stem[len('MotorTown/Content/'):]} of {owner[key][1]} is replaced by {m['name']}")
                owner[key] = (m["id"], m["name"], [])
            owner.setdefault(key, (m["id"], m["name"], []))[2].append((f, path))
    return [x for _, _, fs in owner.values() for x in fs], notes, refused


def load_text(mods, multiplayer=False, sha=""):
    """load.txt for the loader: multiplayer switch, the set's fingerprint, then the switched-on mods in order."""
    out = []
    for m in mods:
        if not m["on"]:
            continue
        copies = [c for c in m["copies"] if m["pak"]]
        tables = m["tables"] if m["pak"] else []
        if tables or copies or m["ops"]:
            out += [f"mod {m['id']}"] + ([f"built {m['built']}"] if m["built"] and (tables or copies) else []) + sorted(o for o in m["ops"] if o.startswith("replace ")) + \
                   (["prefer mod"] if m["prefer"] and copies else []) + \
                   [f"from {g} {moved(m['id'], p)}" for k, g, p in copies if k == "from"] + \
                   [f"whole {g} {moved(m['id'], p)}" for k, g, p in copies if k == "whole"] + \
                   [f"table {p}" for p in tables] + [o for o in m["ops"] if not o.startswith("replace ")]
    same = [x for x in out if not x.startswith("built ")]   # the same mods = the same fingerprint, whenever put in
    fp = hashlib.sha256(("\n".join(same) + "\n" + sha).encode()).hexdigest()[:16]
    return "\n".join([f"multiplayer {'on' if multiplayer else 'off'}", f"# fingerprint {fp}"] + out) + "\n"





def signature(w, mods, settings):
    """Changes when anything the build reads changes: mods, their files, order, switches, the loader being there."""
    parts = [repr(sorted(settings.get(k) or []) if k != "mods_order" else list(settings.get(k) or []))
             for k in ("mods_order", "mods_off", "mods_prefer")]
    parts += [str(bool(settings.get("mods_multiplayer"))), str(os.path.isdir(loader_dir(w))), repr(known(w))]
    for m in mods:
        parts += [m["id"], m["built"]]
        for f in sorted(m["files"]):
            try:
                st = os.stat(f)
                parts.append(f"{f}:{st.st_size}:{st.st_mtime_ns}")
            except OSError:
                parts.append(f + ":gone")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def built():
    return recording.read_json(os.path.join(store_dir(), "built.json"))


def build(w, settings, step=lambda s: None):
    """Builds MotorHub_P.pak and load.txt. The pak is replaced only when its bytes differ."""
    if ingame.game_running():
        raise RuntimeError("Close Motor Town first: the game holds its paks while it runs.")
    step("Reading the mods")
    mods = scan(w, settings)
    sig = signature(w, mods, settings)
    files, notes, refused = plan(mods)
    out = built_pak(w)
    if not os.path.isdir(loader_dir(w)):   # no loader (In the game removed): the pak's moved table copies are no use
        files = []
    if files:
        step(f"Building {PAK} ({len(files)} files)")
        tmp = out + ".tmp"
        try:
            pak.write(tmp, [dict(f, path=p) for f, p in files])   # each file under its path in MotorHub's pak
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        if ingame.file_sha(tmp) == ingame.file_sha(out):
            os.remove(tmp)
        else:
            os.replace(tmp, out)
        sha = ingame.file_sha(out)
    else:
        if os.path.exists(out):
            os.remove(out)
        sha = ""
    text = load_text(mods, bool(settings.get("mods_multiplayer")), sha)
    if os.path.isdir(loader_dir(w)):
        p = os.path.join(loader_dir(w), "load.txt")
        try:
            same = open(p, encoding="utf-8").read() == text
        except OSError:
            same = False
        if not same:
            recording.write_text(p, text)
    rec = {"sig": sig, "sha256": sha, "fingerprint": text.splitlines()[1].split()[2], "at": time.time(),
           "notes": notes, "refused": refused, "files": len(files)}
    os.makedirs(store_dir(), exist_ok=True)
    recording.write_text(os.path.join(store_dir(), "built.json"), json.dumps(rec, indent=1))
    S.log(f"mods: built {PAK} from {len(files)} files" + (f", {len(refused)} mods left out" if refused else ""))
    return f"Built {PAK}: {len(files)} files." if files else "No pak mods are on: MotorHub's pak is removed."


job = S.Job("mods", thread="modbuild", failed="", user=False)   # failed: the signature a build failed at;
                                                                # user: Build now started it (the page waits for it)


def start_build(w, settings, user=False):
    with job.lock:
        if not job.begin(user=user):
            job["user"] = job["user"] or user   # Build now during a build of its own: the page waits for that one
            return False
    try:
        sig = signature(w, scan(w, settings), settings)   # here, not in the thread: scan moves old mod files in
    except Exception as e:
        job.set(busy=False, step="", error=str(e))
        raise

    def work(step):
        try:
            build(w, dict(settings), step=step)
        except Exception:
            job.set(failed=sig)   # not started again until something changes
            raise
    job.run(work, "build")
    return True


# ---- the game's MOD menu, and Find the mod ----

APP_ID = ingame.APP_ID


def saved_dir(w):
    """The game's Saved folder (Config/Windows/CustomPak.ini, SaveGames): in the Proton prefix on Linux."""
    if S.WIN:
        return os.path.join(os.environ.get("LOCALAPPDATA", ""), "MotorTown", "Saved")
    steamapps = os.path.dirname(os.path.dirname(game_root(w)))
    return os.path.join(steamapps, "compatdata", APP_ID, "pfx", "drive_c", "users", "steamuser", "AppData", "Local",
                        "MotorTown", "Saved")


STATES = {
    "missing": "The game hasn't listed any mods yet: switch on a mod here, then start the game once.",
    "new": "Start the game and switch MotorHub on in its MOD menu.",
    "on": "MotorHub is on in the game's MOD menu.",
    "changed": "MotorHub's pak changed since the game last saw it: the game may ask you to check it in its MOD menu.",
    "off": "MotorHub is switched off in the game's MOD menu: switch it on there.",
    "review": "The game wants you to check MotorHub before it loads it: open the game's MOD menu and check it there.",
    "crashed": "The game switched MotorHub off after a crash at start. Find the mod below, or switch it on again in the game's MOD menu.",
}


def pak_state(w):
    """MotorHub_P.pak in the game's own mod list (CustomPak.ini: only read, never written)."""
    def out(k):
        return {"state": k, "why": STATES[k]}
    try:
        with open(os.path.join(saved_dir(w), "Config", "Windows", "CustomPak.ini"), encoding="utf-8-sig", errors="replace") as f:
            text = f.read()
    except OSError:
        return out("new" if os.path.exists(built_pak(w)) else "missing")
    sec = re.search(r"\[CustomPakStateV2\](.*?)(?:\n\[|\Z)", text, re.S)
    vals = dict(re.findall(r"^(Pak\d+\.\w+)=(.*?)\s*$", sec.group(1) if sec else "", re.M))
    key = next((k.split(".")[0] for k, v in vals.items() if k.endswith(".StableKey") and
                v.replace("\\", "/").lower().endswith("motortown/content/paks/" + PAK.lower())), None)
    if not key:
        return out("new" if os.path.exists(built_pak(w)) else "missing")
    get = lambda f: vals.get(f"{key}.{f}", "").lower()
    if get("IncompleteBootDisabled") == "true":
        return out("crashed")
    if get("ReviewPending") == "true":
        return out("review")
    if get("UserEnabled") != "true":
        return out("off")
    try:
        size = os.path.getsize(built_pak(w))
    except OSError:
        size = None
    return out("changed" if size is not None and get("LastSeenFingerprint") != str(size) else "on")


def _backup_saves(w):
    src = os.path.join(saved_dir(w), "SaveGames")
    to = os.path.join(store_dir(), "save-backup-" + time.strftime("%Y-%m-%d"), "SaveGames")
    if os.path.isdir(src) and not os.path.exists(to):
        shutil.rmtree(to + ".tmp", ignore_errors=True)   # an interrupted copy isn't taken for that day's backup
        shutil.copytree(src, to + ".tmp")
        os.rename(to + ".tmp", to)
    return to if os.path.isdir(to) else None


def bisect(w, settings, save, step):
    """Find the mod that crashes the game: half of the suspects on, the player starts the game and says how it went."""
    b = settings.get("mods_bisect")

    def test(b, msg):
        half = b["suspects"][:(len(b["suspects"]) + 1) // 2]
        b["testing"] = half
        save(mods_bisect=b, mods_off=sorted(set(b["before"]) | (set(b["all"]) - set(half))))
        return msg + f" Now {len(half)} of the mods are on: start the game and say how it went."
    if step == "start":
        mods = scan(w, settings)
        ids = [m["id"] for m in mods if m["on"] and m["pak"]]
        if len(ids) < 2:
            return "Find the mod needs at least two pak mods switched on: switch some on here, then start again."
        saved = _backup_saves(w)
        b = {"all": ids, "suspects": ids, "testing": [], "before": list(settings.get("mods_off") or [])}
        return test(b, "Your saves are backed up in MotorHub/mods." if saved else "No saves were found to back up.")
    if not b:
        raise ValueError("Find the mod isn't running: start it first.")
    if step == "stop":
        save(mods_bisect=None, mods_off=b["before"])
        return "Stopped: the mods are switched on and off as before."
    if step not in ("crashed", "fine"):
        raise ValueError(f"unknown step {step!r}")
    b["suspects"] = b["testing"] if step == "crashed" else [i for i in b["suspects"] if i not in b["testing"]]
    if len(b["suspects"]) == 1:   # never 0: a crash keeps the half tested, fine keeps the other (at least one) half
        bad = b["suspects"][0]
        save(mods_bisect=None, mods_off=sorted(set(b["before"]) | {bad}))
        return f"{bad} makes the game crash: it's switched off now."
    return test(b, "Thanks.")


# ---- the shared mod list (a server and its players run the same mods) ----

def export_list(w, settings):
    """The switched-on mods in load order, with their files' sizes and checksums, for others to match."""
    out = []
    for m in scan(w, settings):
        if m["on"]:
            out.append({"id": m["id"], "name": m["name"], "url": m["info"].get("url", ""), "on": True, "prefer": m["prefer"],
                        "files": [{"name": os.path.relpath(f, store_dir()).replace(os.sep, "/"), "size": os.path.getsize(f),
                                   "sha256": ingame.file_sha(f)} for f in sorted(m["files"])]})
    return {"motorhub_mods": 1, "version": S.VERSION, "game_build": ingame.game_build(w), "fingerprint": built().get("fingerprint", ""),
            "multiplayer": True, "mods": out}


def _safe(name):
    return isinstance(name, str) and name and not CONTROL.search(name) and "\\" not in name and ":" not in name and not name.startswith("/") and \
        ".." not in name.split("/")


def import_list(data, settings, save):
    """Compares a shared mod list with MotorHub/mods: lists missing or different files; when all match, applies the
    order, on/off and choices, and switches mods on for multiplayer."""
    if not isinstance(data, dict) or not isinstance(data.get("mods"), list):
        raise ValueError("That isn't a MotorHub mod list. Choose a mod list file that MotorHub exported.")
    missing, ids = [], []
    for m in data["mods"]:
        mid = m.get("id") if isinstance(m, dict) else None
        if not _safe(mid) or not isinstance(m.get("files"), list):
            raise ValueError("The mod list has an entry MotorHub can't read: ask for a fresh export of the list.")
        ids.append(mid)
        for f in m["files"]:
            if not isinstance(f, dict) or not _safe(f.get("name")):
                raise ValueError("The mod list names a file outside MotorHub's mods folder. Don't use that list: ask for a fresh export.")
            p = os.path.join(store_dir(), *f["name"].split("/"))
            why = "missing" if not os.path.isfile(p) else \
                "different" if os.path.getsize(p) != f.get("size") or ingame.file_sha(p) != f.get("sha256") else ""
            if why:
                missing.append({"id": mid, "name": str(m.get("name") or mid)[:200], "file": f["name"], "why": why,
                                "url": str(m.get("url") or "")[:500]})
    if missing:
        return {"applied": False, "missing": missing}
    have = [i for i in settings.get("mods_order") or [] if i not in ids]
    store_ids = sorted({os.path.relpath(os.path.splitext(os.path.join(dp, n))[0], store_dir()).replace(os.sep, "/")
                        for dp, _, ns in os.walk(store_dir()) for n in ns if os.path.splitext(n)[1].lower() in FILES})
    on = {m["id"] for m in data["mods"] if m.get("on", True)}
    save(mods_order=ids + have, mods_off=[i for i in store_ids if i not in on],
         mods_prefer=[m["id"] for m in data["mods"] if m.get("prefer")], mods_multiplayer=True)
    return {"applied": True, "missing": []}


# ---- the page ----

def view(m, res):
    r = res["mods"].get(m["id"], {})
    kind = " + ".join(k for k, v in (("pak", m["pak"] or m.get("io")), ("text", m["text"])) if v)
    return {"id": m["id"], "name": m["name"], "on": m["on"], "held": m["held"], "prefer": m["prefer"], "kind": kind,
            "author": m["info"].get("author", ""), "game": m["info"].get("game", ""), "about": m["info"].get("about", ""),
            "url": m["info"].get("url", ""), "tables": len(m["tables"]), "copies": len(m["copies"]),
            "lines": len(m["ops"]), "warn": m["warn"] + ([HELD] if m["held"] and m["on"] else []), "left": bool(m.get("left")), "added": r.get("added"), "copied": r.get("copied"),
            "changed": r.get("changed"), "notes": r.get("notes", []), "files": sorted(os.path.basename(f) for f in m["files"])}


def others(w):
    """Other mod paks the game loads beside MotorHub's (they still hide the game's tables if they copy them)."""
    try:
        return sorted(n for n in os.listdir(paks_dir(w)) if n.lower().endswith("_p.pak") and n != PAK)
    except OSError:
        return []


def action(body, settings, save, w=None):
    """POST /api/app do=mods: cmd status, on, off, up, down, prefer, anyway, multiplayer, build, move."""
    cmd = body.get("cmd") or "status"
    w = w or ingame.find_game(settings.get("ingame_dir"))
    if not w:
        return {"ok": False, "message": "Motor Town's folder wasn't found: set it in Mods > In the game."}
    settings = dict(settings)

    def keep(**kw):
        save(**kw)
        settings.update(kw)
    running = ingame.game_running()
    if not running:
        _move_old(w, settings, keep)
    mods = note_builds(w, scan(w, settings), settings, keep)
    ids = [m["id"] for m in mods]
    mid = str(body.get("id") or "")
    if cmd in ("on", "off", "up", "down", "prefer", "anyway") and mid not in ids:
        raise ValueError(f"no mod {mid!r}")
    msg = ""
    if cmd in ("on", "off"):
        off = [i for i in settings.get("mods_off") or [] if i != mid] + ([mid] if cmd == "off" else [])
        keep(mods_off=off)
    elif cmd == "prefer":
        pre = [i for i in settings.get("mods_prefer") or [] if i != mid] + ([mid] if body.get("on") else [])
        keep(mods_prefer=pre)
    elif cmd == "anyway":   # a held mod: taken to work with this game build
        b = dict(settings.get("mods_builds") or {})
        if mid in b:
            b[mid] = [b[mid][0], ingame.game_build(w) or b[mid][1]]
            keep(mods_builds=b)
    elif cmd == "multiplayer":
        keep(mods_multiplayer=bool(body.get("on")))
    elif cmd in ("up", "down"):
        i = ids.index(mid)
        j = i - 1 if cmd == "up" else i + 1
        if 0 <= j < len(ids):
            ids[i], ids[j] = ids[j], ids[i]
            keep(mods_order=ids)
    elif cmd == "move":
        name = str(body.get("name") or "")
        if name not in others(w):
            return {"ok": False, "message": f"{name} isn't a mod in the game's Paks folder. Put the mod's file there first, then try again."}
        if running:
            return {"ok": False, "message": "Close Motor Town first: the game holds its paks while it runs."}
        base = os.path.splitext(name)[0]
        ns = [n for n in os.listdir(paks_dir(w)) if os.path.splitext(n)[0] == base and os.path.splitext(n)[1].lower() in FILES]
        there = [n for n in ns if os.path.exists(os.path.join(store_dir(), n))]
        if there:
            return {"ok": False, "message": f"MotorHub's mods has {there[0]} already: remove or rename one of them first."}
        for n in ns:
            shutil.move(os.path.join(paks_dir(w), n), os.path.join(store_dir(), n))
        msg = f"{name} is in MotorHub's mods now."
    elif cmd == "bisect":
        if running:
            return {"ok": False, "message": "Close Motor Town first, then answer."}
        msg = bisect(w, settings, keep, str(body.get("step") or ""))
    elif cmd == "export":
        return {"ok": True, "list": export_list(w, settings)}
    elif cmd == "import":
        imp = import_list(body.get("list"), settings, keep)
        msg = "Done: your mods match the list, and they're on for multiplayer." if imp["applied"] else \
            f"{len(imp['missing'])} files are missing or different. Get those files into MotorHub's mods folder, then import again."
    elif cmd == "build":
        if running:
            return {"ok": False, "message": "Close Motor Town first: the game holds its paks while it runs."}
    elif cmd != "status":
        raise ValueError(f"unknown mods command {cmd!r}")
    if cmd != "status":
        mods = scan(w, settings)
    rec = built()
    sig = signature(w, mods, settings)
    changed = cmd == "build" or rec.get("sig") != sig
    if changed and not running and (cmd == "build" or job["failed"] != sig):   # one running already: start_build starts none (Build now marks it as the user's)
        start_build(w, settings, user=cmd == "build")
    res = result(w)
    return {"ok": True, "message": msg, "import": imp if cmd == "import" else None, "dir": store_dir(), "loader": os.path.isdir(loader_dir(w)), "running": running,
            "when": res["when"], "ms": res["ms"], "at": res["at"], "mods": [view(m, res) for m in mods],
            "others": others(w), "multiplayer": bool(settings.get("mods_multiplayer")),
            "pakstate": pak_state(w), "bisect": settings.get("mods_bisect") or None,
            "build": {"busy": job["busy"], "user": job["busy"] and job["user"], "step": job["step"], "error": job["error"], "waiting": changed and running,
                      "at": rec.get("at"), "fingerprint": rec.get("fingerprint", ""), "notes": rec.get("notes", []),
                      "refused": rec.get("refused", []), "files": rec.get("files", 0)}}
