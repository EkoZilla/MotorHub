"""Self-consistency tests. They prove the decoder matches *my reading* of the doc and that the
pipeline works end to end. They do NOT prove the game's real packets decode correctly."""
import json
import os
import subprocess
import sys
import threading
import time

os.environ["MT_PORT"] = "33377"
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # app/: build.py; app/src: the program
sys.path[:0] = [os.path.join(APP, "src"), APP]

import protocol
import store as S


def test_roundtrip():
    pkt = protocol.make_packet(1.5, 90)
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


def feed(st, seconds, rear_slip=1.0, t_off=0.0, lap_period=20.0):
    t = t_off
    f = 0
    while t < t_off + seconds:
        st.ingest(protocol.make_packet(t, f, rear_slip, lap_period=lap_period))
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


def test_lap_times():
    st = S.Store(history_s=600)
    feed(st, 2 * 62.437 + 1, lap_period=62.437)   # two race laps at the game's 60 packets a second
    assert [l["lap"] for l in st.laps] == [1, 2], st.laps
    assert all(abs(l["time_s"] - 62.437) < 0.02 for l in st.laps), st.laps   # to the packet, not the kept sample (0.05 s)
    print("lap times ok:", [l["time_s"] for l in st.laps])


def test_pause_and_silence():
    st = S.Store(history_s=60)
    feed(st, 2)
    n = len(st.samples)
    import protocol as P
    p = P.decode(protocol.make_packet(3.0, 1))
    p["flags"] |= 0x01
    st.ingest(P.encode_v12(p))
    assert st.paused and len(st.samples) == n, "paused samples must not be stored"
    p = P.decode(protocol.make_packet(3.1, 2, layout="semi"))   # another vehicle, more wheels, still paused
    p["flags"] |= 0x01
    st.ingest(P.encode_v12(p))
    assert len(st.snapshot()["wheels"]) == p["wheel_count"], "a vehicle switch while paused broke the snapshot"
    time.sleep(2.1)
    assert st.status()["receiving"] is False


def test_udp_and_mcp():
    import server  # starts the UDP receiver on MT_PORT
    claude = S.Store()                         # the app's "Open Claude": packets forwarded to Claude's own connector
    S.Receiver(claude, port=33379).start()
    server.store.receiver.forward = ("127.0.0.1", 33379)
    threading.Thread(target=lambda: subprocess.run(
        [sys.executable, os.path.join(os.path.dirname(APP), "motorhub.pyw"), "--simulate", "--port", "33377", "--seconds", "4"]), daemon=True).start()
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
    race = S.Store(history_s=600)
    feed(race, 2 * 62.437 + 1, lap_period=62.437)
    real, server.store = server.store, race
    try:
        res = server.analyze(lap=1)                # a lap that ended over 60 s ago: the whole lap all the same
    finally:
        server.store = real
    assert abs(res.get("seconds", 0) - 62.437) < 0.5, res.get("error", res.get("seconds"))
    adv = server.advise("race")
    assert "## Reading" in adv["guide"] and "## race" in adv["guide"] and "## street" not in adv["guide"], adv["guide"][:200]
    assert claude.rx_count == s["packets_ok"], (claude.rx_count, s["packets_ok"])
    print("udp+mcp ok:", s["packets_ok"], "packets;", snap["gear"], "gear")


def test_truck_layout():
    lay = S.make_layout(protocol.decode(protocol.make_packet(1.0, 1, layout="semi"))["wheels"])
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
    a, b = recording.Recorder(st, st.record_dir), recording.Recorder(st, st.record_dir)   # Record, Stop, Record in one second
    assert a.dir != b.dir and os.path.isdir(a.dir) and os.path.isdir(b.dir), (a.dir, b.dir)
    for d in (recording.path_of(saved["name"], st.record_dir), a.dir, b.dir):   # three opened: the newest two stay
        recording.load(d)
    assert list(recording._cache) == [a.dir, b.dir], list(recording._cache)
    print("recording ok:", saved["samples"], "samples,", saved["size_mb"], "MB")


def test_post_guard():                             # other websites can't POST: only the exact JSON type, from this PC's names
    import http.client
    import socket
    import dashboard
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = dashboard.start(S.Store(history_s=60), port)
    try:
        def post(ctype, host="localhost"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("POST", "/api/mark", body=b'{"label": "x"}', headers={"Content-Type": ctype, "Host": host})
            code = c.getresponse().status
            c.close()
            return code
        assert post("text/plain; x=application/json") == 403      # a type browsers send from any site without asking
        assert post("text/plain") == 403 and post("application/json", host="evil.example") == 403
        assert post("application/json; charset=utf-8") == 400     # let in (no telemetry yet, so mark_run says no)
    finally:
        srv.shutdown()
    print("post guard ok")


def test_ingame():                                 # Overlay > In the game, against a fake game folder (never the real one)
    import hashlib
    import io
    import tempfile
    import zipfile
    import ingame
    import recording
    t = tempfile.mkdtemp()
    real_dir, real_run = recording.data_dir, ingame.game_running
    recording.data_dir = lambda: os.path.join(t, "MotorHub")
    ingame.game_running = lambda: False            # the real game may be running on this PC: the fake folder isn't it
    try:
        lib = os.path.join(t, "lib")
        w = os.path.join(lib, ingame.GAME, ingame.WIN64)
        os.makedirs(os.path.join(w, "D3D12"))
        game = {ingame.EXE: b"game exe", "tbb.dll": b"tbb", os.path.join("D3D12", "x.dll"): b"d3d"}
        for rel, data in game.items():
            with open(os.path.join(w, rel), "wb") as f:
                f.write(data)
        open(os.path.join(w, "vkd3d-proton.cache"), "wb").close()
        steam = os.path.join(t, "steam")
        os.makedirs(os.path.join(steam, "steamapps"))
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), "w") as f:
            f.write('"libraryfolders"\n{\n "0"\n {\n  "path"  "%s"\n }\n}\n' % lib.replace("\\", "\\\\"))
        assert ingame.find_game(None, [steam]) == os.path.abspath(w) and ingame.win64(os.path.join(lib, ingame.GAME)) == os.path.abspath(w)
        assert ingame.find_game(None, [os.path.join(t, "nothing")]) is None

        def zipped(files):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                for n, d in files.items():
                    z.writestr(n, d)
            return b.getvalue()
        mods = "CheatManagerEnablerMod : 1\nKeybinds2 : 0\n\n; Built-in keybinds, do not move up!\nKeybinds : 1\n"
        good = zipped({"dwmapi.dll": b"dll", "ue4ss/UE4SS.dll": b"ue4ss", "ue4ss/Mods/mods.txt": mods})
        sha = lambda b: hashlib.sha256(b).hexdigest()
        evil = zipped({"dwmapi.dll": b"dll", "../escape.txt": b"x"})
        try:
            ingame.install(w, ["rpm"], zip_bytes=evil, sha256=sha(evil))
            raise AssertionError("zip with ../ accepted")
        except ValueError:
            pass
        assert not os.path.exists(os.path.join(lib, ingame.GAME, ingame.WIN64, "..", "escape.txt")) and not os.path.exists(os.path.join(w, "dwmapi.dll"))
        try:
            ingame.install(w, ["rpm"], zip_bytes=good, sha256="0" * 64)
            raise AssertionError("wrong checksum accepted")
        except RuntimeError:
            pass
        ingame.game_running = lambda: True
        try:
            ingame.install(w, ["rpm"], zip_bytes=good, sha256=sha(good))
            raise AssertionError("installed while the game runs")
        except RuntimeError:
            pass
        ingame.game_running = lambda: False
        assert not ingame.backups()   # failed tries (bad zip, bad checksum, game running) leave no backup behind
        ingame.install(w, ["rpm", "gear"], zip_bytes=good, sha256=sha(good))
        clean = ingame.backups()[0]["name"]
        st = ingame.status(w, ["rpm", "gear"])
        assert st["found"] and st["ue4ss"] and st["mod"] and st["ours"], st
        bk = ingame.backups()
        assert len(bk) == 1 and bk[0]["files"] == 3 and bk[0]["first"], bk   # without Proton's cache
        with open(os.path.join(w, "ue4ss", "Mods", "mods.txt")) as f:
            lines = f.read().splitlines()
        assert "CheatManagerEnablerMod : 0" in lines and lines.index("MotorHubHUD : 1") < lines.index("; Built-in keybinds, do not move up!"), lines
        hide = os.path.join(w, "ue4ss", "Mods", "MotorHubHUD", "hide.txt")
        with open(hide) as f:
            assert f.read().split() == ["TachoMeter", "TachometerCanvas", "Gear", "GearWidget", "CircleImage"]
        assert os.path.isfile(os.path.join(w, "ue4ss", "Mods", "MotorHubHUD", "Scripts", "main.lua"))
        saved = {}
        r = ingame.action({"cmd": "hide", "hide": ["speed", "nope"]}, {"ingame_dir": w}, lambda **k: saved.update(k))
        assert r["ok"] and saved == {"ingame_hide": ["speed"]}, (r, saved)
        with open(hide) as f:
            assert f.read().split() == ["DigitalSpeedometer"]
        for i in range(5):               # installs again: no second download (UE4SS is there), the first backup and the newest 3 stay
            ingame.install(w, ["speed"], zip_bytes=b"not used", sha256="x")
        bk = ingame.backups()
        assert len(bk) == 4 and bk[0]["name"] == clean and all(b["files"] == 3 for b in bk), bk   # never the added files
        with open(os.path.join(w, ingame.EXE), "wb") as f:
            f.write(b"broken by an update")
        ingame.restore(w, bk[0]["name"])
        assert sorted(ingame._files(w)) == sorted(game), ingame._files(w)   # MotorHub's files gone, the game's back
        with open(os.path.join(w, ingame.EXE), "rb") as f:
            assert f.read() == b"game exe"
        assert not os.path.exists(ingame.record_path())
        ingame.install(w, ["rpm"], zip_bytes=good, sha256=sha(good))
        ingame.remove(w)
        assert sorted(ingame._files(w)) == sorted(game) and not os.path.exists(os.path.join(w, "ue4ss")), ingame._files(w)
        ingame.install(w, ["rpm"], zip_bytes=good, sha256=sha(good))
        open(os.path.join(w, "ue4ss", "UE4SS.log"), "w").close()   # UE4SS writes it while the game runs and Remove leaves it:
        ingame.remove(w)                                             # Install again must not take it for another tool's UE4SS
        ingame.install(w, ["rpm"], zip_bytes=good, sha256=sha(good))
        assert ingame.status(w, [])["ours"]
        ingame.remove(w)
        os.remove(os.path.join(w, "ue4ss", "UE4SS.log"))
        os.rmdir(os.path.join(w, "ue4ss"))
        os.makedirs(os.path.join(w, "ue4ss", "Mods"))  # UE4SS of the player's own: only the mod comes and goes
        for rel, d in (("dwmapi.dll", "own"), (os.path.join("ue4ss", "UE4SS.dll"), "own"), (os.path.join("ue4ss", "Mods", "mods.txt"), mods)):
            with open(os.path.join(w, rel), "w") as f:
                f.write(d)
        ingame.install(w, ["rpm"], zip_bytes=b"not used", sha256="x")
        assert not ingame.status(w, [])["ours"]
        ingame.remove(w)
        with open(os.path.join(w, "ue4ss", "Mods", "mods.txt")) as f:
            assert f.read() == mods
        assert os.path.isfile(os.path.join(w, "dwmapi.dll")) and not os.path.exists(os.path.join(w, "ue4ss", "Mods", "MotorHubHUD"))
        st = S.Store(history_s=60)                     # live.txt: what the mod draws
        assert ingame.live_text(st, ["speed"]) == "on=0\n"
        feed(st, 2)
        st.last_rx = time.monotonic()
        v = dict(l.split("=", 1) for l in ingame.live_text(st, ["speed", "tires"]).splitlines())
        assert abs(float(v["t"]) - time.time()) < 3 and (ingame.WIN or ingame.live_path(w) == "/dev/shm/motorhub/live.txt"), v   # Linux: RAM
        assert v["on"] == "1" and v["show"] == "speed,tires" and v["gear"] in "RN123456789" and 0 <= float(v["rev"]) <= 1 and 0 <= float(v["fuel"]) <= 1, v
        assert {"t1", "litres", "boost", "hot", "cur", "best"} <= v.keys() and v["t1"].count(",") == 3, v
        assert all(len(v[f"t{i}"].split(",")) == 4 for i in (1, 2, 3, 4)), v
        assert ingame.tire_rgb(40, 5) == [round(134 / 255, 3), round(187 / 255, 3), round(216 / 255, 3)] and ingame.tire_rgb(200, 5)[0] == round(216 / 255, 3)
        assert [ingame.laptime(x) for x in (119.97, 59.94, 61.04, 0)] == ["2:00.0", "0:59.9", "1:01.0", "-"]   # never 1:60.0
        import re
        with open(S.resource("tires.js"), encoding="utf-8") as f:   # the band in the game: the dashboard's tire colours
            js = f.read()
        grab = lambda pat: json.loads(re.search(pat, js).group(1))
        assert grab(r"TIRE = (\[\[.*?\]\])") == [list(r) for r in ingame.TIRE], "tires.js and ingame.TIRE differ"
        assert grab(r"OFFROAD = (\[[^\]]*\])") == list(ingame.OFFROAD) and grab(r"BROWN = (\[[^\]]*\])") == list(ingame.BROWN), "tires.js and ingame.py differ"
        assert v["end"] == v["t"] and ingame.live_text(st, ["speed"]).splitlines()[-1].startswith("end="), v   # end= repeats t=, last
        ingame.install(w, ["rpm"], zip_bytes=b"not used", sha256="x")   # Windows' way, here too: one file overwritten in place
        real_path, p = ingame.live_path, os.path.join(t, "live.txt")
        ingame.live_path = lambda w: p
        try:
            ingame.write_live(w, ingame.live_text(st, ["speed", "tires"]), in_place=True)
            ingame.write_live(w, "on=0\n", in_place=True)   # shorter: the rest of the old data must not stay
            with open(p, "rb") as f:
                assert f.read() == b"on=0\n".ljust(ingame.LIVE_SIZE, b" ")
            assert ingame.write_show(w, ["mid", "laps"])     # the picked pieces, for the mod without MotorHub
            with open(os.path.join(w, ingame.MODS, ingame.MOD, "show.txt")) as f:
                assert f.read() == "mid,laps\n"
            ingame.remove(w)                               # lets go of the file and deletes the mod
            ingame.write_live(w, "on=0\n", in_place=True)  # the feed a moment later: the file isn't made again
            assert ingame._live["fd"] is None and not ingame.mod_present(w)
            assert not os.path.exists(os.path.join(w, ingame.MODS, ingame.MOD)), os.listdir(os.path.join(w, ingame.MODS))   # show.txt too
        finally:
            ingame.live_path = real_path
            with ingame._live_lock:
                ingame._release_live()
        r = ingame.action({"cmd": "show", "show": ["mid", "nope"]}, {}, lambda **k: saved.update(k))
        assert r["show"] == ["mid"] and saved["ingame_show"] == ["mid"], r
    finally:
        recording.data_dir, ingame.game_running = real_dir, real_run
    print("in game ok")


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
    assert build.version(["build.py"], {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.6.0-t"}) == "0.6.0-t"   # a test build
    assert app.newer("v0.6.0", "0.6.0-t") is False and app.newer("0.6.0-t", "0.5.0")   # the suffix doesn't count as newer
    try:
        build.version(["build.py", "v0.6.0 rc"], {}); assert False, "a bad version was taken"
    except SystemExit:
        pass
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


def test_launcher():                               # motorhub.pyw switches to ./venv once, never in a loop
    import importlib.machinery
    import importlib.util
    import tempfile
    loader = importlib.machinery.SourceFileLoader("launcher", os.path.join(os.path.dirname(APP), "motorhub.pyw"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("launcher", loader))
    loader.exec_module(m)
    m.HERE = tempfile.mkdtemp()
    assert m.venv_python([]) is None               # no venv: stays
    py = os.path.join(m.HERE, "venv", *(("Scripts", "pythonw.exe") if os.name == "nt" else ("bin", "python")))
    os.makedirs(os.path.dirname(py))
    open(py, "w").close()
    assert m.venv_python([]) == py                 # a venv: switches to it
    prefix, sys.prefix = sys.prefix, os.path.join(m.HERE, "venv")
    try:
        assert m.venv_python([]) is None           # already running in it: no second switch
    finally:
        sys.prefix = prefix
    print("launcher ok")


def test_chat():                                   # the Claude page: a message goes in on stdin, the answer comes back as items
    if os.name == "nt":
        return print("chat skipped (fake claude is a shell script)")
    import tempfile
    import types
    import app
    import recording
    d = tempfile.mkdtemp()
    fake = os.path.join(d, "claude")
    with open(fake, "w") as f:   # answers each stream-json message like claude -p: init, text, a tool, result
        f.write("#!" + sys.executable + "\nimport json, sys\n"
                "say = lambda **e: print(json.dumps(e), flush=True)\n"
                "say(type='system', subtype='init', session_id='s1', mcp_servers=[{'name': 'motorhub', 'status': 'connected'}])\n"
                "for line in sys.stdin:\n"
                "    q = json.loads(line)['message']['content']\n"
                "    say(type='assistant', message={'content': [{'type': 'tool_use', 'name': 'mcp__motorhub__live_snapshot'}]})\n"
                "    say(type='assistant', message={'content': [{'type': 'text', 'text': 'echo ' + q}]})\n"
                "    say(type='result', subtype='success', is_error=False, session_id='s1')\n")
    os.chmod(fake, 0o755)
    setup, store, data = app.claude_setup, app.store, recording.data_dir
    recording.data_dir = lambda: d                 # chats.json goes here, never into the real app folder
    app.claude_setup = lambda: (fake, os.path.join(d, "mcp.json"))
    app.store = types.SimpleNamespace(receiver=types.SimpleNamespace(forward=None))
    try:
        assert app.action("chat", {"text": "hi"})["ok"]
        assert not app.action("chat", {"text": "again"})["ok"]   # one answer at a time
        for _ in range(100):
            r = app.action("chat_poll", {"since": 0})
            if not r["busy"]:
                break
            time.sleep(0.05)
        assert [(i["role"], i["text"]) for i in r["items"]] == [("you", "hi"), ("tool", "live_snapshot"), ("claude", "echo hi")], r
        assert app.chat_session == "s1" and app.store.receiver.forward == ("127.0.0.1", app.CLAUDE_UDP)
        assert app.action("chat_poll", {"since": 3})["items"] == []
        app.action("chat_new")
        assert app.action("chat_poll", {"since": 3})["n"] == 0 and app.chat_session is None and not app.running(app.chat)
        assert app.action("chat_list")["chats"][0]["id"] == "s1" and app.action("chat_list")["chats"][0]["title"] == "hi"   # saved after the answer
        assert app.action("chat_open", {"id": "s1"})["ok"] and app.chat_session == "s1" and len(app.chat_items) == 3   # reopened, goes on with --resume
        assert not app.action("chat_open", {"id": "gone"})["ok"]
        stopped = types.SimpleNamespace(returncode=-9, wait=lambda: -9, stdout=iter(   # a chat stopped while answering: its last
            ['{"type": "assistant", "message": {"content": [{"type": "text", "text": "late"}]}}\n']))   # lines go nowhere
        n, app.chat_busy = len(app.chat_items), True
        app.chat_read(stopped)
        assert len(app.chat_items) == n and app.chat_busy, app.chat_items   # nor does it end the open chat's answer
        app.chat_busy = False
    finally:
        app.action("chat_new")                     # before data_dir goes back: it saves the open chat
        app.claude_setup, app.store, recording.data_dir = setup, store, data
    print("chat ok")


def test_mod():
    """The in-game mod's Lua against stand-ins for UE4SS (test_mod.lua): with rounded brushes and without, its sealed part
    played by game_stub.lua. Where the private source of the real one is (localdocs/ingame): that too, and game.dat is
    checked to be sealed from it. Needs luajit or lua."""
    import shutil
    import tempfile
    import ingame
    lua = shutil.which("luajit") or shutil.which("lua")
    if not lua:
        return print("mod skipped (no luajit or lua)")
    here = os.path.dirname(os.path.abspath(__file__))
    mod = os.path.join(APP, "src", "ingame", "MotorHubHUD")
    private = os.path.join(os.path.dirname(APP), "localdocs", "ingame")
    read = lambda *p: open(os.path.join(*p), encoding="utf-8").read()
    runs = [(read(here, "game_stub.lua"), "TestVehicle", extra) for extra in ("-", "nobrush")]
    if os.path.isfile(os.path.join(private, "game.lua")):
        key = read(private, "key.txt").strip()
        assert read(mod, "game.dat") == ingame.seal(read(private, "game.lua"), key), "game.dat isn't sealed from localdocs/ingame/game.lua"
        runs.append((read(private, "game.lua"), key, "-", os.path.join(private, "test_car.lua")))
    for src, key, *extra in runs:
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, "game.dat"), "w", newline="\n") as f:
                f.write(ingame.seal(src, key))
            r = subprocess.run([lua, os.path.join(here, "test_mod.lua"), os.path.join(mod, "Scripts", "main.lua"), t, *extra],
                               capture_output=True, text=True, timeout=60)
            assert r.returncode == 0 and "mod ok" in r.stdout, r.stdout + r.stderr
    print("mod ok" + (" (with the real sealed part)" if len(runs) > 2 else ""))


if __name__ == "__main__":
    test_roundtrip(); print("roundtrip ok")
    test_analysis()
    test_lap_times()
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
    test_launcher()
    test_chat()
    test_post_guard()
    test_ingame()
    test_mod()
