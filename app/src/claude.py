"""Claude in the app (App menu > Claude): the Claude page's chat, or Claude Code in a terminal.

Both run Claude Code (`claude`) with MotorHub's own connector (`motorhub --mcp`, server.py) on UDP CLAUDE_UDP; the app
forwards every packet there, so Claude's runs and recordings don't show in the app. Chat: one `claude -p` process kept
open, a turn per message (stream-json on stdin and stdout), only the motorhub tools; past chats in chats.json.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import recording
import store as S

CLAUDE_UDP = 33331          # the app forwards every packet here for Claude's own connector
CHAT_PROMPT = ("You run inside MotorHub's Claude page, next to the user's Motor Town dashboard. The motorhub tools read "
               "the game's live telemetry and saved recordings. Answer briefly, in plain words.")
CHATS = "chats.json"       # the Claude page's past chats: [{id (claude's session), title, at, items}], newest first
CHATS_KEEP = 50
term = None                # Claude Code in a terminal
chat = None                # the Claude page's `claude -p` process
chat_items, chat_session, chat_busy = [], None, False
_chats_lock = threading.Lock()
_chat_lock = threading.Lock()   # two sends at once would start two claude processes


def claude_setup():
    """claude's path and the config of Claude's own MotorHub connector, or an error text."""
    exe = shutil.which("claude")
    if not exe:
        return "Claude Code (claude) is not installed or not on PATH."
    if not getattr(sys, "frozen", False) and importlib.util.find_spec("mcp") is None:   # Claude's connector runs on this same Python
        return "Claude's connector needs the mcp package: pip install -r app/requirements.txt"
    # Linux: the user's own folder (/tmp is shared: another account could own or change the file). Windows: its temp
    # folder, per user already; MotorHub's folder can be anywhere, and an & in its name splits the cmd /c line
    d = tempfile.gettempdir() if S.WIN else recording.data_dir()
    cfg = os.path.join(d, "motorhub-mcp.json")   # Claude's connector gets forwarded packets and serves no dashboard
    recording.write_json(cfg, {"mcpServers": {"motorhub": {"command": recording.SELF[0], "args": recording.SELF[1:] + ["--mcp"],
                                                           "env": {"MT_PORT": str(CLAUDE_UDP), "MT_DASH": "0"}}}})
    return exe, cfg


def open_terminal(store):
    """App menu > Claude > Open in a terminal: Claude Code with the connector loaded."""
    global term
    if S.running(term):
        return {"ok": True, "message": "Claude is already open."}
    if S.running(chat):
        return {"ok": False, "message": "Claude is open in MotorHub's Claude page: press New chat there first. The two can't share the telemetry."}
    r = claude_setup()
    if isinstance(r, str):
        return {"ok": False, "message": r}
    p = S.open_terminal(["claude", "--mcp-config", r[1]])
    if isinstance(p, str):
        return {"ok": False, "message": p}
    term = p
    store.receiver.forward = ("127.0.0.1", CLAUDE_UDP)
    return {"ok": True, "message": "Claude opened in a terminal window."}


def stop():
    """When the app closes: the terminal and the chat."""
    S.kill(term)
    S.kill(chat)


def load_chats():
    d = recording.read_kept(os.path.join(recording.data_dir(), CHATS))
    return [c for c in d if isinstance(c, dict) and c.get("id")] if isinstance(d, list) else []


def save_chat():
    """Keeps the open chat in chats.json (after each answer, and before another one is opened), so it can be reopened."""
    sid, items = chat_session, list(chat_items)
    first = next((i["text"] for i in items if i["role"] == "you"), "")
    if not sid or not first:
        return
    with _chats_lock:
        try:
            old = load_chats()
            title = next((c.get("title") for c in old if c["id"] == sid), None) or " ".join(first.split())[:60]
            chats = [{"id": sid, "title": title, "at": time.time(), "items": items[-400:]}] + [c for c in old if c["id"] != sid]
            recording.write_json(os.path.join(recording.data_dir(), CHATS), chats[:CHATS_KEEP])
        except OSError as e:   # disk full, or the past chats can't be read just now: the open chat goes on
            S.log(f"Claude page: the chat isn't saved: {e}")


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


def chat_action(do, body, store):
    """The Claude page (POST /api/app do=chat...): send a message, read what came since, stop the answer, start over."""
    body = body or {}
    global chat, chat_session, chat_busy
    if do == "chat_poll":
        since = body.get("since")
        since = since if isinstance(since, int) and 0 <= since <= len(chat_items) else 0
        return {"ok": True, "busy": chat_busy, "n": len(chat_items), "items": chat_items[since:], "id": chat_session}
    if do == "chat_list":
        return {"ok": True, "chats": [{"id": c["id"], "title": c.get("title") or "Chat", "at": c.get("at")} for c in load_chats()]}
    if do in ("chat_stop", "chat_new", "chat_open"):
        S.kill(chat)
        chat, chat_busy = None, False
        if do == "chat_stop":
            chat_add("note", "Stopped.")
            return {"ok": True}
        save_chat()
        old = next((c for c in load_chats() if c["id"] == body.get("id")), None) if do == "chat_open" else None
        if do == "chat_open" and not old:
            return {"ok": False, "message": "That chat is no longer saved."}
        chat_items[:] = old["items"] if old else []
        chat_session = old["id"] if old else None   # the next message goes on with it (--resume)
        return {"ok": True}
    text = str(body.get("text") or "").strip()[:8000]
    if not text:
        return {"ok": False, "message": "Type a question first."}
    with _chat_lock:
        if chat_busy:
            return {"ok": False, "message": "Claude is still answering."}
        if S.running(term):
            return {"ok": False, "message": "Claude is open in a terminal: close it first. The two can't share the telemetry."}
        if not S.running(chat):
            r = claude_setup()
            if isinstance(r, str):
                return {"ok": False, "message": r}
            cmd = [r[0], "-p", "--tools", "",   # none of Claude Code's own tools (commands, files, web): only MotorHub's
                   "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--mcp-config", r[1], "--strict-mcp-config", "--allowedTools", "mcp__motorhub", "--append-system-prompt", CHAT_PROMPT]
            if chat_session:   # after Stop or a crash: the same conversation goes on
                cmd += ["--resume", chat_session]
            chat = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", cwd=recording.data_dir(),
                                    start_new_session=not S.WIN, creationflags=S.NO_WINDOW)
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
