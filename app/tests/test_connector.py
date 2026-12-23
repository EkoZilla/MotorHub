"""Self-consistency tests. They prove the decoder matches *my reading* of the doc and that the
pipeline works end to end. They do NOT prove the game's real packets decode correctly."""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

os.environ["MT_PORT"] = "33377"
tempfile.tempdir = tempfile.mkdtemp(prefix="motorhub-test-")   # everything the tests write; gone when they end
atexit.register(shutil.rmtree, tempfile.tempdir, ignore_errors=True)
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # app/: build.py; app/src: the program
sys.path[:0] = [os.path.join(APP, "src"), APP]

import protocol
import recording
import store as S

REAL_DATA_DIR = recording.data_dir   # test_layouts checks its logic; every other test writes into a temp MotorHub folder,
_DATA = os.path.join(tempfile.mkdtemp(), "MotorHub")   # never the user's, whichever test runs first or alone
recording.data_dir = lambda: _DATA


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
    print("roundtrip ok")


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
    assert all(l["time_s"] == 62.437 for l in st.laps), st.laps   # the game's own lap time, as the dashboard's Last shows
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
    st = S.Store(history_s=60)                     # two packets that swap places on the way: no new run; a restart: one
    pk = [protocol.make_packet(1 + i / 60, i) for i in range(30)]
    pk[20], pk[21] = pk[21], pk[20]
    for x in pk + [protocol.make_packet(0.1, 99)]:
        st.ingest(x)
    assert [r["label"] for r in st.runs] == ["auto: first sample", "auto: clock went backwards"], st.runs
    print("pause/silence ok")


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


def test_spawn_layout():                           # the first packets of a car still spawning: every wheel at 0,0
    import ingame
    p = protocol.decode(protocol.make_packet(1.0, 1))
    real = [(w["local_forward_m"], w["local_right_m"]) for w in p["wheels"]]
    st = S.Store()
    for w in p["wheels"]:
        w["local_forward_m"] = w["local_right_m"] = 0.0
    st.ingest(protocol.encode_v12(p))
    assert not st.runs and not st.samples, "a car without wheel positions must not start a run"
    p = protocol.decode(protocol.make_packet(1.1, 2))   # the game's slot order: right wheel first
    order = [1, 0, 3, 2]
    p["wheels"] = [p["wheels"][i] for i in order]
    for w in p["wheels"]:                          # front right worn: tells the sides apart in the in-game feed
        w["tire_damage"] = 0.3 if w["local_forward_m"] > 0 < w["local_right_m"] else 0.0
    st.ingest(protocol.encode_v12(p))
    assert sorted(st.snapshot()["wheels"]) == ["FL", "FR", "RL", "RR"], st.snapshot()["wheels"].keys()
    w = st.snapshot()["wheels"]
    assert w["FL"]["right"] < 0 < w["FR"]["right"] and w["RL"]["fwd"] < 0 < w["FL"]["fwd"], w
    assert all(pos == real[i] for pos, i in zip(st.runs[0]["wheel_pos"], order)), st.runs[0]["wheel_pos"]
    st.last_rx = time.monotonic()
    tires = [l for l in ingame.live_text(st, ["tires"]).splitlines() if l[:2] in ("t1", "t2")]
    assert tires[0].endswith(",100") and tires[1].endswith(",70"), tires
    p = protocol.decode(protocol.make_packet(1.2, 3, layout="semi"))   # a truck, slots reversed: the same four corners
    p["wheels"].reverse()
    for w in p["wheels"]:
        w["tire_damage"] = 0.3 if w["local_right_m"] > 0 and w["local_forward_m"] == max(x["local_forward_m"] for x in p["wheels"]) else 0.0
    st.ingest(protocol.encode_v12(p))
    tires = [l for l in ingame.live_text(st, ["tires"]).splitlines() if l[:1] == "t" and l[1:2].isdigit()]
    assert len(tires) == 4 and tires[0].endswith(",100") and tires[1].endswith(",70"), tires
    print("spawn layout ok")


def test_truck_layout():
    lay = S.make_layout(protocol.decode(protocol.make_packet(1.0, 1, layout="semi"))["wheels"])
    assert lay["n_axles"] == 3 and len(set(lay["labels"])) == 10, lay
    assert sorted(lay["labels"])[:4] == ["A1L", "A1R", "A2Li", "A2Lo"], lay["labels"]
    st, t = S.Store(), 0.0                         # a semi, then a car: the last minute is the car's alone
    for layout, secs in (("semi", 30), ("car", 10)):
        for _ in range(secs * 60):
            st.ingest(protocol.make_packet(t, int(t * 60), layout=layout))
            t += 1 / 60
    data, run = st.select(seconds=60)
    assert {s["run"] for s in data} == {run["id"]} and len(data[0]["w"]) == 4, (len(data), {s["run"] for s in data})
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


def test_bad_packets():                            # NaN in any float is rejected; the receiver keeps going
    import struct
    import tempfile
    pkt = bytearray(protocol.make_packet(1.5, 90))
    struct.pack_into("<f", pkt, 293, float("nan"))  # first float of wheel 0
    try:
        protocol.decode(bytes(pkt))
        raise SystemExit("NaN in a wheel accepted")
    except protocol.DecodeError:
        pass
    st = S.Store(history_s=60, record_dir=tempfile.mkdtemp())
    st.ingest(bytes(pkt))
    st.ingest(protocol.make_packet(1.5, 90))
    assert st.bad_count == 1 and st.rx_count == 1, (st.bad_count, st.rx_count)


def test_handling_no_rear_contact():               # corner samples with no rear wheel on the ground
    lay = {"labels": ["FL", "FR", "RL", "RR"], "n_axles": 2, "axle": [0, 0, 1, 1], "side": ["L", "R", "L", "R"]}
    front, rear = [0, 0.1, 0, 0, 0, 0, 1, 0], [0, 0.2, 0, 0, 0, 0, 0, 0]
    data = [{"spd": 50, "ay": 5.0, "hb": 0, "str": 0.0, "w": [front, front, rear, rear]} for _ in range(12)]
    h = S.handling_section(data, lay)
    assert h["rear_over_front_slip"] is None and h["mean_abs_slip_deg"]["rear"] is None, h


def test_wheel_missing():                          # a wheel no sample carries is left out, not a crash
    lay = {"labels": ["FL", "FR", "RL", "RR"], "n_axles": 2, "axle": [0, 0, 1, 1], "side": ["L", "R", "L", "R"]}
    w = [0, 0.1, 0.2, 80.0, 300.0, 3000.0, 1, 0.0]
    data = [{"w": [w, w]} for _ in range(12)]       # only FL and FR are in the samples
    res = S.wheel_section(data, [0.05] * 12, lay)
    assert set(res["per_wheel"]) == {"FL", "FR"}, res["per_wheel"].keys()
    assert res["per_axle"]["axle2"]["tire_c"] is None and res["per_axle"]["axle1"]["tire_c"] == 80.0, res["per_axle"]


def test_recording_folder_gone():                  # status polls go on after the folder is deleted
    import recording
    import tempfile
    st = S.Store(history_s=60, record_dir=tempfile.mkdtemp())
    rec = recording.Recorder(st, st.record_dir)
    before = rec.info()["size_mb"]
    shutil.rmtree(rec.dir)
    assert rec.info()["size_mb"] == before, before


def test_recording_write_error():                  # disk full mid-recording: it stops, its files are closed, session.json ended
    import tempfile
    st = S.Store(history_s=60, record_dir=tempfile.mkdtemp())
    feed(st, 1)
    st.start_recording()
    feed(st, 2, t_off=2)
    rec = st.rec

    def full(*a):
        raise OSError(28, "No space left on device")
    rec.write = full
    feed(st, 1, t_off=5)
    assert st.rec is None and "recording stopped" in st.last_error, st.last_error
    assert rec.files and all(f[0].closed for f in rec.files.values())
    with open(os.path.join(rec.dir, "session.json"), encoding="utf-8") as f:
        assert json.load(f)["ended"]


def test_recording_untrusted():                    # a recording from someone else: damaged, or made to do harm
    import tempfile
    import recording
    st = S.Store(history_s=60, record_dir=tempfile.mkdtemp())
    feed(st, 1)
    st.start_recording()
    feed(st, 4, t_off=2)
    good = st.stop_recording()["name"]
    with open(os.path.join(st.record_dir, good, "session.json"), encoding="utf-8") as f:
        doc = json.load(f)

    def made(name, d):
        shutil.copytree(os.path.join(st.record_dir, good), os.path.join(st.record_dir, name))
        with open(os.path.join(st.record_dir, name, "session.json"), "w", encoding="utf-8") as f:
            json.dump(d, f)
        return os.path.join(st.record_dir, name)
    for i, bad in enumerate(([], {"runs": [{"id": 1}]}, {"runs": 5}, {**doc, "runs": [{**doc["runs"][0], "samples": "many"}]},
                             {**doc, "runs": [{**doc["runs"][0], "id": "1<img src=x onerror=alert(1)>"}]},
                             {**doc, "runs": [{**doc["runs"][0], "samples": 10 ** 400}]},   # too big for a float
                             {**doc, "runs": [{**doc["runs"][0], "wheels": [{"label": "FL", "forward_m": float("nan"), "right_m": 0}]}]})):
        made(f"bad{i}", bad)
    with open(os.path.join(made("deep", doc), "session.json"), "w", encoding="utf-8") as f:
        f.write('{"runs": ' + "[" * 200000 + "]" * 200000 + "}")
    assert [r["name"] for r in recording.list_all(st.record_dir)] == [good]   # each left out; the good one still lists
    evil = made("evil", {**doc, "laps": [{"run": "<b>", "lap": 1, "time_s": 9.0, "kind": "x"}, *doc["laps"], 7,
                                      *({"run": 1, "lap": 1, "time_s": t, "kind": "x"} for t in (float("nan"), float("inf"), 10 ** 400))]})
    assert recording.load(evil).laps == doc["laps"] == recording.list_all(st.record_dir)[1]["laps"], recording.load(evil).laps
    outside = os.path.join(tempfile.mkdtemp(), "run01.csv")     # a file named outside the recording's folder is never opened
    shutil.copy(os.path.join(st.record_dir, good, "run01.csv"), outside)
    for i, name in enumerate((outside, "../" + good + "/run01.csv", 3, None)):
        d = made(f"path{i}", {**doc, "runs": [{**doc["runs"][0], "file": name}]})
        try:
            assert not recording.load(d).samples, name
        except ValueError:
            pass
    print("recording untrusted ok")


def test_write_text_parallel():                    # two threads write the same file (Install and a switch): neither fails
    import tempfile
    import recording
    p, errs = os.path.join(tempfile.mkdtemp(), "hide.txt"), []

    def write():
        try:
            for _ in range(300):
                recording.write_text(p, "x\n")
        except OSError as e:
            errs.append(e)
    ts = [threading.Thread(target=write) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errs, errs[0]


def test_receiver_reopens():                       # its socket closed and not replaced (rebind found both addresses taken)
    import socket
    st = S.Store()
    st.receiver = S.Receiver(st, port=33371)
    st.receiver.start()
    st.receiver.sock.close()
    for _ in range(60):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"junk", ("127.0.0.1", 33371))
        if st.bad_count:
            break
        time.sleep(0.1)
    assert st.bad_count and st.receiver.is_alive()


def test_receiver_survives():                      # a packet the store trips over: logged, and the next one still comes in
    import socket
    st = S.Store()
    st.receiver = S.Receiver(st, port=33372)
    ingest, said, log = st.ingest, [], S.log

    def trip(data):
        if data == b"trip":
            raise KeyError("a bug")
        ingest(data)
    st.ingest, S.log = trip, lambda *a: said.append(" ".join(map(str, a)))
    try:
        st.receiver.start()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for d in (b"trip", b"trip", protocol.make_packet(1.0, 1)):
                s.sendto(d, ("127.0.0.1", 33372))
        end = time.time() + 3
        while not st.rx_count and time.time() < end:
            time.sleep(0.02)
    finally:
        S.log = log
    assert st.rx_count == 1 and st.receiver.is_alive()
    assert len([x for x in said if "KeyError" in x]) == 1, said   # said once, not 60 times a second


def test_vehicle_changed_paused():                 # a semi right after a car, while paused: no kept sample yet, so no run of its own
    st = S.Store()
    st.ingest(protocol.make_packet(1.0, 1))
    st.latest = p = protocol.decode(protocol.make_packet(2.0, 2, layout="semi"))
    st.paused = True
    names = [w["label"] for w in st.full()["wheels"]]
    assert names == list(st.snapshot()["wheels"]) and len(set(names)) == len(p["wheels"]) > 4, names


def test_page_headers():                           # no other website can show the dashboard in a frame and get clicks on its buttons
    import http.client
    import socket
    import dashboard
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv, nonces = dashboard.start(S.Store(history_s=60), port), []
    try:
        for path in ("/", "/overlay", "/tires.js", "/api/live", "/api/stream", "/nothing-here"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", path, headers={"Host": "localhost"})
            r = c.getresponse()
            h = r.headers
            assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "SAMEORIGIN", (path, h.items())   # the HUD page shows / in a frame
            csp = dict(x.strip().split(" ", 1) for x in h["Content-Security-Policy"].split(";"))
            assert csp["frame-ancestors"] == "'self'" and csp["default-src"] == "'self'" and csp["connect-src"] == "'self'", csp
            if path in ("/", "/overlay"):          # only the page's own scripts run: text from a shared file never does
                body = r.read().decode()
                nonce = csp["script-src"].split("'nonce-")[1].split("'")[0]
                assert "'unsafe-inline'" not in csp["script-src"] and len(nonce) > 20 and nonce not in nonces, csp
                assert f'<script nonce="{nonce}">' in body and "<script>" not in body
                nonces.append(nonce)
            c.close()
    finally:
        srv.shutdown()
    print("page headers ok")


def test_button_error_logged():                    # a button that fails because of a bug leaves a trace; a plain "no" doesn't
    import http.client
    import socket
    import dashboard
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    st, said, log = S.Store(history_s=60), [], S.log
    st.start_recording = lambda: {}["bug"]
    srv = dashboard.start(st, port)
    S.log = lambda *a: said.append(" ".join(map(str, a)))
    try:
        def post(path, body):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json", "Host": "localhost"})
            code = c.getresponse().status
            c.close()
            return code
        assert post("/api/layouts", {"pages": 1}) == 400 and not said, said
        assert post("/api/record", {"on": True}) == 400
        assert len(said) == 1 and "KeyError" in said[0] and "/api/record" in said[0], said
    finally:
        S.log = log
        srv.shutdown()
    print("button error logged ok")


def test_post_guard():                           # other websites can't POST: only the exact JSON type, from this PC's names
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
        assert lines.index("MotorHubMods : 1") < lines.index("; Built-in keybinds, do not move up!"), lines   # the mod loader too
        assert os.path.isfile(os.path.join(w, "ue4ss", "Mods", "MotorHubMods", "Scripts", "main.lua"))
        hide = os.path.join(w, "ue4ss", "Mods", "MotorHubHUD", "hide.txt")
        with open(hide) as f:
            assert f.read().split() == [bytes(b ^ 90 for b in bytes.fromhex("0e3b393235173f2e3f28")).decode(), bytes(b ^ 90 for b in bytes.fromhex("0e3b393235373f2e3f28193b342c3b29")).decode(), bytes(b ^ 90 for b in bytes.fromhex("1d3f3b28")).decode(), bytes(b ^ 90 for b in bytes.fromhex("1d3f3b280d333e3d3f2e")).decode(), bytes(b ^ 90 for b in bytes.fromhex("19332839363f13373b3d3f")).decode()]
        assert os.path.isfile(os.path.join(w, "ue4ss", "Mods", "MotorHubHUD", "Scripts", "main.lua"))
        saved = {}
        r = ingame.action({"cmd": "hide", "hide": ["speed", "nope"]}, {"ingame_dir": w}, lambda **k: saved.update(k))
        assert r["ok"] and saved == {"ingame_hide": ["speed"]}, (r, saved)
        with open(hide) as f:
            assert f.read().split() == [bytes(b ^ 90 for b in bytes.fromhex("1e333d332e3b36092a3f3f3e35373f2e3f28")).decode()]
        assert not st["outdated"] and not ingame.outdated(w) and len(ingame.bundle_id()) == 12
        lua = os.path.join("ue4ss", "Mods", "MotorHubHUD", "Scripts", "main.lua")
        loader = os.path.join("ue4ss", "Mods", "MotorHubMods", "Scripts", "main.lua")
        with open(os.path.join(w, lua), "w") as f:
            f.write("-- an older MotorHub's mod")
        os.remove(os.path.join(w, loader))          # a mod that is new in this MotorHub
        mtxt = os.path.join(w, "ue4ss", "Mods", "mods.txt")
        with open(mtxt) as f:
            kept = [l for l in f.read().splitlines() if not l.startswith("MotorHubMods")]
        with open(mtxt, "w") as f:
            f.write("\n".join(kept) + "\n")
        assert sorted(ingame.outdated(w)) == sorted([lua, loader]) and ingame.status(w, [])["outdated"], ingame.outdated(w)
        nb = len(ingame.backups())
        ingame.game_running = lambda: True
        try:
            ingame.update(w)
            raise AssertionError("updated while the game runs")
        except RuntimeError:
            pass
        ingame.game_running = lambda: False
        assert "Updated" in ingame.update(w)
        assert not ingame.outdated(w) and len(ingame.backups()) == nb   # Update only copies MotorHub's mods: no backup, no download
        with open(hide) as f:
            assert f.read().split() == [bytes(b ^ 90 for b in bytes.fromhex("1e333d332e3b36092a3f3f3e35373f2e3f28")).decode()]        # the player's pieces stay
        with open(mtxt) as f:
            assert "MotorHubMods : 1" in f.read().splitlines()        # the new mod is switched on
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
        manifest = os.path.join(lib, "steamapps", f"appmanifest_{ingame.APP_ID}.acf")   # Restore checks the game's build
        with open(manifest, "w") as f:
            f.write('"AppState"\n{\n\t"buildid"\t\t"100"\n}\n')
        ingame.install(w, ["rpm"], zip_bytes=good, sha256=sha(good))
        new = ingame.backups()[-1]["name"]
        with open(manifest, "w") as f:
            f.write('"AppState"\n{\n\t"buildid"\t\t"101"\n}\n')   # Steam updated the game since
        for bad in ("older version", "damaged", "missing"):
            try:
                ingame.restore(w, new)
                raise AssertionError(f"restore with a backup {bad} accepted")
            except RuntimeError as e:
                assert bad in str(e) and ingame.mod_present(w), e   # nothing removed
            exe = os.path.join(ingame.backup_root(), new, "Win64", ingame.EXE)
            if bad == "older version":   # the next try: the same build, but a backup file with other bytes (same size)
                with open(manifest, "w") as f:
                    f.write('"AppState"\n{\n\t"buildid"\t\t"100"\n}\n')
                with open(exe, "wb") as f:
                    f.write(b"gone exe")
            elif bad == "damaged":       # then: a file gone from the backup
                os.remove(exe)
        ingame.remove(w)
        os.remove(manifest)
        ingame.install(w, ["rpm"], zip_bytes=good, sha256=sha(good))
        built = os.path.join(lib, ingame.GAME, "MotorTown", "Content", "Paks", "MotorHub_P.pak")
        os.makedirs(os.path.dirname(built))
        open(built, "wb").close()                  # Game mods' built pak goes with Remove too
        ingame.remove(w)
        assert not os.path.exists(built)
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
        assert not os.path.exists(os.path.join(w, "ue4ss", "Mods", "MotorHubMods"))
        w2 = os.path.join(t, "lib2", ingame.GAME, ingame.WIN64)   # a copy that fails midway (full disk)
        os.makedirs(os.path.join(w2, "D3D12"))
        for rel, data in game.items():
            with open(os.path.join(w2, rel), "wb") as f:
                f.write(data)
        real_copy2, real_cfo = shutil.copy2, shutil.copyfileobj

        def fails_on(real, n):   # the n-th call raises
            calls = []

            def f(*a, **k):
                calls.append(1)
                if len(calls) == n:
                    raise OSError("disk full")
                return real(*a, **k)
            return f
        before = sorted(os.listdir(ingame.backup_root()))
        shutil.copy2 = fails_on(real_copy2, 2)
        try:
            ingame.backup(w2)
            raise AssertionError("backup with a failed copy accepted")
        except OSError:
            pass
        finally:
            shutil.copy2 = real_copy2
        assert sorted(os.listdir(ingame.backup_root())) == before, os.listdir(ingame.backup_root())   # no half-made folder left
        shutil.copyfileobj = fails_on(real_cfo, 2)   # UE4SS: dwmapi.dll copied, ue4ss/UE4SS.dll cut short
        try:
            ingame.install(w2, ["rpm"], zip_bytes=good, sha256=sha(good))
            raise AssertionError("install with a failed copy went on")
        except OSError:
            pass
        finally:
            shutil.copyfileobj = real_cfo
        added = ingame.load_record()["added"]
        assert "dwmapi.dll" in added and os.path.join("ue4ss", "UE4SS.dll") in added, added
        ingame.remove(w2)
        assert not os.path.exists(os.path.join(w2, "dwmapi.dll")) and not os.path.exists(os.path.join(w2, "ue4ss")), ingame._files(w2)
        assert sorted(ingame._files(w2)) == sorted(game), ingame._files(w2)
        ingame.install(w2, ["rpm"], zip_bytes=good, sha256=sha(good))   # and the next Install is not refused as another tool's
        assert ingame.status(w2, [])["ours"]
        ingame.remove(w2)
        st = S.Store(history_s=60)                     # live.txt: what the mod draws
        assert ingame.live_text(st, ["speed"]) == "on=0\n"
        feed(st, 2)
        st.last_rx = time.monotonic()
        v = dict(l.split("=", 1) for l in ingame.live_text(st, ["speed", "tires"]).splitlines())
        assert abs(float(v["t"]) - time.time()) < 3 and (S.WIN or ingame.live_path(w) == "/dev/shm/motorhub/live.txt"), v   # Linux: RAM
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


def test_live_folder():                            # Linux: live.txt's folder in /dev/shm is this user's own, or it isn't used
    import ingame
    if S.WIN:
        return print("live folder skipped (Windows)")
    real, d = ingame.SHM, tempfile.mkdtemp()
    try:
        ingame.SHM = os.path.join(d, "motorhub")
        assert ingame.live_path("w") == os.path.join(d, "motorhub", "live.txt") and os.stat(ingame.SHM).st_mode & 0o777 == 0o700
        os.chmod(ingame.SHM, 0o777)                # made by hand, open to all: closed again
        ingame.live_path("w")
        assert os.stat(ingame.SHM).st_mode & 0o777 == 0o700
        os.symlink(ingame.SHM, os.path.join(d, "link"))
        for other in (os.path.join(d, "link"), "/usr"):   # a link (someone else's folder at the end of it), or another account's folder
            ingame.SHM = other
            try:
                ingame.live_path("w")
                raise AssertionError(f"wrote into {other}")
            except OSError:
                pass
    finally:
        ingame.SHM = real
    print("live folder ok")


def test_update_check():
    import app
    import ssl
    if not S.WIN:   # the Linux build's OpenSSL finds no certificates of its own: the system's are loaded instead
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
    assert REAL_DATA_DIR.__wrapped__() == recording.user_dir(), REAL_DATA_DIR.__wrapped__()
    recording.app_dir = lambda: d
    assert REAL_DATA_DIR.__wrapped__() == os.path.join(d, "MotorHub")
    recording.app_dir = real_app_dir
    d = os.path.join(d, "MotorHub")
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


def test_stream():                                 # /api/stream: an event after a packet, nothing without one, its thread ends with the client
    import socket
    import dashboard
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    st = S.Store(history_s=60)
    srv = dashboard.start(st, port)
    try:
        before = threading.active_count()
        c = socket.create_connection(("127.0.0.1", port), timeout=5)
        c.sendall(b"GET /api/stream?hz=30 HTTP/1.1\r\nHost: localhost\r\n\r\n")
        buf = b""

        def events(until):              # (name, data) of every event read until until(buf)
            nonlocal buf
            end = time.time() + 5
            while not until(buf) and time.time() < end:
                buf += c.recv(65536)
            assert until(buf), buf[-300:]
            return [(e.split(b"\n")[0][7:].decode(), json.loads(e.split(b"data: ", 1)[1]))
                    for e in buf.split(b"\n\n") if e.startswith(b"event: ")]
        ev = events(lambda b: b.count(b"event: ") >= 2)       # at once: what there is (no packet yet)
        assert b"text/event-stream" in buf and b"retry: 1000" in buf, buf[:300]
        assert ev[0][0] == "live" and ev[0][1]["status"]["packets_ok"] == 0 and "error" in ev[0][1]["snap"], ev[0]
        assert ev[1][0] == "full" and "error" in ev[1][1], ev[1]
        time.sleep(0.6)                 # no packet: nothing sent (receiving and recording didn't change)
        c.setblocking(False)
        try:
            assert c.recv(65536) == b"", "sent without new data"
        except BlockingIOError:
            pass
        c.setblocking(True)
        c.settimeout(5)
        buf = b""
        t0 = time.monotonic()
        st.ingest(protocol.make_packet(3.0, 7))
        ev = events(lambda b: b"event: live" in b and b"event: full" in b and b.endswith(b"\n\n"))
        assert time.monotonic() - t0 < 0.5
        live = [d for n, d in ev if n == "live"][-1]
        full = [d for n, d in ev if n == "full"][-1]
        assert live["status"]["packets_ok"] == 1 and live["snap"]["speed_kmh"] > 0, live
        assert set(live) == {"status", "snap"} and full["frame_number"] == 7
        assert threading.active_count() == before + 1, (before, threading.active_count())   # one thread for the client
        c.close()
        end = time.time() + 2
        while threading.active_count() > before and time.time() < end:
            time.sleep(0.02)
        assert threading.active_count() == before, "the stream's thread outlived its client"
        assert time.time() < end - 1.5, "closed stream noticed late"   # within half a second (the idle wait)
    finally:
        srv.shutdown()
    print("stream ok")


def test_stream_rate():                            # driving (60 packets a second): the page gets its 20 a second, not half of it
    import socket
    import dashboard
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    st = S.Store(history_s=60)
    srv, on = dashboard.start(st, port), True

    def drive():
        n = 0
        while on:
            st.ingest(protocol.make_packet(n / 60, n))
            n += 1
            time.sleep(1 / 60)
    t = threading.Thread(target=drive, daemon=True)
    t.start()
    try:
        c = socket.create_connection(("127.0.0.1", port), timeout=5)
        c.sendall(b"GET /api/stream?hz=20 HTTP/1.1\r\nHost: localhost\r\n\r\n")
        buf, end = b"", time.monotonic() + 2
        while time.monotonic() < end:
            buf += c.recv(65536)
        c.close()
    finally:
        on = False
        t.join()
        srv.shutdown()
    live, full = buf.count(b"event: live") / 2, buf.count(b"event: full") / 2
    assert 15 <= live <= 21 and 3.5 <= full <= 6, (live, full)
    print("stream rate ok")


def test_dashboard_pages():                         # the built-in dashboards and the page's work while hidden
    import re
    with open(os.path.join(APP, "src", "dashboard.html"), encoding="utf-8") as f:
        page = f.read()
    panels = set(re.findall(r"(\w+): \['", page[page.index("const PANELS"):page.index("const it =")]))
    block = page[page.index("const DEFAULT_PAGES"):page.index("const OLD_DEFAULTS")]
    pages = dict(re.findall(r"\{id: '(\w+)'.*?items: \[(.*?)\]\}", block, re.S))
    assert set(pages) == {"cockpit", "tunes", "stats"}, pages.keys()
    items = {k: [(p, *map(int, n)) for p, *n in re.findall(r"it\('(\w+)', (\d+), (\d+), (\d+), (\d+)\)", v)] for k, v in pages.items()}
    for k, its in items.items():
        assert len({i[0] for i in its}) == len(its) and {i[0] for i in its} <= panels, k
        for n, (p, x, y, w, h) in enumerate(its):
            assert x + w <= 24 and w >= 2 and h >= 2, (k, p)
            for q, x2, y2, w2, h2 in its[n + 1:]:
                assert not (x < x2 + w2 and x2 < x + w and y < y2 + h2 and y2 < y + h), (k, p, q)   # no two panels overlap
    cockpit = {i[0] for i in items["cockpit"]}
    assert "motion" not in cockpit and "motion" in {i[0] for i in items["stats"]} and len(cockpit) < 16
    sig = lambda its: " ".join(",".join(map(str, i)) for i in its)
    old = dict(re.findall(r"(\w+): \['(.*?)'\]", page[page.index("const OLD_DEFAULTS"):page.index("const layoutSig")].replace("' +\n    '", ""), re.S))
    assert old and all(sig(items[k]) not in v for k, v in old.items()), old   # an old default opens as today's, never the other way round
    assert "backdrop-filter" not in page   # nothing blurred behind: the panels under it change 10 times a second
    assert '<div id="toast" role="status"' in page and "appmsg" not in page   # one place for messages: the toast
    assert not re.search(r"\$\{[rl]\.(id|run|lap)\}", page), "a recording's run or lap number goes into the page unescaped"
    assert not re.search(r"<[^>]*\son\w+=", page)      # inline handlers: the page's security policy blocks them
    bars = set(re.findall(r'class="savebar" id="(\w+)"', page))
    forms = set(re.findall(r"^  (\w+): \{fields:", page[page.index("const FORMS"):page.index("const fvals")], re.M))
    assert bars and bars == forms, (bars, forms)   # every save bar has its form's fields and save, and only those
    for f in ("pollLive", "pollFull", "pollAnalysis", "pollRuns"):
        body = page[page.index(f"async function {f}()"):][:900]
        assert "awake()" in body, f   # a minimized window polls nothing (Full only slowly, for the map) and draws nothing
    print("dashboard pages ok")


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


def test_close_reason():                           # the log's last line says why MotorHub closed: none = a crash
    import signal
    import tempfile
    d = tempfile.mkdtemp()
    run = ("import os, sys, time\nsys.path.insert(0, sys.argv[1])\nimport recording, store as S\n"
           "recording.data_dir = lambda: sys.argv[2]\nS.start_log(sys.argv[3])\n"
           "if sys.argv[3] == 'error': 1 / 0\n"
           "if sys.argv[3] == 'signal':\n    S.from_env()\n    print('up', flush=True)\n    time.sleep(20)\n")
    env = {**os.environ, "MT_PORT": "33376", "MT_RECORD_DIR": os.path.join(d, "rec")}

    def last(how):
        p = subprocess.Popen([sys.executable, "-c", run, os.path.join(APP, "src"), d, how], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        if how == "signal":
            assert p.stdout.readline().strip() == "up"
            p.send_signal(signal.SIGTERM)
        p.communicate(timeout=10)
        name = max(f for f in os.listdir(os.path.join(d, "logs")) if f.endswith(f"_{how}.log"))
        with open(os.path.join(d, "logs", name), encoding="utf-8") as f:
            return f.read().rstrip().splitlines()[-1]
    assert last("done").endswith(" closed: exit")
    assert last("error").endswith(" closed: error")
    if os.name != "nt":                              # Windows: SIGTERM ends a process without running its handler
        assert last("signal").endswith(" closed: signal")
    print("close reason ok")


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
    run = app.window.timer(lambda: 1 / 0, n.append)       # an error in a GLib timer: logged once, the timer keeps going
    assert run(None) == 1 and run(None) == 1 and len(n) == 1 and "ZeroDivisionError" in n[0]
    app.save_settings(bind="127.0.0.1", only=None, overlay=None)
    print("settings saves ok")


def test_settings_bad():                           # after test_layouts: a settings.json that can't be read is copied, not lost
    import app
    import recording
    p = os.path.join(recording.data_dir(), recording.SETTINGS)
    keep = open(p, encoding="utf-8").read()
    try:
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"bind": "0.0.0.0", ')
        assert app.load_settings() == {} and open(p + ".bad", encoding="utf-8").read() == '{"bind": "0.0.0.0", '
        app.save_settings(only=None)
        with open(p, "w", encoding="utf-8") as f:
            f.write("broken again")
        assert app.load_settings() == {} and open(p + ".bad", encoding="utf-8").read() == '{"bind": "0.0.0.0", '   # the first kept
    finally:
        os.remove(p + ".bad")
        with open(p, "w", encoding="utf-8") as f:
            f.write(keep)
    print("settings bad ok")


def test_files_unreadable():                       # layouts, chats and settings that can't be read are never written over blindly
    import dashboard
    import recording
    d, real = tempfile.mkdtemp(), recording.data_dir
    recording.data_dir = lambda: d
    try:
        doc = {"version": 1, "pages": [{"id": "mine", "name": "Mine", "items": []}]}
        for name, read in ((dashboard.LAYOUTS, dashboard.load_layouts), ("chats.json", __import__("claude").load_chats)):
            p = os.path.join(d, name)
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"pages": [{"id": "mine", ')         # cut off (a disk error, a hand edit)
            assert not read() and open(p + ".bad", encoding="utf-8").read() == '{"pages": [{"id": "mine", ', name
        dashboard.save_layouts(doc)
        assert dashboard.load_layouts() == doc
        p = os.path.join(d, dashboard.LAYOUTS)
        os.remove(p)
        os.mkdir(p)                                          # there, but can't be read now (stands for no permission, a locked file)
        try:
            dashboard.load_layouts()
            raise AssertionError("unreadable layouts taken for none: the page would save its defaults over them")
        except OSError:
            pass
        p = os.path.join(d, recording.SETTINGS)
        os.mkdir(p)
        assert recording.load_settings() == {}               # the app still starts
        try:
            recording.save_settings(bind="0.0.0.0")
            raise AssertionError("saved over settings that couldn't be read")
        except OSError:
            pass
    finally:
        recording.data_dir = real
    print("files unreadable ok")


def test_log_in_signal():                          # SIGTERM while the main thread writes a log line: no deadlock with itself
    done = []

    def both():
        with S._log_lock:                          # where the signal's own log() lands: the same thread, mid-write
            S.log("test: a line inside a line")
            done.append(1)
    keep, S._log_file = S._log_file, open(os.path.join(tempfile.mkdtemp(), "x.log"), "a", encoding="utf-8")
    try:
        t = threading.Thread(target=both, daemon=True)
        t.start()
        t.join(3)
    finally:
        S._log_file.close()
        S._log_file = keep
    assert done, "log() waits for itself"


def test_welcome():                                # after test_layouts: settings.json in its temp folder
    import types
    import app
    import dashboard
    app.save_settings(data_seen=None, welcome_skip=None)
    assert app.welcome_due()
    st = S.Store()

    class Proc:                                   # Send test data's process: running while code is None
        code = None
        def poll(self):
            return self.code
    real, app.sim = app.sim, Proc()
    try:
        t = threading.Thread(target=app.watch_first_data, args=(st, 0.02), daemon=True)
        t.start()
        st.ingest(protocol.make_packet(1.0, 1))      # test data: doesn't count as the game's
        time.sleep(0.15)
        assert t.is_alive() and app.welcome_due() and not app.load_settings().get("data_seen")
        app.sim.code = 0                              # test data stopped; then the game sends
        time.sleep(0.1)
        st.ingest(protocol.make_packet(1.1, 2))
        t.join(2)
        assert not t.is_alive() and app.load_settings()["data_seen"] is True and not app.welcome_due()
    finally:
        app.sim = real
    app.save_settings(data_seen=None)
    assert app.welcome_due() and app.action("welcome_skip")["ok"] and not app.welcome_due()   # Skip / Done
    app.save_settings(data_seen=True)
    app.watch_first_data(st)                      # remembered already: returns at once
    app.save_settings(data_seen=None, welcome_skip=None)
    assert dashboard.receiver_info(st) is None    # no receiver: nothing to show
    st.receiver = types.SimpleNamespace(bind="127.0.0.1", only=None, port=33390, last_from="127.0.0.1", ignored=0, ignored_from=None)
    info = dashboard.receiver_info(st)            # the setup steps' address, port and rx (browser too)
    assert info["bind"] == "127.0.0.1" and info["port"] == 33390 and info["lan_ip"] is None and info["rx"]["ok"] == 2, info
    try:
        app.action("guide", {"page": "../x"}); assert False, "a guide page outside the list was opened"
    except ValueError:
        pass
    print("welcome ok")


def test_welcome_test_data():                      # Send test data isn't the game: the setup steps get told so
    import app
    st = S.Store()

    class Proc:                                   # Send test data's process: running until done is set
        def __init__(self):
            self.done = threading.Event()
        def poll(self):
            return 0 if self.done.is_set() else None
        def wait(self):
            self.done.wait()
    real, app.sim = (app.sim, app.test_rx, app.test_wait), Proc()
    app.test_rx = app.test_wait = 0
    try:
        app.count_test_data(st, app.sim, after=0.05)
        assert app.test_data() == {"on": True, "packets": 0}, app.test_data()
        for i in range(3):
            st.ingest(protocol.make_packet(1.0 + i / 20, i + 1))
        app.sim.done.set()
        assert app.test_data()["on"]              # a moment after it stopped still counts as test data
        for _ in range(100):
            if not app.test_data()["on"]:
                break
            time.sleep(0.02)
        assert app.test_data() == {"on": False, "packets": 3}, app.test_data()
        st.ingest(protocol.make_packet(2.0, 9))      # the game: counted as rx, not as test data
        assert st.rx_count - app.test_data()["packets"] == 1
    finally:
        app.sim, app.test_rx, app.test_wait = real
    print("welcome test data ok")


def test_welcome_upgrade():                        # after test_layouts: settings.json in its temp folder
    import app
    keep, real = app.load_settings(), S.VERSION
    try:
        for k in ("data_seen", "welcome_skip", "version"):
            keep.setdefault(k, None)
        app.save_settings(data_seen=None, welcome_skip=None, version=None)
        s = app.load_settings(); s.pop("data_seen"); s.pop("version"); s.pop("welcome_skip")
        import recording
        recording.write_json(os.path.join(recording.data_dir(), recording.SETTINGS), {**s, "version": "0.5.0"}, indent=1)
        app.note_version()                        # settings.json from a version before the setup steps: MotorHub ran here
        assert not app.welcome_due() and app.load_settings()["data_seen"] is True, app.load_settings()
        recording.write_json(os.path.join(recording.data_dir(), recording.SETTINGS), s, indent=1)
        S.VERSION = "0.6.0"
        app.note_version()                        # first start ever: the steps open, and still at the next start
        assert app.welcome_due() and app.load_settings()["version"] == "0.6.0" and app.load_settings()["data_seen"] is False
        app.note_version()
        assert app.welcome_due()
    finally:
        S.VERSION, app.updated = real, None
        app.save_settings(**keep)
    print("welcome upgrade ok")


def test_gtk_signals():                            # Linux: SIGTERM ends gtk_main even when the save before it fails
    import app

    class Gtk:
        quit = 0
        def gtk_main_quit(self):
            self.quit += 1

    class Gobj:
        def g_unix_signal_add(self, sig, fn, data):
            pass

    def before():
        raise OSError("disk full")
    gtk, why = Gtk(), S._close["why"]
    try:
        keep = app.window.gtk_signals(gtk, Gobj(), before)
        assert keep[0](None) == 0 and gtk.quit == 1, gtk.quit   # removed after it ran, and gtk_main ends
    finally:
        S._close["why"] = why
    print("gtk signals ok")


def test_quit_saves_fail():                        # Quit quits even when the recording or the window's place can't be saved
    import app
    store, cleanup, timer, places, why = app.store, app.cleanup, app.threading.Timer, app.window.save_places, S._close["why"]
    ran = []

    class Later:
        def __init__(self, s, fn):
            pass

        def start(self):
            ran.append("exit")

    def fail(*a):
        raise OSError(28, "No space left on device")
    app.store = type("St", (), {"stop_recording": fail})()
    app.window.save_places, app.cleanup, app.threading.Timer = fail, lambda: ran.append("cleanup"), Later
    try:
        assert app.action("quit")["ok"] and ran == ["cleanup", "exit"], ran
    finally:
        app.store, app.cleanup, app.threading.Timer, app.window.save_places, S._close["why"] = store, cleanup, timer, places, why
    print("quit saves fail ok")


def test_terminal_cmd():                           # Claude and SteamCMD in a terminal window
    win = S.WIN
    try:
        S.WIN = True                               # Windows: an & in a path (the account name) stays inside the quotes
        assert S.terminal_cmd(["claude", "--mcp-config", r"C:\Users\Tom & Jo\AppData\Local\Temp\motorhub-mcp.json"]) == \
            r'cmd /s /c "claude --mcp-config "C:\Users\Tom & Jo\AppData\Local\Temp\motorhub-mcp.json""'
        assert S.terminal_cmd(["claude", "--mcp-config", r"C:\Users\Tom&Jo\m.json"]) == r'cmd /s /c "claude --mcp-config "C:\Users\Tom&Jo\m.json""'
        assert S.terminal_cmd(["C:\\my steam\\steamcmd.exe", "+quit"], keep=True) == 'cmd /s /k ""C:\\my steam\\steamcmd.exe" +quit"'
        S.WIN = False                              # Linux: SteamCMD's window stays open at the end, so a failed login can be read
        c = S.terminal_cmd(["steamcmd", "+quit"], keep=True, term=["xterm", "-e"])
        assert c[:2] == ["xterm", "-e"] and c[-2:] == ["steamcmd", "+quit"] and any("read" in a for a in c), c
        assert S.terminal_cmd(["claude"], term=["xterm", "-e"]) == ["xterm", "-e", "claude"]
    finally:
        S.WIN = win
    print("terminal cmd ok")


def test_overlay():                                # the overlay's commands that open no window (page, hide, size, toggle, lock, reset)
    import re
    import window
    ids = re.findall(r'class="[^"]*\bit\b[^"]*" id="(\w+)"', open(os.path.join(APP, "src", "overlay.html"), encoding="utf-8").read())
    assert [p[0] for p in window.hud_state()["pieces"]] == ids, ids   # the page's Pieces list names overlay.html's pieces
    assert window.overlay("page", {"page": "cockpit"})["ok"] and window.hud_state()["page"] == "cockpit"
    assert window.overlay("hide", {"hide": ["fuelg"]})["ok"] and window.hud_state()["hide"] == ["fuelg"]
    for bad in ("fuelg", ["x" * 21], ["a"] * 21, [1]):   # not a list of short names: refused, nothing hidden
        assert not window.overlay("hide", {"hide": bad})["ok"] and window.hud_state()["hide"] == [], bad
    assert not window.overlay("size", {"w": "x", "h": 1})["ok"]
    for cmd in ("toggle", "lock"):                 # the hotkey or Lock while it is closed
        r = window.overlay(cmd)
        assert not r["ok"] and "not open" in r["message"] and not window.hud_state()["locked"], r
    n = window.hud_reset
    assert window.overlay("reset")["ok"] and window.hud_reset == n + 1 and window.hud_state()["page"] == ""
    assert window.overlay("close")["ok"] and not window.hud_state()["open"]
    print("overlay ok")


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
    import claude
    import recording
    d = tempfile.mkdtemp()
    fake = os.path.join(d, "claude")
    with open(fake, "w") as f:   # answers each stream-json message like claude -p: init, text, a tool, result
        f.write("#!" + sys.executable + "\nimport json, sys\n"
                f"open({os.path.join(d, 'args.json')!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
                "say = lambda **e: print(json.dumps(e), flush=True)\n"
                "say(type='system', subtype='init', session_id='s1', mcp_servers=[{'name': 'motorhub', 'status': 'connected'}])\n"
                "for line in sys.stdin:\n"
                "    q = json.loads(line)['message']['content']\n"
                "    say(type='assistant', message={'content': [{'type': 'tool_use', 'name': 'mcp__motorhub__live_snapshot'}]})\n"
                "    say(type='assistant', message={'content': [{'type': 'text', 'text': 'echo ' + q}]})\n"
                "    say(type='result', subtype='success', is_error=False, session_id='s1')\n")
    os.chmod(fake, 0o755)
    setup, store, data = claude.claude_setup, app.store, recording.data_dir
    recording.data_dir = lambda: d                 # chats.json goes here, never into the real app folder
    claude.claude_setup = lambda: (fake, os.path.join(d, "mcp.json"))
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
        assert claude.chat_session == "s1" and app.store.receiver.forward == ("127.0.0.1", claude.CLAUDE_UDP)
        with open(os.path.join(d, "args.json"), encoding="utf-8") as f:
            args = json.load(f)
        assert args[args.index("--tools") + 1] == "" and "--strict-mcp-config" in args and \
            args[args.index("--allowedTools") + 1] == "mcp__motorhub", args   # none of Claude Code's own tools: no commands, no files
        assert app.action("chat_poll", {"since": 3})["items"] == []
        app.action("chat_new")
        assert app.action("chat_poll", {"since": 3})["n"] == 0 and claude.chat_session is None and not S.running(claude.chat)
        assert app.action("chat_list")["chats"][0]["id"] == "s1" and app.action("chat_list")["chats"][0]["title"] == "hi"   # saved after the answer
        assert app.action("chat_open", {"id": "s1"})["ok"] and claude.chat_session == "s1" and len(claude.chat_items) == 3   # reopened, goes on with --resume
        assert not app.action("chat_open", {"id": "gone"})["ok"]
        stopped = types.SimpleNamespace(returncode=-9, wait=lambda: -9, stdout=iter(   # a chat stopped while answering: its last
            ['{"type": "assistant", "message": {"content": [{"type": "text", "text": "late"}]}}\n']))   # lines go nowhere
        n, claude.chat_busy = len(claude.chat_items), True
        claude.chat_read(stopped)
        assert len(claude.chat_items) == n and claude.chat_busy, claude.chat_items   # nor does it end the open chat's answer
        claude.chat_busy = False
    finally:
        app.action("chat_new")                     # before data_dir goes back: it saves the open chat
        claude.claude_setup, app.store, recording.data_dir = setup, store, data
    print("chat ok")


def pak(path, files, encrypted=False):
    """A .pak of version 11 holding only a file list (the part mods.pak_files reads), as UnrealPak and repak write it."""
    import struct
    fs = lambda s: struct.pack("<i", len(s.encode()) + 1) + s.encode() + b"\0"
    dirs = {}
    for f in files:
        d, n = f.rsplit("/", 1)
        dirs.setdefault(d + "/", []).append(n)
    fdi = struct.pack("<i", len(dirs)) + b"".join(fs(d) + struct.pack("<i", len(ns)) + b"".join(fs(n) + struct.pack("<i", i) for i, n in enumerate(ns))
                                                  for d, ns in dirs.items())
    head = b"x" * 16                               # where the files' data would be
    index_at = len(head)
    index_len = len(fs("../../../")) + 4 + 8 + 4 + 4 + 8 + 8 + 20 + 4 + 4
    fdi_at = index_at + index_len
    index = fs("../../../") + struct.pack("<iQIIQQ", len(files), 0, 0, 1, fdi_at, len(fdi)) + b"\0" * 20 + struct.pack("<ii", 0, 0)
    assert len(index) == index_len
    foot = b"\0" * 16 + bytes([encrypted]) + struct.pack("<IiQQ", 0x5A6F12E1, 11, index_at, len(index)) + b"\0" * 20 + b"\0" * 160
    with open(path, "wb") as f:
        f.write(head + index + fdi + foot)


def test_pak():
    import hashlib
    import struct
    import tempfile
    import pak as P
    t = tempfile.mkdtemp()
    a, b, out = (os.path.join(t, n) for n in ("a.pak", "b.pak", "out.pak"))
    C = "MotorTown/Content/"
    P.make(a, {C + "A/DT_A.uasset": b"a1", C + "A/DT_A.uexp": (b"a2" * 50, 1)}, ("Oodle",))
    P.make(b, {C + "B/x.uasset": (b"bb", 1), C + "A/DT_A.uasset": b"B!"}, ("Zlib", "Oodle"))
    A, B = P.read(a), P.read(b)
    assert [f["path"] for f in A["files"]] == [C + "A/DT_A.uasset", C + "A/DT_A.uexp"] and A["methods"] == ["Oodle"], A
    raw = lambda f: open(f["src"], "rb").read()[f["start"]:f["start"] + f["size"]]
    uexp = A["files"][1]
    moved = C + "MotorHub/a/A/DT_A.uexp"
    P.write(out, B["files"] + [dict(uexp, path=moved)])
    O = P.read(out)
    got = {f["path"]: f for f in O["files"]}
    assert sorted(got) == sorted([C + "B/x.uasset", C + "A/DT_A.uasset", moved]), sorted(got)
    assert raw(got[moved]) == raw(uexp) and raw(got[C + "A/DT_A.uasset"]) == raw(B["files"][1])
    name = lambda f, pk: pk["methods"][f["method"] - 1] if f["method"] else None
    assert name(got[C + "B/x.uasset"], O) == "Zlib" and name(got[moved], O) == "Oodle" and name(got[C + "A/DT_A.uasset"], O) is None
    assert sorted(P.pak_files(out)) == sorted(got)
    first = open(out, "rb").read()
    P.write(out, B["files"] + [dict(uexp, path=moved)])
    assert open(out, "rb").read() == first, "not deterministic"
    try:
        P.write(out, B["files"] + B["files"][:1])
        raise AssertionError("duplicate path written")
    except ValueError:
        pass
    pak(os.path.join(t, "enc.pak"), [C + "x.uasset"], encrypted=True)
    try:
        P.read(os.path.join(t, "enc.pak"))
        raise AssertionError("encrypted pak read")
    except ValueError:
        pass
    idx_at = lambda b: struct.unpack_from("<Q", b, len(b) - P.FOOT + 25)[0]   # an entry with the encryption bit: refused
    b = bytearray(open(a, "rb").read())
    e = A["files"][0]["enc"]
    k = b.index(e, idx_at(b))
    struct.pack_into("<I", b, k, struct.unpack_from("<I", e)[0] | 1 << 22)
    n = struct.unpack_from("<Q", b, len(b) - P.FOOT + 33)[0]
    b[len(b) - P.FOOT + 41:len(b) - P.FOOT + 61] = hashlib.sha1(b[idx_at(b):idx_at(b) + n]).digest()
    open(a, "wb").write(b)
    try:
        P.read(a)
        raise AssertionError("encrypted entry read")
    except ValueError as x:
        assert "encrypted" in str(x), x
    good = open(out, "rb").read()                  # damaged downloads: always a ValueError the Game mods page can say, never a
    foot = len(good) - P.FOOT                      # MemoryError or OverflowError that takes the whole page down
    damaged = os.path.join(t, "damaged.pak")
    for name, at, v in (("index offset", 25, 1 << 62), ("index size", 33, 1 << 62), ("index offset", 25, (1 << 64) - 1), ("index size", 33, foot + 1)):
        b = bytearray(good)
        struct.pack_into("<Q", b, foot + at, v)
        open(damaged, "wb").write(b)
        for read in (P.pak_files, P.read):
            try:
                read(damaged)
                raise AssertionError(f"damaged {name} read")
            except ValueError:
                pass
    i = idx_at(good)
    _, j = P._fstr_read(good[i:], 0)
    fdi = i + j + 12 + 40 + 4                      # the full directory index's offset and size, in the index
    for at, v in ((0, 1 << 62), (8, 1 << 62)):
        b = bytearray(good)
        struct.pack_into("<Q", b, fdi + at, v)
        open(damaged, "wb").write(b)
        try:
            P.pak_files(damaged)
            raise AssertionError("damaged file list read")
        except ValueError:
            pass
    b = bytearray(good)                            # a file that starts past the index: refused, never a negative size
    e, o = O["files"][0]["enc"], O["files"][0]
    k = b.index(e, i)
    struct.pack_into("<I" if o["ow"] == 4 else "<Q", b, k + o["opos"], len(good) + 5)
    n = struct.unpack_from("<Q", b, foot + 33)[0]
    b[foot + 41:foot + 61] = hashlib.sha1(b[i:i + n]).digest()
    open(damaged, "wb").write(b)
    try:
        P.read(damaged)
        raise AssertionError("a file outside the pak read")
    except ValueError:
        pass
    print("pak ok")


def test_real_pak():                               # a pak made by Unreal's tools: MotorHub reads and writes its index alike
    import struct
    import tempfile
    import pak as P
    top = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "localdocs", "example-mods")
    paks = sorted(os.path.join(d, n) for d, _, ns in os.walk(top) for n in ns if n.lower().endswith(".pak"))
    if not paks:
        return print("real pak skipped (no pak in localdocs/example-mods)")
    src = min(paks, key=os.path.getsize)
    tail, off, n = P._foot(src)
    with open(src, "rb") as f:
        f.seek(off)
        idx = f.read(n)
        mount, i = P._fstr_read(idx, 0)
        count, seed = struct.unpack_from("<iQ", idx, i)
        has, po, ps = struct.unpack_from("<IQQ", idx, i + 12)
        assert has, "no path hash index"
        f.seek(po)
        phi = f.read(ps)
        _, _, listed = P._fdi(f, idx)
    (k,) = struct.unpack_from("<i", phi, 0)
    theirs = {struct.unpack_from("<Q", phi, 4 + 12 * j)[0]: struct.unpack_from("<i", phi, 12 + 12 * j)[0] for j in range(k)}
    assert k == count == len(listed) and phi[4 + 12 * k:] == struct.pack("<i", 0), (k, count, phi[4 + 12 * k:])
    ours = {P._fnv64(d.lstrip("/") + name, seed): loc for d, name, loc in listed}
    assert ours == theirs, "path hashes differ from Unreal's"
    folders = lambda p: {(d, tuple(sorted(x for x, _ in ns))) for d, ns in _fdi_dirs(p).items()}
    t = tempfile.mkdtemp()
    try:
        out = os.path.join(t, "out.pak")
        R = P.read(src)
        P.write(out, R["files"])
        assert folders(out) == folders(src), "the folder list differs from Unreal's"
        raw = lambda f: open(f["src"], "rb").read()[f["start"]:f["start"] + f["size"]]
        got = {f["path"]: f for f in P.read(out)["files"]}
        assert all(raw(got[f["path"]]) == raw(f) for f in R["files"][:50])
    finally:
        shutil.rmtree(t, ignore_errors=True)
    print(f"real pak ok ({os.path.basename(src)}, {count} files)")


def _fdi_dirs(path):                               # a pak's full directory index as {folder: [(name, entry)]}, empty ones too
    import struct
    import pak as P
    _, off, n = P._foot(path)
    with open(path, "rb") as f:
        f.seek(off)
        idx = f.read(n)
        _, i = P._fstr_read(idx, 0)
        i += 12
        i += 4 + (36 if struct.unpack_from("<I", idx, i)[0] else 0)
        fo, fs = struct.unpack_from("<QQ", idx, i + 4)
        f.seek(fo)
        b = f.read(fs)
    out, j = {}, 4
    for _ in range(struct.unpack_from("<i", b, 0)[0]):
        d, j = P._fstr_read(b, j)
        out[d], (k,) = [], struct.unpack_from("<i", b, j)
        j += 4
        for _ in range(k):
            name, j = P._fstr_read(b, j)
            out[d].append((name, struct.unpack_from("<i", b, j)[0]))
            j += 4
    return out


def _mods_env():                                   # a fake game folder and MotorHub/ for the Game mods tests
    import tempfile
    import ingame
    import mods
    import recording
    t = tempfile.mkdtemp()
    real = recording.data_dir, ingame.game_running
    recording.data_dir = lambda: os.path.join(t, "MotorHub")
    ingame.game_running = lambda: False
    w = os.path.join(t, "Motor Town", ingame.WIN64)
    os.makedirs(mods.loader_dir(w)); os.makedirs(mods.store_dir()); os.makedirs(mods.paks_dir(w))
    with open(os.path.join(mods.loader_dir(w), "known.txt"), "w") as f:
        f.write("game Vehicles /Game/Data/Vehicles/Vehicles.Vehicles VehicleRow\n"
                "part Vehicles /Game/Data/Vehicles/Vehicles_Part.Vehicles_Part\n")

    def undo():
        import shutil
        recording.data_dir, ingame.game_running = real
        shutil.rmtree(t, ignore_errors=True)
    return t, w, undo


def test_mods():                                   # Mods > Game mods: the mods in MotorHub/mods, order, on/off
    import ingame
    import mods
    import pak as P
    t, w, undo = _mods_env()
    try:
        md, ld = mods.store_dir(), mods.loader_dir(w)
        c = "MotorTown/Content/"
        P.make(os.path.join(md, "CoolParts_P.pak"), {c + "CoolParts/DT_CoolParts.uasset": b"t", c + "CoolParts/DT_CoolParts.uexp": b"t",
            c + "CoolParts/SM_Wheel.uasset": b"m", c + "Data/Vehicles/Vehicles.uasset": b"v", c + "Data/Vehicles/Vehicles_Part.uasset": b"p",
            c + "CoolParts/Sounds/Vehicles-Horn_2.uasset": b"s", c + "CoolParts/Models/Vehicles.uasset": b"m"})   # names like tables, not tables
        os.makedirs(os.path.join(md, "sub"))
        pak(os.path.join(md, "sub", "Locked_P.pak"), [c + "X/DT_X.uasset"], encrypted=True)
        with open(os.path.join(md, "CoolParts_P.mhmod"), "w") as f:
            f.write("name Cool parts\nauthor Someone\nurl https://example.com/cool\nreplace game\nset Vehicles CarA Price 5\n")
        with open(os.path.join(md, "Cheap.mhmod"), "w") as f:
            f.write("# cheaper\nname Cheap trucks\nset Vehicles TruckA Price 100\ncopy Vehicles TruckA TruckA_Red\nnonsense line\n")
        saved = {}

        def save(**k):
            saved.update(k)
        r = mods.action({}, saved, save, w=w)
        assert [m["id"] for m in r["mods"]] == ["Cheap", "CoolParts_P", "sub/Locked_P"] and r["loader"], r   # new ones by name
        cool = r["mods"][1]
        assert cool["name"] == "Cool parts" and cool["kind"] == "pak + text" and cool["tables"] == 1 and cool["lines"] == 2, cool
        assert cool["copies"] == 2 and cool["url"] == "https://example.com/cool" and not cool["warn"], cool
        assert "encrypted" in r["mods"][2]["warn"][0], r["mods"][2]
        r = mods.action({"cmd": "down", "id": "Cheap"}, saved, save, w=w)
        assert saved["mods_order"][:2] == ["CoolParts_P", "Cheap"] and r["mods"][0]["id"] == "CoolParts_P", saved
        r = mods.action({"cmd": "off", "id": "CoolParts_P"}, saved, save, w=w)
        assert saved["mods_off"] == ["CoolParts_P"] and not r["mods"][0]["on"] and os.path.isfile(os.path.join(md, "CoolParts_P.pak"))
        assert r["mods"][2]["left"] and mods.count(saved) == (1, 3), mods.count(saved)
        assert r["mods"][0]["files"] == ["CoolParts_P.mhmod", "CoolParts_P.pak"], r["mods"][0]   # the Selected mod panel lists the file names   # the Mods card: a pak + text mod counted once; the encrypted pak left out, as on the page
        r = mods.action({"cmd": "on", "id": "CoolParts_P"}, saved, save, w=w)
        assert saved["mods_off"] == [] and r["mods"][0]["on"]
        r = mods.action({"cmd": "prefer", "id": "CoolParts_P", "on": True}, saved, save, w=w)
        assert saved["mods_prefer"] == ["CoolParts_P"] and r["mods"][0]["prefer"]
        mods.action({"cmd": "multiplayer", "on": True}, saved, save, w=w)
        assert saved["mods_multiplayer"] is True
        with open(os.path.join(ld, "result.txt"), "w") as f:
            f.write("when\tbefore world 2 (/Game/Maps/World)\ntook\t12\nmod\tCoolParts_P\t3\t0\t1\nnote\tCoolParts_P\tVehicles CarA: x\ty\n")
        r = mods.action({}, saved, save, w=w)
        cool = next(m for m in r["mods"] if m["id"] == "CoolParts_P")
        assert r["when"].startswith("before world 2") and r["ms"] == 12 and (cool["added"], cool["changed"], cool["notes"]) == (3, 1, ["Vehicles CarA: x\ty"]), cool
        for bad in ({"cmd": "on", "id": "../x"}, {"cmd": "nope"}):
            try:
                mods.action(bad, saved, save, w=w)
                raise AssertionError(bad)
            except ValueError:
                pass
        # mods from before (the game's Paks/~mods, MotorHub/mod/off) move into MotorHub/mods once
        tilde, off = os.path.join(mods.paks_dir(w), "~mods"), os.path.join(ingame.mod_dir(), "off")
        os.makedirs(tilde); os.makedirs(off)
        open(os.path.join(tilde, "Old.mhmod"), "w").write("name Old\n")
        open(os.path.join(off, "Gone.mhmod"), "w").write("name Gone\n")
        r = mods.action({}, saved, save, w=w)
        ids = {m["id"]: m["on"] for m in r["mods"]}
        assert ids.get("Old") is True and ids.get("Gone") is False and not os.listdir(tilde) and not os.listdir(off), ids
        # another *_P.pak in the game's Paks: listed, and moved into MotorHub on request
        P.make(os.path.join(mods.paks_dir(w), "Other_P.pak"), {c + "O/DT_O.uasset": b"o"})
        r = mods.action({}, saved, save, w=w)
        assert r["others"] == ["Other_P.pak"], r["others"]
        ingame.game_running = lambda: True
        assert mods.action({"cmd": "move", "name": "Other_P.pak"}, saved, save, w=w)["ok"] is False
        ingame.game_running = lambda: False
        r = mods.action({"cmd": "move", "name": "Other_P.pak"}, saved, save, w=w)
        assert r["ok"] and os.path.isfile(os.path.join(md, "Other_P.pak")) and r["others"] == [], r
        P.make(os.path.join(mods.paks_dir(w), "Other_P.pak"), {c + "O/DT_O2.uasset": b"o2"})   # same name again: refused, nothing moved
        open(os.path.join(mods.paks_dir(w), "Other_P.mhmod"), "w").write("name New\n")
        r = mods.action({"cmd": "move", "name": "Other_P.pak"}, saved, save, w=w)
        assert r["ok"] is False and os.path.isfile(os.path.join(mods.paks_dir(w), "Other_P.mhmod")), r
        assert "DT_O2" not in str(P.pak_files(os.path.join(md, "Other_P.pak")))
        os.remove(os.path.join(mods.paks_dir(w), "Other_P.pak")); os.remove(os.path.join(mods.paks_dir(w), "Other_P.mhmod"))
        # a file name with a line break (Linux only: Windows has none): left out, never in load.txt; ids that differ
        if os.name != "nt":                        # only by _ and space stay apart
            open(os.path.join(md, "Bad\nmod x.mhmod"), "w").write("set Vehicles CarA Price 1\n")
            r = mods.action({}, saved, save, w=w)
            bad = next(m for m in r["mods"] if "\n" in m["id"])
            assert bad["warn"] and bad["lines"] == 0, bad
            os.remove(os.path.join(md, "Bad\nmod x.mhmod"))
        assert mods.moved("A B", "/Game/X") != mods.moved("A_B", "/Game/X") and mods.moved("A_B", "/Game/X") == "/Game/MotorHub/A_B/X"
        assert mods.action({"cmd": "move", "name": "../x_P.pak"}, saved, save, w=w)["ok"] is False
    finally:
        undo()
    print("mods ok")


def test_mod_text_files():                         # a text mod from Notepad (a BOM), and a result.txt caught half written
    import mods
    t, w, undo = _mods_env()
    try:
        p = os.path.join(mods.store_dir(), "Cheap.mhmod")
        with open(p, "w", encoding="utf-8-sig") as f:
            f.write("name Cheap trucks\nset Vehicles TruckA Price 100\n")
        assert mods._text(p) == ({"name": "Cheap trucks"}, ["set Vehicles TruckA Price 100"]), mods._text(p)
        os.makedirs(mods.loader_dir(w), exist_ok=True)
        with open(os.path.join(mods.loader_dir(w), "result.txt"), "w", encoding="utf-8") as f:
            f.write("when\tbefore world 1\ntook\t12\nmod\tA\t1\t2\t3\nmod\tB\t1\t2\t\n")
        r = mods.result(w)
        assert r["ms"] == 12 and r["mods"]["A"]["added"] == 1 and "added" not in r["mods"].get("B", {}), r
    finally:
        undo()
    print("mod text files ok")


def test_build():                                  # one MotorHub_P.pak from the mods, and load.txt for the loader
    import ingame
    import mods
    import pak as P
    t, w, undo = _mods_env()
    try:
        md, ld = mods.store_dir(), mods.loader_dir(w)
        c = "MotorTown/Content/"
        # A: a copy of the game's Vehicles list + its own table + a shared file; B: replaces the game's whole part table + the shared file
        P.make(os.path.join(md, "A.pak"), {c + "Data/Vehicles/Vehicles.uasset": b"A-list", c + "Data/Vehicles/Vehicles.uexp": b"A-list2",
                                          c + "A/DT_A.uasset": b"A-own", c + "Shared/Tex.uasset": b"A-tex"}, ("Oodle",))
        P.make(os.path.join(md, "B.pak"), {c + "Data/Vehicles/Vehicles_Part.uasset": b"B-part", c + "Shared/Tex.uasset": b"B-tex"}, ("Oodle",))
        P.make(os.path.join(md, "Locked.pak"), {c + "L/DT_L.uasset": b"x"})
        with open(os.path.join(md, "Locked.pak"), "r+b") as f:   # its index is encrypted: left out, the others still build
            f.seek(-P.FOOT + 16, 2)
            f.write(b"\1")
        settings = {"mods_order": ["A", "B", "Locked"], "mods_prefer": ["A"]}
        mods.build(w, settings)
        built = mods.built_pak(w)
        got = {f["path"]: f for f in P.read(built)["files"]}
        raw = lambda f: open(f["src"], "rb").read()[f["start"]:f["start"] + f["size"]]
        assert sorted(got) == sorted([c + "MotorHub/A/Data/Vehicles/Vehicles.uasset", c + "MotorHub/A/Data/Vehicles/Vehicles.uexp",
                                      c + "A/DT_A.uasset", c + "Shared/Tex.uasset", c + "MotorHub/B/Data/Vehicles/Vehicles_Part.uasset"]), sorted(got)
        assert raw(got[c + "Shared/Tex.uasset"]).endswith(b"B-tex")      # the later mod wins
        load = open(os.path.join(ld, "load.txt")).read().splitlines()
        assert load[0] == "multiplayer off" and load[1].startswith("# fingerprint ") and len(load[1].split()[2]) == 16, load
        assert load[2:] == ["mod A", "prefer mod", "from Vehicles /Game/MotorHub/A/Data/Vehicles/Vehicles", "table /Game/A/DT_A",
                            "mod B", "whole /Game/Data/Vehicles/Vehicles_Part /Game/MotorHub/B/Data/Vehicles/Vehicles_Part"], load
        rec = mods.built()
        assert any("Shared/Tex" in n and "B" in n for n in rec["notes"]) and any("Locked" in n for n in rec["refused"]), rec
        stamp = os.stat(built).st_mtime_ns
        mods.build(w, settings)
        assert os.stat(built).st_mtime_ns == stamp           # same bytes: not written again (the game would ask to review it)
        # status starts a build by itself once something changed, and only when the game is closed
        assert mods.action({}, settings, lambda **k: None, w=w)["build"]["busy"] is False   # nothing changed
        os.utime(os.path.join(md, "B.pak"), (1, 1))
        ingame.game_running = lambda: True
        r = mods.action({}, settings, lambda **k: None, w=w)
        assert r["build"]["busy"] is False and r["build"]["waiting"], r["build"]
        ingame.game_running = lambda: False
        assert mods.action({}, settings, lambda **k: None, w=w)["build"]["busy"] is True
        for _ in range(100):
            if not mods.job["busy"]:
                break
            time.sleep(0.05)
        r = mods.action({}, settings, lambda **k: None, w=w)
        assert not r["build"]["busy"] and not r["build"]["waiting"] and not r["build"]["error"], r["build"]
        settings["mods_multiplayer"] = True
        mods.build(w, settings)
        load2 = open(os.path.join(ld, "load.txt")).read().splitlines()
        assert load2[0] == "multiplayer on" and load2[1] == load[1]   # the switch isn't part of the fingerprint
        # a pak whose files name a compression method its footer hasn't got: that mod left out, the others build
        P.make(os.path.join(md, "Odd.pak"), {c + "O/DT_O.uasset": (b"o", 1)}, ("Gzip",))
        with open(os.path.join(md, "Odd.pak"), "r+b") as f:   # its footer names no method now
            f.seek(-P.FOOT + 61, 2)
            f.write(b"\0" * 32)
        settings["mods_order"].append("Odd")
        mods.build(w, settings)
        assert any("Odd" in n for n in mods.built()["refused"]) and os.path.exists(built), mods.built()
        # a failed build isn't started again on every poll; the next change builds again
        real_write, calls = mods.pak.write, []
        def broken(*a, **k):
            calls.append(1)
            raise OSError("disk full")
        mods.pak.write = broken
        try:
            os.utime(os.path.join(md, "B.pak"), (2, 2))
            for _ in range(3):
                mods.action({}, settings, lambda **k: None, w=w)
                for _ in range(100):
                    if not mods.job["busy"]:
                        break
                    time.sleep(0.05)
            assert len(calls) == 1 and "disk full" in mods.job["error"], (calls, mods.job)
            assert not [n for n in os.listdir(os.path.dirname(built)) if n.endswith(".tmp")]   # no half-written pak left
        finally:
            mods.pak.write = real_write
        os.utime(os.path.join(md, "B.pak"), (3, 3))
        mods.action({}, settings, lambda **k: None, w=w)
        for _ in range(100):
            if not mods.job["busy"]:
                break
            time.sleep(0.05)
        assert not mods.job["error"] and mods.built()["sig"], mods.job
        # without the loader (In the game > Remove) there's no MotorHub pak: a build removes it and writes none
        shutil.rmtree(ld)
        mods.build(w, settings)
        assert not os.path.exists(built)
        os.makedirs(ld)
        settings["mods_off"] = ["A", "B", "Locked", "Odd"]
        mods.build(w, settings)
        assert not os.path.exists(built)                     # no pak mod on: no MotorHub pak
        # the first build, before the loader has written known.txt (ld is new): the game's tables are known by their names
        P.make(os.path.join(md, "First.pak"), {c + "DataAsset/Items/Items.uasset": b"i", c + "DataAsset/Items/Items_First.uasset": b"o",
                                              c + "DataAsset/VehicleParts/VehicleParts0.uasset": b"p", c + "M/Itemsbox.uasset": b"m"})
        mods.build(w, {"mods_order": ["First"], "mods_off": ["A", "B", "Locked", "Odd"]})
        load = open(os.path.join(ld, "load.txt")).read().splitlines()
        assert load[2:] == ["mod First", "from Items /Game/MotorHub/First/DataAsset/Items/Items",
                            "whole /Game/DataAsset/VehicleParts/VehicleParts0 /Game/MotorHub/First/DataAsset/VehicleParts/VehicleParts0",
                            "table /Game/DataAsset/Items/Items_First"], load
        assert sorted(P.pak_files(built)) == sorted([c + "MotorHub/First/DataAsset/Items/Items.uasset", c + "DataAsset/Items/Items_First.uasset",
                                                     c + "MotorHub/First/DataAsset/VehicleParts/VehicleParts0.uasset", c + "M/Itemsbox.uasset"])
    finally:
        undo()
    print("build ok")


def test_build_busy():                             # only Build now's build holds the Game mods buttons
    import mods
    t, w, undo = _mods_env()
    real, go = mods.build, threading.Event()
    mods.build = lambda w, settings, step=None: go.wait(5) and "built"
    try:
        open(os.path.join(mods.store_dir(), "A.mhmod"), "w").close()
        r = mods.action({}, {}, lambda **k: None, w=w)       # a status after a change: the automatic build
        assert r["build"]["busy"] and not r["build"]["user"], r["build"]
        r = mods.action({"cmd": "build"}, {}, lambda **k: None, w=w)   # Build now while it runs: the page waits for it
        assert r["build"]["busy"] and r["build"]["user"], r["build"]
        go.set()
        for _ in range(100):
            if not mods.job["busy"]:
                break
            time.sleep(0.02)
        assert not mods.action({}, {}, lambda **k: None, w=w)["build"]["user"]
    finally:
        go.set()
        for _ in range(100):
            if not mods.job["busy"]:
                break
            time.sleep(0.02)
        mods.build = real
        undo()
    print("build busy ok")


def test_find_mod():                               # the game's MOD menu state, and Find the mod (halving after a crash)
    import mods
    import pak as P
    t, w, undo = _mods_env()
    real_saved = mods.saved_dir
    sd = os.path.join(t, "Saved")
    mods.saved_dir = lambda w: sd
    try:
        ini = os.path.join(sd, "Config", "Windows", "CustomPak.ini")
        assert mods.pak_state(w)["state"] == "missing"
        os.makedirs(os.path.dirname(ini))
        def entry(**kw):
            v = {"UserEnabled": "True", "IncompleteBootDisabled": "False", "ReviewPending": "False", "LastSeenFingerprint": "5"}
            v.update(kw)
            with open(ini, "w") as f:
                f.write("[CustomPakStateV2]\nVersion=2\nCount=2\nPak0.StableKey=s:/x/other_p.pak\nPak0.UserEnabled=False\n" +
                        "Pak1.StableKey=s:/steamapps/common/motor town/motortown/content/paks/motorhub_p.pak\n" +
                        "".join(f"Pak1.{k}={x}\n" for k, x in v.items()))
        with open(mods.built_pak(w), "wb") as f:
            f.write(b"12345")
        assert mods.pak_state(w)["state"] == "new"          # built, and the game hasn't run with mods yet
        with open(ini, "w") as f:
            f.write("[CustomPakStateV2]\nCount=0\n")
        assert mods.pak_state(w)["state"] == "new"
        entry()
        assert mods.pak_state(w)["state"] == "on"
        entry(LastSeenFingerprint="9")
        assert mods.pak_state(w)["state"] == "changed"
        entry(UserEnabled="False")
        assert mods.pak_state(w)["state"] == "off"
        entry(ReviewPending="True")
        assert mods.pak_state(w)["state"] == "review"
        entry(IncompleteBootDisabled="True")
        assert mods.pak_state(w)["state"] == "crashed"
        # Find the mod: four pak mods, one off from before
        c = "MotorTown/Content/"
        for n in "ABCDE":
            P.make(os.path.join(mods.store_dir(), n + ".pak"), {c + n + "/DT_" + n + ".uasset": n.encode()})
        os.makedirs(os.path.join(sd, "SaveGames"))
        open(os.path.join(sd, "SaveGames", "slot.sav"), "w").write("save")
        half = os.path.join(mods.store_dir(), "save-backup-" + time.strftime("%Y-%m-%d"), "SaveGames.tmp")
        os.makedirs(half)                                   # an interrupted copy from before: replaced, not taken as the backup
        open(os.path.join(half, "part.sav"), "w").write("x")
        settings = {"mods_off": ["E"]}
        save = lambda **k: settings.update(k)
        on = lambda: sorted(m for m in "ABCDE" if m not in settings["mods_off"])
        r = mods.action({"cmd": "bisect", "step": "start"}, settings, save, w=w)
        assert r["ok"] and on() == ["A", "B"] and r["bisect"]["suspects"] == ["A", "B", "C", "D"], (r, settings)
        backups = [d for d in os.listdir(mods.store_dir()) if d.startswith("save-backup-")]
        assert len(backups) == 1 and os.path.isfile(os.path.join(mods.store_dir(), backups[0], "SaveGames", "slot.sav"))
        assert os.listdir(os.path.join(mods.store_dir(), backups[0])) == ["SaveGames"] and \
            not os.path.exists(os.path.join(mods.store_dir(), backups[0], "SaveGames", "part.sav"))
        r = mods.action({"cmd": "bisect", "step": "fine"}, settings, save, w=w)    # A+B started fine: it's C or D
        assert on() == ["C"] and r["bisect"]["suspects"] == ["C", "D"], (r, settings)
        r = mods.action({"cmd": "bisect", "step": "crashed"}, settings, save, w=w)  # C alone crashed: C
        assert r["bisect"] is None and "C" in r["message"] and on() == ["A", "B", "D"], (r, settings)
        mods.action({"cmd": "bisect", "step": "start"}, settings, save, w=w)
        assert len([d for d in os.listdir(mods.store_dir()) if d.startswith("save-backup-")]) == 1   # backed up once a day
        r = mods.action({"cmd": "bisect", "step": "stop"}, settings, save, w=w)
        assert r["bisect"] is None and on() == ["A", "B", "D"], settings
        shutil.rmtree(os.path.join(sd, "SaveGames"))         # no saves found: nothing is backed up, and it says so
        for d in [d for d in os.listdir(mods.store_dir()) if d.startswith("save-backup-")]:
            shutil.rmtree(os.path.join(mods.store_dir(), d))
        r = mods.action({"cmd": "bisect", "step": "start"}, settings, save, w=w)
        assert r["bisect"] and "backed up in" not in r["message"] and "No saves" in r["message"], r["message"]
        mods.action({"cmd": "bisect", "step": "stop"}, settings, save, w=w)
    finally:
        mods.saved_dir = real_saved
        undo()
    print("find mod ok")


def test_examples():                                # docs/examples: every line a note, an info line or a loader line
    import mods
    d = os.path.join(os.path.dirname(APP), "docs", "examples")
    if not os.path.isdir(d):
        return print("examples skipped (not in this copy)")
    for n in sorted(os.listdir(d)):
        info, ops = mods._text(os.path.join(d, n))
        lines = [l for l in open(os.path.join(d, n), encoding="utf-8").read().splitlines() if l.strip() and not l.startswith("#")]
        assert len(lines) == len(info) + len(ops), n + ": a line neither MotorHub nor the loader reads"
        assert info.get("name") and ops, n
    print("examples ok")


def test_mod_list():                               # Share mod list / Import mod list (server and players match)
    import mods
    import pak as P
    t, w, undo = _mods_env()
    try:
        c = "MotorTown/Content/"
        for n in "AB":
            P.make(os.path.join(mods.store_dir(), n + ".pak"), {c + n + "/DT_" + n + ".uasset": n.encode()})
        open(os.path.join(mods.store_dir(), "A.mhmod"), "w").write("name Mod A\nurl https://example.com/a\n")
        settings = {"mods_order": ["B", "A"], "mods_prefer": ["A"]}
        mods.build(w, settings)
        lst = mods.export_list(w, settings)
        assert [m["id"] for m in lst["mods"]] == ["B", "A"] and lst["fingerprint"] == mods.built()["fingerprint"], lst
        a = lst["mods"][1]
        assert a["url"] == "https://example.com/a" and a["prefer"] and sorted(f["name"] for f in a["files"]) == ["A.mhmod", "A.pak"], a
        mine = {"mods_order": ["A", "B"], "mods_off": ["B"]}
        save = lambda **k: mine.update(k)
        r = mods.import_list(json.loads(json.dumps(lst)), mine, save)
        assert r["applied"] and not r["missing"], r
        assert mine["mods_order"][:2] == ["B", "A"] and mine["mods_off"] == [] and mine["mods_prefer"] == ["A"] and mine["mods_multiplayer"] is True, mine
        open(os.path.join(mods.store_dir(), "A.pak"), "ab").write(b"changed")
        before = dict(mine)
        r = mods.import_list(lst, mine, save)
        assert not r["applied"] and [x["file"] for x in r["missing"]] == ["A.pak"] and r["missing"][0]["url"] == "https://example.com/a", r
        assert mine == before
        bad = json.loads(json.dumps(lst))
        bad["mods"][0]["files"][0]["name"] = "../evil.pak"
        try:
            mods.import_list(bad, mine, save)
            raise AssertionError("path accepted")
        except ValueError:
            pass
        bad = json.loads(json.dumps(lst))
        bad["mods"][0]["id"] = "B\\nmod evil"
        try:
            mods.import_list(bad, mine, save)
            raise AssertionError("line break in an id accepted")
        except ValueError:
            pass
        r = mods.action({"cmd": "export"}, settings, lambda **k: None, w=w)
        assert r["ok"] and r["list"]["mods"], r
        r = mods.action({"cmd": "import", "list": lst}, mine, save, w=w)
        assert r["ok"] and r["import"]["missing"], r
    finally:
        undo()
    print("mod list ok")


def test_mods_game_update():                       # a game update: paks from before it are held back until replaced or allowed
    import time
    import ingame
    import mods
    import pak as P
    t, _, undo = _mods_env()
    real = mods.saved_dir
    try:
        steamapps = os.path.join(t, "steamapps")
        w = os.path.join(steamapps, "common", "Motor Town", ingame.WIN64)
        os.makedirs(mods.loader_dir(w)); os.makedirs(mods.paks_dir(w))
        mods.saved_dir = lambda w: os.path.join(t, "Saved")
        os.makedirs(os.path.join(t, "Saved", "SaveGames"))
        open(os.path.join(t, "Saved", "SaveGames", "0.sav"), "w").write("mine")

        def steam(build, at):
            with open(os.path.join(steamapps, "appmanifest_1369670.acf"), "w") as f:
                f.write(f'"AppState"\n{{\n\t"buildid"\t\t"{build}"\n\t"LastUpdated"\t\t"{at:.0f}"\n}}\n')

        def put_in(name, data=b"t"):
            P.make(os.path.join(mods.store_dir(), name + ".pak"), {f"MotorTown/Content/{name}/DT_{name}.uasset": data})

        def act(**body):
            r = mods.action(body, saved, lambda **k: saved.update(k), w=w)
            end = time.time() + 10
            while mods.job["busy"] and time.time() < end:
                time.sleep(0.01)
            assert not mods.job["busy"] and not mods.job["error"], mods.job["error"]
            return {m["id"]: m for m in r["mods"]}

        def held():
            return sorted(i for i, m in act().items() if m["held"])

        def load():
            return open(os.path.join(mods.loader_dir(w), "load.txt"), encoding="utf-8").read()
        backups = lambda: [n for n in os.listdir(mods.store_dir()) if n.startswith("save-backup-")]
        saved, now = {}, time.time()
        steam(100, now - 100)
        put_in("A"); put_in("B")
        open(os.path.join(mods.store_dir(), "Text.mhmod"), "w").write("set Vehicles CarA Price 5\n")
        assert held() == [] and load().count("built 100") == 2 and not backups(), load()   # the text mod needs none
        fp = mods.built()["fingerprint"]
        steam(200, now)
        assert held() == ["A", "B"] and load().count("built 100") == 2, load()
        assert "updated" in act()["A"]["warn"][0], act()["A"]
        assert len(backups()) == 1, "the saves weren't copied at the update"
        put_in("A", b"for the new game")                                                   # a new version of the mod
        assert held() == ["B"] and "built 200" in load(), load()
        act(cmd="anyway", id="B")
        assert held() == [] and load().count("built 200") == 2, load()
        put_in("A")                                                                         # the first set again
        act()
        assert mods.built()["fingerprint"] == fp, "the game build is in the mod list's fingerprint"
        # settings from a MotorHub that kept no builds: its last build older than the game's update = from before it
        rec = mods.built()
        saved.clear(); saved["mods_off"] = []
        mods.recording.write_json(os.path.join(mods.store_dir(), "built.json"), dict(rec, at=now - 50))
        assert held() == ["A", "B"], saved
        put_in("C")
        assert held() == ["A", "B"], "a mod put in after the update is held back"
        # no Steam manifest: nothing held, what was noted is kept
        kept = dict(saved["mods_builds"])
        os.remove(os.path.join(steamapps, "appmanifest_1369670.acf"))
        assert held() == [] and saved["mods_builds"] == kept
    finally:
        mods.saved_dir = real
        undo()
    print("mods game update ok")


def test_loader():
    """The mod loader's Lua against stand-ins for UE4SS and the game's tables (test_loader.lua), in a scratch Mods folder."""
    import shutil
    import tempfile
    lua = None   # the mods ship sealed: their Lua tests stay private
    if not lua:
        return print("loader skipped (no luajit or lua)")
    here = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory() as t:
        s = os.path.join(t, "steamapps", "common", "Motor Town", "MotorTown", "Binaries", "Win64", "ue4ss", "Mods", "MotorHubMods", "Scripts")
        os.makedirs(s)
        shutil.copy(os.path.join(APP, "src", "ingame", "MotorHubMods", "Scripts", "main.lua"), s)
        r = subprocess.run([lua, os.path.join(here, "test_loader.lua"), os.path.join(s, "main.lua")], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and "loader ok" in r.stdout, r.stdout + r.stderr
    print("loader ok")


def test_mod():
    """The in-game mod's Lua against stand-ins for UE4SS (test_mod.lua): with rounded brushes and without, its sealed part
    played by game_stub.lua. Where the private source of the real one is (localdocs/ingame): that too, and game.dat is
    checked to be sealed from it. Needs luajit or lua."""
    import shutil
    import tempfile
    import ingame
    lua = None   # the mods ship sealed: their Lua tests stay private
    if not lua:
        return print("mod skipped (no luajit or lua)")
    here = os.path.dirname(os.path.abspath(__file__))
    mod = os.path.join(APP, "src", "ingame", "MotorHubHUD")
    private = os.path.join(os.path.dirname(APP), "localdocs", "ingame")
    read = lambda *p: open(os.path.join(*p), encoding="utf-8").read()
    runs = [(read(here, "game_stub.lua"), "TestController", extra) for extra in ("-", "nobrush")]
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


def _dedi_dir():                                   # a scratch MotorHub folder for the Server card tests
    import tempfile, recording
    t = tempfile.mkdtemp()
    real = recording.data_dir
    recording.data_dir = lambda: os.path.join(t, "MotorHub")
    return t, lambda: setattr(recording, "data_dir", real)


def test_mod_cards():                              # the Mods menu's cards: one cheap state each
    import app
    import ingame
    import mods
    t, w, undo = _mods_env()
    try:
        open(os.path.join(w, ingame.EXE), "w").close()
        app.save_settings(ingame_dir=w)
        for _ in range(500):                      # a build an earlier test started (slow on Windows): done first
            if not mods.job["busy"]:
                break
            time.sleep(0.02)
        r = app.mod_cards()
        assert r["ok"] and r["mods"] == {"on": 0, "all": 0, "busy": False}, r
        assert r["server"] == {"installed": False, "running": False, "busy": False} and r["overlay"]["open"] is False, r
        app.save_settings(mods_off=["B"])
        for n in ("A.mhmod", "B.mhmod", "C_P.pak", "C_P.mhmod"):
            open(os.path.join(mods.store_dir(), n), "w").close()
        r = app.mod_cards()
        assert r["ingame"] == {"found": True, "mod": False, "busy": False, "outdated": False, "bundle": ingame.bundle_id()} and r["mods"]["on"] == 1 and r["mods"]["all"] == 3, r   # C_P.pak empty: can't be read, not on
        assert app.action("modcards") == r
        import pak as P
        P.make(os.path.join(mods.store_dir(), "C_P.pak"), {"MotorTown/Content/C/DT_C.uasset": b"c"})   # a pak the page can read
        odd = ("Bad\x01.mhmod",) if os.name != "nt" else ()   # Windows has no control characters in names
        for n in ("Io.utoc", "Io.ucas", "Io.sig") + odd:   # left out (IoStore, a control character): listed, not on
            open(os.path.join(mods.store_dir(), n), "w").close()
        r, page = app.mod_cards(), mods.action({}, app.load_settings(), app.save_settings, w=w)
        assert r["mods"]["all"] == len(page["mods"]) == 4 + len(odd), (r, page["mods"])
        assert r["mods"]["on"] == len([m for m in page["mods"] if m["on"] and not m["left"]]) == 2, (r, page["mods"])
        bad = os.path.join(mods.store_dir(), "Broken.pak")   # a pak whose file list can't be read: listed, not on
        with open(bad, "wb") as f:
            f.write(b"not a pak")
        r, page = app.mod_cards(), mods.action({}, app.load_settings(), app.save_settings, w=w)
        assert r["mods"]["all"] == 5 + len(odd) and r["mods"]["on"] == 2, r
        assert r["mods"]["on"] == len([m for m in page["mods"] if m["on"] and not m["left"]]), (r, page["mods"])
        P.make(bad, {"MotorTown/Content/Broken/DT_B.uasset": b"b"})   # a fresh copy (a new size): read again, on
        assert app.mod_cards()["mods"]["on"] == 3
        if os.name != "nt" and os.geteuid() != 0:   # can't be opened for a while (no new stamp): off, then on again
            shut = os.path.join(mods.store_dir(), "Shut.pak")
            P.make(shut, {"MotorTown/Content/Shut/DT_S.uasset": b"s"})
            os.chmod(shut, 0)
            try:
                assert app.mod_cards()["mods"]["on"] == 3
            finally:
                os.chmod(shut, 0o644)
            assert app.mod_cards()["mods"]["on"] == 4, "a pak that couldn't be opened once stays off"
        for _ in range(250):                      # the status started a build: done before the folder goes
            if not mods.job["busy"]:
                break
            time.sleep(0.02)
    finally:
        undo()
    print("mod cards ok")


def test_dedicated_config():
    import dedicated as D
    t, undo = _dedi_dir()
    try:
        os.makedirs(D.game_dir())
        assert D.ensure_config() == {} and not os.path.exists(D.config_path())   # not installed: no sample, nothing written
        try:
            D.save_config({"ServerName": "x"})
            raise AssertionError("saved before the install")
        except ValueError as e:
            assert "Install the server first" in str(e), e
        with open(os.path.join(D.game_dir(), "DedicatedServerConfig_Sample.json"), "w") as f:
            json.dump({"ServerName": "x", "MaxPlayers": 10, "HostWebAPIServerPassword": "ENTER PASSWORD HERE",
                       "Other": [1]}, f)
        assert D.load_config() == {}
        assert D.status()["config"]["ServerName"] == "x" and D.load_config() == {}   # the sample shows, nothing written
        c = D.save_config({"ServerName": "First"})       # saved before the first start: built on the sample
        assert c["ServerName"] == "First" and c["Other"] == [1] and c["HostWebAPIServerPassword"] not in D.NO_PASSWORD, c
        os.remove(D.config_path())
        c = D.ensure_config()
        pw = c["HostWebAPIServerPassword"]
        assert pw != "ENTER PASSWORD HERE" and len(pw) >= 20, pw
        assert D.ensure_config()["HostWebAPIServerPassword"] == pw
        c = D.save_config({"ServerName": "Mine", "MaxPlayers": 12, "Other": 5})
        assert c["ServerName"] == "Mine" and c["MaxPlayers"] == 12 and c["Other"] == [1], c
        assert D.load_config() == c
        assert (os.stat(D.config_path()).st_mode & 0o777) == 0o600 or S.WIN, oct(os.stat(D.config_path()).st_mode)
        for bad in ({"MaxPlayers": "lots"}, {"MaxPlayers": True}, {"MaxPlayers": 0}, {"MaxPlayers": 101},
                    {"HostWebAPIServerPort": 0}, {"HostWebAPIServerPort": 65536}):
            try:
                D.save_config(bad)
                raise AssertionError(bad)
            except ValueError:
                pass
        with open(D.config_path(), "w") as f:
            f.write('{"ServerName": ')
        try:
            D.load_config()
            raise AssertionError("broken config loaded")
        except ValueError:
            pass
    finally:
        undo()
    print("dedicated config ok")


def test_dedicated_steamcmd():
    import io, tarfile, zipfile
    import dedicated as D
    t, undo = _dedi_dir()

    def archive(files):
        b = io.BytesIO()
        if S.WIN:
            with zipfile.ZipFile(b, "w") as z:
                for n, d in files.items():
                    z.writestr(n, d)
        else:
            with tarfile.open(fileobj=b, mode="w:gz") as z:
                for n, d in files.items():
                    i = tarfile.TarInfo(n)
                    i.size = len(d)
                    z.addfile(i, io.BytesIO(d))
        return b.getvalue()
    try:
        good = {"steamcmd.exe": b"x"} if S.WIN else {"steamcmd.sh": b"#!/bin/sh", "linux32/steamcmd": b"x"}
        bad = {**good, "../evil": b"x"}
        try:
            D.get_steamcmd(data=archive(bad))
            raise AssertionError("archive with ../ unpacked")
        except ValueError:
            pass
        assert not os.path.exists(os.path.join(D.server_dir(), "evil"))
        assert not os.path.exists(os.path.join(D.server_dir(), "steamcmd"))
        assert D.get_steamcmd(data=archive(good)) == D.steamcmd_path() and os.path.isfile(D.steamcmd_path())
        if not S.WIN:
            assert os.access(D.steamcmd_path(), os.X_OK)
        assert D.install_cmd("me") == [D.steamcmd_path(), "+@sSteamCmdForcePlatformType", "windows",
                                       "+force_install_dir", D.game_dir(), "+login", "me",
                                       "+app_update", "2223650", "-beta", "beta", "validate", "+quit"]
        for u in ("a b", "", "x;rm", "a"):
            try:
                D.install_cmd(u)
                raise AssertionError(u)
            except ValueError:
                pass
        assert D.installed_build() is None and not D.installed()
        os.makedirs(os.path.join(D.game_dir(), "steamapps"))
        with open(os.path.join(D.game_dir(), "steamapps", "appmanifest_2223650.acf"), "w") as f:
            f.write('"AppState"\n{\n\t"appid"\t\t"2223650"\n\t"buildid"\t\t"26722073"\n}\n')
        assert D.installed_build() == "26722073"
    finally:
        undo()
    print("dedicated steamcmd ok")


def test_dedicated_process():
    import shutil, ingame
    import dedicated as D
    t, undo = _dedi_dir()
    real_libs = ingame.libraries

    def alive(pid):
        if S.WIN:
            return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        try:
            with open(f"/proc/{pid}/stat") as f:
                return f.read().split(") ")[1][0] != "Z"   # a zombie is dead, only not reaped yet
        except OSError:
            return False
    try:
        kid = os.path.join(t, "kid.pid")
        code = ("import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                f"open({kid!r}, 'w').write(str(p.pid)); time.sleep(60)")
        if S.WIN:                      # the name check reads the image name: a python.exe copy named as the server
            exe = os.path.join(t, D.EXE)
            shutil.copy(sys.executable, exe)
            cmd = [exe, "-c", code]
        else:
            cmd = [sys.executable, "-c", code, D.EXE]
        assert D.running() is None
        pid = D.start(cmd=cmd)
        assert D.running() == pid
        try:
            D.start(cmd=cmd)
            raise AssertionError("second server started")
        except RuntimeError as e:
            assert "already running" in str(e)
        for _ in range(100):
            if os.path.exists(kid) and open(kid).read():
                break
            time.sleep(0.05)
        child = int(open(kid).read())
        assert alive(pid) and alive(child)
        assert D.close() is True
        for _ in range(60):
            if not alive(pid) and not alive(child):
                break
            time.sleep(0.1)
        assert not alive(pid) and not alive(child), (alive(pid), alive(child))
        assert D.running() is None and D.close() is False
        with open(os.path.join(D.server_dir(), "server.pid"), "w") as f:   # pid of a live process that isn't the server
            f.write(str(os.getpid()))
        assert D.running() is None and not os.path.exists(os.path.join(D.server_dir(), "server.pid"))
        if not S.WIN:   # found by its exe path only (Wine runs it in a session of its own): asked to stop, given time to save
            ready, saved = os.path.join(t, "ready"), os.path.join(t, "saved")
            code = (f"import signal, sys, time\ndef stop(*a):\n    time.sleep(0.3); open({saved!r}, 'w').close(); sys.exit(0)\n"
                    f"signal.signal(signal.SIGTERM, stop); open({ready!r}, 'w').close(); time.sleep(60)")
            p = subprocess.Popen([sys.executable, "-c", code, D.exe_path()])   # in our process group: no group of its own
            for _ in range(100):
                if os.path.exists(ready):
                    break
                time.sleep(0.05)
            assert D.running() == p.pid
            assert D.close() is True
            p.wait(5)
            assert os.path.exists(saved), "killed before it could save"
        if not S.WIN:
            lib = os.path.join(t, "lib")
            proton = os.path.join(lib, "steamapps", "common", "Proton - Experimental", "proton")
            os.makedirs(os.path.dirname(proton))
            open(proton, "w").close()
            ingame.libraries = lambda roots=None: [lib]
            assert D.proton_path() == proton
            c = D.launch_cmd()
            assert c[:2] == [proton, "run"] and c[2] == D.exe_path(), c
            assert c[3:] == ["Jeju_World?listen?", "-server", "-log", "-useperfthreads", f"-DediConfig={D.config_path()}"], c
    finally:
        ingame.libraries = real_libs
        undo()
    print("dedicated process ok")


def test_dedicated_status():
    import http.server, socket
    from urllib.parse import urlparse, parse_qs
    import dedicated as D
    t, undo = _dedi_dir()

    class Api(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            ok = parse_qs(u.query).get("password") == ["pw-123"]
            body = {"player/count": {"num_players": 2}, "player/list": {"0": {"name": "Ann"}, "1": {"name": "Bo"}}}.get(u.path.strip("/"))
            reply = {"data": body, "succeeded": True, "code": 0} if ok and body else {"succeeded": False, "code": 401}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        os.makedirs(D.server_dir())
        D._write({"HostWebAPIServerPassword": "pw-123", "HostWebAPIServerPort": srv.server_port, "ServerName": "S"})
        assert D.web("player/count") == {"num_players": 2}
        assert D.status()["players"] is None            # stopped: the Web API isn't asked
        real_running, D.running = D.running, lambda: 4242
        try:
            st = D.status()
        finally:
            D.running = real_running
        assert st["players"] == 2 and st["names"] == ["Ann", "Bo"], st
        assert st["warning"] == "Closing MotorHub does not stop the server. Use Close to stop it."
        assert st["installed"] is False and st["config"]["ServerName"] == "S"
        D._write({"HostWebAPIServerPassword": "wrong", "HostWebAPIServerPort": srv.server_port})
        assert D.web("player/count") is None
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
        s.close()
        D._write({"HostWebAPIServerPassword": "pw-123", "HostWebAPIServerPort": free})
        t0 = time.time()
        assert D.web("player/count") is None and time.time() - t0 < 1.5
        st = D.status()
        assert st["players"] is None and st["names"] == []
        assert D.log_tail() == []
        os.makedirs(D.log_dir())
        old, new = os.path.join(D.log_dir(), "a.log"), os.path.join(D.log_dir(), "b.log")
        with open(old, "w") as f:
            f.write("old\n")
        with open(new, "w") as f:
            f.write("".join(f"line {i}\n" for i in range(50)))
        os.utime(old, (1, 1))
        assert D.log_tail(40) == [f"line {i}" for i in range(10, 50)]
        with open(D.config_path(), "w") as f:
            f.write("{")
        assert "error" in D.status()["config"]
    finally:
        srv.shutdown()
        undo()
    print("dedicated status ok")


def test_dedicated_action():
    import dedicated as D
    t, undo = _dedi_dir()
    saved = {}
    try:
        st = D.action({}, {}, lambda **kw: saved.update(kw))
        assert st["ok"] and st["warning"] == D.WARNING and st["user"] == "" and st["installing"] is False, st
        r = D.action({"cmd": "install", "user": "me"}, {}, lambda **kw: saved.update(kw))
        assert r["ok"] and r["cmd"] == D.install_cmd("me") and saved == {"server_user": "me"}, (r, saved)
        r = D.action({"cmd": "install", "user": "a b"}, {}, lambda **kw: saved.update(kw))
        assert r["ok"] is False and r["message"], r
        assert D.action({}, {"server_user": "me"}, lambda **kw: None)["user"] == "me"
        os.makedirs(D.server_dir())
        D._write({"MaxPlayers": 10})
        r = D.action({"cmd": "save", "config": {"MaxPlayers": "x"}}, {}, lambda **kw: None)
        assert r["ok"] is False and "MaxPlayers" in r["message"], r
        r = D.action({"cmd": "save", "config": {"MaxPlayers": 12}}, {}, lambda **kw: None)
        assert r["ok"] and D.load_config()["MaxPlayers"] == 12, r
        r = D.action({"cmd": "start"}, {}, lambda **kw: None)
        assert r["ok"] is False and "isn't installed" in r["message"], r
        assert D.action({"cmd": "close"}, {}, lambda **kw: None)["ok"] is False
        try:
            D.action({"cmd": "nope"}, {}, lambda **kw: None)
            raise AssertionError("unknown cmd accepted")
        except ValueError:
            pass
    finally:
        undo()
    print("dedicated action ok")


def test_dedicated_review():                       # fixes from the final review
    import dedicated as D
    t, undo = _dedi_dir()
    try:
        # no Start while SteamCMD still installs
        os.makedirs(os.path.dirname(D.exe_path()))
        open(D.exe_path(), "w").close()
        D.installer = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            r = D.action({"cmd": "start"}, {}, lambda **kw: None)
            assert r["ok"] is False and "installing" in r["message"], r
            r = D.action({"cmd": "install", "user": "me"}, {}, lambda **kw: None)
            assert r["ok"] is False and "installing" in r["message"], r
            r = D.action({"cmd": "steamcmd"}, {}, lambda **kw: None)   # deletes the steamcmd folder: refused
            assert r["ok"] is False and "installing" in r["message"], r
        finally:
            D.installer.kill()
            D.installer.wait()
        # no Start while mods are copied into the server (job busy)
        D.job["busy"] = True
        try:
            D.start(cmd=[sys.executable, "-c", "pass"])
            raise AssertionError("started while copying")
        except RuntimeError as e:
            assert "copied" in str(e), e
        finally:
            D.job["busy"] = False
        if not S.WIN:   # a server whose launcher died (no pid file) is still found by its exe path, and Close ends it
            orphan = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", D.exe_path()], start_new_session=True)
            try:
                assert D.running() == orphan.pid
                assert D.close() is True
                orphan.wait(timeout=6)
                assert D.running() is None
            finally:
                orphan.kill()
    finally:
        undo()
    print("dedicated review ok")


def test_dedicated_mods():                         # Server card: MotorHub's mod build into the server, or as a zip
    import hashlib, io, zipfile
    import dedicated as D
    import ingame
    t, undo = _dedi_dir()
    try:
        game = os.path.join(t, "game")
        gp, gl = os.path.join(game, "MotorHub_P.pak"), os.path.join(game, "load.txt")
        os.makedirs(game)
        open(gp, "wb").write(b"PAK")
        open(gl, "w").write("multiplayer off\n# fingerprint 0123456789abcdef\n")
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("dwmapi.dll", b"ue4ss loader")
            f.writestr("ue4ss/UE4SS.dll", b"ue4ss")
            f.writestr("ue4ss/Mods/mods.txt", "BPModLoaderMod : 1\n; Built-in keybinds, do not move up!\nKeybinds : 1\n")
        good = z.getvalue()
        sha = hashlib.sha256(good).hexdigest()
        try:
            D.install_mods(gp, gl, zip_bytes=good, sha256=sha)
            raise AssertionError("installed without a server")
        except RuntimeError:
            pass
        w = os.path.dirname(D.exe_path())
        os.makedirs(w)
        open(D.exe_path(), "w").close()
        try:
            D.install_mods(gp, gl, zip_bytes=b"bad", sha256=sha)
            raise AssertionError("bad UE4SS download used")
        except RuntimeError:
            pass
        assert not os.path.exists(os.path.join(w, "dwmapi.dll"))
        D.install_mods(gp, gl, zip_bytes=good, sha256=sha)
        assert open(os.path.join(w, "dwmapi.dll"), "rb").read() == b"ue4ss loader"
        loader = os.path.join(w, ingame.MODS, ingame.LOADER)
        assert os.path.isfile(os.path.join(loader, "Scripts", "main.lua")) and open(os.path.join(loader, "load.txt")).read().startswith("multiplayer")
        assert not os.path.exists(os.path.join(w, ingame.MODS, ingame.MOD))          # the HUD isn't for a server
        mt = open(os.path.join(w, ingame.MODS, "mods.txt")).read()
        assert "MotorHubMods : 1" in mt and "MotorHubHUD" not in mt and mt.index("MotorHubMods") < mt.index("Keybinds"), mt
        assert open(os.path.join(D.game_dir(), "MotorTown", "Content", "Paks", "MotorHub_P.pak"), "rb").read() == b"PAK"
        out = os.path.join(t, "pack.zip")
        D.export_pack(out, gp, gl, zip_bytes=good, sha256=sha)
        names = zipfile.ZipFile(out).namelist()
        for n in ("MotorTown/Binaries/Win64/dwmapi.dll", "MotorTown/Binaries/Win64/ue4ss/Mods/MotorHubMods/Scripts/main.lua",
                  "MotorTown/Binaries/Win64/ue4ss/Mods/MotorHubMods/load.txt", "MotorTown/Binaries/Win64/ue4ss/Mods/mods.txt",
                  "MotorTown/Content/Paks/MotorHub_P.pak"):
            assert n in names, (n, names)
        if not S.WIN:                              # Proton loads UE4SS's dwmapi.dll only with this
            env = {}
            real = D.subprocess.Popen
            D.subprocess.Popen = lambda cmd, **kw: (env.update(kw["env"]), real([sys.executable, "-c", "pass"]))[1]
            try:
                D.start(cmd=["x"])
            finally:
                D.subprocess.Popen = real
            assert env.get("WINEDLLOVERRIDES") == "dwmapi=n,b", env
            os.remove(D.pid_path())
    finally:
        undo()
    print("dedicated mods ok")


if __name__ == "__main__":   # every test_ function, in the order they are written (some use what an earlier one set up)
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
