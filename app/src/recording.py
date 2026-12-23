"""Save driving sessions to disk and load them back for analysis.

One folder per recording, readable by people (spreadsheet, text editor) and by AI:
    <recordings>/2026-12-06_114500_Fortem/
        session.json   what was recorded: runs, vehicles, wheels, laps, column meanings, a summary per run
        run01.csv      one row per sample (20 per second) of one run; one vehicle per run

Default folder: recordings/ next to the program (motorhub.exe), or ~/.local/share/MotorHub/recordings /
%APPDATA%\\MotorHub\\recordings when that folder is read-only. MT_RECORD_DIR overrides it. Loaded recordings go through the same analysis as live data.
"""
import csv
import functools
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time

import protocol
import store as S

FORMAT = "MotorHub recording v1"
# (csv column, compact sample key, meaning, decimals); time_s is written from the sample's "t"
COLUMNS = [
    ("time_s", "t", "seconds since the recording started (paused time is skipped)", 3),
    ("lap", "lap", "lap number (event race) or attempt number (time attack / autocross); empty outside races", 0),
    ("speed_kmh", "spd", "speed, km/h", 2),
    ("rpm", "rpm", "engine rpm", 0),
    ("max_rpm", "maxrpm", "engine rev limit, rpm", 0),
    ("gear", "gear", "gear: negative = reverse, 0 = neutral", 0),
    ("max_gear", "maxgear", "number of forward gears", 0),
    ("throttle", "thr", "throttle pedal 0..1", 3),
    ("brake", "brk", "brake pedal 0..1", 3),
    ("steering", "str", "steering -1 (left) .. 1 (right)", 3),
    ("handbrake", "hb", "handbrake 0/1", 0),
    ("flags", "f1", "status bits, see flag_bits", 0),
    ("flags2", "f2", "more status bits, see flag_bits", 0),
    ("accel_fwd_ms2", "ax", "acceleration forward (+) / braking (-), m/s^2; divide by 9.81 for g", 3),
    ("accel_right_ms2", "ay", "sideways acceleration, m/s^2 (+ = to the right)", 3),
    ("accel_up_ms2", "az", "vertical acceleration, m/s^2", 3),
    ("yaw_rate_rads", "yaw", "turning rate around the vertical axis, rad/s", 4),
    ("power_kw", "kw", "engine power, kW", 2),
    ("torque_nm", "nm", "engine torque, N*m", 1),
    ("boost_bar", "boost", "turbo boost, bar", 3),
    ("coolant_c", "cool", "coolant temperature, C", 1),
    ("fuel_rate_lph", "fuel_lph", "fuel use, litres per hour", 2),
    ("fuel_l", "fuel", "fuel in the tank, litres (kWh for electric)", 2),
    ("engine_damage", "edmg", "engine damage 0..1", 4),
    ("mass_kg", "mass", "vehicle mass incl. cargo and trailers, kg", 0),
]
POSITION = [("x_m", "world position x, m"), ("y_m", "world position y, m"), ("z_m", "world position z, m")]
# per wheel, written as <wheel label>_<suffix>, e.g. FL_tire_c; index into the compact sample's wheel tuple
WHEEL = [
    ("slip_ratio", "wheel slip ratio (+ spinning, - locking)", 3),
    ("slip_angle_deg", "tire slip angle, degrees", 2),
    ("susp", "suspension travel 0 (fully extended) .. 1 (fully compressed)", 3),
    ("tire_c", "tire temperature, C", 1),
    ("brake_c", "brake temperature, C", 0),
    ("load_n", "vertical load on the tire, N", 0),
    ("contact", "tire touching the ground 0/1", 0),
    ("tire_damage", "tire wear/damage 0..1", 4),
]
INTS = {"lap", "rpm", "max_rpm", "gear", "max_gear", "handbrake", "flags", "flags2", "mass_kg"}


def app_dir():
    """The folder the program lives in: next to motorhub.exe / motorhub, or the project folder (above app/src/)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# how to run this program again with other arguments: the built app is one executable
SELF = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.join(app_dir(), "motorhub.pyw")]
FOLDER = "MotorHub"     # every file the app writes lives in this folder
@functools.cache
def data_dir():
    """The MotorHub folder next to the program: settings.json, layouts.json, recordings/, dashboards/, logs/.
    So the whole app is one portable folder. Falls back to a per-user MotorHub folder when the program's
    folder is read-only (e.g. Program Files)."""
    d = os.path.join(app_dir(), FOLDER)
    try:   # really write: on Windows os.access ignores folder permissions (Program Files says "writable")
        os.makedirs(d, exist_ok=True)
        tempfile.TemporaryFile(dir=d).close()
    except OSError:
        return user_dir()
    return d


def user_dir():
    if S.WIN:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "MotorHub")


def default_dir():
    return os.environ.get("MT_RECORD_DIR") or os.path.join(data_dir(), "recordings")


def read_json(path, default=None):
    """A JSON file's content; default ({} if None) when it is missing or can't be read. utf-8-sig: a BOM is fine too."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if default is None else default


def read_kept(path):
    """A JSON file only the user has (settings, dashboards, chats): {} when there is none yet, and when it is broken; then
    a copy stays as <file>.bad, since the next save writes over it. OSError when it is there but can't be read just now
    (locked, no permission): the caller must not save then, that would wipe it."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        name = os.path.basename(path)
        if not os.path.exists(path + ".bad"):   # the first broken one is kept
            try:
                shutil.copyfile(path, path + ".bad")
                S.log(f"{name} can't be read ({e}): copied to {name}.bad")
            except OSError as e2:
                S.log(f"{name} can't be read ({e}) nor copied: {e2}")
        return {}


def write_json(path, doc, **kw):
    """Write a JSON file in one go: a temp file of this thread first, then swapped in, so a crash or a save
    at the same time (another thread, the overlay process) never leaves half a file."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)   # data_dir() made MotorHub's folder once: it may be gone since
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, **kw)
    os.replace(tmp, path)


_text_lock = threading.Lock()   # one <file>.tmp name (Remove deletes it by name): two threads must not share it at once


def write_text(path, text):
    """A text file written whole and renamed into place, so a reader never sees half of it."""
    with _text_lock:
        with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(path + ".tmp", path)


SETTINGS = "settings.json"   # the app's settings (Settings page, window and HUD places, mods), next to layouts.json
settings_lock = threading.RLock()   # settings.json: one read or write at a time in this process (app.listen holds it around its save)


def _settings():
    d = read_kept(os.path.join(data_dir(), SETTINGS))
    return d if isinstance(d, dict) else {}


def load_settings():
    with settings_lock:   # Windows can't swap the file in while it is open here
        try:
            return _settings()
        except OSError as e:
            S.log(f"settings.json can't be read just now: {e}")
            return {}


def save_settings(**kw):
    """Changes some settings and keeps the rest: OSError when the rest can't be read. Saves can come at once from several
    threads (window events) and from the Linux overlay process, so each has its own temp file and the read and write go together."""
    with settings_lock:
        write_json(os.path.join(data_dir(), SETTINGS), {**_settings(), **kw}, indent=1)


def _num(v, d):
    return "" if v is None else (int(round(v)) if d == 0 else round(v, d))


class Recorder:
    """Writes samples as they arrive. Store.ingest calls write() under the store lock."""

    def __init__(self, store, root=None):
        self.store, self.root = store, root or default_dir()
        p = store.latest or {}
        tag = re.sub(r"[^A-Za-z0-9_-]+", "-", p.get("vehicle_key") or "")[:40]
        base, n = time.strftime("%Y-%m-%d_%H%M%S") + (f"_{tag}" if tag else ""), 1
        while True:
            self.name = base + (f"_{n}" if n > 1 else "")
            self.dir = os.path.join(self.root, self.name)
            try:
                os.makedirs(self.dir)
                break
            except FileExistsError:   # another recording started in the same second (Record, Stop, Record; Claude's connector)
                n += 1
        self.started, self.wall0 = time.strftime("%Y-%m-%d %H:%M:%S"), time.time()
        self.t0 = None
        self.size = 0           # bytes, last known (info() keeps it when the folder is gone)
        self.files = {}          # run id -> [file, csv writer, samples]
        self.runs = {}           # run id -> run dict (as the store has it)
        self.lap_start = len(store.laps)
        self.write_session()
        S.log("recording to", self.dir)

    def write(self, run, s, p):
        if self.t0 is None:
            self.t0 = s["t"]
        f = self.files.get(run["id"])
        if f is None:
            labels = run["layout"]["labels"]
            fh = open(os.path.join(self.dir, f"run{run['id']:02d}.csv"), "x", newline="", encoding="utf-8", buffering=1)   # line by line: survives a kill
            w = csv.writer(fh)
            w.writerow([c[0] for c in COLUMNS] + [c[0] for c in POSITION] +
                       [f"{lab}_{c[0]}" for lab in labels for c in WHEEL])
            f = self.files[run["id"]] = [fh, w, 0]
            self.runs[run["id"]] = run
            self.write_session()
        row = [_num(s["t"] - self.t0 if k == "t" else s[k], d) for _, k, _, d in COLUMNS]
        row += [round(c / 100, 2) for c in p["position_cm"]]
        row += [_num(x[i], WHEEL[i][2]) for x in s["w"] for i in range(len(WHEEL))]
        f[1].writerow(row)
        f[2] += 1

    def info(self):
        try:
            self.size = sum(os.path.getsize(os.path.join(self.dir, n)) for n in os.listdir(self.dir))
        except OSError:          # folder removed while recording: keep the last size, polled at 10 Hz
            pass
        return {"name": self.name, "folder": self.dir, "seconds": round(time.time() - self.wall0),
                "size_mb": round(self.size / 1e6, 2), "samples": sum(f[2] for f in self.files.values())}

    def write_session(self, ended=None, summaries=None):
        laps = [l for l in self.store.laps[self.lap_start:] if l["run"] in self.runs]
        doc = {
            "format": FORMAT,
            "about": "Motor Town telemetry recorded by MotorHub. One CSV per run (a run = one vehicle and setup, "
                     "named by the driver with a label and notes). 20 rows per second; paused time is not recorded.",
            "started": self.started, "ended": ended,
            "game_protocol": ".".join(map(str, (self.store.latest or {}).get("version", ()))) or None,
            "runs": [{
                "id": run["id"], "file": f"run{run['id']:02d}.csv", "label": run["label"], "notes": run["notes"],
                "vehicle_name": run["vehicle_name"], "vehicle_key": run["vehicle_key"],
                "samples": self.files[run["id"]][2] if run["id"] in self.files else 0,
                "wheels": [{"label": lab, "forward_m": round(f, 2), "right_m": round(r, 2)}
                           for lab, (f, r) in zip(run["layout"]["labels"], run["wheel_pos"])],
                **({"summary": summaries[run["id"]]} if summaries and run["id"] in summaries else {}),
            } for run in self.runs.values()],
            "laps": laps,
            "columns": {**{c[0]: c[2] for c in COLUMNS}, **dict(POSITION),
                        **{f"<wheel>_{c[0]}": c[1] for c in WHEEL}},
            "flag_bits": {"flags": {hex(k): v for k, v in protocol.FLAGS.items()},
                          "flags2": {hex(k): v for k, v in protocol.FLAGS2.items()}},
        }
        write_json(os.path.join(self.dir, "session.json"), doc, indent=2)

    def close(self):
        """Called by Store.stop_recording with the store lock released."""
        for f in self.files.values():
            f[0].close()
        summaries = {}
        rec = load(self.dir)
        for run in rec.runs:
            data, info = rec.select(run=run["id"])
            if data:
                a = S.analyze(data, info)
                a.get("engine", {}).pop("full_throttle_power_curve_rpm_kw_nm", None)
                summaries[run["id"]] = a
        self.write_session(ended=time.strftime("%Y-%m-%d %H:%M:%S"), summaries=summaries)
        _cache.pop(self.dir, None)
        S.log("recording saved:", self.dir)
        return self.info()


# ---------------- reading back ----------------

_cache = {}
_cache_lock = threading.Lock()


def read_session(d):
    """A recording folder's session.json, checked: recordings are shared, so it can be damaged or made to do harm. ValueError
    when it isn't one. Run ids are whole numbers and a run's file is a name in this folder; other laps are left out."""
    try:
        with open(os.path.join(d, "session.json"), encoding="utf-8") as f:
            doc = json.load(f)
        for r in doc["runs"]:
            if type(r["id"]) is not int or type(r["samples"]) is not int or not 0 <= r["samples"] < 1e9 \
                    or os.path.basename(r["file"]) != r["file"] or ":" in r["file"]:
                raise ValueError("a run with a bad id, sample count or file name")
            r.update({k: str(r[k]) for k in ("label", "notes", "vehicle_name", "vehicle_key")})
            for w in r["wheels"]:
                if not ("label" in w and abs(w["forward_m"]) < 1e6 and abs(w["right_m"]) < 1e6):   # NaN fails it too
                    raise ValueError("a wheel without a label or a place")
        doc.update({k: str(doc[k]) if doc.get(k) else None for k in ("started", "ended")})
        doc["laps"] = [x for x in doc.get("laps") or [] if isinstance(x, dict) and type(x.get("run")) is int and type(x.get("lap")) is int
                       and isinstance(x.get("time_s"), (int, float)) and abs(x["time_s"]) < 1e9]
    except (AttributeError, KeyError, TypeError, RecursionError) as e:
        raise ValueError(f"not a recording: {e!r}") from None
    return doc


def list_all(root=None):
    root = root or default_dir()
    out = []
    for name in sorted(os.listdir(root), reverse=True) if os.path.isdir(root) else []:
        d = os.path.join(root, name)
        try:
            doc = read_session(d)
            size = sum(os.path.getsize(os.path.join(d, n)) for n in os.listdir(d))
        except (OSError, ValueError):   # not a recording, or damaged: the others still list
            continue
        out.append({"name": name, "started": doc["started"], "ended": doc["ended"], "size_mb": round(size / 1e6, 2),
                    "runs": [{"id": r["id"], "label": r["label"], "notes": r["notes"], "vehicle": r["vehicle_name"],
                              "seconds": round(r["samples"] * S.KEEP_INTERVAL_S)} for r in doc["runs"]],
                    "laps": doc["laps"]})
    return out


def path_of(name, root=None):
    """Folder of a recording by name; only names directly inside the recordings folder."""
    if not name or os.path.basename(name) != name or name.startswith("."):
        raise ValueError("bad recording name")
    d = os.path.join(root or default_dir(), name)
    if not os.path.isfile(os.path.join(d, "session.json")):
        raise ValueError(f"no recording named {name}")
    return d


def load(d):
    """A Store holding a recording's samples, runs and laps, so select/run_list/analyze work on it."""
    stamp = max(os.path.getmtime(os.path.join(d, n)) for n in os.listdir(d))
    with _cache_lock:
        hit = _cache.get(d)
        if hit and hit[0] == stamp:
            return hit[1]
    doc = read_session(d)
    st = S.Store(history_s=10 ** 8)
    st.laps = doc["laps"]
    for r in doc["runs"]:
        wheels = [{"local_forward_m": w["forward_m"], "local_right_m": w["right_m"]} for w in r["wheels"]]
        labels = [w["label"] for w in r["wheels"]]
        st.runs.append({"id": r["id"], "label": r["label"], "notes": r["notes"], "vehicle_key": r["vehicle_key"],
                        "vehicle_name": r["vehicle_name"], "layout": S.make_layout(wheels),
                        "wheel_pos": [(w["forward_m"], w["right_m"]) for w in r["wheels"]],
                        "started_at": doc["started"] or ""})
        try:
            fh = open(os.path.join(d, r["file"]), newline="", encoding="utf-8")
        except OSError:
            continue
        with fh:
            for row in csv.DictReader(fh):
                try:
                    s = {k: (int(row[c]) if c in INTS else float(row[c])) if row[c] != "" else None
                         for c, k, _, _ in COLUMNS}
                    s["w"] = [tuple(int(row[f"{lab}_{c}"]) if c == "contact" else float(row[f"{lab}_{c}"])
                                    for c, _, _ in WHEEL) for lab in labels]
                except (KeyError, ValueError, TypeError):
                    continue                     # a half-written last line while recording
                s["run"] = r["id"]
                st.samples.append(s)
    st.samples = type(st.samples)(sorted(st.samples, key=lambda s: s["t"]), maxlen=st.samples.maxlen)
    with _cache_lock:   # the newest two (Compare needs two): an hour of samples is ~180 MB
        _cache.pop(d, None)
        while len(_cache) >= 2:
            _cache.pop(next(iter(_cache)))
        _cache[d] = (stamp, st)
    return st
