"""Local web dashboard for the Motor Town telemetry store.

Embedded in server.py, or standalone (no Claude): motorhub --dashboard
Port MT_DASH_PORT (default 8765); UDP settings as in store.from_env.
Binds to 127.0.0.1 only. Nothing leaves your machine.
"""
import json
import os
import re
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import recording
import store as S

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
_save_lock = threading.Lock()     # saves can arrive in parallel: one at a time
EXPORTS = "dashboards"           # exported dashboards, files to share, in the same folder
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
    with _save_lock:
        recording.write_json(os.path.join(d, LAYOUTS), doc, indent=1)


def tilde(path):
    """Path to show in the page: ~/... instead of the full home folder."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def export_dashboard(doc):
    """Save one dashboard as dashboards/<name>.json to share; the same name is overwritten. Returns the path."""
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        raise ValueError("a dashboard needs an items list")
    name = str(doc.get("name") or "Dashboard").strip()[:40]
    d = os.path.join(recording.data_dir(), EXPORTS)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, (re.sub(r"[^\w\- ]+", "", name).strip() or "Dashboard") + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"motorhub": "dashboard", "version": 1, "name": name, "icon": str(doc.get("icon") or "grid")[:20],
                   "items": doc["items"]}, f, indent=1)
    return path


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
            try:
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass   # the page is gone already, e.g. the overlay window replaced by its own Lock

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
                if u.path == "/overlay":
                    with open(S.resource("overlay.html"), "rb") as f:
                        return self._send(200, f.read(), "text/html")
                if u.path == "/icon.svg":   # the app icon, also the tab's
                    with open(S.resource("icon.svg"), "rb") as f:
                        return self._send(200, f.read(), "image/svg+xml")
                if u.path == "/tires.js":   # tire colours, shared by both pages
                    with open(S.resource("tires.js"), "rb") as f:
                        return self._send(200, f.read(), "text/javascript")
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
                    app = sys.modules.get("app")
                    return self._send(200, {"app": bool(app), "version": S.VERSION, "update": app and app.update,
                                            "updated": app and app.updated, "checked": app and app.checked,
                                            "settings": app and app.settings_info(),
                                            "overlay": app and app.hud_state()})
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
                    A, B = S.analyze(da, ra), S.analyze(db, rb)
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
