"""Local web dashboard for the Motor Town telemetry store.

Embedded in server.py, or standalone (no Claude): python motortown.py --dashboard
Port MT_DASH_PORT (default 8765); UDP settings as in store.from_env.
Binds to 127.0.0.1 only. Nothing leaves your machine.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import recording
import store as S

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
_save_lock = threading.Lock()     # saves can arrive in parallel; they share one temp file
LAYOUTS = "layouts.json"          # the user's dashboard pages and panel positions, next to the program (recording.data_dir())


def load_layouts():
    try:
        with open(os.path.join(recording.data_dir(), LAYOUTS), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}                 # first run: the page uses its built-in defaults


def save_layouts(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list):
        raise ValueError("layouts must be an object with a pages list")
    d = recording.data_dir()
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, LAYOUTS + ".tmp")
    with _save_lock:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1)
        os.replace(tmp, os.path.join(d, LAYOUTS))


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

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
                if u.path == "/":
                    with open(S.resource("dashboard.html"), "rb") as f:
                        return self._send(200, f.read(), "text/html")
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
                    return self._send(200, S.analyze(data, info))
                if u.path == "/api/layouts":
                    return self._send(200, load_layouts())
                if u.path == "/api/app":     # running as the app (window), so its App menu works
                    app = sys.modules.get("launcher")
                    return self._send(200, {"app": bool(app), "version": S.VERSION, "update": app and app.update,
                                            "settings": app and app.settings_info()})
                if u.path == "/api/runs":
                    return self._send(200, self._src(q).run_list())
                if u.path == "/api/laps":
                    src = self._src(q)
                    with src.lock:
                        return self._send(200, list(src.laps))
                if u.path == "/api/recordings":
                    folder = store.record_dir or recording.default_dir()
                    home = os.path.expanduser("~")
                    if folder.startswith(home + os.sep):      # show ~/..., not the full home path
                        folder = "~" + folder[len(home):]
                    return self._send(200, {"folder": folder,
                                            "current": store.recording_status(),
                                            "saved": recording.list_all(store.record_dir)})
                if u.path == "/api/compare":
                    a, b = self._int(q, "a"), self._int(q, "b")
                    da, ra = self._src(q, "sa").select(run=a)
                    db, rb = self._src(q, "sb").select(run=b)
                    if not da or not db:
                        return self._send(200, {"error": "a run has no stored samples"})
                    A, B = S.analyze(da, ra), S.analyze(db, rb)
                    if "error" in A or "error" in B:
                        return self._send(200, {"error": "not enough samples in one run"})
                    return self._send(200, {"changed": S.diff(A, B)})
                return self._send(404, {"error": "not found"})
            except ValueError as e:  # bad recording name
                return self._send(404, {"error": str(e)})
            except Exception as e:  # keep the dashboard alive on analysis bugs
                S.log("dashboard error:", repr(e))
                return self._send(500, {"error": repr(e)})

        def do_POST(self):
            # JSON content-type forces a CORS preflight, so other websites can't POST here.
            if not self._host_ok() or "application/json" not in self.headers.get("Content-Type", ""):
                return self._send(403, {"error": "forbidden"})
            path = urlparse(self.path).path
            if path not in ("/api/mark", "/api/record", "/api/layouts", "/api/app"):
                return self._send(404, {"error": "not found"})
            try:
                n = min(int(self.headers.get("Content-Length", "0")), 262144 if path == "/api/layouts" else 4096)
                body = json.loads(self.rfile.read(n) or b"{}")
                if path == "/api/layouts":
                    save_layouts(body)
                    return self._send(200, {"saved": True})
                if path == "/api/app":
                    if "launcher" not in sys.modules:
                        return self._send(404, {"error": "only in the MotorHub app"})
                    return self._send(200, sys.modules["launcher"].action(body.get("do"), body))
                if path == "/api/record":
                    on = bool(body.get("on"))
                    return self._send(200, {"recording": store.start_recording() if on else None,
                                            "saved": None if on else store.stop_recording()})
                label = str(body.get("label", "")).strip()[:80] or "unnamed"
                notes = str(body.get("notes", "")).strip()[:300]
                return self._send(200, {"run": store.mark_run(label, notes)})
            except Exception as e:
                return self._send(400, {"error": str(e)})

    return H


def start(store, port=None):
    port = port or int(os.environ.get("MT_DASH_PORT", "8765"))
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(store))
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
