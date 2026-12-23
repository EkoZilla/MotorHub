"""Live telemetry store + analysis for the Motor Town connector.

Receiver thread -> Store.ingest() -> downsampled ring buffer -> analyze().
Nothing here prints to stdout (the MCP stdio transport owns it); log to stderr.
"""
import atexit
import errno
import math
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
from collections import deque

import protocol

try:
    from _version import VERSION    # "0.2.0": written by app/build.py from the release tag, only into the built app
except ImportError:
    VERSION = "dev"                 # running from source, or a build without a tag
KEEP_INTERVAL_S = 0.045      # ~20 Hz kept out of 60 Hz received
MAX_DT = 0.25                # cap per-sample time weight so gaps don't inflate fractions
G = 9.81


_log_file = None             # MotorHub/logs/<start>_<mode>.log once start_log() ran
_log_lock = threading.RLock()   # R: a signal's log() can land in the middle of the main thread's own


def log(*a):
    line = " ".join(str(x) for x in a)
    try:
        print(line, file=sys.stderr, flush=True)
    except (OSError, ValueError, AttributeError, RuntimeError):   # windowed Windows app: no console; a signal's line inside another
        pass
    if _log_file:
        with _log_lock:
            try:
                _log_file.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
                _log_file.flush()
            except (OSError, ValueError, RuntimeError):
                pass


_close = {"why": None, "said": False}


def closing(why):
    """Why MotorHub is closing ("Quit", "window closed", "signal", "error", ...): the first reason given counts."""
    if not _close["why"]:
        _close["why"] = why


def log_closed():
    """The log's last line, once: "closed: <why>". Runs at exit (atexit) and before Quit's os._exit, which skips
    atexit; a log without it ended in a crash or a hard kill."""
    if not _close["said"]:
        _close["said"] = True
        log("closed:", _close["why"] or "exit")


def on_signal(sig, frame):
    """SIGTERM or SIGINT where Python's handlers run (not in the Linux app window's gtk_main: app.gtk_signals)."""
    log(f"{signal.Signals(sig).name}: closing")
    closing("signal")
    if sig == signal.SIGINT:
        raise KeyboardInterrupt
    sys.exit(0)


def start_log(mode, keep=20):
    """Log to MotorHub/logs/<date_time>_<mode>.log: what the app logs, uncaught errors (any thread) and hard
    crashes (faulthandler, e.g. inside the window libraries). Keeps the newest `keep` files."""
    global _log_file
    import faulthandler
    import recording
    d = os.path.join(recording.data_dir(), "logs")
    try:
        os.makedirs(d, exist_ok=True)
        for f in sorted(f for f in os.listdir(d) if f.endswith(".log"))[:-(keep - 1) or None]:
            try:
                os.remove(os.path.join(d, f))
            except OSError:          # Windows: still open in another MotorHub (e.g. Claude's connector)
                pass
        _log_file = open(os.path.join(d, time.strftime("%Y-%m-%d_%H%M%S") + f"_{mode}.log"), "a", encoding="utf-8")
    except OSError as e:
        log("no log file:", e)
        return None
    faulthandler.enable(_log_file)

    def crash(t, v, tb):
        if not issubclass(t, KeyboardInterrupt):
            log("CRASH:", "".join(traceback.format_exception(t, v, tb)).rstrip())

    def main_crash(t, v, tb):   # uncaught in the main thread: the program ends
        closing("Ctrl+C" if issubclass(t, KeyboardInterrupt) else "error")
        crash(t, v, tb)
    sys.excepthook = main_crash
    threading.excepthook = lambda a: crash(a.exc_type, a.exc_value, a.exc_traceback)
    atexit.register(log_closed)   # registered first, so it runs last: after the recording is finished and cleanup
    log(f"MotorHub {VERSION} ({mode}) on {platform.platform()}, Python {platform.python_version()}")
    return _log_file.name


def resource(name):
    """Path of a bundled data file (dashboard.html, TUNING_GUIDE.md), from source or a PyInstaller build."""
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


# ---- programs MotorHub starts (test data, Claude, the HUD, SteamCMD) ----

WIN = sys.platform == "win32"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WIN else 0
TERMINALS = (["konsole", "--nofork", "-e"], ["xterm", "-e"], ["gnome-terminal", "--wait", "--"])


def running(proc):
    return proc is not None and proc.poll() is None


def kill(proc):
    """Ends a program MotorHub started, with what it started (Linux: its process group; Windows: its process tree)."""
    if not running(proc):
        return
    if WIN:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, 15)
        except ProcessLookupError:
            pass


def terminal_cmd(cmd, keep=False, term=None):
    """The command that runs cmd in a new terminal window, or None (Linux) when no terminal program is there.
    keep: the window stays open at the end, so an error can be read. Windows: a string; cmd /s strips only the outer
    quotes, so each quoted argument stays whole, an & in a path (the account name) too."""
    if WIN:
        q = lambda a: a if re.fullmatch(r"[\w+\-.:/\\=]+", a) else f'"{a}"'
        return f'cmd /s /{"k" if keep else "c"} "' + " ".join(map(q, cmd)) + '"'
    term = term or next((t for t in TERMINALS if shutil.which(t[0])), None)
    if not term:
        return None
    return term + (["sh", "-c", '"$@"; echo; read -p "Press Enter to close this window. " _', "sh"] if keep else []) + cmd


def open_terminal(cmd, keep=False):
    """Runs cmd in a new terminal window: its Popen, or the message to show when there is no terminal program."""
    line = terminal_cmd(cmd, keep)
    if line is None:
        return (f"No terminal found: install one of {', '.join(t[0] for t in TERMINALS)}, "
                f"or run this in a terminal yourself: {subprocess.list2cmdline(cmd)}")
    if WIN:
        return subprocess.Popen(line, creationflags=subprocess.CREATE_NEW_CONSOLE)
    return subprocess.Popen(line, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            start_new_session=True)


def from_env(bind=None):
    """Store + running UDP receiver, configured by MT_PORT, MT_BIND (wins over `bind`), MT_FORWARD, MT_HISTORY_S, MT_RECORD_DIR."""
    st = Store(history_s=int(os.environ.get("MT_HISTORY_S", "1200")), record_dir=os.environ.get("MT_RECORD_DIR") or None)
    st.receiver = Receiver(st, bind=os.environ.get("MT_BIND") or bind or "127.0.0.1", port=int(os.environ.get("MT_PORT", "33330")),
                           forward=os.environ.get("MT_FORWARD") or None)
    st.receiver.start()
    atexit.register(st.stop_recording)            # finish session.json on a normal exit
    if threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGTERM"):
        for sig in (signal.SIGTERM, signal.SIGINT):   # killed politely or Ctrl+C -> normal exit, recording finished
            signal.signal(sig, on_signal)
    return st


def r(x, n=2):
    return None if x is None else round(x, n)


def mean(v):
    return sum(v) / len(v) if v else None


def pstdev(v):
    """Population standard deviation in floats (statistics.pstdev works in exact fractions: ~4x slower, same rounded result)."""
    m = math.fsum(v) / len(v)
    return math.sqrt(math.fsum((x - m) ** 2 for x in v) / len(v))


class Job(dict):
    """A task that runs in the background while the page polls its state: busy, step, error, plus the given fields.
    A dict, so status() hands it to the page as it is; reads and writes go through lock (an RLock: callers may hold it)."""

    def __init__(self, name, thread=None, lock=None, **fields):
        super().__init__(busy=False, step="", error="", **fields)
        self.name, self.thread, self.fields = name, thread or name, fields
        self.lock = lock or threading.RLock()

    def set(self, **kw):
        with self.lock:
            self.update(kw)

    def state(self):
        with self.lock:
            return dict(self)

    def start(self, work, what="", **reset):
        """begin() + run(): False (nothing started) while one runs."""
        if not self.begin(**reset):
            return False
        self.run(work, what)
        return True

    def try_start(self, fn, *args, **kw):
        """For a page's button: runs fn(*args, step=..., **kw) in the background. {"ok": True}, or why not."""
        if not self.start(lambda step: fn(*args, step=step, **kw), fn.__name__):
            return {"ok": False, "message": "Already working on it: wait until it is done."}
        return {"ok": True}

    def begin(self, **reset):
        """Marks the job busy; False while one runs. reset: fields set now, after the given ones' defaults."""
        with self.lock:
            if self["busy"]:
                return False
            self.update(busy=True, step="Starting", error="", **{**self.fields, **reset})
            return True

    def run(self, work, what=""):
        """Runs work(step) in a thread (after begin()); its result is the done message where the job has a done field."""
        def run():
            try:
                msg = work(lambda s: self.set(step=s))
                self.set(busy=False, step="", **({"done": msg} if "done" in self else {}))
            except Exception as e:
                log(f"{self.name}: {what or getattr(work, '__name__', 'job')} failed: {e!r}")
                self.set(busy=False, step="", error=str(e))
        threading.Thread(target=run, daemon=True, name=self.thread).start()


class Store:
    def __init__(self, history_s=1200, record_dir=None):
        self.lock = threading.RLock()
        self.samples = deque(maxlen=int(history_s / KEEP_INTERVAL_S))
        self.latest = None
        self.last_rx = None           # time.monotonic() of last valid packet
        self.paused = False
        self.rx_count = 0
        self.bad_count = 0
        self.last_error = None
        self.runs = []                # dicts: id, label, notes, vehicle_key, vehicle_name, layout, t0
        self.laps = []                # completed lap / attempt records
        self._last_kept_t = None
        self._cur_run = None
        self._lap_max = 0.0
        self._attempt = 0
        self._last_elapsed = None
        self._finished = False
        self._cur_lap_key = None
        self.record_dir = record_dir    # None = recording.default_dir()
        self.rec = None                 # recording.Recorder while recording
        self.news = threading.Condition()   # notified after every packet: the dashboard's push stream waits on it

    # ---------------- ingest ----------------
    def ingest(self, data: bytes):
        self._ingest(data)
        with self.news:
            self.news.notify_all()

    def _ingest(self, data: bytes):
        try:
            p = protocol.decode(data)
        except protocol.DecodeError as e:
            with self.lock:
                self.bad_count += 1
                self.last_error = str(e)
            return
        with self.lock:
            self.rx_count += 1
            self.last_rx = time.monotonic()
            self.latest = p
            self.paused = bool(p["flags"] & 0x01)
            if "wheels" not in p:
                self.last_error = "v1.0 packet: no wheel/engine data, upgrade game"
                return
            if self.paused:
                return
            ws = p["wheels"]   # a car still spawning sends every wheel at 0,0: its run would get a layout with no sides
            if ws and all(abs(w["local_forward_m"]) < 0.01 and abs(w["local_right_m"]) < 0.01 for w in ws):
                return
            t = p["timestamp_us"] / 1e6
            if self._last_kept_t is not None and t < self._last_kept_t:
                if t > self._last_kept_t - 1.0:   # packets that swapped places on the way (Wi-Fi): the older one is dropped
                    return
                self._new_run(p, "auto: clock went backwards")
            run = self._ensure_run(p)
            lap = self._track_laps(p, run["id"])   # every packet: a lap ends at its packet, not at the next kept sample
            if self._last_kept_t is not None and 0 <= t - self._last_kept_t < KEEP_INTERVAL_S:
                return
            self._last_kept_t = t
            s = self._compact(p, t, run["id"])
            s["lap"] = lap
            self.samples.append(s)
            if self.rec:
                try:
                    self.rec.write(run, s, p)
                except OSError as e:     # disk full, folder removed: stop recording, keep receiving
                    self.last_error = f"recording stopped: {e}"
                    log(self.last_error)
                    rec, self.rec = self.rec, None
                    for f in rec.files.values():
                        try:
                            f[0].close()
                        except OSError:
                            pass
                    try:                 # ended, so it lists as a finished recording (no summaries: the disk may be full)
                        rec.write_session(ended=time.strftime("%Y-%m-%d %H:%M:%S"))
                    except OSError:
                        pass

    def _ensure_run(self, p):
        key = p.get("vehicle_key") or str(p["vehicle_class_hash"])
        if self._cur_run is None or self._cur_run["vehicle_key"] != key:
            self._new_run(p, "auto: vehicle changed" if self._cur_run else "auto: first sample")
        return self._cur_run

    def _new_run(self, p, label, notes=""):
        key = p.get("vehicle_key") or str(p["vehicle_class_hash"])
        run = {
            "id": len(self.runs) + 1, "label": label, "notes": notes,
            "vehicle_key": key, "vehicle_name": p.get("vehicle_name_en", ""),
            "layout": make_layout(p.get("wheels", [])),
            "wheel_pos": [(w["local_forward_m"], w["local_right_m"]) for w in p.get("wheels", [])],
            "started_at": time.strftime("%H:%M:%S"),
        }
        self.runs.append(run)
        self._cur_run = run
        self._attempt = 0
        self._last_elapsed = None
        self._lap_max = 0.0
        self._cur_lap_key = None
        return run

    def mark_run(self, label, notes=""):
        with self.lock:
            if self.latest is None:
                raise RuntimeError("no telemetry received yet")
            return self._new_run(self.latest, label, notes)["id"]

    @staticmethod
    def _compact(p, t, run_id):
        a = p["acceleration_local_cm_s2"]
        w = [(x["slip_ratio"], x["slip_angle_deg"], x["suspension_ratio"], x["tire_temp_c"],
              x["brake_temp_c"], x["vertical_load_n"], x["contact"], x["tire_damage"])
             for x in p["wheels"]]
        return {
            "t": t, "run": run_id, "lap": None,
            "spd": p["speed_kmh"], "rpm": p["engine_rpm"], "maxrpm": p["engine_max_rpm"],
            "gear": p["current_gear"], "maxgear": p["max_forward_gear"],
            "thr": p["throttle"], "brk": p["brake"], "str": p["steering"], "hb": p["handbrake"],
            "f1": p["flags"], "f2": p["flags2"],
            "ax": a[0] / 100.0, "ay": a[1] / 100.0, "az": a[2] / 100.0,
            "yaw": p["angular_velocity_local_rad_s"][2],
            "kw": p["engine_power_kw"], "nm": p["engine_torque_nm"], "boost": p["boost_bar"],
            "cool": p["coolant_temp_c"], "fuel_lph": p["fuel_rate_lph"],
            "fuel": p["fuel_amount"], "edmg": p["engine_damage"],
            "mass": p["combination_gross_weight_kg"] if "combination_gross_weight_kg" in p
            else p["gross_weight_kg"],
            "w": w,
        }

    def _track_laps(self, p, run_id):
        """Records laps and attempts as they end; returns the sample's lap (None outside races)."""
        src = p["race_source"]
        if src == 0:
            self._last_elapsed = None
            self._finished = False
            self._cur_lap_key = None
            return None
        if src == 1:
            key = p["lap_number"]
            if self._cur_lap_key is None:
                self._cur_lap_key = key
            if key > self._cur_lap_key:
                self._record_lap(run_id, self._cur_lap_key, self._game_lap(p), "event race lap")
                self._lap_max = 0.0
                self._cur_lap_key = key
            self._lap_max = max(self._lap_max, p["lap_time_s"])
            fin = bool(p["flags2"] & 0x08000)
            if fin and not self._finished:
                self._record_lap(run_id, key, self._game_lap(p), "event race final lap")
            self._finished = fin
            return key
        else:
            el = p["race_elapsed_s"]
            if self._last_elapsed is not None and el + 1.0 < self._last_elapsed:
                self._record_lap(run_id, self._attempt, self._last_elapsed, "attempt")
                self._attempt += 1
            self._last_elapsed = el
            return self._attempt

    def _game_lap(self, p):
        """The game's own time for the lap that just ended (what Last shows), else the last lap clock seen. The game's
        is used only when the two agree to 0.1 s, so a last_lap_s still holding the lap before is never taken."""
        g = p.get("last_lap_s") or 0
        return g if abs(g - self._lap_max) < 0.1 else self._lap_max

    def _record_lap(self, run_id, key, secs, kind):
        if secs and secs > 1:
            self.laps.append({"run": run_id, "lap": key, "time_s": r(secs, 3), "kind": kind})

    # ---------------- recording to disk ----------------
    def start_recording(self):
        import recording
        with self.lock:
            if self.rec is None:
                self.rec = recording.Recorder(self, self.record_dir)
            return self.rec.info()

    def stop_recording(self):
        with self.lock:
            rec, self.rec = self.rec, None
        return rec.close() if rec else None

    def recording_status(self):
        with self.lock:
            return self.rec.info() if self.rec else None

    # ---------------- queries ----------------
    def status(self):
        with self.lock:
            age = None if self.last_rx is None else time.monotonic() - self.last_rx
            p = self.latest or {}
            return {
                "receiving": age is not None and age < 2.0,
                "seconds_since_last_packet": r(age, 1),
                "paused": self.paused,
                "packets_ok": self.rx_count, "packets_rejected": self.bad_count,
                "last_error": self.last_error,
                "protocol": ".".join(map(str, p.get("version", ()))) or None,
                "vehicle": p.get("vehicle_name_en"),
                "stored_samples": len(self.samples),
                "current_run": self._cur_run["id"] if self._cur_run else None,
                "recording": self.rec.info() if self.rec else None,
            }

    def snapshot(self):
        with self.lock:
            p = self.latest
            if p is None:
                return {"error": "no packets received yet"}
            lay = self._layout()
            wheels = {}
            for i, w in enumerate(p.get("wheels", [])):
                wheels[lay["labels"][i]] = {
                    "tire_c": r(w["tire_temp_c"], 1), "brake_c": r(w["brake_temp_c"], 0),
                    "slip_ratio": r(w["slip_ratio"], 3), "slip_deg": r(w["slip_angle_deg"], 2),
                    "susp": r(w["suspension_ratio"], 2), "load_n": r(w["vertical_load_n"], 0),
                    "surface": w["surface"], "contact": w["contact"],
                    "tire_dmg": r(w["tire_damage"], 3),
                    "fwd": r(w["local_forward_m"], 2), "right": r(w["local_right_m"], 2)}
            return {
                "vehicle": p.get("vehicle_name_en"), "paused": self.paused,
                "speed_kmh": r(p["speed_kmh"], 1), "rpm": r(p["engine_rpm"], 0),
                "max_rpm": r(p["engine_max_rpm"], 0), "gear": p["current_gear"],
                "throttle": r(p["throttle"]), "brake": r(p["brake"]), "steer": r(p["steering"]),
                "power_kw": r(p.get("engine_power_kw"), 1), "torque_nm": r(p.get("engine_torque_nm"), 1),
                "boost_bar": r(p.get("boost_bar"), 2), "coolant_c": r(p.get("coolant_temp_c"), 1),
                "fuel_l": r(p.get("fuel_amount"), 1), "fuel_lph": r(p.get("fuel_rate_lph"), 1),
                "lat_g": r(p["acceleration_local_cm_s2"][1] / 100 / G, 2),
                "long_g": r(p["acceleration_local_cm_s2"][0] / 100 / G, 2),
                "mass_kg": r(p.get("combination_gross_weight_kg", p.get("gross_weight_kg")), 0),
                "trailers": p.get("trailer_count"), "wheels": wheels,
                "fuel_cap_l": r(p.get("fuel_capacity"), 1),
                "road_limit_kmh": r(p.get("road_speed_limit_kmh"), 0),
                "aids": {"abs": bool(p["flags"] & 0x10), "tc": bool(p["flags"] & 0x20),
                         "limiter": bool(p.get("flags2", 0) & 0x10),
                         "overheat": bool(p.get("flags2", 0) & 0x04),
                         "handbrake": bool(p["handbrake"]),
                         "shifting": bool(p.get("flags2", 0) & 0x20)},
                "race": {"source": p.get("race_source"), "lap": p.get("lap_number"),
                         "lap_time_s": r(p.get("lap_time_s"), 3), "last_lap_s": r(p.get("last_lap_s"), 3),
                         "best_lap_s": r(p.get("best_lap_s"), 3)},
            }

    def _layout(self):
        """The latest packet's wheel layout: the run's, unless the vehicle changed since (while paused, or between kept
        samples). Call with the lock held."""
        ws = self.latest.get("wheels", [])
        lay = self._cur_run and self._cur_run["layout"]
        return lay if lay and len(lay["labels"]) == len(ws) else make_layout(ws)

    def full(self):
        """Every decoded field of the latest packet, plus readable enum/flag names."""
        with self.lock:
            p = self.latest
            labels = p and self._layout()["labels"]
        if p is None:
            return {"error": "no packets received yet"}
        o = _jsonable(p)
        o["flag_names"] = protocol.flag_names(p["flags"], protocol.FLAGS)
        if "flags2" in p:
            o["flag2_names"] = protocol.flag_names(p["flags2"], protocol.FLAGS2)
            o["enum_names"] = {k: protocol.enum_name(k, p[k]) for k in protocol.ENUMS}
            o["wheels"] = [dict(w, label=labels[i],
                                surface_name=protocol.enum_name("surface", w["surface"]))
                           for i, w in enumerate(p["wheels"])]
            ax = p["acceleration_local_cm_s2"]
            o["derived"] = {
                "lat_g": r(ax[1] / 100 / G, 3), "long_g": r(ax[0] / 100 / G, 3),
                "vert_g": r(ax[2] / 100 / G, 3),
                "heading_deg": r(_yaw_deg(p["rotation_xyzw"]), 1),
                "fuel_l_per_100km": r(100 * p["fuel_rate_lph"] / p["speed_kmh"], 2)
                if p["speed_kmh"] > 5 else None,
                "total_cargo_kg": r(p["cargo_weight_kg"] + p.get("trailers_cargo_weight_kg", 0), 0),
                "over_road_limit_kmh": r(p["speed_kmh"] - p["road_speed_limit_kmh"], 1)
                if p["road_speed_limit_kmh"] > 0 else None,
            }
        return o

    def select(self, seconds=None, run=None, lap=None):
        with self.lock:
            data = list(self.samples)
            runs = {x["id"]: x for x in self.runs}
        if not data:
            return [], None
        if run is not None:
            data = [s for s in data if s["run"] == run]
        elif seconds is not None:   # the newest vehicle only: another one's wheels and engine would mix into it
            cut, key = data[-1]["t"] - seconds, runs[data[-1]["run"]]["vehicle_key"]
            data = [s for s in data if s["t"] >= cut and runs[s["run"]]["vehicle_key"] == key]
        else:
            data = [s for s in data if s["run"] == data[-1]["run"]]
        if lap is not None:
            data = [s for s in data if s["lap"] == lap]
        return data, (runs.get(data[-1]["run"]) if data else None)

    def run_list(self):
        with self.lock:
            counts = {}
            for s in self.samples:
                counts[s["run"]] = counts.get(s["run"], 0) + 1
            return [{"id": x["id"], "label": x["label"], "notes": x["notes"],
                     "vehicle": x["vehicle_name"], "started": x["started_at"],
                     "seconds_stored": r(counts.get(x["id"], 0) * KEEP_INTERVAL_S, 0)}
                    for x in self.runs]


def _yaw_deg(q):
    x, y, z, w = q
    return math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))


def _jsonable(p):
    o = dict(p)
    o["version"] = ".".join(map(str, p["version"]))
    for k in ("timestamp_us", "vehicle_id", "money"):
        if k in o:
            o[k] = str(o[k])
    return o


# ---------------- layout ----------------

def make_layout(wheels):
    pos = [(w["local_forward_m"], w["local_right_m"]) for w in wheels]
    if not pos:
        return {"labels": [], "axle": [], "side": [], "n_axles": 0}
    order = sorted(range(len(pos)), key=lambda i: -pos[i][0])
    axle = [0] * len(pos)
    k = 0
    for j, i in enumerate(order):
        if j and pos[order[j - 1]][0] - pos[i][0] > 0.35:
            k += 1
        axle[i] = k
    side = ["L" if p[1] < -0.05 else "R" if p[1] > 0.05 else "C" for p in pos]
    n_axles = k + 1
    if len(pos) == 4 and n_axles == 2:
        labels = [("F" if axle[i] == 0 else "R") + side[i] for i in range(4)]
    else:
        labels = [f"A{axle[i] + 1}{side[i]}" for i in range(len(pos))]
        for lab in set(labels):                 # dual wheels share axle+side: outer "o", inner "i"
            same = sorted((i for i in range(len(pos)) if labels[i] == lab), key=lambda i: -abs(pos[i][1]))
            if len(same) > 1:
                for n, i in enumerate(same):
                    labels[i] += "o" if n == 0 else "i" if len(same) == 2 else str(n + 1)
    return {"labels": labels, "axle": axle, "side": side, "n_axles": n_axles}


# ---------------- analysis ----------------

def analyze(data, run):
    if len(data) < 20:
        return {"error": "not enough driving samples (need ~1 s of unpaused driving)",
                "samples": len(data)}
    lay = run["layout"]
    nw = len(lay["labels"])
    dts = [MAX_DT if i == 0 else min(max(data[i]["t"] - data[i - 1]["t"], 0), MAX_DT)
           for i in range(len(data))]
    total = sum(dts)

    def frac(pred):
        return sum(d for s, d in zip(data, dts) if pred(s)) / total

    moving = [s for s in data if s["spd"] > 5]
    out = {
        "vehicle": run["vehicle_name"], "run": run["id"], "run_label": run["label"],
        "run_notes": run["notes"], "seconds": r(total, 1),
        "speed_kmh": {"max": r(max(s["spd"] for s in data), 1),
                      "avg_moving": r(mean([s["spd"] for s in moving]), 1)},
        "mass_kg_avg": r(mean([s["mass"] for s in data]), 0),
        "inputs": {
            "full_throttle_pct": r(100 * frac(lambda s: s["thr"] > 0.95), 1),
            "braking_pct": r(100 * frac(lambda s: s["brk"] > 0.1), 1),
            "coasting_pct": r(100 * frac(lambda s: s["thr"] < 0.05 and s["brk"] < 0.05), 1),
            "handbrake_pct": r(100 * frac(lambda s: s["hb"]), 2),
            "steer_sat_pct": r(100 * frac(lambda s: abs(s["str"]) > 0.9), 1),
        },
        "peaks_g": {
            "lateral": r(max(abs(s["ay"]) for s in data) / G, 2),
            "accel": r(max(s["ax"] for s in data) / G, 2),
            "braking": r(-min(s["ax"] for s in data) / G, 2),
        },
        "driver_aids_pct": {
            "abs_active": r(100 * frac(lambda s: s["f1"] & 0x10), 1),
            "tc_active": r(100 * frac(lambda s: s["f1"] & 0x20), 1),
        },
        "airborne_pct": r(100 * frac(lambda s: s["w"] and not any(w[6] for w in s["w"])), 2),
    }
    out["engine"] = engine_section(data, dts, total)
    if nw:
        out["wheels"] = wheel_section(data, dts, lay)
        out["handling"] = handling_section(data, lay)
        out["braking"] = braking_traction_section(data, lay)
    return out


_analyzed = []                   # [(key, first sample, last sample, result)], newest last: analyze_cached()
_analyzed_lock = threading.Lock()


def analyze_cached(data, run):
    """analyze() for the dashboard's polls, which ask every few seconds: the same samples (the very same objects, and
    as many) and the same run give the earlier result, so nothing new is ever missed. The result must not be changed."""
    if not data:
        return analyze(data, run)
    key = (run["id"], run["label"], run["notes"], run["vehicle_name"], len(data))
    with _analyzed_lock:
        for k, first, last, res in _analyzed:
            if k == key and first is data[0] and last is data[-1]:
                return res
    res = analyze(data, run)
    with _analyzed_lock:
        _analyzed.append((key, data[0], data[-1], res))
        del _analyzed[:-8]       # a few: live, a recording, compare's two runs
    return res


def engine_section(data, dts, total):
    cool = [s["cool"] for s in data]
    top_gear = max(s["maxgear"] for s in data)
    at_limiter_top = [s for s in data if s["gear"] == top_gear and top_gear > 0]
    lim_pct = 100 * sum(d for s, d in zip(data, dts) if s["f2"] & 0x10) / total
    shifts = []
    for a, b in zip(data, data[1:]):
        if a["run"] == b["run"] and 0 < a["gear"] < b["gear"] and a["maxrpm"] > 0:
            shifts.append((a["gear"], a["rpm"] / a["maxrpm"]))
    bins = {}
    for s in data:
        if s["thr"] > 0.9 and s["gear"] > 0 and s["kw"] > 0 and s["rpm"] > 0:
            bins.setdefault(int(s["rpm"] // 250) * 250, []).append((s["kw"], s["nm"]))
    curve = [[b, r(mean([x[0] for x in v]), 1), r(mean([x[1] for x in v]), 0)]
             for b, v in sorted(bins.items()) if len(v) >= 5]
    peak = max(curve, key=lambda c: c[1]) if curve else None
    maxrpm = max(s["maxrpm"] for s in data)
    return {
        "max_rpm_limit": r(maxrpm, 0), "peak_rpm_seen": r(max(s["rpm"] for s in data), 0),
        "rev_limiter_pct": r(lim_pct, 2),
        "coolant_c": {"avg": r(mean(cool), 1), "max": r(max(cool), 1)},
        "overheated_pct": r(100 * sum(d for s, d in zip(data, dts) if s["f2"] & 0x04) / total, 2),
        "boost_bar_max": r(max(s["boost"] for s in data), 2),
        "fuel_lph_avg_moving": r(mean([s["fuel_lph"] for s in data if s["spd"] > 5]), 1),
        "engine_damage_max": r(max(s["edmg"] for s in data), 3),
        "upshifts": {"count": len(shifts),
                     "avg_rpm_pct_of_max": r(100 * mean([x[1] for x in shifts]), 1) if shifts else None,
                     "min_rpm_pct": r(100 * min(x[1] for x in shifts), 1) if shifts else None,
                     "max_rpm_pct": r(100 * max(x[1] for x in shifts), 1) if shifts else None},
        "top_gear": top_gear,
        "time_in_top_gear_pct": r(100 * len(at_limiter_top) / len(data), 1),
        "full_throttle_power_curve_rpm_kw_nm": curve,
        "peak_power": {"rpm": peak[0], "kw": peak[1]} if peak else None,
    }


def wheel_section(data, dts, lay):
    res = {}
    n = len(lay["labels"])
    for i in range(n):
        ws = [s["w"][i] for s in data if len(s["w"]) > i]
        if not ws:                         # no sample carries this wheel
            continue
        temps = [w[3] for w in ws]
        loads = [w[5] for w in ws if w[6]]
        sus = [w[2] for w in ws]
        res[lay["labels"][i]] = {
            "tire_c": {"avg": r(mean(temps), 1), "max": r(max(temps), 1)},
            "brake_c_max": r(max(w[4] for w in ws), 0),
            "load_n": {"avg": r(mean(loads), 0), "max": r(max(loads), 0) if loads else None,
                       "stdev": r(pstdev(loads), 0) if len(loads) > 2 else None},
            "susp_ratio_avg": r(mean(sus), 2),
            "bottomed_pct": r(100 * sum(1 for x in sus if x > 0.95) / len(sus), 1),
            "topped_out_pct": r(100 * sum(1 for x in sus if x < 0.05) / len(sus), 1),
            "off_ground_pct": r(100 * sum(1 for w in ws if not w[6]) / len(ws), 1),
            "tire_damage_max": r(max(w[7] for w in ws), 3),
        }
    have = [i for i in range(n) if lay["labels"][i] in res]
    axle_avg = {}
    for a in range(lay["n_axles"]):
        idx = [i for i in have if lay["axle"][i] == a]
        axle_avg[f"axle{a + 1}"] = {
            "tire_c": r(mean([res[lay["labels"][i]]["tire_c"]["avg"] for i in idx]), 1),
            "load_share_pct": None}
    tot_load = sum(res[l]["load_n"]["avg"] or 0 for l in res)
    for a in range(lay["n_axles"]):
        idx = [i for i in have if lay["axle"][i] == a]
        if tot_load:
            axle_avg[f"axle{a + 1}"]["load_share_pct"] = r(
                100 * sum(res[lay["labels"][i]]["load_n"]["avg"] or 0 for i in idx) / tot_load, 1)
    left = [res[lay["labels"][i]]["tire_c"]["avg"] for i in have if lay["side"][i] == "L"]
    right = [res[lay["labels"][i]]["tire_c"]["avg"] for i in have if lay["side"][i] == "R"]
    return {"per_wheel": res, "per_axle": axle_avg,
            "tire_temp_left_minus_right_c": r(mean(left) - mean(right), 1) if left and right else None}


def handling_section(data, lay):
    """Heuristic only: compares slip angle front vs rear while cornering."""
    n = len(lay["labels"])
    if lay["n_axles"] < 2:
        return {"note": "single-axle layout, no front/rear comparison"}
    front = [i for i in range(n) if lay["axle"][i] == 0]
    rear = [i for i in range(n) if lay["axle"][i] == lay["n_axles"] - 1]
    corner = [s for s in data if s["spd"] > 30 and abs(s["ay"]) > 3.0 and not s["hb"]
              and len(s["w"]) == n]
    if len(corner) < 10:
        return {"note": "not enough cornering (>0.3 g, >30 km/h) samples", "samples": len(corner)}

    def axle_slip(idx):
        v = [abs(s["w"][i][1]) for s in corner for i in idx if s["w"][i][6]]
        return mean(v)
    f, rr = axle_slip(front), axle_slip(rear)
    ratio = rr / f if f and rr is not None else None
    lean = None
    if ratio is not None:
        lean = "rear slides more (oversteer-ish)" if ratio > 1.15 else \
            "front slides more (understeer-ish)" if ratio < 0.87 else "roughly balanced"
    sat = [s for s in corner if abs(s["str"]) > 0.9]
    return {"cornering_samples": len(corner),
            "mean_abs_slip_deg": {"front": r(f, 2), "rear": r(rr, 2)},
            "rear_over_front_slip": r(ratio, 2), "tendency_heuristic": lean,
            "avg_lat_g_in_corners": r(mean([abs(s["ay"]) for s in corner]) / G, 2),
            "steering_saturated_in_corners_pct": r(100 * len(sat) / len(corner), 1)}


def braking_traction_section(data, lay):
    n = len(lay["labels"])
    last = lay["n_axles"] - 1
    if n == 0:
        return {}
    brk = [s for s in data if s["brk"] > 0.5 and s["spd"] > 20 and len(s["w"]) == n]
    acc = [s for s in data if s["thr"] > 0.8 and s["spd"] > 5 and len(s["w"]) == n]

    def by_axle(samples, k):
        return [abs(s["w"][i][0]) for s in samples for i in range(n) if lay["axle"][i] == k]
    res = {"hard_braking_samples": len(brk), "hard_throttle_samples": len(acc)}
    if brk:
        res["lockup_pct_of_hard_braking"] = r(100 * sum(
            1 for s in brk if any(abs(w[0]) > 0.5 for w in s["w"])) / len(brk), 1)
        res["brake_temp_max_c"] = {lay["labels"][i]: r(max(s["w"][i][4] for s in brk), 0)
                                   for i in range(n)}
        res["avg_abs_slip_ratio_front_vs_rear"] = [r(mean(by_axle(brk, 0)), 3),
                                                   r(mean(by_axle(brk, last)), 3)]
    if acc:
        res["wheelspin_pct_of_hard_throttle"] = r(100 * sum(
            1 for s in acc if any(abs(w[0]) > 0.3 for w in s["w"])) / len(acc), 1)
        res["avg_abs_slip_ratio_front_vs_rear_on_throttle"] = [r(mean(by_axle(acc, 0)), 3),
                                                               r(mean(by_axle(acc, last)), 3)]
    return res


def flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten(v, key + "."))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = v
    return out


def diff(a, b):
    fa, fb = flatten(a), flatten(b)
    rows = {}
    for k in fa:
        if k in fb and k not in ("run", "seconds") and fa[k] != fb[k]:
            rows[k] = {"a": fa[k], "b": fb[k], "delta": r(fb[k] - fa[k], 3)}
    return rows


# ---------------- UDP receiver ----------------

class Receiver(threading.Thread):
    def __init__(self, store, bind="127.0.0.1", port=33330, forward=None):
        super().__init__(daemon=True)
        self.store = store
        self.bind, self.port = bind, port
        self.swap = threading.Lock()
        self.sock = self._open(bind)
        self.only = None                   # sender IPv4 to accept (Settings: one game PC); None = anyone who reaches the port
        self.last_from = None              # for Settings' live status: who sent the last packet let in,
        self.ignored, self.ignored_from = 0, None   # and packets dropped by `only` (count, last sender)
        self.tripped = set()               # errors in ingest, logged once each
        self.forward = None
        if forward:
            h, p = forward.rsplit(":", 1)
            self.forward = (h, int(p))
        log(f"listening for Motor Town telemetry on udp://{bind}:{port}")

    def _open(self, bind, wait=0.0):
        """Bound socket. `wait`: retry "in use" that long, for the old socket the receive loop still holds (<= 0.5 s)."""
        end = time.monotonic() + wait
        while True:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            try:
                sock.bind((bind, self.port))
                sock.settimeout(0.5)
                return sock
            except OSError as e:
                sock.close()
                if e.errno != errno.EADDRINUSE or time.monotonic() > end:
                    raise
            time.sleep(0.05)

    def rebind(self, bind):
        """Listen on another address now (127.0.0.1 = this PC, 0.0.0.0 = any network). Fails with OSError and keeps the old one."""
        with self.swap:
            self.sock.close()              # free the port first: 0.0.0.0 and 127.0.0.1 can't both hold it
            try:
                self.sock = self._open(bind, wait=2)
            except OSError:
                self.sock = self._open(self.bind, wait=2)
                raise
            self.bind = bind
        log(f"listening for Motor Town telemetry on udp://{bind}:{self.port}")

    def run(self):
        while True:
            sock = self.sock
            try:
                data, src = sock.recvfrom(4096)
            except (socket.timeout, ConnectionResetError):   # Windows reports a closed forward target this way
                continue
            except OSError:
                if sock.fileno() == -1:        # closed: by rebind() (carry on with its new socket), or rebind() could
                    with self.swap:            # open neither address: open it again here, every second until it works
                        if sock is self.sock:
                            try:
                                self.sock = self._open(self.bind)
                            except OSError:
                                pass
                    if sock is self.sock:
                        time.sleep(1)
                continue                       # another error (Windows: a datagram over 4 KB): that one is dropped
            if self.only and src[0] != self.only:
                self.ignored, self.ignored_from = self.ignored + 1, src[0]
                continue
            self.last_from = src[0]
            if self.forward:
                try:
                    sock.sendto(data, self.forward)
                except OSError:
                    pass
            try:
                self.store.ingest(data)
            except Exception:                  # a bug: said once, and the next packet still comes in
                e = traceback.format_exc().rstrip()
                if e not in self.tripped and len(self.tripped) < 20:
                    self.tripped.add(e)
                    log("packet not handled:", e)
