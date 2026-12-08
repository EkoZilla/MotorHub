"""Self-consistency tests. They prove the decoder matches *my reading* of the doc and that the
pipeline works end to end. They do NOT prove the game's real packets decode correctly."""
import json
import os
import subprocess
import sys
import threading
import time

os.environ["MT_PORT"] = "33377"

import protocol
import simulate
import store as S


def test_roundtrip():
    pkt = simulate.make_packet(1.5, 90)
    assert len(pkt) == 858, len(pkt)
    p = protocol.decode(pkt)
    assert p["version"] == (1, 2) and p["vehicle_key"] == "sim_coupe"
    assert len(p["wheels"]) == 4 and p["trailer_count"] == 0
    assert p["wheels"][0]["local_forward_m"] > 0
    # v1.1 truncation (849 bytes) must still decode; header payload_size must match
    v11 = bytearray(pkt[:849])
    v11[5], v11[6], v11[7] = 1, 841 & 255, 841 >> 8
    assert "trailer_count" not in protocol.decode(bytes(v11))
    for bad in (b"", b"XXXX" + pkt[4:], pkt[:-1], b"MTTM" + bytes([2]) + pkt[5:]):
        try:
            protocol.decode(bad)
            raise SystemExit("should have rejected")
        except protocol.DecodeError:
            pass


def feed(st, seconds, rear_slip=1.0, t_off=0.0):
    t = t_off
    f = 0
    while t < t_off + seconds:
        st.ingest(simulate.make_packet(t, f, rear_slip))
        t += 1 / 60
        f += 1


def test_analysis():
    st = S.Store(history_s=600)
    feed(st, 45)
    data, run = st.select(seconds=40)
    a = S.analyze(data, run)
    assert a["wheels"]["per_wheel"]["FL"]["tire_c"]["max"] > 80
    assert a["handling"]["tendency_heuristic"] == "roughly balanced", a["handling"]
    assert a["engine"]["peak_power"]["rpm"] in range(4500, 6500), a["engine"]["peak_power"]
    assert a["engine"]["upshifts"]["count"] > 0
    assert len(st.laps) >= 1 and abs(st.laps[0]["time_s"] - 20) < 0.5, st.laps
    # A/B: more rear slip must read as oversteer-ish and show in the diff
    run_b = st.mark_run("loose rear", "test")
    feed(st, 45, rear_slip=1.6, t_off=45.0)
    db, rb = st.select(run=run_b)
    b = S.analyze(db, rb)
    assert "oversteer" in b["handling"]["tendency_heuristic"], b["handling"]
    d = S.diff(S.analyze(*st.select(run=1)), b)
    assert "handling.rear_over_front_slip" in d, list(d)[:10]
    print("analysis ok:", b["handling"]["tendency_heuristic"],
          "| peak power", a["engine"]["peak_power"])


def test_pause_and_silence():
    st = S.Store(history_s=60)
    feed(st, 2)
    n = len(st.samples)
    import protocol as P
    p = P.decode(simulate.make_packet(3.0, 1))
    p["flags"] |= 0x01
    st.ingest(P.encode_v12(p))
    assert st.paused and len(st.samples) == n, "paused samples must not be stored"
    time.sleep(2.1)
    assert st.status()["receiving"] is False


def test_udp_and_mcp():
    import server  # starts the UDP receiver on MT_PORT
    claude = S.Store()                         # the app's "Open Claude": packets forwarded to Claude's own connector
    S.Receiver(claude, port=33379).start()
    server.store.receiver.forward = ("127.0.0.1", 33379)
    threading.Thread(target=lambda: subprocess.run(
        [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "simulate.py"), "--port", "33377", "--seconds", "4"]), daemon=True).start()
    time.sleep(5)
    s = server.status()
    assert s["receiving"] is False or s["packets_ok"] > 100  # stream may just have ended
    assert s["packets_ok"] > 100 and s["packets_rejected"] == 0, s
    snap = server.live_snapshot()
    assert "FL" in snap["wheels"] and snap["vehicle"] == "Sim Coupe", snap
    full = server.all_telemetry()
    assert full["enum_names"]["race_source"] == "event race", full["enum_names"]
    assert "vehicle_present" in full["flag_names"] and "ignition_on" in full["flag2_names"]
    assert full["wheels"][0]["label"] == "FL" and full["wheels"][0]["surface_name"] == "asphalt"
    assert full["version"] == "1.2" and isinstance(full["timestamp_us"], str)
    json.dumps(full)
    res = server.analyze(seconds=30)
    assert "wheels" in res, res
    adv = server.advise("race")
    assert "## Reading" in adv["guide"] and "## race" in adv["guide"] and "## street" not in adv["guide"], adv["guide"][:200]
    assert claude.rx_count == s["packets_ok"], (claude.rx_count, s["packets_ok"])
    print("udp+mcp ok:", s["packets_ok"], "packets;", snap["gear"], "gear")


def test_truck_layout():
    lay = S.make_layout(protocol.decode(simulate.make_packet(1.0, 1, layout="semi"))["wheels"])
    assert lay["n_axles"] == 3 and len(set(lay["labels"])) == 10, lay
    assert sorted(lay["labels"])[:4] == ["A1L", "A1R", "A2Li", "A2Lo"], lay["labels"]
    print("semi layout ok:", " ".join(lay["labels"]))


def test_recording():
    import tempfile
    import recording
    st = S.Store(history_s=60, record_dir=tempfile.mkdtemp())
    feed(st, 1)
    st.start_recording()
    feed(st, 8, t_off=2)
    st.mark_run("soft rear", "rear springs -2")
    feed(st, 8, t_off=10, rear_slip=2.0)
    saved = st.stop_recording()
    rec = recording.load(recording.path_of(saved["name"], st.record_dir))
    assert [r["label"] for r in rec.runs][1:] == ["soft rear"], rec.runs
    a = S.analyze(*rec.select(run=rec.runs[1]["id"]))
    assert a["run_label"] == "soft rear" and "oversteer" in a["handling"]["tendency_heuristic"], a
    meta = recording.list_all(st.record_dir)[0]
    assert meta["ended"] and len(meta["runs"]) == 2, meta
    print("recording ok:", saved["samples"], "samples,", saved["size_mb"], "MB")


def test_update_check():
    import app
    import ssl
    if not app.WIN:   # the Linux build's OpenSSL finds no certificates of its own: the system's are loaded instead
        real, none = ssl.get_default_verify_paths, ssl.get_default_verify_paths()._replace(cafile=None, capath=None)
        ssl.get_default_verify_paths = lambda: none
        try:
            assert app.tls().cert_store_stats()["x509_ca"] > 0
        finally:
            ssl.get_default_verify_paths = real
    assert app.newer("v0.2.0", "0.1.0") and app.newer("v0.10.0", "0.9.9") and app.newer("v1.0", "0.9.9")
    assert not app.newer("v0.1.0", "0.1.0") and not app.newer("v0.0.9", "0.1.0")
    rel = lambda t, **k: {"tag_name": t, "html_url": "u/" + t, "body": "notes " + t, "published_at": "2027-01-02T00:00:00Z", **k}
    up = app.pick_update([rel("v0.4.0", prerelease=True), rel("v0.3.0"), rel("v0.2.0"), rel("v0.1.0")], "0.1.0")
    assert up["version"] == "v0.3.0" and up["url"] == "u/v0.3.0" and [n["version"] for n in up["notes"]] == ["v0.3.0", "v0.2.0"], up
    assert up["notes"][1] == {"version": "v0.2.0", "date": "2027-01-02", "text": "notes v0.2.0"}
    assert app.pick_update([rel("v0.1.0")], "0.1.0") is None and app.pick_update([], "0.1.0") is None
    came = app.pick_update([rel("v0.3.0"), rel("v0.2.0"), rel("v0.1.5"), rel("v0.1.0")], "0.1.0", upto="0.2.0")   # updated 0.1.0 -> 0.2.0
    assert [n["version"] for n in came["notes"]] == ["v0.2.0", "v0.1.5"], came
    print("update check ok")


def test_layouts():
    import tempfile
    import dashboard
    import recording
    d = tempfile.mkdtemp()
    real_app_dir = recording.app_dir
    blocked = os.path.join(d, "a-file")
    open(blocked, "w").close()
    recording.app_dir = lambda: blocked            # can't make a folder there -> per-user MotorHub folder
    assert recording.data_dir.__wrapped__() == recording.user_dir(), recording.data_dir.__wrapped__()
    with open(os.path.join(d, "layouts.json"), "w") as f:   # files of an older version next to the program
        f.write('{"pages": []}')
    os.makedirs(os.path.join(d, "recordings", "2026-12-01_x"))
    recording.app_dir = lambda: d
    assert recording.data_dir.__wrapped__() == os.path.join(d, "MotorHub")
    assert sorted(os.listdir(os.path.join(d, "MotorHub"))) == ["layouts.json", "recordings"], os.listdir(os.path.join(d, "MotorHub"))
    assert os.path.isdir(os.path.join(d, "MotorHub", "recordings", "2026-12-01_x")) and not os.path.exists(os.path.join(d, "layouts.json"))
    recording.app_dir = real_app_dir
    d = os.path.join(d, "MotorHub")
    os.remove(os.path.join(d, "layouts.json"))
    recording.data_dir = lambda: d                 # never the real app folder
    assert dashboard.load_layouts() == {}
    doc = {"version": 1, "current": "d1", "pages": [{"id": "d1", "name": "Drift", "items": [{"p": "map", "x": 0, "y": 0, "w": 7, "h": 9}]}]}
    dashboard.save_layouts(doc)
    assert dashboard.load_layouts() == doc
    ts = [threading.Thread(target=dashboard.save_layouts, args=({**doc, "n": i},)) for i in range(30)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert dashboard.load_layouts()["pages"] == doc["pages"]   # parallel saves leave valid JSON
    try:
        dashboard.save_layouts({"pages": "nope"})
        raise AssertionError("bad layouts accepted")
    except ValueError:
        pass
    path = dashboard.export_dashboard({"name": "Drift/../x: 1", "icon": "grid", "items": doc["pages"][0]["items"]})
    assert os.path.dirname(path) == os.path.join(d, "dashboards") and os.path.basename(path) == "Driftx 1.json", path
    with open(path, encoding="utf-8") as f:
        assert json.load(f)["motorhub"] == "dashboard"
    print("layouts ok")


def test_listen_setting():
    import socket
    import app                               # after test_layouts: settings.json goes to its temp folder
    st = S.Store()
    st.receiver = S.Receiver(st, port=33378)
    st.receiver.start()
    app.store = st

    def hit():                                    # a junk datagram to the port: counted as rejected if received
        n = st.bad_count
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"junk", ("127.0.0.1", 33378))
        for _ in range(40):
            if st.bad_count > n:
                return True
            time.sleep(0.05)
    assert hit()
    assert not app.listen("192.168.1.999")["ok"] and not app.listen("game pc")["ok"]
    assert hit() and st.receiver.bind == "127.0.0.1"
    r = app.listen("203.0.113.7")                # the game PC: any network, only that sender
    assert r["ok"] and st.receiver.bind == "0.0.0.0" and app.load_settings() == {"bind": "0.0.0.0", "only": "203.0.113.7"}, r
    assert not hit()                              # from 127.0.0.1: ignored, and Settings' live status says by whom
    rx = app.settings_info()["rx"]
    assert rx["ignored"] >= 1 and rx["ignored_from"] == "127.0.0.1", rx
    assert not app.listen("224.0.0.1")["ok"] and not app.listen("255.255.255.255")["ok"]   # not a PC's address
    app.bind_warning = "saved address failed at start"
    r = app.listen("0.0.0.0")
    assert r["ok"] and r["settings"]["only"] is None and app.load_settings() == {"bind": "0.0.0.0", "only": None}, r
    assert app.bind_warning is None and r["settings"]["rx"]["ignored"] == 0   # a new pick: old warning and count gone
    assert hit() and st.receiver.is_alive()       # same receiver thread, new socket
    assert app.settings_info()["rx"]["from"] == "127.0.0.1"
    assert app.listen("localhost")["ok"] and app.load_settings()["bind"] == "127.0.0.1" and hit()
    print("listen setting ok")


def test_version():                                # after test_layouts: settings.json in its temp folder
    import app
    import build
    assert build.version(["build.py"], {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.2.0"}) == "0.2.0"
    assert build.version(["build.py", "1.4"], {}) == "1.4" and build.version(["build.py"], {"GITHUB_REF_TYPE": "branch"}) == "dev"
    assert S.VERSION == "dev"                     # from source: no _version.py
    app.note_version(); assert app.updated is None    # dev: nothing to compare
    real, S.VERSION = S.VERSION, "0.2.0"          # as a built release
    app.save_settings(version="0.0.1"); app.updated = None
    app.note_version()                            # first start after updating from 0.0.1
    assert app.updated == {"from": "0.0.1", "version": S.VERSION, "notes": []}, app.updated
    assert app.action("seen_updated")["ok"] and app.updated is None and app.load_settings()["version"] == S.VERSION
    app.note_version()
    assert app.updated is None                    # shown once only
    app.save_settings(version="99.0.0"); app.note_version()   # an older version again: no notice, just remember
    assert app.updated is None and app.load_settings()["version"] == S.VERSION
    S.VERSION = real
    print("version memory ok")


def test_log():                                    # after test_layouts: MotorHub/logs goes to its temp folder
    import faulthandler
    hooks = sys.excepthook, threading.excepthook
    for _ in range(3):
        if S._log_file:                           # one per process in the app; close so Windows can delete old ones
            faulthandler.disable(); S._log_file.close()
        path = S.start_log("test", keep=2)
        time.sleep(1.1)                           # file names have seconds
    assert len(os.listdir(os.path.dirname(path))) <= 2, os.listdir(os.path.dirname(path))
    t = threading.Thread(target=lambda: 1 / 0)
    t.start(); t.join()
    S.log("page error:", "x")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert "MotorHub " in text and "CRASH:" in text and "ZeroDivisionError" in text and "page error: x" in text, text
    faulthandler.disable(); S._log_file.close(); S._log_file = None
    sys.excepthook, threading.excepthook = hooks
    print("log file ok")


def test_settings_saves():                         # after test_layouts: settings.json in its temp folder
    import app
    import recording
    app.save_settings(bind="0.0.0.0", only="203.0.113.7")
    errs = []

    def drag(i):                                   # like dragging a window on Windows: each move saved from its own thread
        for k in range(30):
            try:
                app.save_settings(overlay={"x": i, "y": k, "w": 1338, "h": 156})
            except Exception as e:
                errs.append(repr(e))
    ts = [threading.Thread(target=drag, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    s = app.load_settings()
    assert not errs and s["bind"] == "0.0.0.0" and s["only"] == "203.0.113.7" and s["overlay"]["w"] == 1338, (errs[:3], s)
    assert not [f for f in os.listdir(recording.data_dir()) if f.endswith(".tmp")]
    n = []
    run = app.timer(lambda: 1 / 0, n.append)       # an error in a GLib timer: logged once, the timer keeps going
    assert run(None) == 1 and run(None) == 1 and len(n) == 1 and "ZeroDivisionError" in n[0]
    app.save_settings(bind="127.0.0.1", only=None, overlay=None)
    print("settings saves ok")


if __name__ == "__main__":
    test_roundtrip(); print("roundtrip ok")
    test_analysis()
    test_pause_and_silence(); print("pause/silence ok")
    test_udp_and_mcp()
    test_truck_layout()
    test_recording()
    test_layouts()
    test_log()
    test_listen_setting()
    test_version()
    test_settings_saves()
    test_update_check()
