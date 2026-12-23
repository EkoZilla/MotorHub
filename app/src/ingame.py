"""Mods > In the game: hides Motor Town's own driving HUD with a small UE4SS mod (ingame/MotorHubHUD).

Install backs up the game's program folder (MotorTown/Binaries/Win64) into MotorHub/mod/backupfiles/, downloads UE4SS
from its official GitHub release (fixed version, SHA-256 checked, nothing downloaded is run) and adds MotorHub's mod.
MotorHub/mod/ingame.json lists every file added, so Remove takes out exactly those. UE4SS is never shipped with MotorHub.
The mod reads hide.txt (part names, one per line) every 2 s, so the switches work while the game runs.
"""
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

import recording
import store as S

UE4SS_VERSION = "v4.0.0"
UE4SS_URL = "https://github.com/UE4SS-RE/RE-UE4SS/releases/download/v4.0.0/UE4SS_v4.0.0.zip"
UE4SS_SHA256 = "251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45"
UE4SS_MB = 8.8
EXE = "MotorTown-Win64-Shipping.exe"
WIN64 = os.path.join("MotorTown", "Binaries", "Win64")
GAME = os.path.join("steamapps", "common", "Motor Town")
APP_ID = "1369670"                # Motor Town on Steam
MOD = "MotorHubHUD"
LOADER = "MotorHubMods"   # the mod loader (mods.py): other mods' rows into the game's tables
OURS = (MOD, LOADER)
MODS = os.path.join("ue4ss", "Mods")
OFF_MODS = ("CheatManagerEnablerMod", "ConsoleCommandsMod", "ConsoleEnablerMod", "BPML_GenericFunctions", "BPModLoaderMod")   # UE4SS's own, not needed
SKIP = ("vkd3d-proton.cache",)   # Proton's shader cache: rebuilt by itself, not worth backing up
KEEP = 3                          # newest backups kept, plus the very first one (the clean game)
LAUNCH = 'WINEDLLOVERRIDES="dwmapi=n,b" %command%'   # Proton loads UE4SS's dwmapi.dll only with this
SHM = "/dev/shm/motorhub"   # Linux: live.txt lives in RAM (tmpfs), never on the disk; the game sees it as Z:/dev/shm/motorhub

# id, label, parts of the game's driving HUD, hidden by default. Names found in the game 2026-12-09 (UE4SS dump).
PIECES = [
    ("rpm", "Rev counter", [bytes(b ^ 90 for b in bytes.fromhex("0e3b393235173f2e3f28")).decode(), bytes(b ^ 90 for b in bytes.fromhex("0e3b393235373f2e3f28193b342c3b29")).decode()], True),
    ("gear", bytes(b ^ 90 for b in bytes.fromhex("1d3f3b28")).decode(), [bytes(b ^ 90 for b in bytes.fromhex("1d3f3b28")).decode(), bytes(b ^ 90 for b in bytes.fromhex("1d3f3b280d333e3d3f2e")).decode(), bytes(b ^ 90 for b in bytes.fromhex("19332839363f13373b3d3f")).decode()], True),
    ("speed", "Speed", [bytes(b ^ 90 for b in bytes.fromhex("1e333d332e3b36092a3f3f3e35373f2e3f28")).decode()], True),
    ("gauges", "Fuel, boost and temperature bars", [bytes(b ^ 90 for b in bytes.fromhex("163f2c3f361d3b2f3d3f29")).decode(), bytes(b ^ 90 for b in bytes.fromhex("1f222e283b1d3b2f3d3f29")).decode(), bytes(b ^ 90 for b in bytes.fromhex("1c2f3f361d3b2f3d3f29123528332035342e3b36183522")).decode(), bytes(b ^ 90 for b in bytes.fromhex("183535292e1d3b2f3d3f")).decode(), bytes(b ^ 90 for b in bytes.fromhex("193535363b342e0e3f372a1d3b2f3d3f")).decode()], True),
    ("mpg", "Fuel use (L/100 km)", [bytes(b ^ 90 for b in bytes.fromhex("170a1d")).decode()], True),
    ("lamps", "Warning lamps (ESC, TCS, lights)", [bytes(b ^ 90 for b in bytes.fromhex("1e3b293238353b283e171c1e0d333e3d3f2e")).decode()], True),
    ("keys", "Key hints (cruise control, mirror, sport)", [bytes(b ^ 90 for b in bytes.fromhex("0c3f323339363f113f2329")).decode()], True),
    ("gmeter", "G-force meter", [bytes(b ^ 90 for b in bytes.fromhex("1d173f2e3f280d333e3d3f2e")).decode()], False),
    ("limit", "Speed limit sign (the minimap keeps its own)", [bytes(b ^ 90 for b in bytes.fromhex("092a3f3f3e163337332e09333d340d333e3d3f2e")).decode()], True),
    ("pedals", "Pedal bars", [bytes(b ^ 90 for b in bytes.fromhex("0a3f3e3b36291835283e3f28")).decode()], False),
    ("steering", "Steering", [bytes(b ^ 90 for b in bytes.fromhex("092e3f3f2833343d152c3f28363b23")).decode()], False),
]
DEFAULT_HIDE = [p[0] for p in PIECES if p[3]]
# MotorHub's own pieces the mod draws into the game's driving HUD, from live.txt: the over-the-screen overlay's band,
# same pieces and names as OV_PIECES in dashboard.html (ids of the .it pieces in overlay.html), then the gearbox gate,
# which only the mod can draw (read from the game: telemetry has no range or split)
SHOW = [("tires", "Tires"), ("fuelg", "Fuel"), ("lampsL", "ABS, TC, P, LIM"), ("mid", "Speed and gear"),
        ("laps", "Lap times"), ("lampsR", "Hot, shift"), ("boostg", "Boost"), ("gate", "Gearbox (trucks)")]
DEFAULT_SHOW = [p[0] for p in SHOW]
TIRE = [(0, 134, 187, 216), (0.2, 11, 123, 193), (0.4, 237, 196, 19), (0.58, 237, 196, 19), (0.78, 244, 120, 79), (1, 216, 96, 101)]   # as tires.js
OFFROAD, BROWN = (1, 2, 10, 11), (110, 72, 38)

job = S.Job("in game", thread="ingame", done="")


def mod_dir():
    return os.path.join(recording.data_dir(), "mod")


def backup_root():
    return os.path.join(mod_dir(), "backupfiles")


def record_path():
    return os.path.join(mod_dir(), "ingame.json")


# ---- live data for the mod ----

def tire_rgb(c, surface):
    """tires.js tireCol as 0..1 floats: light blue cold .. red hot (40..130 °C), off-road mostly brown."""
    f = max(0.0, min(1.0, (c - 40) / 90))
    j = max(1, next(i for i, r in enumerate(TIRE) if r[0] >= f))
    a, b = TIRE[j - 1], TIRE[j]
    m = (f - a[0]) / (b[0] - a[0])
    h = [a[i] + (b[i] - a[i]) * m for i in (1, 2, 3)]
    if surface in OFFROAD:
        h = [v * .35 + BROWN[i] * .65 for i, v in enumerate(h)]
    return [round(v / 255, 3) for v in h]


def laptime(t):
    if not t or t <= 0:
        return "-"
    t = round(t, 1)   # first: 119.97 is 2:00.0, not 1:60.0
    return f"{int(t // 60)}:{t % 60:04.1f}"


def live_text(st, show):
    """What the mod draws, as key=value lines (simple to read in Lua). on=0: hide MotorHub's pieces (no data, paused)."""
    stat, s = st.status(), st.snapshot()
    if "error" in s or not stat["receiving"] or s["paused"]:
        return "on=0\n"
    g = s["gear"]
    ratio = s["rpm"] / s["max_rpm"] if s["max_rpm"] else 0
    ws, tires = list(s["wheels"].values()), []
    for end in (max, min) if ws else ():   # the four corners by position (the game's slot order isn't left to right):
        f = end(w["fwd"] for w in ws)      # front-most and rear-most axle, outer left then outer right
        axle = [w for w in ws if abs(w["fwd"] - f) < 0.35]
        tires += [min(axle, key=lambda w: w["right"]), max(axle, key=lambda w: w["right"])]
    a, race, fl, cap, boost = s["aids"], s["race"], s.get("fuel_l"), s.get("fuel_cap_l"), s.get("boost_bar")
    ff = fl / cap if fl is not None and cap else 0
    out = {"on": 1, "t": round(time.time(), 3), "show": ",".join(show), "speed": round(s["speed_kmh"]), "gear": "R" if g < 0 else "N" if g == 0 else g,
           "rev": round(max(0, min(1, ratio)), 3), "rpm": round(s["rpm"]),
           "fuel": round(max(0, min(1, ff)), 3), "litres": "-" if fl is None else round(fl), "lo": int(bool(cap) and ff < .12),
           "boost": "-" if boost is None else f"{boost:.1f}",
           "abs": int(a["abs"]), "tc": int(a["tc"]), "lim": int(a["limiter"]), "hb": int(a["handbrake"]), "hot": int(a["overheat"]),
           "cur": laptime(race["lap_time_s"]), "last": laptime(race["last_lap_s"]), "best": laptime(race["best_lap_s"])}
    for i, w in enumerate(tires):   # colour = temperature, number = tread left, as on the overlay
        out[f"t{i + 1}"] = ",".join(map(str, tire_rgb(w["tire_c"], w["surface"]) + [round(100 * (1 - (w.get("tire_dmg") or 0)))]))
    out["end"] = out["t"]   # last line, = t: the mod takes the data only when both match (not caught mid-write)
    return "".join(f"{k}={v}\n" for k, v in out.items())


def live_path(w):
    """Where live.txt goes. Linux: RAM (/dev/shm), so ~30 writes a second never reach the SSD; the mod reads it
    through Wine's Z: drive. Windows: the mod's folder, as a temporary file kept in memory (see write_live)."""
    if S.WIN:
        return os.path.join(w, MODS, MOD, "live.txt")
    os.makedirs(SHM, mode=0o700, exist_ok=True)
    st = os.lstat(SHM)                 # /dev/shm is open to every account: only this user's own folder, closed to the others
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise PermissionError(f"{SHM} belongs to another account on this PC")
    if st.st_mode & 0o077:
        os.chmod(SHM, 0o700)
    return os.path.join(SHM, "live.txt")


LIVE_SIZE = 1024   # Windows: live.txt keeps this size (or the next 1024 up), overwritten in place
_live = {"fd": None, "path": None, "size": LIVE_SIZE}
_live_lock = threading.Lock()   # the feed's writes and Remove: Windows can't delete a file MotorHub holds open


def _release_live():
    """Closes MotorHub's handle on live.txt (Windows), so the file can be deleted. Call with _live_lock held."""
    if _live["fd"] is not None:
        os.close(_live["fd"])
        _live["fd"] = _live["path"] = None


def write_live(w, text, in_place=S.WIN):
    """Linux: a new file in RAM (/dev/shm), renamed over the old one. Windows: one file, created as temporary
    (O_SHORT_LIVED: Windows keeps it in its memory cache and writes it to the disk only if memory runs short), kept
    open and overwritten in place at a fixed size, so no new file, rename or size change reaches the disk. A read
    caught mid-write has t= and end= from different writes: the mod skips it."""
    p = live_path(w)
    if not in_place:
        recording.write_text(p, text)
        return
    data = text.encode()
    with _live_lock:
        if _live["path"] != p:
            _release_live()
            if not mod_present(w):   # removed meanwhile: don't make the file again
                return
            _live["fd"] = os.open(p, os.O_RDWR | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0) | getattr(os, "O_SHORT_LIVED", 0))
            _live["path"], _live["size"] = p, LIVE_SIZE
        _live["size"] = max(_live["size"], -(-len(data) // LIVE_SIZE) * LIVE_SIZE)
        os.lseek(_live["fd"], 0, os.SEEK_SET)
        os.write(_live["fd"], data.ljust(_live["size"], b" "))   # spaces: no key=value, the mod reads past them


def feed(st, settings, every=1 / 30):
    """Thread: writes live.txt while the mod is installed (see write_live), ~30 times a second, in RAM; unchanged
    data is not written again. t= lets the mod tell stale data from live data when MotorHub has stopped."""
    w, found_at, last, shown = None, 0.0, None, None
    while True:
        time.sleep(every)
        try:
            if time.monotonic() - found_at > 2:   # the game folder, the mod and the switches: looked up again every 2 s
                conf = settings()
                w = find_game(conf.get("ingame_dir"))
                w = w if w and mod_present(w) else None
                show = conf.get("ingame_show", DEFAULT_SHOW)
                found_at = time.monotonic()
                if w and ((w, show) != shown or not os.path.isfile(os.path.join(w, MODS, MOD, "show.txt"))):   # follows the
                    # switches, and is made again after Remove + Install
                    with _live_lock:
                        if mod_present(w) and write_show(w, show):
                            shown = (w, show)
            if not w:
                with _live_lock:
                    _release_live()
                time.sleep(2)
                continue
            text = live_text(st, show)
            head, _, rest = text.partition("\nt=")
            sec, _, body = rest.partition("\n")
            now = (head, sec.split(".")[0], body.rpartition("end=")[0])
            if now == last:   # same numbers within the same second: not written again
                continue
            write_live(w, text)
            last = now
        except Exception as e:   # a game folder gone, a file in use: opened again next time
            with _live_lock:
                _release_live()
            if last != repr(e):
                S.log(f"in game: live.txt: {e!r}")
                last = repr(e)


# ---- finding the game ----

def steam_roots():
    if S.WIN:
        roots = []
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.append(winreg.QueryValueEx(k, "SteamPath")[0])
        except OSError:
            pass
        return roots + [os.path.expandvars(r"%ProgramFiles(x86)%\Steam")]
    h = os.path.expanduser("~")
    return [os.path.join(h, ".steam", "steam"), os.path.join(h, ".local", "share", "Steam"),
            os.path.join(h, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam")]


def libraries(roots=None):
    """Every Steam library folder: the Steam folders themselves and those in steamapps/libraryfolders.vdf."""
    out = []
    for r in roots if roots is not None else steam_roots():
        out.append(r)
        try:
            with open(os.path.join(r, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
                out += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
        except OSError:
            pass
    return list(dict.fromkeys(out))


def win64(path):
    """The game's Win64 folder from a folder the user gave: Win64 itself, the game folder or anything in between."""
    if not path:
        return None
    path = os.path.expanduser(path.strip().strip('"'))
    for d in (path, os.path.join(path, WIN64), os.path.join(path, "Binaries", "Win64"), os.path.join(path, "Win64")):
        if os.path.isfile(os.path.join(d, EXE)):
            return os.path.abspath(d)
    return None


def find_game(saved=None, roots=None):
    return win64(saved) or next((w for w in (win64(os.path.join(lib, GAME)) for lib in libraries(roots)) if w), None)


RUNNING_REUSE_S = 2.0   # a "running" answer is reused this long: the Mods pages ask every second (Windows: a tasklist each)
_seen_running = 0.0     # time.monotonic() the game was last seen running


def game_running():
    """Whether Motor Town runs. Only "running" is reused (RUNNING_REUSE_S): "not running" is always checked again,
    so nothing is changed in the game folder on an old answer."""
    global _seen_running
    if time.monotonic() - _seen_running < RUNNING_REUSE_S:
        return True
    if S.WIN:
        try:
            out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXE}", "/NH"], capture_output=True, text=True,
                                 creationflags=0x08000000, timeout=5).stdout
            on = EXE.lower() in out.lower()
        except Exception:   # can't tell: say it runs, so no file is changed under a running game (not reused: asked again)
            return True
    else:
        on = bool(pids(EXE))
    if on:
        _seen_running = time.monotonic()
    return on


def pids(text):
    """Linux: pids of processes whose command line has text in it (Wine paths with \\ read as /)."""
    want, out = text.encode(), []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    if want in f.read().replace(b"\\", b"/"):
                        out.append(int(pid))
            except OSError:
                pass
    return out


# ---- what is installed ----

def load_record():
    return recording.read_json(record_path())


def ue4ss_present(w):
    return os.path.isfile(os.path.join(w, "dwmapi.dll")) and os.path.isfile(os.path.join(w, "ue4ss", "UE4SS.dll"))


def mod_present(w):
    return os.path.isfile(os.path.join(w, MODS, MOD, "Scripts", "main.lua"))


def backups():
    root = backup_root()
    names = [n for n in os.listdir(root) if os.path.isfile(os.path.join(root, n, "backup.json"))] if os.path.isdir(root) else []
    names.sort(key=lambda n: os.path.getmtime(os.path.join(root, n, "backup.json")))   # oldest first; names of one second don't sort right
    out = []
    for n in names:
        try:
            with open(os.path.join(root, n, "backup.json"), encoding="utf-8") as f:
                b = json.load(f)
            out.append({"name": n, "made": b.get("made", ""), "mb": round(sum(x["size"] for x in b["files"].values()) / 1e6),
                        "files": len(b["files"]), "first": n == names[0]})
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return out


def status(w, hide, show=DEFAULT_SHOW):
    j = job.state()
    on = bool(w) and mod_present(w)
    return {"dir": w or "", "found": bool(w), "ue4ss": bool(w) and ue4ss_present(w), "mod": on,
            "ours": bool(load_record().get("ue4ss")), "running": game_running(), "job": j, "backups": backups(),
            "hide": hide, "pieces": [{"id": i, "name": n, "default": d} for i, n, _, d in PIECES],
            "show": show, "draw": [{"id": i, "name": n} for i, n in SHOW],
            "launch": LAUNCH, "linux": not S.WIN, "ue4ss_version": UE4SS_VERSION, "ue4ss_mb": UE4SS_MB,
            "backup_dir": backup_root(), "outdated": bool(on and outdated(w))}


# ---- backup ----

def file_sha(path):
    """SHA-256 of a file in hex; "" when it doesn't exist."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
    except FileNotFoundError:
        return ""
    return h.hexdigest()


def _files(w, leave=()):
    """Game files under Win64 (relative paths), without Proton's caches and without the files MotorHub added."""
    out = []
    for root, dirs, names in os.walk(w):
        for n in names:
            rel = os.path.relpath(os.path.join(root, n), w)
            if not n.startswith(SKIP) and rel not in leave:
                out.append(rel)
    return sorted(out)


def game_build(w, key="buildid"):
    """Steam's build id of the game installed at w (from steamapps/appmanifest_<id>.acf), or another of its numbers
    (LastUpdated: when Steam last updated it); "" when unknown."""
    steamapps = w
    for _ in range(5):   # Win64 -> Binaries -> MotorTown -> Motor Town -> common -> steamapps
        steamapps = os.path.dirname(steamapps)
    try:
        with open(os.path.join(steamapps, f"appmanifest_{APP_ID}.acf"), encoding="utf-8") as f:
            m = re.search(rf'"{key}"\s+"(\d+)"', f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def backup(w, step=lambda s: None):
    """Copy of the game's Win64 folder, every file checked against the original. No backup, no install."""
    added = set(load_record().get("added", []))   # MotorHub's own files are not the game's: Remove takes them out
    files = _files(w, added)
    base, n = os.path.join(backup_root(), time.strftime("%Y-%m-%d_%H%M%S")), 1
    while os.path.exists(dst := base + (f"_{n}" if n > 1 else "") + "_before-install"):   # two installs in one second
        n += 1
    os.makedirs(os.path.join(dst, "Win64"))
    out = {}
    try:
        for i, rel in enumerate(files):
            step(f"Backing up the game folder ({i + 1}/{len(files)})")
            src, to = os.path.join(w, rel), os.path.join(dst, "Win64", rel)
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copy2(src, to)
            a = file_sha(src)
            if file_sha(to) != a:
                raise OSError(f"the backup copy of {rel} doesn't match the game's file. Nothing was changed: try Install again.")
            out[rel] = {"size": os.path.getsize(src), "sha256": a}
    except Exception:
        shutil.rmtree(dst, ignore_errors=True)   # no backup.json, so it would never be listed or pruned
        raise
    recording.write_json(os.path.join(dst, "backup.json"), {"game_dir": w, "made": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                            "game_build": game_build(w), "files": out}, indent=1)
    names = [b["name"] for b in backups()]
    for old in names[1:-KEEP]:   # the first (the clean game) and the newest KEEP stay
        shutil.rmtree(os.path.join(backup_root(), old), ignore_errors=True)
    return os.path.basename(dst)


# ---- install / remove / restore ----

def _download(tls=None):
    with urllib.request.urlopen(urllib.request.Request(UE4SS_URL, headers={"User-Agent": "MotorHub"}), timeout=60, context=tls) as r:
        return r.read(64 << 20)


def fetch_ue4ss(tls=None, zip_bytes=None, sha256=UE4SS_SHA256):
    """UE4SS's zip, downloaded (or zip_bytes: tests) and checked against its pinned SHA-256; RuntimeError if it doesn't match."""
    data = zip_bytes if zip_bytes is not None else _download(tls)
    if hashlib.sha256(data).hexdigest() != sha256:
        raise RuntimeError("The UE4SS download doesn't match the expected file. Nothing was changed: try Install again.")
    return data


def inside(root, name, what):
    """Where an archive member lands under root; ValueError for any path that would leave it."""
    name = name.replace("\\", "/")
    to = os.path.realpath(os.path.join(root, *name.split("/")))
    if name.startswith("/") or ":" in name or ".." in name.split("/") or not to.startswith(os.path.realpath(root) + os.sep):
        raise ValueError(f"{what} has a file that would land outside its folder: {name}")
    return to


def zip_members(z, w):
    """Files of the zip and where they go: refuses any that would land outside the Win64 folder."""
    out = []
    for i in z.infolist():
        if i.is_dir():
            continue
        out.append((i, os.path.relpath(inside(w, i.filename, "the UE4SS download"), os.path.realpath(w))))
    return out


def write_hide(w, hide):
    parts = [p for i, _, ps, _ in PIECES if i in hide for p in ps]
    recording.write_text(os.path.join(w, MODS, MOD, "hide.txt"), "".join(q + "\n" for q in parts))


def write_show(w, show):
    """show.txt: the pieces picked under MotorHub's HUD in the game, so the mod knows them while MotorHub isn't running.
    Written whole and renamed into place (False: the mod had it open on Windows; tried again by the feed)."""
    try:
        recording.write_text(os.path.join(w, MODS, MOD, "show.txt"), ",".join(show) + "\n")
        return True
    except OSError:
        return False


def _mods_txt(w, ours, add=True):
    """Switches MotorHub's mods on in UE4SS's mods.txt (and UE4SS's own extra mods off, when MotorHub installed UE4SS);
    add=False only takes it out again."""
    p = os.path.join(w, MODS, "mods.txt")
    try:
        with open(p, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    lines = [l for l in lines if l.split(":")[0].strip() not in OURS]
    if ours:
        lines = [f"{l.split(':')[0].strip()} : 0" if l.split(":")[0].strip() in OFF_MODS else l for l in lines]
    if add:
        at = next((i for i, l in enumerate(lines) if l.startswith("; Built-in keybinds")), len(lines))   # UE4SS: keybinds stay last
        lines[at:at] = [f"{m} : 1" for m in OURS]
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def _ours():
    """(path in the game's Win64 folder, bundled file) for every file of MotorHub's own mods (the HUD and the loader)."""
    for mod in OURS:
        src = S.resource(os.path.join("ingame", mod))
        for root, _, names in os.walk(src):
            for n in names:
                yield os.path.join(MODS, mod, os.path.relpath(os.path.join(root, n), src)), os.path.join(root, n)


def _copy_ours(w, added):
    for rel, src in _ours():
        os.makedirs(os.path.dirname(os.path.join(w, rel)), exist_ok=True)
        added.add(rel)   # before the copy: a file cut short is still ours to remove
        shutil.copy2(src, os.path.join(w, rel))


def outdated(w):
    """MotorHub's mod files in the game folder that differ from this MotorHub's (a newer MotorHub brings newer ones), or
    are missing; empty when the mod isn't installed. Nothing is copied by itself: the player presses Update."""
    if not (w and mod_present(w)):
        return []
    out = []
    for rel, src in _ours():
        try:
            with open(os.path.join(w, rel), "rb") as a, open(src, "rb") as b:
                if a.read() == b.read():
                    continue
        except OSError:
            pass
        out.append(rel)
    return out


def bundle_id():
    """A short fingerprint of this MotorHub's mod files: the page remembers 'Later' per fingerprint, so a newer one asks again."""
    h = hashlib.sha256()
    for rel, src in sorted(_ours()):
        h.update(rel.replace(os.sep, "/").encode() + b"\0")
        with open(src, "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:12]


def closed():
    if game_running():
        raise RuntimeError("Close Motor Town first: its files can't be changed while it runs.")


def update(w, step=lambda s: None):
    """Copies this MotorHub's mod files over the installed ones; UE4SS, the backups and the player's settings
    (hide.txt, show.txt, layout.txt) stay as they are."""
    closed()
    if not mod_present(w):
        raise RuntimeError("MotorHub's mod isn't in the game: press Install.")
    rec = load_record()
    added = set(rec.get("added", []))
    step("Updating MotorHub's mods")
    try:
        _copy_ours(w, added)
        _mods_txt(w, bool(rec.get("ue4ss")))   # a mod that is new in this MotorHub (the loader) is switched on too
    finally:
        if rec:   # Remove takes out files that are new in this version too
            recording.write_json(record_path(), {**rec, "added": sorted(added)}, indent=1)
    return "Updated. Start the game, or restart it if it was open."


def install(w, hide, tls=None, zip_bytes=None, sha256=UE4SS_SHA256, step=lambda s: None):
    closed()
    rec = load_record()
    added = set(rec.get("added", []))
    ours = bool(rec.get("ue4ss"))
    if not ue4ss_present(w):
        for f in ("dwmapi.dll", os.path.join("ue4ss", "UE4SS.dll")):   # the loader, not the folder: Remove leaves UE4SS.log
            if os.path.exists(os.path.join(w, f)) and f not in added:
                raise RuntimeError(f"{f} is already in the game folder, put there by another tool. Remove it there first, then try again.")
    z = None
    if not ue4ss_present(w):   # download and check first: a bad download leaves no backup and no change behind
        step(f"Downloading UE4SS {UE4SS_VERSION} from GitHub")
        z = zipfile.ZipFile(io.BytesIO(fetch_ue4ss(tls, zip_bytes, sha256)))
        members = zip_members(z, w)
    step("Backing up the game folder")
    name = backup(w, step)
    try:   # the record is written even when a copy fails midway: Remove then takes out what got copied
        if z:
            step("Unpacking UE4SS")
            with z:
                for i, rel in members:
                    to = os.path.join(w, rel)
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    added.add(rel)   # before the copy: a file cut short is still ours to remove
                    with z.open(i) as src, open(to, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            ours = True
        step("Adding MotorHub's mods")
        _copy_ours(w, added)
        write_hide(w, hide)
        added.add(os.path.join(MODS, MOD, "hide.txt"))
        if ours:
            added.add(os.path.join(MODS, "mods.txt"))
        _mods_txt(w, ours)
    finally:
        os.makedirs(mod_dir(), exist_ok=True)
        recording.write_json(record_path(), {"game_dir": w, "installed": time.strftime("%Y-%m-%d %H:%M:%S"),
                                             "ue4ss": UE4SS_VERSION if ours else None,
                                             "backup": name, "added": sorted(added)}, indent=1)
    return "Installed. " + ("Add the launch option below in Steam, then start the game." if not S.WIN else "Start the game.")


def remove(w, step=lambda s: None):
    with _live_lock:   # the feed lets go of live.txt and waits until the mod's files are gone
        _release_live()
        return _remove(w, step)


def _remove(w, step):
    closed()
    rec = load_record()
    step("Removing MotorHub's files from the game folder")
    real = os.path.realpath(w) + os.sep
    for rel in rec.get("added", []):
        p = os.path.realpath(os.path.join(w, rel))
        if p.startswith(real) and os.path.isfile(p):
            os.remove(p)
    if not rec.get("ue4ss"):   # UE4SS was there before MotorHub: only take MotorHub's mod out of its list
        for mod in OURS:
            shutil.rmtree(os.path.join(w, MODS, mod), ignore_errors=True)
        if os.path.isfile(os.path.join(w, MODS, "mods.txt")):
            _mods_txt(w, False, add=False)
    # written by feed(), the HUD's edit mode (layout.txt), mods.py (load.txt) and the loader, not by Install
    for mod, f in [(MOD, f) for f in ("live.txt", "live.txt.tmp", "show.txt", "show.txt.tmp", "layout.txt")] + \
            [(LOADER, f) for f in ("load.txt", "load.txt.tmp", "known.txt", "result.txt")]:
        if os.path.isfile(os.path.join(w, MODS, mod, f)):
            os.remove(os.path.join(w, MODS, mod, f))
    built = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(w))), "MotorTown", "Content", "Paks", "MotorHub_P.pak")
    if os.path.isfile(built):   # Game mods' build (mods.py): without the loader its table copies are of no use
        os.remove(built)
    for d in sorted({os.path.dirname(os.path.join(w, r)) for r in rec.get("added", [])}, key=len, reverse=True):
        while os.path.realpath(d).startswith(real) and os.path.isdir(d) and not os.listdir(d):   # folders MotorHub made, now empty
            os.rmdir(d)
            d = os.path.dirname(d)
    if os.path.exists(record_path()):
        os.remove(record_path())
    return "Removed. The game shows its own HUD again" + (" (the Steam launch option can stay or go)." if not S.WIN else ".")


def restore(w, name, step=lambda s: None):
    closed()
    if name not in [b["name"] for b in backups()]:
        raise ValueError(f"The backup {name} isn't there any more: pick another one from the list.")
    src = os.path.join(backup_root(), name)
    with open(os.path.join(src, "backup.json"), encoding="utf-8") as f:
        b = json.load(f)
    files, was, now = b["files"], b.get("game_build", ""), game_build(w)
    if was and now and was != now:   # older program files on a newer game: it would crash or not match servers
        raise RuntimeError("This backup is from an older version of the game (Steam updated it since). Nothing was changed: "
                           "use Remove, then Steam's Verify integrity of game files.")
    missing = [rel for rel in files if not os.path.isfile(os.path.join(src, "Win64", rel))]
    if missing:   # checked before anything is removed: a half-restored game folder is worse than none
        raise RuntimeError(f"The backup {name} is missing {len(missing)} files, such as {missing[0]}. Nothing was changed: pick another backup.")
    for i, rel in enumerate(files):
        step(f"Checking the backup ({i + 1}/{len(files)})")
        if file_sha(os.path.join(src, "Win64", rel)) != files[rel]["sha256"]:
            raise RuntimeError(f"The backup {name} is damaged ({rel} isn't what was saved). Nothing was changed: pick another backup.")
    remove(w, step)
    for i, rel in enumerate(files):
        step(f"Putting back the game files ({i + 1}/{len(files)})")
        to = os.path.join(w, rel)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.copy2(os.path.join(src, "Win64", rel), to)
    return f"Restored the game folder from the backup of {name[:15].replace('_', ' ')}."


def action(body, settings, save, tls=None):
    """POST /api/app do=ingame: cmd status, dir, hide, install, update, remove, restore. settings/save: app's settings.json;
    tls: makes the TLS context for the download (only Install needs one)."""
    cmd = body.get("cmd") or "status"
    if cmd == "dir":
        w = win64(body.get("dir"))
        if not w:
            return {"ok": False, "message": f"No {EXE} in that folder. Pick the game's main folder, or its MotorTown/Binaries/Win64 folder."}
        save(ingame_dir=w)
        settings = {**settings, "ingame_dir": w}
    w = find_game(settings.get("ingame_dir"))
    hide = settings.get("ingame_hide", DEFAULT_HIDE)
    show = settings.get("ingame_show", DEFAULT_SHOW)
    if cmd == "show":   # feed() writes show.txt within 2 s
        show = [i for i in body.get("show") or [] if i in {p[0] for p in SHOW}]
        save(ingame_show=show)
    if cmd == "hide":
        hide = [i for i in body.get("hide") or [] if i in {p[0] for p in PIECES}]
        save(ingame_hide=hide)
        if w and mod_present(w):
            write_hide(w, hide)
    if cmd in ("status", "dir", "hide", "show"):   # install, update, remove, restore run in the background: status() shows their step
        return {"ok": True, **status(w, hide, show)}
    if not w:
        return {"ok": False, "message": "Motor Town's folder wasn't found: enter it above."}
    if cmd == "install":
        return job.try_start(install, w, hide, tls=tls() if callable(tls) else tls)
    if cmd == "update":
        return job.try_start(update, w)
    if cmd == "remove":
        return job.try_start(remove, w)
    if cmd == "restore":
        return job.try_start(restore, w, str(body.get("name") or ""))
    raise ValueError(f"unknown in-game command {cmd!r}")


def seal(text, key):
    """The mod's game.dat: text (Lua) sealed with key (unseal() in main.lua opens it)."""
    m = 2147483647
    def h(v):
        for b in key.encode():
            v = (v * 131 + b) % m
        return v
    s, out = h(1) or 1, bytearray()
    for b in text.encode():
        s = s * 16807 % m
        out.append((b + s) % 256)
    return f"{h(7)}\n{out.hex()}\n"


if __name__ == "__main__":   # developers: the private README says how
    src, k = sys.argv[1:3]
    with open(src, encoding="utf-8") as f, open(os.path.join(S.resource("ingame"), MOD, "game.dat"), "w", newline="\n") as o:
        o.write(seal(f.read(), k))
