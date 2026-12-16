"""The app: what `motorhub` with no arguments opens. Receives telemetry and shows the dashboard in its own window.

Windows: pywebview (Edge WebView2, part of Windows 10/11). Linux: the system's GTK + WebKitGTK through ctypes,
so nothing is bundled. No web view available: opens the normal browser instead.
Closing the window ends the program (a recording in progress is finished first).
Test data and Claude are started from the dashboard's App menu (POST /api/app).
"""
import atexit
import ctypes
import errno
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import webbrowser

import dashboard
import dedicated
import ingame
import mods
import recording
import store as S

WIN = os.name == "nt"
# how to run this program again with other arguments: the built app is one executable
SELF = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.join(recording.app_dir(), "motorhub.pyw")]
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WIN else 0
CLAUDE_UDP = 33331          # the app forwards every packet here for Claude's own connector
TERMINALS = (["konsole", "--nofork", "-e"], ["xterm", "-e"], ["gnome-terminal", "--wait", "--"])
SYSTEM_LIBS = ("libgtk-3.so.0", "libwebkit2gtk-4.1.so.0", "libgobject-2.0.so.0", "libX11.so.6")
HOTKEY = "Ctrl+Shift+O"    # locks and unlocks the overlay, also while the game has the focus
REPO = "EkoZilla/MotorHub"
GUIDE = f"https://github.com/{REPO}/blob/main/docs/GUIDE.md"
save_main = None             # Windows: saves the main window's size; Quit runs it, as it closes no window
bind_warning = None          # the saved "Receive game data on" address failed at start; shown in Settings until a new pick
store = sim = claude = None   # sim and claude: processes started from the dashboard, stopped when the app closes
URL = f"http://localhost:{os.environ.get('MT_DASH_PORT', '8765')}"
HUD = "MotorHub HUD"       # the overlay window's title (Windows finds it by this)
hud = None                 # the overlay: Linux its own process (--overlay), Windows a pywebview window
hud_open = hud_locked = False
hud_game = None            # Windows: the last window outside MotorHub that had the focus (the game); Lock gives it back
hud_reset = 0              # counts Reset presses, so the Linux HUD process sees each one


update = None              # newer release on GitHub: {"version", "url", "notes"}, found at start
updated = None             # first start after an update: {"from", "version", "notes"} until shown
checked = False            # the update check has finished (or failed)
SETTINGS = "settings.json"  # the app's Settings page (listen address), next to layouts.json
_settings_lock = threading.RLock()   # settings.json: one read or write at a time in this process (listen holds it around its save)


def terminal():
    return next((t for t in TERMINALS if shutil.which(t[0])), None)


def no_terminal(cmd):
    """The message when no terminal program is there: what to install, or the command to run by hand."""
    return (f"No terminal found: install one of {', '.join(t[0] for t in TERMINALS)}, "
            f"or run this in a terminal yourself: {subprocess.list2cmdline(cmd)}")


def load_settings():
    with _settings_lock:   # Windows can't swap the file in while it is open here
        p = os.path.join(recording.data_dir(), SETTINGS)
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except OSError:
            return {}
        except ValueError as e:   # the next save writes only its own keys: a copy keeps the user's settings
            if not os.path.exists(p + ".bad"):   # the first broken one is kept
                try:
                    shutil.copyfile(p, p + ".bad")
                    S.log(f"settings.json can't be read ({e}): copied to settings.json.bad")
                except OSError as e2:
                    S.log(f"settings.json can't be read ({e}) nor copied: {e2}")
            return {}


def save_settings(**kw):
    """Changes some settings and keeps the rest. Saves can come at once from several threads (window events)
    and from the Linux overlay process, so each has its own temp file and the read and write go together."""
    with _settings_lock:
        d = recording.data_dir()
        os.makedirs(d, exist_ok=True)
        recording.write_json(os.path.join(d, SETTINGS), {**load_settings(), **kw}, indent=1)


def settings_info():
    info = dashboard.receiver_info(store)
    if not info:
        return None
    return {**info, "env": bool(os.environ.get("MT_BIND")), "folder": dashboard.tilde(recording.data_dir()), "warning": bind_warning}


def welcome_due():
    """The setup steps (welcome window) open at start until game data has arrived once or the player pressed Skip."""
    s = load_settings()
    return not (s.get("data_seen") or s.get("welcome_skip"))


test_rx, test_wait = 0, 0   # packets that came while Send test data ran (and a second after): the setup steps don't count them as the game's


def count_test_data(st, proc, after=1.0):
    """Adds the packets that arrive while Send test data's process runs (and `after` seconds more) to test_rx."""
    global test_wait
    base, test_wait = st.rx_count, test_wait + 1

    def wait():
        global test_rx, test_wait
        proc.wait()
        time.sleep(after)
        test_rx += st.rx_count - base
        test_wait -= 1
    threading.Thread(target=wait, daemon=True, name="test data").start()


def test_data():
    """For the setup steps: is Send test data running, and how many packets so far were test data, not the game's."""
    return {"on": running(sim) or test_wait > 0, "packets": test_rx}


def watch_first_data(st, every=1.0):
    """Remembers in settings.json that game data has arrived (data_seen), also with no page open, so the welcome
    window stops opening at start. Packets that come while Send test data runs (and a second after) don't count."""
    if load_settings().get("data_seen"):
        return
    base, was = st.rx_count, False
    while True:
        n, busy = st.rx_count, running(sim)
        if busy or was:
            base = n
        elif n > base:
            save_settings(data_seen=True)
            S.log(f"first game data received from {st.receiver.last_from if getattr(st, 'receiver', None) else '?'}")
            return
        was = busy
        time.sleep(every)


def listen(bind):
    """Settings > Receive game data on: 127.0.0.1 (this PC), 0.0.0.0 (any network) or the game PC's address
    (any network, but only packets from that sender). Applies now and on the next start."""
    bind = str(bind or "").strip()
    bind = "127.0.0.1" if bind.lower() in ("", "localhost") else bind
    try:
        ipaddress.IPv4Address(bind)
    except ValueError:
        return {"ok": False, "message": f"{bind[:40]!r} is not an IPv4 address like 127.0.0.1 or 192.168.1.20."}
    if os.environ.get("MT_BIND"):
        return {"ok": False, "message": "MT_BIND is set when MotorHub was started, so it decides the address. To pick it here, start MotorHub without MT_BIND."}
    global bind_warning
    only, note = None, ""
    if not (bind.startswith("127.") or bind == "0.0.0.0"):
        a = ipaddress.IPv4Address(bind)
        if a.is_multicast or a.is_reserved or a.is_unspecified:
            return {"ok": False, "message": f"{bind} can't be a PC's address. Look it up in the game PC's network settings."}
        only, bind = bind, "0.0.0.0"
        if only == dashboard.lan_ip():
            note = " That's this PC's own address: for a game on this PC, This PC only is simpler."
        elif not a.is_private:
            note = f" {only} isn't a home network address: check it in the game PC's network settings."
    with _settings_lock:
        try:
            store.receiver.rebind(bind)
        except OSError as e:
            why = "that isn't an address of this PC" if e.errno == errno.EADDRNOTAVAIL else e.strerror or str(e)
            return {"ok": False, "message": f"Can't receive on {bind}: {why}. Still on {store.receiver.bind}. "
                                           "Pick another address, or close the program that uses the port."}
        store.receiver.only = only
        store.receiver.ignored, store.receiver.ignored_from = 0, None
        save_settings(bind=bind, only=only)
        bind_warning = None
    where = f"only from {only}" if only else "this PC only" if bind.startswith("127.") else "any network"
    return {"ok": True, "warn": bool(note), "message": f"Receiving game data {where}.{note}", "settings": settings_info()}


def newer(tag, cur):
    v = lambda s: tuple(int(x) for x in re.findall(r"\d+", s)[:3])
    return v(tag) > v(cur)


def pick_update(releases, cur, upto=None):
    """From GitHub's release list (newest first): the newest release above `cur` (and not above `upto`), with
    the notes of every release in between, so someone who skipped versions sees all that changed. None if none."""
    new = [r for r in releases if not r.get("draft") and not r.get("prerelease") and newer(r.get("tag_name", ""), cur)
           and not (upto and newer(r.get("tag_name", ""), upto))]
    if not new:
        return None
    return {"version": new[0]["tag_name"], "url": new[0]["html_url"],
            "notes": [{"version": r["tag_name"], "date": (r.get("published_at") or "")[:10],
                       "text": (r.get("body") or "")[:20000]} for r in new[:10]]}


def note_version():
    """At start: remember this version in settings.json. Started for the first time after an update: keep
    `updated` until the dashboard has shown "Updated to vX" (then do=seen_updated saves the version)."""
    global updated
    s = load_settings()
    last = s.get("version")
    seen = {} if "data_seen" in s else {"data_seen": isinstance(last, str)}   # a version saved before the setup steps
    if seen.get("data_seen"):          # existed: MotorHub ran here before, so the welcome window doesn't open by itself
        save_settings(**seen)
    if S.VERSION == "dev":             # from source: no release to compare with
        return
    if isinstance(last, str) and newer(S.VERSION, last):
        updated = {"from": last, "version": S.VERSION, "notes": []}
        S.log(f"updated from {last} to {S.VERSION}")
    elif last != S.VERSION:            # first start ever (data_seen False: its saved version doesn't count as an earlier run), or an older version again
        save_settings(version=S.VERSION, **seen)


CA_FILES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem")


def tls():
    """Checks GitHub's certificate with the system's certificates. The Linux build carries the OpenSSL of the Ubuntu
    it was built on, which looks only where Ubuntu keeps them: on Fedora and others it found none, so every check failed."""
    ctx = ssl.create_default_context()
    d = ssl.get_default_verify_paths()   # None where that place doesn't exist on this system
    if not WIN and not (d.cafile or d.capath):
        ca = next((p for p in CA_FILES if os.path.exists(p)), None)
        if ca:
            ctx.load_verify_locations(ca)
    return ctx


def check_update():
    """Once at start: is there a newer MotorHub release, and what's in it? Also the notes of what came with
    this version after an update. Offline or no release: nothing happens."""
    global update, checked
    if S.VERSION == "dev":
        checked = True
        S.log("update check skipped: dev version (running from source)")
        return
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases?per_page=20", headers={"User-Agent": "MotorHub"})
        with urllib.request.urlopen(req, timeout=10, context=tls()) as r:
            releases = json.load(r)
        update = pick_update(releases, S.VERSION)
        if update:
            S.log("new MotorHub release:", update["version"])
        if updated:
            updated["notes"] = (pick_update(releases, updated["from"], upto=S.VERSION) or {}).get("notes", [])
    except Exception as e:
        S.log("update check skipped:", e)
    finally:
        checked = True


def claude_setup():
    """claude's path and the config of Claude's own MotorHub connector, or an error text."""
    exe = shutil.which("claude")
    if not exe:
        return "Claude Code (claude) is not installed or not on PATH."
    if not getattr(sys, "frozen", False) and importlib.util.find_spec("mcp") is None:   # Claude's connector runs on this same Python
        return "Claude's connector needs the mcp package: pip install -r app/requirements.txt"
    # Linux: the user's own folder (/tmp is shared: another account could own or change the file). Windows: its temp
    # folder, per user already; MotorHub's folder can be anywhere, and an & in its name splits the cmd /c line
    d = tempfile.gettempdir() if WIN else recording.data_dir()
    os.makedirs(d, exist_ok=True)
    cfg = os.path.join(d, "motorhub-mcp.json")
    with open(cfg, "w", encoding="utf-8") as f:   # Claude's connector gets forwarded packets and serves no dashboard
        json.dump({"mcpServers": {"motorhub": {"command": SELF[0], "args": SELF[1:] + ["--mcp"],
                                                "env": {"MT_PORT": str(CLAUDE_UDP), "MT_DASH": "0"}}}}, f)
    return exe, cfg


def claude_cmd():
    """Command that opens a terminal running Claude Code with the connector loaded, or an error text."""
    r = claude_setup()
    if isinstance(r, str):
        return r
    cfg = r[1]
    if WIN:   # a string: cmd /s strips only the outer quotes, so cfg's own quotes keep an & in its path (the account name) whole
        return 'cmd /s /c "claude --mcp-config "' + cfg + '""'
    term = terminal()
    return term + ["claude", "--mcp-config", cfg] if term else no_terminal(["claude", "--mcp-config", cfg])


CHAT_PROMPT = ("You run inside MotorHub's Claude page, next to the user's Motor Town dashboard. The motorhub tools read "
               "the game's live telemetry and saved recordings. Answer briefly, in plain words.")
chat = None                # Claude page: one `claude -p` process kept open, a turn per message (stream-json on stdin/stdout)
chat_items, chat_session, chat_busy = [], None, False
CHATS = "chats.json"       # the Claude page's past chats: [{id (claude's session), title, at, items}], newest first
CHATS_KEEP = 50
_chats_lock = threading.Lock()
_chat_lock = threading.Lock()   # two sends at once would start two claude processes


def load_chats():
    try:
        with open(os.path.join(recording.data_dir(), CHATS), encoding="utf-8") as f:
            d = json.load(f)
        return [c for c in d if isinstance(c, dict) and c.get("id")] if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def save_chat():
    """Keeps the open chat in chats.json (after each answer, and before another one is opened), so it can be reopened."""
    sid, items = chat_session, list(chat_items)
    first = next((i["text"] for i in items if i["role"] == "you"), "")
    if not sid or not first:
        return
    with _chats_lock:
        old = load_chats()
        title = next((c["title"] for c in old if c["id"] == sid), " ".join(first.split())[:60])
        chats = [{"id": sid, "title": title, "at": time.time(), "items": items[-400:]}] + [c for c in old if c["id"] != sid]
        d = recording.data_dir()
        os.makedirs(d, exist_ok=True)
        recording.write_json(os.path.join(d, CHATS), chats[:CHATS_KEEP])


def chat_add(role, text):
    chat_items.append({"role": role, "text": text})


def chat_read(proc):
    """Claude's answers, as its stream-json events arrive: text, the tools it used, the end of each turn."""
    global chat_session, chat_busy
    other = []   # lines that aren't events: claude's own errors (not logged in, bad option)
    for line in proc.stdout:
        if proc is not chat:   # stopped (New chat, Stop, another chat opened): its last lines belong to no chat now
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            other = (other + [line.strip()])[-5:]
            continue
        if not isinstance(ev, dict):
            continue
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            chat_session = ev.get("session_id") or chat_session
            if any(m.get("name") == "motorhub" and m.get("status") != "connected" for m in ev.get("mcp_servers") or []):
                chat_add("error", "MotorHub's connector didn't start for Claude, so it can't read the telemetry.")
        elif t == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if b.get("type") == "text" and (b.get("text") or "").strip():
                    chat_add("claude", b["text"])
                elif b.get("type") == "tool_use":
                    chat_add("tool", str(b.get("name") or "").replace("mcp__motorhub__", ""))
        elif t == "result":
            chat_session = ev.get("session_id") or chat_session
            if ev.get("is_error"):
                chat_add("error", str(ev.get("result") or ev.get("subtype") or "Claude stopped with an error.")[:2000])
            chat_busy = False
            save_chat()
    proc.wait()
    if chat_busy and proc is chat:
        chat_add("error", "\n".join(x for x in other if x)[-2000:] or f"Claude stopped (exit code {proc.returncode}).")
        chat_busy = False
    S.log("Claude page: claude exited with", proc.returncode)


def chat_action(do, body):
    """The Claude page: send a message, read what came since, stop the answer, start over."""
    global chat, chat_session, chat_busy
    if do == "chat_poll":
        since = (body or {}).get("since")
        since = since if isinstance(since, int) and 0 <= since <= len(chat_items) else 0
        return {"ok": True, "busy": chat_busy, "n": len(chat_items), "items": chat_items[since:], "id": chat_session}
    if do == "chat_list":
        return {"ok": True, "chats": [{"id": c["id"], "title": c.get("title") or "Chat", "at": c.get("at")} for c in load_chats()]}
    if do in ("chat_stop", "chat_new", "chat_open"):
        kill(chat)
        chat, chat_busy = None, False
        if do == "chat_stop":
            chat_add("note", "Stopped.")
            return {"ok": True}
        save_chat()
        old = next((c for c in load_chats() if c["id"] == (body or {}).get("id")), None) if do == "chat_open" else None
        if do == "chat_open" and not old:
            return {"ok": False, "message": "That chat is no longer saved."}
        chat_items[:] = old["items"] if old else []
        chat_session = old["id"] if old else None   # the next message goes on with it (--resume)
        return {"ok": True}
    text = str((body or {}).get("text") or "").strip()[:8000]
    if not text:
        return {"ok": False, "message": "Type a question first."}
    with _chat_lock:
        if chat_busy:
            return {"ok": False, "message": "Claude is still answering."}
        if running(claude):
            return {"ok": False, "message": "Claude is open in a terminal: close it first. The two can't share the telemetry."}
        if not running(chat):
            r = claude_setup()
            if isinstance(r, str):
                return {"ok": False, "message": r}
            cmd = [r[0], "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--mcp-config", r[1], "--strict-mcp-config", "--allowedTools", "mcp__motorhub", "--append-system-prompt", CHAT_PROMPT]
            if chat_session:   # after Stop or a crash: the same conversation goes on
                cmd += ["--resume", chat_session]
            chat = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", cwd=recording.data_dir(),
                                    start_new_session=not WIN, creationflags=NO_WINDOW)
            store.receiver.forward = ("127.0.0.1", CLAUDE_UDP)
            threading.Thread(target=chat_read, args=(chat,), daemon=True).start()
        chat_add("you", text)
        chat_busy = True
    try:
        chat.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
        chat.stdin.flush()
    except OSError as e:
        chat_busy = False
        return {"ok": False, "message": f"Claude is not answering ({e}). Send your message again; if this keeps happening, "
                                       "check that Claude Code is signed in: run claude in a terminal."}
    return {"ok": True}


def running(proc):
    return proc is not None and proc.poll() is None


def kill(proc):
    if not running(proc):
        return
    if WIN:   # whole process tree: the terminal and what runs in it
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, 15)
        except ProcessLookupError:
            pass


def cleanup():
    kill(sim)
    kill(claude)
    kill(chat)
    kill(None if WIN else hud)


def hud_state():
    up = hud_open and (hud is not None if WIN else running(hud))
    conf = load_settings()
    return {"open": up, "locked": up and hud_locked, "page": conf.get("overlay_page") or "", "hide": conf.get("overlay_hide") or [],
            "reset": hud_reset, "grip": WIN}


def hud_default(x, y, w, h):
    """First place of the HUD on a screen at x, y of w x h: centered, just above its bottom; 1338 x 156 on a 1080p screen."""
    hh = max(90, round(h * 156 / 1080))
    ww = min(w, round(hh * 1338 / 156))
    return {"x": x + (w - ww) // 2, "y": y + h - hh - h // 30, "w": ww, "h": hh}


def overlay(cmd, body=None):
    """The HUD over the game. App menu: open it (movable) or unlock it; its own buttons: lock (clicks go through) or close."""
    global hud, hud_open, hud_locked, hud_reset
    up = hud_state()["open"]
    if cmd == "close":
        hud_open = False
        if WIN and hud:
            win_hud(None)
        return {"ok": True, "message": "Overlay closed."}
    if cmd == "page":      # what it shows: "" the HUD, else a dashboard's id
        page = str((body or {}).get("page") or "")[:80]
        save_settings(overlay_page=page)
        return {"ok": True}
    if cmd == "reset":     # first place and size, the HUD shown
        save_settings(overlay=None, overlay_page="", overlay_hide=[])
        hud_reset += 1
        if WIN and hud:   # the same window to its first place: replacing it would cut off this very request
            u = ctypes.windll.user32
            g = hud_default(0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1))
            hud.resize(g["w"], g["h"])
            hud.move(g["x"], g["y"])
        return {"ok": True, "message": "Overlay reset."}
    if cmd == "size":      # Windows: the unlocked HUD's corner grip (it has no frame to drag)
        try:
            w, h = int((body or {}).get("w")), int((body or {}).get("h"))
        except (TypeError, ValueError):
            return {"ok": False}
        if WIN and hud and not hud_locked:
            hud.resize(max(200, min(w, 10000)), max(60, min(h, 4000)))
        return {"ok": True}
    if cmd == "hide":      # HUD pieces switched off in its Pieces list
        hide = (body or {}).get("hide")
        ok = isinstance(hide, list) and len(hide) <= 20 and all(isinstance(h, str) and len(h) <= 20 for h in hide)
        save_settings(overlay_hide=hide if ok else [])
        return {"ok": ok}
    if cmd == "toggle":    # the hotkey: lock an unlocked overlay, unlock a locked one (below)
        if not up:
            return {"ok": False, "message": "The overlay is not open: open it from Mods > Over the screen."}
        if not hud_locked:
            return overlay("lock")
    if cmd == "lock":
        if not up:
            return {"ok": False, "message": "The overlay is not open: open it from Mods > Over the screen."}
        hud_locked = True
        if WIN:
            win_hud(True)
        return {"ok": True, "message": f"Overlay locked: clicks go to the game. Unlock it with {HOTKEY} or from the App menu."}
    if up and not hud_locked:
        return {"ok": True, "message": f"The overlay is open: move it, then lock it with {HOTKEY} or here."}
    hud_open, hud_locked = True, False
    if WIN:
        win_hud(False)
    elif not up:   # own process on X11 (XWayland on a Wayland desktop): there "always on top" works, as for the game
        env = dict(os.environ, GDK_BACKEND="x11") if os.environ.get("DISPLAY") else None
        hud = subprocess.Popen(SELF + ["--overlay"], env=env, start_new_session=True)
    return {"ok": True, "message": f"Overlay open: move and resize it over the game, then lock it with {HOTKEY} or here. "
                                   "The game must run windowed or borderless, not fullscreen."}


def win_hud(locked):
    """Windows: replace the HUD window, frameless, see-through and on top either way (a framed window can't be
    see-through on Windows). Unlocked it is dragged to move and resized by its corner grip (the page's cmd size);
    locked clicks go through. None: close it. Position and size are kept in settings.json."""
    global hud, hud_game
    import ctypes.wintypes
    import webview
    u = ctypes.WinDLL("user32")   # its own copy: types set on ctypes.windll.user32 would change pywebview's calls too
    u.GetForegroundWindow.restype = ctypes.c_void_p
    fg, pid = u.GetForegroundWindow(), ctypes.c_ulong()
    u.GetWindowThreadProcessId(ctypes.c_void_p(fg), ctypes.byref(pid))
    if fg and pid.value != os.getpid():   # the game, most likely: Lock gives it the focus back
        hud_game = fg
    if hud:
        old, hud = hud, None
        win_save(old)
        old.destroy()
    if locked is None:
        return
    g = load_settings().get("overlay")
    u.MonitorFromPoint.argtypes, u.MonitorFromPoint.restype = (ctypes.wintypes.POINT, ctypes.c_uint32), ctypes.c_void_p
    if not g or not u.MonitorFromPoint(ctypes.wintypes.POINT(int(g["x"] + g["w"] // 2), int(g["y"] + g["h"] // 2)), 0):
        g = hud_default(0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1))   # main screen; also when the saved one's centre is on no screen (0: MONITOR_DEFAULTTONULL)
    w = webview.create_window(HUD, URL + "/overlay", width=g["w"], height=g["h"], x=g["x"], y=g["y"],
                              on_top=True, frameless=True, transparent=True, easy_drag=not locked, background_color="#05070d")
    threading.Thread(target=see_through, args=(w, locked, g, hud_game if locked else None), daemon=True).start()
    def closing():   # closed with its own X (Lock and Close save in win_hud); returns nothing: False would stop the close
        if hud is w:
            win_save(w)
    w.events.closing += closing

    def closed():   # closed with the window's own X while unlocked
        global hud, hud_open
        if hud is w:
            hud, hud_open = None, False
    w.events.closed += closed
    hud = w


def win_save(w):
    save_settings(overlay={"x": w.x, "y": w.y, "w": w.width, "h": w.height})


class DWM_BLURBEHIND(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint32), ("enable", ctypes.c_int), ("region", ctypes.c_void_p), ("on_max", ctypes.c_int)]


def see_through(w, locked, g, game):
    """Windows: make the HUD window really see-through, and when locked let clicks go through it. pywebview's transparent
    only clears WebView2's own background; the form behind it paints solid grey (except, by luck, the first one),
    and Windows 11 adds its system backdrop under that (switched off first). Blur-behind with an empty region (no
    blur) makes DWM use each pixel's alpha, and a black form is alpha 0 there. Waits for the page: the shown event
    can fire before a handler is added. By the window's own handle: while Lock swaps windows, two share the title.
    Also puts back its size and always-on-top, which the steps before lose, and keeps it above the game while it is
    open, even a game that is itself always on top."""
    try:
        if not w.events.loaded.wait(20):
            return
        from System import Action
        from System.Drawing import Color
        u, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")   # own copies: the types set below must not reach pywebview's calls
        u.GetWindowLongW.argtypes, u.SetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int), (ctypes.c_void_p, ctypes.c_int, ctypes.c_long)
        u.SetLayeredWindowAttributes.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_ubyte, ctypes.c_uint32)
        gdi.CreateRectRgn.restype = ctypes.c_void_p
        f = w.native   # the WinForms form behind the pywebview window
        h = ctypes.c_void_p(f.Handle.ToInt64())
        # Windows 11 fills a window's see-through parts with its system backdrop (flat #202020 in dark mode, Mica
        # tint otherwise), so blur-behind alone came out opaque grey. DWMWA_SYSTEMBACKDROP_TYPE (38) = DWMSBT_NONE (1)
        # turns that off. Windows 10 doesn't know the attribute and just returns an error: nothing to undo there.
        nb = ctypes.c_int(1)
        ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(h, 38, ctypes.byref(nb), 4)
        bb = DWM_BLURBEHIND(1 | 2, 1, gdi.CreateRectRgn(0, 0, -1, -1), 0)   # DWM_BB_ENABLE | DWM_BB_BLURREGION
        r = ctypes.windll.dwmapi.DwmEnableBlurBehindWindow(h, ctypes.byref(bb))
        f.Invoke(Action(lambda: setattr(f, "BackColor", Color.Black)))
        if locked:   # GWL_EXSTYLE |= WS_EX_LAYERED | WS_EX_TRANSPARENT; a layered window stays invisible until it gets an opacity
            u.SetWindowLongW(h, -20, u.GetWindowLongW(h, -20) | 0x80000 | 0x20)
            u.SetLayeredWindowAttributes(h, 0, 255, 2)   # LWA_ALPHA, fully opaque: the page's own alpha still shows
        w.resize(g["w"], g["h"])   # pywebview sizes the window before taking its frame off: it came out a frame's width smaller
        u.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
        u.SetWindowPos(h, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x13)   # HWND_TOPMOST again (the changes above drop it); SWP_NOSIZE|NOMOVE|NOACTIVATE
        S.log(f"overlay window: see-through {'on' if r == 0 else f'failed {r & 0xFFFFFFFF:#x}'}, locked {locked}")
        if game:   # the new window took the focus: back to the game (a window gone by now just fails)
            u.SetForegroundWindow(ctypes.c_void_p(game))
        while hud is w:   # Windows puts the window activated last on top of the others that are always on top
            time.sleep(2)
            u.SetWindowPos(h, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x13)
    except Exception as e:   # a window closed meanwhile, or no .NET: the HUD still works, just not see-through
        S.log(f"overlay window: see-through failed: {e!r}")


def open_folder(d):
    """Shows a folder in the file manager (made first if it isn't there), or opens a file in its app."""
    if not os.path.isfile(d):
        os.makedirs(d, exist_ok=True)
    if WIN:
        os.startfile(d)
    else:
        subprocess.Popen(["xdg-open", d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "message": f"Opened {dashboard.tilde(d)}."}


def mod_cards():
    """One state per card in the Mods menu; cheap enough to ask every few seconds (no pak read, no Web API call)."""
    conf = load_settings()
    w = ingame.find_game(conf.get("ingame_dir"))
    on, n = mods.count(conf)
    up = dedicated.installed()
    return {"ok": True, "overlay": hud_state(),
            "ingame": {"found": bool(w), "mod": bool(w) and ingame.mod_present(w), "busy": ingame.job["busy"],
                       "outdated": bool(ingame.outdated(w)), "bundle": ingame.bundle_id()},   # the page asks to Update, never copies
            "mods": {"on": on, "all": n, "busy": mods.job["busy"]},
            "server": {"installed": up, "running": bool(up and dedicated.running()), "busy": dedicated.job["busy"] or dedicated.installing()}}


def action(do, body=None):
    """Buttons in the dashboard's App menu."""
    global sim, claude, updated
    if do == "folder":            # show the MotorHub folder (or dashboards/, logs/) in the file manager
        sub = (body or {}).get("sub") or ""
        if sub not in ("", dashboard.EXPORTS, "logs", "mod"):
            raise ValueError(f"unknown folder {sub!r}")
        return open_folder(os.path.join(recording.data_dir(), sub))
    if do == "listen":
        return listen((body or {}).get("bind"))
    if do == "simulate":
        if running(sim):
            return {"ok": True, "message": "Test data is already being sent."}
        sim = subprocess.Popen(SELF + ["--simulate", "--port", os.environ.get("MT_PORT", "33330"), "--seconds", "60"],
                               start_new_session=not WIN, creationflags=NO_WINDOW)
        count_test_data(store, sim)
        return {"ok": True, "message": "Sending 60 s of test data (not real game data)."}
    if isinstance(do, str) and do.startswith("chat"):
        return chat_action(do, body)
    if do == "claude":
        if running(claude):
            return {"ok": True, "message": "Claude is already open."}
        if running(chat):
            return {"ok": False, "message": "Claude is open in MotorHub's Claude page: press New chat there first. The two can't share the telemetry."}
        cmd = claude_cmd()
        if isinstance(cmd, str):
            return {"ok": False, "message": cmd}
        store.receiver.forward = ("127.0.0.1", CLAUDE_UDP)
        io = dict(creationflags=subprocess.CREATE_NEW_CONSOLE) if WIN else \
            dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
        claude = subprocess.Popen(cmd, **io)
        return {"ok": True, "message": "Claude opened in a terminal window."}
    if do == "overlay":
        return overlay((body or {}).get("cmd"), body)
    if do == "modcards":
        return mod_cards()
    if do == "ingame":            # Mods > In the game: UE4SS + MotorHub's mod that hides the game's own HUD
        return ingame.action(body or {}, load_settings(), save_settings, tls)
    if do == "mods":              # Mods > Game mods: other mods' rows into the game's tables (mods.py, the loader mod)
        if (body or {}).get("cmd") == "folder":
            return open_folder(mods.store_dir())
        return mods.action(body or {}, load_settings(), save_settings)
    if do == "server":            # Server: the dedicated server (dedicated.py), installed by SteamCMD
        body = body or {}
        if body.get("cmd") == "config":
            try:
                dedicated.ensure_config()
            except (OSError, ValueError) as e:
                return {"ok": False, "message": str(e)}
            path = dedicated.config_path()
            if not os.path.exists(path):
                return {"ok": False, "message": "There is no config yet: Install the server first."}
            return open_folder(path)
        r = dedicated.action(body, load_settings(), save_settings, tls)
        if "cmd" in r:                # SteamCMD in a terminal: the player logs in there, MotorHub never sees the password
            if not os.path.isfile(r["cmd"][0]):
                return {"ok": False, "message": "Get SteamCMD first."}
            cmd = dedicated.terminal_cmd(r["cmd"])
            if WIN:   # kept: Start waits until the terminal (and SteamCMD in it) has closed
                dedicated.installer = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE)
            else:
                term = terminal()
                if not term:
                    return {"ok": False, "message": no_terminal(r["cmd"])}
                dedicated.installer = subprocess.Popen(term + cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                       stdin=subprocess.DEVNULL, start_new_session=True)
            return {"ok": True, "message": "SteamCMD opened in a terminal: log in there. The card shows the server when it's done."}
        return r
    if do == "seen_updated":
        save_settings(version=S.VERSION)
        updated = None
        return {"ok": True}
    if do == "guide":             # the full guide, or one page of it (the setup steps' "Game on another PC?")
        page = (body or {}).get("page")
        if page not in (None, "network"):
            raise ValueError(f"unknown guide page {page!r}")
        webbrowser.open(GUIDE if not page else GUIDE.replace("GUIDE.md", f"guide/{page}.md"))
        return {"ok": True, "message": "Opened the guide in your browser."}
    if do == "welcome_skip":      # the setup steps' Skip or Done: they no longer open by themselves
        save_settings(welcome_skip=True)
        return {"ok": True}
    if do == "releases" and update:
        webbrowser.open(update["url"])   # the system browser, not the app window
        return {"ok": True, "message": f"Opened the {update['version']} download page."}
    if do == "quit":
        store.stop_recording()
        if WIN:       # os._exit below runs no window events, so their closing saves happen here
            if hud:
                win_save(hud)
            if save_main:
                save_main()
        cleanup()
        S.closing("Quit")
        threading.Timer(0.3, lambda: (S.log_closed(), os._exit(0))).start()   # after the reply is sent
        return {"ok": True, "message": "MotorHub closed."}
    raise ValueError(f"unknown action {do!r}")


class GdkRGBA(ctypes.Structure):
    _fields_ = [(c, ctypes.c_double) for c in "rgba"]


class GdkRectangle(ctypes.Structure):
    _fields_ = [(c, ctypes.c_int) for c in ("x", "y", "w", "h")]


TICK = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)


def timer(fn, log=S.log):
    """A GLib timer callback that keeps running after an error: an uncaught one could stop it for good.
    Each different error is logged once."""
    said = set()

    @TICK
    def run(_):
        try:
            return fn()
        except Exception:
            msg = traceback.format_exc()[-1800:]
            if msg not in said:
                said.add(msg)
                log(msg)
            return 1
    return run


def app_log(msg):
    """The Linux overlay process has no log file of its own: its errors go into the app's (MotorHub/logs)."""
    try:
        req = urllib.request.Request(URL + "/api/log", json.dumps({"msg": "overlay process: " + msg}).encode(),
                                     {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=1).close()
    except OSError:
        S.log("overlay process:", msg)


def gtk_libs():
    """The system's GTK, WebKitGTK and GObject (their dependencies' functions too, e.g. GLib and cairo), or None."""
    if getattr(sys, "frozen", False):   # built app: WebKit's helper processes must load the system libraries, not the bundled ones
        os.environ["LD_LIBRARY_PATH"] = os.environ.get("LD_LIBRARY_PATH_ORIG", "")
    try:   # names from a tuple, not literals: PyInstaller would otherwise bundle WebKit (~150 MB) into the app
        gtk, wk, gobj = (ctypes.CDLL(n) for n in SYSTEM_LIBS[:3])
    except OSError:
        return None
    if not gtk.gtk_init_check(None, None):
        return None
    for f in (gtk.gtk_window_new, wk.webkit_web_view_new, gtk.gtk_widget_get_screen, gtk.gdk_screen_get_rgba_visual,
              gtk.cairo_region_create, gtk.gdk_display_get_default, gtk.gdk_display_get_primary_monitor,
              gtk.gdk_display_get_monitor, gtk.gtk_settings_get_default, gtk.gtk_css_provider_new, gtk.gdk_screen_get_default,
              gtk.gtk_header_bar_new):
        f.restype = ctypes.c_void_p
    return gtk, wk, gobj


WINDOW = (1716, 900)       # first size of the app window, inside the frame; a size the user gives it is kept


def window_size():
    g = load_settings().get("window") or {}
    try:
        return max(640, int(g["w"])), max(400, int(g["h"]))
    except (KeyError, TypeError, ValueError):
        return WINDOW


TITLEBAR = "#0c1019"       # the title bar's colour: the dashboard header's, so the two read as one bar


def gtk_titlebar(gtk, gobj, win):
    """Linux: the window's own dark title bar (a GTK header bar) in place of the desktop's light or grey one."""
    gobj.g_object_set(ctypes.c_void_p(gtk.gtk_settings_get_default()), b"gtk-application-prefer-dark-theme", 1, None)
    css = (f"headerbar{{background:{TITLEBAR};border:0;box-shadow:none;min-height:30px;padding:0 4px}}"
           "headerbar .title{color:rgba(225,232,245,.55);font-weight:600;font-size:90%}"
           "headerbar button{color:#c9d3e6;background:none;border:0;box-shadow:none;min-height:22px;min-width:22px;padding:2px}"
           "headerbar button:hover{background:rgba(255,255,255,.08)}").encode()
    prov = ctypes.c_void_p(gtk.gtk_css_provider_new())
    gtk.gtk_css_provider_load_from_data(prov, css, len(css), None)
    gtk.gtk_style_context_add_provider_for_screen(ctypes.c_void_p(gtk.gdk_screen_get_default()), prov, 800)   # USER: above the theme
    bar = ctypes.c_void_p(gtk.gtk_header_bar_new())
    gtk.gtk_header_bar_set_show_close_button(bar, 1)
    gtk.gtk_window_set_titlebar(win, bar)
    gtk.gtk_window_set_icon_from_file(win, S.resource("icon.png").encode(), None)


def gtk_window(url):
    """Linux: a GTK window with a WebKit view, through the system libraries. False if they are missing."""
    libs = gtk_libs()
    if not libs:
        return False
    gtk, wk, gobj = libs
    win, view = ctypes.c_void_p(gtk.gtk_window_new(0)), ctypes.c_void_p(wk.webkit_web_view_new())
    gtk_titlebar(gtk, gobj, win)
    gtk.gtk_window_set_title(win, b"MotorHub")
    gtk.gtk_window_set_default_size(win, *window_size())
    gtk.gtk_container_add(win, view)
    wk.webkit_web_view_load_uri(view, url.encode())
    gobj.g_signal_connect_data(win, b"destroy", ctypes.cast(gtk.gtk_main_quit, ctypes.c_void_p), None, None, 0)
    gtk.gtk_widget_show_all(win)
    seen = {"size": None, "saved": window_size()}

    def keep_size():   # a new size is saved once it holds still for a second; maximized doesn't count
        w, h = ctypes.c_int(), ctypes.c_int()
        gtk.gtk_window_get_size(win, ctypes.byref(w), ctypes.byref(h))
        now = (w.value, h.value)
        if now == seen["size"] and now != seen["saved"] and not gtk.gtk_window_is_maximized(win):
            save_settings(window={"w": now[0], "h": now[1]})
            seen["saved"] = now
        seen["size"] = now
        return 1

    keep = timer(keep_size)   # kept in a variable: GLib calls it until the window closes
    gobj.g_timeout_add(1000, keep, None)
    signals = gtk_signals(gtk, gobj)   # kept in a variable, as keep above
    gtk.gtk_main()
    return True


def gtk_signals(gtk, gobj, before=None):
    """Linux: SIGTERM and SIGINT end gtk_main(), so the normal exit runs (atexit: recording finished, cleanup, the
    log's "closed" line). Python's own handlers can't do it: they run between bytecodes, and the main thread sits in
    gtk_main(). GLib watches the signals instead. Returns the callbacks: keep them while gtk_main runs."""
    keep = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        def on(sig=sig):
            S.log(f"{sig.name}: closing")
            S.closing("signal")
            try:   # a failing save (OSError, a window gone) must not keep the process up: it would ignore SIGTERM
                if before:
                    before()
            except Exception as e:
                S.log(f"{sig.name}: saving before closing failed: {e!r}")
            gtk.gtk_main_quit()
            return 0     # removed: a second signal now does what it does by default (SIGTERM: ends the process)
        keep.append(timer(on))
        gobj.g_unix_signal_add(int(sig), keep[-1], None)
    return keep


ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


def x11_hotkey():
    """Linux overlay process: grabs the hotkey on the X server, where the game runs too (Proton, XWayland on Wayland),
    so it works while the game has the focus (not while a native Wayland window has it). Returns a function that
    says whether it was pressed since the last call, or None if there is no X server or the key is taken."""
    if not os.environ.get("DISPLAY"):
        return None
    try:
        x = ctypes.CDLL(SYSTEM_LIBS[3])
    except OSError:
        return None
    x.XOpenDisplay.restype, x.XOpenDisplay.argtypes = ctypes.c_void_p, (ctypes.c_char_p,)
    x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = ctypes.c_ulong, (ctypes.c_void_p,)
    x.XStringToKeysym.restype, x.XStringToKeysym.argtypes = ctypes.c_ulong, (ctypes.c_char_p,)
    x.XKeysymToKeycode.restype, x.XKeysymToKeycode.argtypes = ctypes.c_ubyte, (ctypes.c_void_p, ctypes.c_ulong)
    x.XGrabKey.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int)
    x.XSync.argtypes, x.XPending.argtypes = (ctypes.c_void_p, ctypes.c_int), (ctypes.c_void_p,)
    x.XNextEvent.argtypes, x.XSetErrorHandler.restype = (ctypes.c_void_p, ctypes.c_void_p), ctypes.c_void_p
    x.XkbSetDetectableAutoRepeat.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
    dpy = x.XOpenDisplay(None)
    if not dpy:
        return None
    root, code, failed = x.XDefaultRootWindow(dpy), x.XKeysymToKeycode(dpy, x.XStringToKeysym(b"o")), []
    on_error = ERROR_HANDLER(lambda d, e: failed.append(1) or 0)   # Xlib's own handler would end the process
    old = x.XSetErrorHandler(on_error)
    for locks in (0, 2, 16, 18):              # Ctrl+Shift (4|1), also with Caps Lock (2) and Num Lock (16) on
        x.XGrabKey(dpy, code, 4 | 1 | locks, root, 0, 1, 1)   # GrabModeAsync for pointer and keyboard
    x.XkbSetDetectableAutoRepeat(dpy, 1, None)   # a held key sends no releases in between, so repeats can be told apart
    x.XSync(dpy, 0)
    x.XSetErrorHandler(ctypes.c_void_p(old))  # back to GTK's
    if failed:
        S.log(f"overlay: {HOTKEY} is taken by another program")
        return None
    ev, down = (ctypes.c_long * 24)(), [False]   # an XEvent (its first int is the type); the key is held

    def pressed():
        hit = False
        while x.XPending(dpy):
            x.XNextEvent(dpy, ev)
            kind = ctypes.c_int.from_buffer(ev).value
            hit = hit or (kind == 2 and not down[0])   # KeyPress, not a repeat of a held key
            down[0] = kind == 2 if kind in (2, 3) else down[0]
        return hit
    return pressed


def win_hotkey():
    """Windows: the hotkey locks or unlocks the overlay from anywhere, the game included. Runs in its own thread."""
    import ctypes.wintypes
    u = ctypes.windll.user32
    if not u.RegisterHotKey(None, 1, 0x2 | 0x4 | 0x4000, 0x4F):   # MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, the O key
        S.log(f"overlay: {HOTKEY} is taken by another program")
        return
    msg = ctypes.wintypes.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:   # WM_HOTKEY
            try:
                overlay("toggle")
            except Exception as e:
                S.log("overlay hotkey:", repr(e))


def post_app(body):
    """The Linux overlay process asks the app (same as the page's buttons)."""
    req = urllib.request.Request(URL + "/api/app", json.dumps(body).encode(), {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=1).close()


def overlay_main():
    """Linux HUD process (motorhub --overlay, started by the app): a transparent window kept above the game.
    Follows the app's overlay state: unlocked has a title bar to move and resize it; locked has none and
    lets clicks through. Closes when the app closes it or is gone. Position and size are kept in settings.json."""
    libs = gtk_libs()
    if not libs:
        sys.exit("The overlay needs GTK 3 and WebKitGTK 4.1.")
    gtk, wk, gobj = libs
    def first_place():   # along the bottom of the main screen
        d = ctypes.c_void_p(gtk.gdk_display_get_default())
        m = gtk.gdk_display_get_primary_monitor(d) or gtk.gdk_display_get_monitor(d, 0)
        r = GdkRectangle()
        gtk.gdk_monitor_get_geometry(ctypes.c_void_p(m), ctypes.byref(r))
        return hud_default(r.x, r.y, r.w, r.h)

    def place(g):
        gtk.gtk_window_resize(win, int(g["w"]), int(g["h"]))
        gtk.gtk_window_move(win, int(g["x"]), int(g["y"]))

    win = ctypes.c_void_p(gtk.gtk_window_new(0))
    gtk.gtk_window_set_title(win, HUD.encode())
    gtk.gtk_window_set_gravity(win, 10)   # GDK_GRAVITY_STATIC: positions are the inside's, the same with or without a title bar
    def on_screen(g):   # the saved place's centre is on a screen (not one unplugged since)
        d = ctypes.c_void_p(gtk.gdk_display_get_default())
        cx, cy, r = g["x"] + g["w"] // 2, g["y"] + g["h"] // 2, GdkRectangle()
        for i in range(gtk.gdk_display_get_n_monitors(d)):
            gtk.gdk_monitor_get_geometry(ctypes.c_void_p(gtk.gdk_display_get_monitor(d, i)), ctypes.byref(r))
            if r.x <= cx < r.x + r.w and r.y <= cy < r.y + r.h:
                return True
        return False
    g = load_settings().get("overlay")
    g = g if g and on_screen(g) else first_place()
    gtk.gtk_window_set_default_size(win, int(g["w"]), int(g["h"]))
    gtk.gtk_window_move(win, int(g["x"]), int(g["y"]))
    gtk.gtk_window_set_keep_above(win, 1)
    gtk.gtk_window_set_skip_taskbar_hint(win, 1)
    gtk.gtk_window_set_skip_pager_hint(win, 1)
    vis = gtk.gdk_screen_get_rgba_visual(ctypes.c_void_p(gtk.gtk_widget_get_screen(win)))
    if vis:   # a compositor: see-through background
        gtk.gtk_widget_set_visual(win, ctypes.c_void_p(vis))
        gtk.gtk_widget_set_app_paintable(win, 1)
    view = ctypes.c_void_p(wk.webkit_web_view_new())
    wk.webkit_web_view_set_background_color(view, ctypes.byref(GdkRGBA(0, 0, 0, 0)))
    gtk.gtk_container_add(win, view)
    wk.webkit_web_view_load_uri(view, (URL + "/overlay").encode())
    gobj.g_signal_connect_data(win, b"destroy", ctypes.cast(gtk.gtk_main_quit, ctypes.c_void_p), None, None, 0)
    gtk.gtk_widget_show_all(win)
    locked, seen = [False], {"reset": None, "geo": None, "saved": dict(g), "again": None}
    hotkey = x11_hotkey()

    def geo():
        x, y, w, h = (ctypes.c_int() for _ in range(4))
        gtk.gtk_window_get_position(win, ctypes.byref(x), ctypes.byref(y))
        gtk.gtk_window_get_size(win, ctypes.byref(w), ctypes.byref(h))
        return {"x": x.value, "y": y.value, "w": w.value, "h": h.value}

    def save():
        seen["saved"] = geo()
        save_settings(overlay=seen["saved"])

    def tick():
        try:
            with urllib.request.urlopen(URL + "/api/app", timeout=1) as r:
                o = json.load(r).get("overlay") or {}
        except (OSError, ValueError):
            o = {}                       # the app is gone
        if not o.get("open"):
            save()
            gtk.gtk_main_quit()
            return 0
        if hotkey and hotkey():
            post_app({"do": "overlay", "cmd": "toggle"})
        if seen["again"]:    # once more: the window manager may have squeezed it while it was still at its old place
            place(seen["again"])
            seen["again"] = None
        if seen["reset"] is not None and o.get("reset") != seen["reset"]:
            seen["again"] = first_place()
            place(seen["again"])
        seen["reset"] = o.get("reset")
        now = geo()      # moved or resized: kept once it holds still for one tick
        if now == seen["geo"] and now != seen["saved"]:
            save()
        seen["geo"] = now
        if o.get("locked") != locked[0]:
            locked[0] = bool(o.get("locked"))
            if locked[0]:
                save()
            gtk.gtk_window_set_decorated(win, int(not locked[0]))
            gtk.gtk_window_set_accept_focus(win, int(not locked[0]))
            region = ctypes.c_void_p(gtk.cairo_region_create()) if locked[0] else None   # empty input area: clicks go through
            gtk.gtk_widget_input_shape_combine_region(win, region)
            if region:
                gtk.cairo_region_destroy(region)
        return 1

    follow = timer(tick, app_log)
    gobj.g_timeout_add(300, follow, None)
    signals = gtk_signals(gtk, gobj, save)   # kept in a variable: GLib calls them
    gtk.gtk_main()


def webview_window(url):
    """Windows: pywebview with Edge WebView2. False if it can't start."""
    try:
        import webview
        w, h = window_size()
        win = webview.create_window("MotorHub", url, width=w, height=h, background_color="#05070d")
        big = [False]                    # maximized or minimized: that size isn't kept
        win.events.maximized += lambda: big.__setitem__(0, True)
        win.events.minimized += lambda: big.__setitem__(0, True)
        win.events.restored += lambda: big.__setitem__(0, False)
        def closing():   # the size is saved once, at close (or Quit); returns nothing: False would stop the close
            if not big[0]:
                save_settings(window={"w": win.width, "h": win.height})
        global save_main
        win.events.closing += closing
        save_main = closing
        threading.Thread(target=win_titlebar, args=(win,), daemon=True).start()
        webview.start()
        return True
    except Exception as e:
        S.log("no app window:", repr(e))
        return False


def win_titlebar(w):
    """Windows: a dark title bar in the dashboard header's colour (Windows 11; Windows 10 gets its dark one) and the
    MotorHub icon (pywebview takes the exe's: python.exe's when run from source)."""
    try:
        if not w.events.shown.wait(20):
            return
        from System import Action
        from System.Drawing import Icon
        f = w.native
        h = ctypes.c_void_p(f.Handle.ToInt64())
        bgr = lambda c: ctypes.c_int(int(c[5:7] + c[3:5] + c[1:3], 16))   # #rrggbb -> COLORREF 0x00bbggrr
        dwm = ctypes.WinDLL("dwmapi")
        for attr, val in ((20, ctypes.c_int(1)), (35, bgr(TITLEBAR)), (34, bgr(TITLEBAR)), (36, bgr("#c9d3e6"))):
            dwm.DwmSetWindowAttribute(h, attr, ctypes.byref(val), 4)   # dark mode, caption, border, title text
        f.Invoke(Action(lambda: setattr(f, "Icon", Icon(S.resource("icon.ico")))))
    except Exception as e:   # no .NET or an old Windows: the window works, just with the default title bar
        S.log(f"app window: title bar not changed: {e!r}")


def main():
    global store, bind_warning
    if WIN and getattr(sys, "frozen", False):
        k = ctypes.windll.kernel32    # double-clicked: drop the empty console window, keep it when started from a terminal
        if k.GetConsoleProcessList((ctypes.c_uint * 2)(), 2) == 1:
            k.FreeConsole()
    try:
        conf = load_settings()
        saved = conf.get("bind")
        try:
            store = S.from_env(saved)
            if not os.environ.get("MT_BIND") and isinstance(conf.get("only"), str):
                store.receiver.only = conf["only"]
        except OSError as e:
            if not saved or saved == "127.0.0.1":
                raise
            S.log(f"can't receive on the saved address {saved}, using 127.0.0.1")   # e.g. that network is gone
            bind_warning = (f"MotorHub couldn't receive on the saved address {saved} ({e.strerror or e}), so it receives "
                            "from this PC only for now. Check the address, then press Save.")
            store = S.from_env()
    except OSError as e:          # UDP port taken: MotorHub is already running, show that one
        S.log("telemetry port busy, opening the running MotorHub:", e)
    else:
        atexit.register(cleanup)
        if WIN:
            threading.Thread(target=win_hotkey, daemon=True).start()
        note_version()
        threading.Thread(target=check_update, daemon=True).start()
        threading.Thread(target=ingame.feed, args=(store, load_settings), daemon=True, name="ingame feed").start()   # live.txt for the in-game mod
        threading.Thread(target=watch_first_data, args=(store,), daemon=True, name="first data").start()   # the welcome window's end
        if not dashboard.start(store):
            sys.exit("The dashboard port is taken by another program.")
    if (webview_window if WIN else gtk_window)(URL):
        S.closing("window closed")   # a signal or Quit said so first, if that was why
        return
    webbrowser.open(URL)          # no app window possible: the browser shows the same dashboard
    if store:
        S.log("MotorHub runs until you press Quit in the dashboard's App menu (or Ctrl+C).")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass

