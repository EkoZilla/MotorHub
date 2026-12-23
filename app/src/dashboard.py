"""Local web dashboard for the Motor Town telemetry store.

Embedded in server.py, or standalone (no Claude): motorhub --dashboard
Port MT_DASH_PORT (default 8765); UDP settings as in store.from_env.
Binds to 127.0.0.1 only. Nothing leaves your machine.
"""
import json
import os
import re
import secrets
import select
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import recording
import store as S

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
_save_lock = threading.Lock()     # saves can arrive in parallel: one at a time
EXPORTS = "dashboards"           # exported dashboards, files to share, in the same folder
LAYOUTS = "layouts.json"          # the user's dashboard pages and panel positions, next to the program (recording.data_dir())
PAGES = {"/": ("dashboard.html", "text/html"), "/overlay": ("overlay.html", "text/html"),   # bundled files the pages load
         "/icon.svg": ("icon.svg", "image/svg+xml"), "/tires.js": ("tires.js", "text/javascript")}
# What the pages may load and run: only their own files, and only the scripts written in them (each gets the nonce), so
# text from a shared file can't run as code. No other website can show them in a frame. unsafe-eval: pywebview's own calls.
CSP = ("default-src 'self'; script-src 'self' 'nonce-{}' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")


def load_layouts():
    """{} at first: the page uses its built-in defaults. OSError when the file can't be read just now: the page then saves nothing."""
    with _save_lock:   # Windows can't swap the file in while it is open here
        return recording.read_kept(os.path.join(recording.data_dir(), LAYOUTS))


def save_layouts(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list):
        raise ValueError("layouts must be an object with a pages list")
    with _save_lock:
        recording.write_json(os.path.join(recording.data_dir(), LAYOUTS), doc, indent=1)


def tilde(path):
    """Path to show in the page: ~/... instead of the full home folder."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def lan_ip():
    """This PC's address on the local network (what the game on another PC sends to). No packet is sent."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))    # a documentation address: only picks the route
            return s.getsockname()[0]
    except OSError:
        return None


def receiver_info(store):
    """Where game data is received and what has arrived: the setup steps (welcome window) in the app and the
    browser, and Settings' live line. None without a receiver."""
    r = getattr(store, "receiver", None)
    if not r:
        return None
    st = store.status()
    return {"bind": r.bind, "only": r.only, "port": r.port, "lan_ip": None if r.bind.startswith("127.") else lan_ip(),
            "os": "windows" if S.WIN else sys.platform,
            "rx": {"ok": st["packets_ok"], "bad": st["packets_rejected"], "error": st["last_error"],
                   "age": st["seconds_since_last_packet"], "from": r.last_from, "ignored": r.ignored, "ignored_from": r.ignored_from}}


def export_dashboard(doc):
    """Save one dashboard as dashboards/<name>.json to share; the same name is overwritten. Returns the path."""
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        raise ValueError("a dashboard needs an items list")
    name = str(doc.get("name") or "Dashboard").strip()[:40]
    path = os.path.join(recording.data_dir(), EXPORTS, (re.sub(r"[^\w\- ]+", "", name).strip() or "Dashboard") + ".json")
    recording.write_json(path, {"motorhub": "dashboard", "version": 1, "name": name, "icon": str(doc.get("icon") or "grid")[:20],
                                "items": doc["items"]}, indent=1)
    return path


class Feed:
    """What the push stream (/api/stream) sends, made once for all its clients: /api/live's and /api/full's bodies
    as server-sent events, made again only when the data changed."""
    KEEPALIVE_S = 15      # a comment line after this long without an event, so a dead connection is noticed

    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self._live = self._full = (None, None)

    @staticmethod
    def event(name, obj):
        return f"event: {name}\ndata: {json.dumps(obj)}\n\n".encode()

    def live(self):
        """(key, event): new key = something the page shows changed (a packet, receiving, recording)."""
        st = self.store.status()
        key = json.dumps({k: v for k, v in st.items() if k != "seconds_since_last_packet"}, sort_keys=True)
        with self.lock:
            if self._live[0] != key:
                self._live = (key, self.event("live", {"status": st, "snap": self.store.snapshot()}))
            return self._live

    def full(self):
        """(key, event): new key = a new packet (the page's own key: frame, time and flags)."""
        with self.store.lock:
            p = self.store.latest
            key = p and (p.get("frame_number"), p.get("timestamp_us"), p.get("flags"), p.get("flags2"))
        with self.lock:
            if self._full[0] != key or self._full[1] is None:
                self._full = (key, self.event("full", self.store.full()))
            return self._full


def _gone(sock):
    """The client closed the connection (it sends nothing else on a stream)."""
    try:
        if not select.select([sock], [], [], 0)[0]:
            return False
        return not sock.recv(512)
    except (OSError, ValueError):
        return True


def make_handler(store):
    feed = Feed(store)

    class H(BaseHTTPRequestHandler):
        nonce = ""

        def log_message(self, *a):
            pass

        def end_headers(self):   # on every answer
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "SAMEORIGIN")   # the HUD's page shows a dashboard in a frame
            self.send_header("Content-Security-Policy", CSP.format(self.nonce))
            super().end_headers()

        def _send(self, code, body, ctype="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            try:
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass   # the page is gone already, e.g. the overlay window replaced by its own Lock

        def _stream(self, hz, with_full):
            """Server-sent events until the client goes: 'live' (as /api/live) when it changed, at most hz a second;
            'full' (as /api/full) on a new packet, at most 5 a second. Nothing new: nothing sent but a keep-alive.
            One thread per client (ThreadingHTTPServer); it waits on the store's packet signal, so the receiver
            never waits for a client."""
            gap = 1 / min(max(hz or 20, 1), 30)
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            sock, out = self.connection, self.wfile
            live_k = full_k = object()          # nothing sent yet: the first of each goes at once
            next_live = next_full = 0.0
            last_write = time.monotonic()
            try:
                out.write(b"retry: 1000\n\n")   # reconnect after a second when the app restarts
                out.flush()
                while True:
                    seen = store.rx_count + store.bad_count
                    now = time.monotonic()
                    wait = None                  # a new live event waits for its turn: sleep only that long
                    idle = 0.25                  # else wait for a packet; a new full event's turn or this ends the wait
                    k, ev = feed.live()
                    if k != live_k:
                        if now >= next_live:
                            out.write(ev); live_k, next_live, last_write = k, now + gap, now
                        else:
                            wait = next_live - now
                    if with_full:
                        k, ev = feed.full()
                        if k != full_k:
                            if now >= next_full:
                                out.write(ev); full_k, next_full, last_write = k, now + 0.2, now
                            else:
                                idle = min(idle, next_full - now)
                    if now - last_write > Feed.KEEPALIVE_S:
                        out.write(b": keep-alive\n\n"); last_write = now
                    out.flush()
                    if wait is not None:
                        time.sleep(wait)
                    else:                        # a new packet, or a quarter second (receiving / recording time)
                        with store.news:
                            store.news.wait_for(lambda: store.rx_count + store.bad_count != seen, idle)
                    if _gone(sock):
                        break
            except (OSError, ValueError):        # the page went (closed, reloaded): this thread ends with it
                pass
            except Exception:                    # a bug: end this stream (the page reconnects), keep the server
                S.log("dashboard stream error:", traceback.format_exc().rstrip())

        def _host_ok(self):
            return self.headers.get("Host", "").rsplit(":", 1)[0] in ALLOWED_HOSTS

        @staticmethod
        def _int(q, k):
            try:
                return int(q[k][0])
            except (KeyError, ValueError, IndexError):
                return None

        @staticmethod
        def _src(q, k="source"):
            """The live store, or a saved recording loaded as a store (?source=<recording name>)."""
            name = q.get(k, ["live"])[0]
            return store if name == "live" else recording.load(recording.path_of(name, store.record_dir))

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            u = urlparse(self.path)
            q = parse_qs(u.query)
            try:
                if u.path in PAGES:
                    name, ctype = PAGES[u.path]
                    with open(S.resource(name), "rb") as f:
                        body = f.read()
                    if ctype == "text/html":
                        self.nonce = secrets.token_urlsafe(16)
                        body = body.replace(b"<script>", b'<script nonce="%s">' % self.nonce.encode())
                    return self._send(200, body, ctype)
                if u.path == "/api/stream":
                    return self._stream(self._int(q, "hz"), q.get("full", ["1"])[0] != "0")
                if u.path == "/api/live":
                    return self._send(200, {"status": store.status(), "snap": store.snapshot()})
                if u.path == "/api/full":
                    return self._send(200, store.full())
                if u.path == "/api/analysis":
                    try:
                        secs = float(q.get("seconds", ["60"])[0])
                    except ValueError:
                        secs = 60.0
                    run = self._int(q, "run")
                    data, info = self._src(q).select(seconds=None if run is not None else secs, run=run,
                                              lap=self._int(q, "lap"))
                    if not data:
                        return self._send(200, {"error": "no samples yet"})
                    return self._send(200, S.analyze_cached(data, info))
                if u.path == "/api/layouts":
                    return self._send(200, load_layouts())
                if u.path == "/api/app":     # running as the app (window), so its App menu works
                    app = sys.modules.get("app")
                    return self._send(200, {"app": bool(app), "version": S.VERSION, "update": app and app.update,
                                            "updated": app and app.updated, "checked": app and app.checked,
                                            "settings": app and app.settings_info(), "receiver": receiver_info(store),
                                            "test": app and app.test_data(),   # Send test data: the setup steps don't count it
                                            "welcome": app and app.welcome_due(),   # browser only: the page remembers it
                                            "overlay": app and app.window.hud_state()})
                if u.path == "/api/runs":
                    return self._send(200, self._src(q).run_list())
                if u.path == "/api/laps":
                    src = self._src(q)
                    with src.lock:
                        return self._send(200, list(src.laps))
                if u.path == "/api/recordings":
                    folder = tilde(store.record_dir or recording.default_dir())
                    return self._send(200, {"folder": folder,
                                            "current": store.recording_status(),
                                            "saved": recording.list_all(store.record_dir)})
                if u.path == "/api/compare":
                    a, b = self._int(q, "a"), self._int(q, "b")
                    da, ra = self._src(q, "sa").select(run=a)
                    db, rb = self._src(q, "sb").select(run=b)
                    if not da or not db:
                        return self._send(200, {"error": "a run has no stored samples"})
                    A, B = S.analyze_cached(da, ra), S.analyze_cached(db, rb)
                    if "error" in A or "error" in B:
                        return self._send(200, {"error": "not enough samples in one run"})
                    return self._send(200, {"changed": S.diff(A, B)})
                return self._send(404, {"error": "not found"})
            except ValueError as e:  # bad recording name
                return self._send(404, {"error": str(e)})
            except Exception as e:  # keep the dashboard alive on analysis bugs
                S.log("dashboard error:", traceback.format_exc().rstrip())
                return self._send(500, {"error": repr(e)})

        def do_POST(self):
            # JSON content-type forces a CORS preflight, so other websites can't POST here. The exact type:
            # "text/plain; x=application/json" needs no preflight, so a check for the words would let them in.
            if not self._host_ok() or self.headers.get_content_type() != "application/json":
                return self._send(403, {"error": "forbidden"})
            path = urlparse(self.path).path
            if path not in ("/api/mark", "/api/record", "/api/layouts", "/api/app", "/api/export", "/api/log"):
                return self._send(404, {"error": "not found"})
            try:
                n = min(int(self.headers.get("Content-Length", "0")), 262144 if path in ("/api/layouts", "/api/export", "/api/app") else 4096)   # app: chat messages
                body = json.loads(self.rfile.read(n) or b"{}")
                if path == "/api/layouts":
                    save_layouts(body)
                    return self._send(200, {"saved": True})
                if path == "/api/log":       # an error in the page itself, so it lands in the log file too
                    S.log("page error:", str(body.get("msg", ""))[:2000])
                    return self._send(200, {"logged": True})
                if path == "/api/export":
                    return self._send(200, {"file": tilde(export_dashboard(body))})
                if path == "/api/app":
                    if "app" not in sys.modules:
                        return self._send(404, {"error": "only in the MotorHub app"})
                    return self._send(200, sys.modules["app"].action(body.get("do"), body))
                if path == "/api/record":
                    on = bool(body.get("on"))
                    return self._send(200, {"recording": store.start_recording() if on else None,
                                            "saved": None if on else store.stop_recording()})
                label = str(body.get("label", "")).strip()[:80] or "unnamed"
                notes = str(body.get("notes", "")).strip()[:300]
                return self._send(200, {"run": store.mark_run(label, notes)})
            except (ValueError, OSError, RuntimeError) as e:   # a plain "no": bad input, a file or folder, no telemetry yet
                return self._send(400, {"error": str(e)})
            except Exception as e:       # a bug: in the log too
                S.log(f"dashboard error: POST {path}:", traceback.format_exc().rstrip())
                return self._send(400, {"error": str(e) or repr(e)})

    return H


class Server(ThreadingHTTPServer):
    allow_reuse_address = not S.WIN   # Windows: it would let a second program take the port while this one serves on it


def start(store, port=None):
    port = port or int(os.environ.get("MT_DASH_PORT", "8765"))
    try:
        srv = Server(("127.0.0.1", port), make_handler(store))
    except OSError as e:
        S.log(f"dashboard NOT started on port {port}: {e}")
        return None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    S.log(f"dashboard: http://localhost:{port}")
    return srv


def main():
    if not start(S.from_env()):
        raise SystemExit(1)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
