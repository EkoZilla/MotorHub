"""Server: the Motor Town dedicated server, installed by SteamCMD into MotorHub/server/ and run detached,
so it keeps running when MotorHub closes."""
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile

import ingame
import recording
import store as S

WIN = sys.platform == "win32"
STEAMCMD_URL = ("https://steamcdn-a.akamaihd.net/client/installer/steamcmd.zip" if WIN else
                "https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz")

APP_ID = "2223650"
BRANCH = "beta"
EXE = "MotorTownServer-Win64-Shipping.exe"
MAIN = ("ServerName", "Password", "MaxPlayers", "bAllowModdedVehicle", "bEnableHostWebAPIServer", "HostWebAPIServerPort")
NO_PASSWORD = ("", "ENTER PASSWORD HERE")
LIMITS = {"MaxPlayers": (1, 100), "HostWebAPIServerPort": (1, 65535)}


def server_dir():
    return os.path.join(recording.data_dir(), "server")


def game_dir():
    return os.path.join(server_dir(), "game")


def exe_path():
    return os.path.join(game_dir(), "MotorTown", "Binaries", "Win64", EXE)


def config_path():
    return os.path.join(server_dir(), "DedicatedServerConfig.json")


def load_config():
    """The server's config; {} when there is none yet. ValueError (with the JSON error) when it is broken."""
    try:
        with open(config_path(), encoding="utf-8-sig") as f:
            c = json.load(f)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as e:
        raise ValueError(f"DedicatedServerConfig.json can't be read ({e}). Fix the file, or delete it to start from a fresh copy.") from None
    if not isinstance(c, dict):
        raise ValueError("DedicatedServerConfig.json isn't a settings object. Delete it to start from a fresh copy.")
    return c


def _write(c):
    os.makedirs(server_dir(), exist_ok=True)
    tmp = config_path() + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:   # the Web API password
        json.dump(c, f, indent=2)
    os.replace(tmp, config_path())


def _sample():
    try:
        with open(os.path.join(game_dir(), "DedicatedServerConfig_Sample.json"), encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def ensure_config():
    """The config, made from the server's sample on first use; the Web API gets a random password.
    {} (nothing written) when there is no sample either: the server isn't installed yet."""
    c = load_config() or _sample()
    if not c:
        return {}
    if c.get("HostWebAPIServerPassword", "") in NO_PASSWORD:
        c["HostWebAPIServerPassword"] = secrets.token_urlsafe(18)
        _write(c)
    return c


def save_config(changes):
    """Changes only the card's fields (MAIN), each keeping its type; every other field stays as it is."""
    c = load_config() or ensure_config()
    if not c:
        raise ValueError("Install the server first.")
    for k, v in changes.items():
        if k not in MAIN:
            continue
        old = c.get(k)
        if isinstance(old, bool) or k.startswith("b"):
            ok = isinstance(v, bool)
        elif isinstance(old, int) or k in LIMITS:
            ok = isinstance(v, int) and not isinstance(v, bool)
        else:
            ok = isinstance(v, str)
        if not ok:
            raise ValueError(f"{k}: {v!r} isn't the right kind of value. Enter what the field asks for.")
        if k in LIMITS and not LIMITS[k][0] <= v <= LIMITS[k][1]:
            raise ValueError(f"{k} must be from {LIMITS[k][0]} to {LIMITS[k][1]}: enter a number in that range.")
        c[k] = v
    _write(c)
    return c


# ---- SteamCMD ----

def steamcmd_path():
    return os.path.join(server_dir(), "steamcmd", "steamcmd.exe" if WIN else "steamcmd.sh")


def get_steamcmd(tls=None, data=None, step=lambda s: None):
    """Downloads SteamCMD from Valve (unless data is given) and unpacks it into MotorHub/server/steamcmd.
    Unpacked into a temporary folder first, so a broken download leaves nothing half-written."""
    if data is None:
        step("Downloading SteamCMD")
        req = urllib.request.Request(STEAMCMD_URL, headers={"User-Agent": "MotorHub"})
        with urllib.request.urlopen(req, timeout=60, context=tls) as r:
            data = r.read(32 << 20)
    step("Unpacking SteamCMD")
    os.makedirs(server_dir(), exist_ok=True)
    tmp = tempfile.mkdtemp(dir=server_dir())
    try:
        if WIN:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for i in z.infolist():
                    to = ingame._inside(tmp, i.filename, "the SteamCMD download")
                    if not i.is_dir():
                        os.makedirs(os.path.dirname(to), exist_ok=True)
                        with z.open(i) as a, open(to, "wb") as b:
                            shutil.copyfileobj(a, b)
        else:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as z:
                for i in z.getmembers():
                    to = ingame._inside(tmp, i.name, "the SteamCMD download")
                    if i.isfile():
                        os.makedirs(os.path.dirname(to), exist_ok=True)
                        with z.extractfile(i) as a, open(to, "wb") as b:
                            shutil.copyfileobj(a, b)
                        os.chmod(to, 0o755 if i.mode & 0o111 or i.name in ("steamcmd.sh", "linux32/steamcmd") else 0o644)
        final = os.path.dirname(steamcmd_path())
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return steamcmd_path()


def install_cmd(user):
    """SteamCMD's command line that installs or updates the server (beta branch, Windows files) into game_dir()."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{2,64}", user or ""):
        raise ValueError("Enter your Steam account name (letters, digits, _ . -).")
    return [steamcmd_path(), "+@sSteamCmdForcePlatformType", "windows", "+force_install_dir", game_dir(),
            "+login", user, "+app_update", APP_ID, "-beta", BRANCH, "validate", "+quit"]


def installed_build():
    try:
        with open(os.path.join(game_dir(), "steamapps", f"appmanifest_{APP_ID}.acf"), encoding="utf-8") as f:
            m = re.search(r'"buildid"\s+"(\d+)"', f.read())
        return m and m.group(1)
    except OSError:
        return None


def installed():
    return os.path.isfile(exe_path())


# ---- the server process ----

_proc = None   # the Popen of a server this MotorHub started: polled so it doesn't stay a zombie after it ends
installer = None   # the terminal running SteamCMD: no Start (and no second install) while it is open
_start_lock = threading.Lock()   # the dashboard serves requests in parallel: a double click starts one server


def installing():
    return installer is not None and installer.poll() is None


def terminal_cmd(cmd):
    """SteamCMD's command for a terminal that stays open at the end, so a failed login can be read."""
    if WIN:   # a string: cmd /k strips only the first and last quote, so /s keeps the paths' quotes intact
        return 'cmd /s /k "' + subprocess.list2cmdline(cmd) + '"'
    return ["sh", "-c", '"$@"; echo; read -p "Press Enter to close this window. " _', "sh"] + cmd


def pid_path():
    return os.path.join(server_dir(), "server.pid")


def proton_path():
    """Linux: Proton Experimental from the first Steam library that has it."""
    for lib in ingame.libraries():
        p = os.path.join(lib, "steamapps", "common", "Proton - Experimental", "proton")
        if os.path.isfile(p):
            return p
    return None


def launch_cmd():
    args = [exe_path(), "Jeju_World?listen?", "-server", "-log", "-useperfthreads", f"-DediConfig={config_path()}"]
    if WIN:
        return args
    p = proton_path()
    if not p:
        raise RuntimeError("Proton Experimental wasn't found: install it in Steam (Library > Tools).")
    return [p, "run"] + args


def _is_server(pid):
    """True when that process is alive and is the server (by its command line / image name), not another program
    that got the same pid later."""
    if WIN:
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                 text=True, creationflags=0x08000000, timeout=5).stdout
        except Exception:
            return False
        return f'"{EXE.lower()}"' in out.lower()
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return EXE.encode() in f.read()
    except OSError:
        return False


def _by_path():
    """Linux: pids of processes running this server's exe (Wine may run it in a session of its own, so it can outlive
    the Proton process whose pid was saved)."""
    return ingame.pids(exe_path())


def running():
    """The server's pid while it runs (also one started by an earlier MotorHub); else None."""
    if _proc is not None:
        _proc.poll()
    try:
        with open(pid_path()) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        pid = None
    if pid and _is_server(pid):
        return pid
    if pid:
        try:
            os.remove(pid_path())
        except OSError:
            pass
    if not WIN:
        found = _by_path()
        return found[0] if found else None
    return None


def start(cmd=None):
    """Starts the server detached, so it keeps running when MotorHub closes. cmd: only for tests."""
    global _proc
    with _start_lock:
        return _start(cmd)


def _start(cmd):
    global _proc
    if installing():
        raise RuntimeError("SteamCMD is still installing: wait until its window says it's done.")
    if job["busy"]:
        raise RuntimeError("Mods or files are still being copied into the server: wait until they're done.")
    if running():
        raise RuntimeError("The server is already running. Close it first if you want to restart it.")
    cmd = cmd or launch_cmd()
    env = dict(os.environ)
    if not WIN:
        pfx = os.path.join(server_dir(), "pfx")
        os.makedirs(pfx, exist_ok=True)
        env["STEAM_COMPAT_DATA_PATH"] = pfx
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = next((r for r in ingame.steam_roots() if os.path.isdir(r)), "")
        env["WINEDLLOVERRIDES"] = "dwmapi=n,b"   # Proton loads UE4SS's dwmapi.dll (Game mods' loader) only with this
    io_ = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
               cwd=os.path.dirname(cmd[0]) if os.path.isabs(cmd[0]) else None)
    if WIN:
        io_["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        io_["start_new_session"] = True   # own process group: Close ends Proton/Wine and the server together
    _proc = subprocess.Popen(cmd, **io_)
    os.makedirs(server_dir(), exist_ok=True)
    with open(pid_path(), "w") as f:
        f.write(str(_proc.pid))
    return _proc.pid


def _taskkill(pid, force=False):
    """Windows: ends the process and its children; without force it asks them to close first."""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T"] + (["/F"] if force else []), capture_output=True,
                       creationflags=0x08000000, timeout=15)
    except subprocess.TimeoutExpired:
        pass


def close():
    """Kills the server and everything it started. False when no server ran."""
    pid = running()
    if not pid:
        return False
    if WIN:
        _taskkill(pid)
        for _ in range(300):   # the server gets 30 s to save and exit
            if not _is_server(pid):
                break
            time.sleep(0.1)
        _taskkill(pid, force=True)
    else:
        def send(sig):   # the group (Proton, wineserver, children) and the server itself, if Wine runs it in a session of its own
            try:
                os.killpg(pid, sig)
            except ProcessLookupError:   # pid found by the exe path: no group of that id
                pass
            for p in _by_path():
                try:
                    os.kill(p, sig)
                except ProcessLookupError:
                    pass
        send(signal.SIGTERM)
        for _ in range(300):   # 30 s: the server saves on SIGTERM
            if _proc is not None:
                _proc.poll()
            if not _is_server(pid) and not _by_path():
                break
            time.sleep(0.1)
        send(signal.SIGKILL)
        ws = proton_path()
        ws = ws and os.path.join(os.path.dirname(ws), "files", "bin", "wineserver")
        pfx = os.path.join(server_dir(), "pfx", "pfx")
        if ws and os.path.isfile(ws) and os.path.isdir(pfx):   # ends all else still running in the server's Wine prefix
            try:
                subprocess.run([ws, "-k"], env={**os.environ, "WINEPREFIX": pfx}, capture_output=True, timeout=15)
            except subprocess.TimeoutExpired:
                pass
    if _proc is not None:
        try:
            _proc.wait(timeout=5)
        except Exception:
            pass
    try:
        os.remove(pid_path())
    except OSError:
        pass
    return True


# ---- status: log and Web API ----

WARNING = "Closing MotorHub does not stop the server. Use Close to stop it."


def log_dir():
    return os.path.join(game_dir(), "MotorTown", "Saved", "ServerLog")


def log_tail(lines=40):
    """The last lines of the newest server log; read and closed again, so the server keeps writing it."""
    try:
        files = [os.path.join(log_dir(), f) for f in os.listdir(log_dir())]
        newest = max((f for f in files if os.path.isfile(f)), key=os.path.getmtime)
        with open(newest, "rb") as f:
            f.seek(max(0, os.path.getsize(newest) - 64 * 1024))
            text = f.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        return []
    return text.splitlines()[-lines:]


def web(path, timeout=1.0):
    """GET on the server's Host Web API; its data, or None when it is off, not ready or says no."""
    try:
        c = load_config()
        q = urllib.parse.urlencode({"password": c.get("HostWebAPIServerPassword", "")})
        url = f"http://127.0.0.1:{int(c.get('HostWebAPIServerPort', 8080))}/{path}?{q}"
        with urllib.request.urlopen(url, timeout=timeout) as r:
            d = json.loads(r.read(1 << 20))
        return d.get("data") if d.get("succeeded") else None
    except Exception:
        return None


def status():
    try:
        config = {k: v for k, v in (load_config() or _sample()).items() if k in MAIN}
    except ValueError as e:
        config = {"error": str(e)}
    pid = running()
    count = web("player/count") if pid else None   # stopped: no 1 s wait on every poll
    names = web("player/list") if count else None
    if isinstance(names, dict):
        names = list(names.values())
    return {"installed": installed(), "build": installed_build(), "running": pid,
            "players": count.get("num_players") if isinstance(count, dict) else None,
            "names": [p.get("name", "?") for p in names or [] if isinstance(p, dict)],
            "log": log_tail(), "config": config, "warning": WARNING, "steamcmd": os.path.isfile(steamcmd_path())}


# ---- MotorHub's mod build in the server ----

WIN64 = os.path.join("MotorTown", "Binaries", "Win64")


def _pack(pak_path, load_path, tls=None, zip_bytes=None, sha256=ingame.UE4SS_SHA256, step=lambda s: None):
    """What a server needs for Game mods: UE4SS, MotorHub's loader (not the HUD), load.txt, mods.txt and the built pak,
    as [(path below the server's folder, bytes or a file path)]."""
    for p in (pak_path, load_path):
        if not os.path.isfile(p):
            raise RuntimeError("Build the mods first (Mods > Game mods), with In the game installed.")
    step("Downloading UE4SS")
    data = zip_bytes if zip_bytes is not None else ingame._download(tls)
    import hashlib
    if hashlib.sha256(data).hexdigest() != sha256:
        raise RuntimeError("The UE4SS download doesn't match the expected file. Nothing was changed: try Install again.")
    out, mods_txt = [], ""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for i, rel in ingame._members(z, game_dir()):
            rel = rel.replace(os.sep, "/")
            if rel == "ue4ss/Mods/mods.txt":
                mods_txt = z.read(i).decode("utf-8", "replace")
            else:
                out.append((f"{WIN64}/{rel}".replace(os.sep, "/"), z.read(i)))
    lines = [l for l in mods_txt.splitlines() if l.split(":")[0].strip() not in ingame.OURS]
    lines = [f"{l.split(':')[0].strip()} : 0" if l.split(":")[0].strip() in ingame.OFF_MODS else l for l in lines]
    at = next((k for k, l in enumerate(lines) if l.startswith("; Built-in keybinds")), len(lines))
    lines[at:at] = [f"{ingame.LOADER} : 1"]
    out.append((f"{WIN64}/ue4ss/Mods/mods.txt", ("\n".join(lines) + "\n").encode()))
    src = S.resource(os.path.join("ingame", ingame.LOADER))
    for root, _, names in os.walk(src):
        for n in names:
            rel = os.path.relpath(os.path.join(root, n), src).replace(os.sep, "/")
            out.append((f"{WIN64}/ue4ss/Mods/{ingame.LOADER}/{rel}", os.path.join(root, n)))
    out.append((f"{WIN64}/ue4ss/Mods/{ingame.LOADER}/load.txt", load_path))
    out.append(("MotorTown/Content/Paks/MotorHub_P.pak", pak_path))
    return out


def install_mods(pak_path, load_path, tls=None, zip_bytes=None, sha256=ingame.UE4SS_SHA256, step=lambda s: None):
    """Game mods into this PC's server: run again after the mods change."""
    if not installed():
        raise RuntimeError("The server isn't installed yet: install it first, from the Server page.")
    if running():
        raise RuntimeError("Close the server first: it holds its files while it runs.")
    files = _pack(pak_path, load_path, tls, zip_bytes, sha256, step)
    step("Copying into the server")
    for rel, d in files:
        to = os.path.join(game_dir(), *rel.split("/"))
        os.makedirs(os.path.dirname(to), exist_ok=True)
        if isinstance(d, bytes):
            with open(to, "wb") as f:
                f.write(d)
        else:
            shutil.copyfile(d, to)
    return "Mods are in the server: they load at its next start."


def export_pack(out, pak_path, load_path, tls=None, zip_bytes=None, sha256=ingame.UE4SS_SHA256, step=lambda s: None):
    """The same files as a zip, to unpack into a rented server's folder."""
    files = _pack(pak_path, load_path, tls, zip_bytes, sha256, step)
    step("Writing the zip")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out + ".tmp", "w", zipfile.ZIP_DEFLATED) as z:
        for rel, d in files:
            if isinstance(d, bytes):
                z.writestr(rel, d)
            else:
                z.write(d, rel)
    os.replace(out + ".tmp", out)
    return f"Saved {os.path.basename(out)} in MotorHub/server: unpack it into the server's folder."


# ---- Server (POST /api/app do=server) ----

job = {"busy": False, "step": "", "error": "", "done": ""}   # the SteamCMD download, run in the background


def _bg(fn, *args, **kw):
    """Runs a SteamCMD download, a mod install or a pack in the background; status() shows its step and result."""
    with _start_lock:
        if job["busy"]:
            return {"ok": False, "message": "Already working on it: wait until it is done."}
        job.update(busy=True, step="Starting", error="", done="")

    def run():
        try:
            msg = fn(*args, step=lambda s: job.update(step=s), **kw)
            job.update(busy=False, step="", done=msg if isinstance(msg, str) and not os.path.isabs(msg) else "Done.")
        except Exception as e:
            S.log(f"server: {fn.__name__} failed: {e!r}")
            job.update(busy=False, step="", error=str(e))
    threading.Thread(target=run, daemon=True, name="server").start()
    return {"ok": True}


def _built(settings):
    """The game's built pak and load.txt (Mods > Game mods)."""
    import mods
    w = ingame.find_game(settings.get("ingame_dir"))
    if not w:
        raise RuntimeError("Motor Town's folder wasn't found: set it in Mods > In the game.")
    return mods.built_pak(w), os.path.join(mods.loader_dir(w), "load.txt")


def action(body, settings, save, tls=None):
    """cmd: status (default), steamcmd, install (returns the SteamCMD command for app.py to open in a terminal),
    save, start, close. settings/save: app's settings.json; tls: makes the download's TLS context."""
    cmd = body.get("cmd") or "status"
    try:
        if cmd == "status":
            return {"ok": True, **status(), "job": dict(job), "installing": installing(), "user": settings.get("server_user", "")}
        if cmd == "steamcmd":
            if installing():   # this job deletes the steamcmd folder SteamCMD runs from
                raise RuntimeError("SteamCMD is still installing: wait until its window says it's done.")
            return _bg(get_steamcmd, tls=tls() if callable(tls) else tls)
        if cmd == "mods":
            return _bg(install_mods, *_built(settings), tls=tls() if callable(tls) else tls)
        if cmd == "pack":
            out = os.path.join(server_dir(), "MotorHub-server-mods-" + time.strftime("%Y-%m-%d") + ".zip")
            return _bg(export_pack, out, *_built(settings), tls=tls() if callable(tls) else tls)
        if cmd == "install":
            if installing():
                return {"ok": False, "message": "SteamCMD is still installing in its window: wait until it says it's done."}
            if running():
                return {"ok": False, "message": "Close the server before updating it."}
            c = install_cmd(str(body.get("user") or ""))
            save(server_user=body["user"])
            return {"ok": True, "cmd": c}
        if cmd == "save":
            save_config(body.get("config") or {})
            return {"ok": True, "message": "Saved. The server uses it from its next start."}
        if cmd == "start":
            if not installed():
                return {"ok": False, "message": "The server isn't installed yet: Install it first."}
            ensure_config()
            start()
            return {"ok": True, "message": "The server is starting."}
        if cmd == "close":
            if not close():
                return {"ok": False, "message": "No server is running."}
            return {"ok": running() is None, "message": "The server is closed." if running() is None else "The server didn't close. Wait a minute, then try Close again."}
    except (ValueError, RuntimeError, OSError) as e:
        return {"ok": False, "message": str(e)}
    raise ValueError(f"unknown server command {cmd!r}")
