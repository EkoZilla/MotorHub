"""Motor Town telemetry -> MCP server (stdio). Started by Claude: motorhub --mcp

Also serves the dashboard at http://localhost:8765 (MT_DASH_PORT, MT_DASH=0 to disable).
Env: MT_PORT=33330 MT_BIND=127.0.0.1 MT_FORWARD=host:port MT_HISTORY_S=1200
     MT_RECORD_DIR=/some/dir (where recordings are saved; default per-user data folder)
"""
import os

from mcp.server.fastmcp import FastMCP

import dashboard
import recording
import store as S

store = S.from_env()
if os.environ.get("MT_DASH", "1") != "0":
    dashboard.start(store)

mcp = FastMCP("motorhub")


@mcp.tool()
def status() -> dict:
    """Is Motor Town telemetry arriving? Packet counts, protocol version, vehicle, current run.
    Call this first. If receiving is false the game is not sending (walking, menu, output off)."""
    return store.status()


@mcp.tool()
def live_snapshot() -> dict:
    """Latest single sample: speed, rpm, gear, inputs, g-forces, and per-wheel tire/brake temp,
    slip, suspension, load, surface. A point-in-time reading, not an analysis."""
    return store.snapshot()


@mcp.tool()
def all_telemetry() -> dict:
    """Every field of the latest packet exactly as decoded (position, quaternion, world/local
    velocity, angular velocity, all flags with names, autopilot/cruise/limiter, navigation,
    weather, odometer, money, race fields, every wheel incl. angular velocity and suspension
    travel, trailer weights) plus a few derived values (g, heading, l/100km). Use when
    live_snapshot lacks a field. int64 values are strings."""
    return store.full()


def _source(name):
    return store if not name else recording.load(recording.path_of(name, store.record_dir))


@mcp.tool()
def analyze(seconds: float = 60, run: int | None = None, lap: int | None = None,
            recording: str | None = None) -> dict:
    """Analyze driving: inputs, g peaks, engine/power curve/shift points, per-wheel
    temps/load/suspension (bottoming, topping out), cornering balance, braking and wheelspin.
    Default window is the last `seconds`. Pass `run` (see list_runs) to analyze a whole run,
    and `lap` to restrict it to one lap/attempt (of `run`, else of the current run). Paused time is excluded.
    Pass `recording` (a name from list_recordings) to analyze a saved session instead of live data."""
    whole = run is not None or lap is not None   # a lap: all of it, also when it ended more than `seconds` ago
    data, run_info = _source(recording).select(seconds=None if whole else seconds, run=run, lap=lap)
    if not data:
        return {"error": "no samples in that selection"}
    return S.analyze(data, run_info)


@mcp.tool()
def mark_run(label: str, notes: str = "") -> dict:
    """Start a new named run from now on. Telemetry has NO tuning values (springs, camber, gearing,
    pressures are not sent), so tell this tool what you changed in `notes`, e.g.
    label='soft rear', notes='rear springs -2 clicks'. Then compare_runs shows the effect."""
    return {"run": store.mark_run(label, notes)}


@mcp.tool()
def list_runs(recording: str | None = None) -> list:
    """All runs this session (auto-created on vehicle change, or via mark_run) with stored seconds.
    Pass `recording` to list the runs of a saved session instead."""
    return _source(recording).run_list()


@mcp.tool()
def compare_runs(a: int, b: int, recording_a: str | None = None, recording_b: str | None = None) -> dict:
    """A/B two runs: full analysis of each plus a list of every numeric metric that changed
    (delta = b - a). Use after mark_run to judge a setup change. Only valid for comparable
    conditions: same car, same route, similar driving. Runs are live unless `recording_a` /
    `recording_b` name saved sessions (list_recordings), so runs from different days can be compared."""
    da, ra = _source(recording_a).select(run=a)
    db, rb = _source(recording_b).select(run=b)
    if not da or not db:
        return {"error": "one of the runs has no stored samples (history is a ring buffer)"}
    A, B = S.analyze(da, ra), S.analyze(db, rb)
    if "error" in A or "error" in B:
        return {"a": A, "b": B}
    return {"a": A, "b": B, "changed_metrics": S.diff(A, B)}


@mcp.tool()
def record(on: bool) -> dict:
    """Start (on=true) or stop (on=false) saving the live telemetry to disk, so it can be analyzed
    later with list_recordings / analyze(recording=...). Stopping writes a summary per run.
    Only record when the driver asks: files grow by roughly 15-35 MB per hour."""
    return {"recording": store.start_recording()} if on else {"saved": store.stop_recording()}


@mcp.tool()
def list_recordings() -> dict:
    """Saved driving sessions, newest first: name (use it as `recording` in analyze, list_runs,
    compare_runs), start/end time, runs with vehicle, label, notes and seconds, and laps.
    Each is a folder with session.json (runs, column meanings, per-run summary) and one CSV per run,
    readable directly if you need raw samples."""
    return {"folder": store.record_dir or recording.default_dir(), "current": store.recording_status(),
            "saved": recording.list_all(store.record_dir)}


GOALS = ("race", "street", "offroad", "trucking", "towing")


@mcp.tool()
def advise(goal: str) -> dict:
    """Tuning advice inputs for a goal: race (track), street, offroad, trucking (cargo), towing
    (trailers). Returns the current run's analysis (symptoms) and the matching TUNING_GUIDE.md rules.
    Telemetry has no setup data: ask the driver what is installed, and look up parts in the CSV at
    `parts_csv` in the result (every game part with the stats it changes). Base advice on the symptoms first, then the goal;
    say which changes to A/B test one at a time with mark_run / compare_runs."""
    if goal not in GOALS:
        return {"error": f"goal must be one of {GOALS}"}
    with open(S.resource("TUNING_GUIDE.md"), encoding="utf-8") as f:
        sections = {x.split("\n", 1)[0].strip(): "## " + x for x in f.read().split("\n## ")[1:]}
    out = {"goal": goal, "guide": "\n".join(v for k, v in sections.items() if k.startswith("Reading") or k == goal),
           "parts_csv": S.resource("parts.csv")}
    data, run = store.select(seconds=None)
    if data:
        a = S.analyze(data, run)
        a.get("engine", {}).pop("full_throttle_power_curve_rpm_kw_nm", None)
        out["current_run_analysis"] = a
    return out


@mcp.tool()
def laps() -> dict:
    """Completed laps / time-attack-autocross attempts seen this session. Event-race times are
    this PC's own measurement (they can differ from the official result by network latency)."""
    with store.lock:
        p = store.latest or {}
        return {"completed": list(store.laps),
                "game_reports": {"best_lap_s": S.r(p.get("best_lap_s"), 3),
                                 "last_lap_s": S.r(p.get("last_lap_s"), 3),
                                 "lap_number": p.get("lap_number"),
                                 "race_source": p.get("race_source")}}


def main():
    mcp.run()  # stdio

