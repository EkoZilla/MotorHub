"""The app: what `motorhub` with no arguments opens. Receives telemetry and shows the dashboard in its own window
(window.py; no web view available: the normal browser). Closing the window ends the program (a recording in progress
is finished first). The dashboard's App menu, Settings and Mods pages ask it through POST /api/app (action()).
"""
import atexit
import ctypes
import errno
import ipaddress
import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import claude
import dashboard
import dedicated
import ingame
import mods
import recording
import store as S
import window
from recording import load_settings, save_settings

REPO = "EkoZilla/MotorHub"
GUIDE = f"https://github.com/{REPO}/blob/main/docs/GUIDE.md"
bind_warning = None          # the saved "Receive game data on" address failed at start; shown in Settings until a new pick
store = sim = None           # sim: Send test data's process, stopped when the app closes
update = None              # newer release on GitHub: {"version", "url", "notes"}, found at start
updated = None             # first start after an update: {"from", "version", "notes"} until shown
checked = False            # the update check has finished (or failed)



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
    return {"on": S.running(sim) or test_wait > 0, "packets": test_rx}


def watch_first_data(st, every=1.0):
    """Remembers in settings.json that game data has arrived (data_seen), also with no page open, so the welcome
    window stops opening at start. Packets that come while Send test data runs (and a second after) don't count."""
    if load_settings().get("data_seen"):
        return
    base, was = st.rx_count, False
    while True:
        n, busy = st.rx_count, S.running(sim)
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
    with recording.settings_lock:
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
    if not S.WIN and not (d.cafile or d.capath):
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


def cleanup():
    S.kill(sim)
    claude.stop()
    window.close()


def open_folder(d):
    """Shows a folder in the file manager (made first if it isn't there), or opens a file in its app."""
    if not os.path.isfile(d):
        os.makedirs(d, exist_ok=True)
    if S.WIN:
        os.startfile(d)
    else:
        subprocess.Popen(["xdg-open", d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "message": f"Opened {dashboard.tilde(d)}."}


def mod_cards():
    """One state per card in the Mods menu; cheap enough to ask every few seconds (each pak read once per file change, no Web API call)."""
    conf = load_settings()
    w = ingame.find_game(conf.get("ingame_dir"))
    on, n = mods.count(conf)
    up = dedicated.installed()
    return {"ok": True, "overlay": window.hud_state(),
            "ingame": {"found": bool(w), "mod": bool(w) and ingame.mod_present(w), "busy": ingame.job["busy"],
                       "outdated": bool(ingame.outdated(w)), "bundle": ingame.bundle_id()},   # the page asks to Update, never copies
            "mods": {"on": on, "all": n, "busy": mods.job["busy"]},
            "server": {"installed": up, "running": bool(up and dedicated.running()), "busy": dedicated.job["busy"] or dedicated.installing()}}


def action(do, body=None):
    """Buttons in the dashboard's App menu."""
    global sim, updated
    body = body or {}
    if do == "folder":            # show the MotorHub folder (or dashboards/, logs/) in the file manager
        sub = body.get("sub") or ""
        if sub not in ("", dashboard.EXPORTS, "logs", "mod"):
            raise ValueError(f"unknown folder {sub!r}")
        return open_folder(os.path.join(recording.data_dir(), sub))
    if do == "listen":
        return listen(body.get("bind"))
    if do == "simulate":
        if S.running(sim):
            return {"ok": True, "message": "Test data is already being sent."}
        sim = subprocess.Popen(recording.SELF + ["--simulate", "--port", os.environ.get("MT_PORT", "33330"), "--seconds", "60"],
                               start_new_session=not S.WIN, creationflags=S.NO_WINDOW)
        count_test_data(store, sim)
        return {"ok": True, "message": "Sending 60 s of test data (not real game data)."}
    if isinstance(do, str) and do.startswith("chat"):
        return claude.chat_action(do, body, store)
    if do == "claude":
        return claude.open_terminal(store)
    if do == "overlay":
        return window.overlay(body.get("cmd"), body)
    if do == "modcards":
        return mod_cards()
    if do == "ingame":            # Mods > In the game: UE4SS + MotorHub's mod that hides the game's own HUD
        return ingame.action(body, load_settings(), save_settings, tls)
    if do == "mods":              # Mods > Game mods: other mods' rows into the game's tables (mods.py, the loader mod)
        if body.get("cmd") == "folder":
            return open_folder(mods.store_dir())
        return mods.action(body, load_settings(), save_settings)
    if do == "server":            # Server: the dedicated server (dedicated.py), installed by SteamCMD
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
            p = S.open_terminal(r["cmd"], keep=True)   # kept open at the end, so a failed login can be read
            if isinstance(p, str):
                return {"ok": False, "message": p}
            dedicated.installer = p   # Start waits until the terminal (and SteamCMD in it) has closed
            return {"ok": True, "message": "SteamCMD opened in a terminal: log in there. The card shows the server when it's done."}
        return r
    if do == "seen_updated":
        save_settings(version=S.VERSION)
        updated = None
        return {"ok": True}
    if do == "guide":             # the full guide, or one page of it (the setup steps' "Game on another PC?")
        page = body.get("page")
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
        for save in (store.stop_recording, window.save_places):   # places: os._exit below runs no window events
            try:
                save()
            except Exception as e:   # disk full, a file in use: it still quits
                S.log(f"Quit: saving before closing failed: {e!r}")
        cleanup()
        S.closing("Quit")
        threading.Timer(0.3, lambda: (S.log_closed(), os._exit(0))).start()   # after the reply is sent
        return {"ok": True, "message": "MotorHub closed."}
    raise ValueError(f"unknown action {do!r}")




def main():
    global store, bind_warning
    if S.WIN and getattr(sys, "frozen", False):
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
        if S.WIN:
            threading.Thread(target=window.win_hotkey, daemon=True).start()
        note_version()
        threading.Thread(target=check_update, daemon=True).start()
        threading.Thread(target=ingame.feed, args=(store, load_settings), daemon=True, name="ingame feed").start()   # live.txt for the in-game mod
        threading.Thread(target=watch_first_data, args=(store,), daemon=True, name="first data").start()   # the welcome window's end
        if not dashboard.start(store):
            sys.exit("The dashboard port is taken by another program.")
    if window.show(window.URL):
        S.closing("window closed")   # a signal or Quit said so first, if that was why
        return
    webbrowser.open(window.URL)   # no app window possible: the browser shows the same dashboard
    if store:
        S.log("MotorHub runs until you press Quit in the dashboard's App menu (or Ctrl+C).")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass

