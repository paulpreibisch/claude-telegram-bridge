#!/usr/bin/env python3
"""
telegram-bridge.py — Telegram ↔ Claude Code sidecar

Polls your Telegram bot for new messages, routes them through
`claude -p --resume` to maintain context, sends responses back.

Each Telegram chat gets its own persistent Claude session.
Run this in a terminal alongside (or instead of) Claude Code.

Usage:
    TELEGRAM_BOT_TOKEN=your_token python telegram-bridge.py

    Or put your token in ~/.claude/channels/telegram/.env:
        TELEGRAM_BOT_TOKEN=your_token

Stop with Ctrl+C.

Requirements:
    pip install requests
    claude CLI installed and on PATH (https://claude.ai/code)
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

# ── Config ──────────────────────────────────────────────────────────────────

BOT_TOKEN_FILE = Path.home() / ".claude" / "channels" / "telegram" / ".env"
STATE_FILE     = Path(__file__).parent / ".telegram-bridge-state.json"
PROJECT_ROOT   = Path(__file__).parent

POLL_TIMEOUT   = 30   # long-poll seconds
RETRY_DELAY    = 5    # seconds between error retries
MAX_MSG_LEN    = 4000 # Telegram max is 4096; leave buffer for safety

# Extra directories to expose to Claude (comma-separated paths via env var)
# Example: CLAUDE_ADD_DIRS="/home/user/notes,/home/user/projects"
EXTRA_DIRS = [d.strip() for d in os.getenv("CLAUDE_ADD_DIRS", "").split(",") if d.strip()]

# ── Bot token ────────────────────────────────────────────────────────────────

def load_bot_token() -> str:
    if BOT_TOKEN_FILE.exists():
        for line in BOT_TOKEN_FILE.read_text().splitlines():
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                return line.split("=", 1)[1].strip()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token:
        sys.exit(
            f"[ERROR] Bot token not found.\n"
            f"  Set env var: TELEGRAM_BOT_TOKEN=your_token\n"
            f"  Or create:   {BOT_TOKEN_FILE}  with line: TELEGRAM_BOT_TOKEN=your_token"
        )
    return token

# ── State (session IDs per chat) ─────────────────────────────────────────────

def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return {"sessions": {}, "last_update_id": 0}

def save_state(state: dict):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))

# ── Telegram API ─────────────────────────────────────────────────────────────

def tg(token: str, method: str, **kwargs) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    resp = requests.post(url, json=kwargs, timeout=40)
    return resp.json()

def get_updates(token: str, offset: int) -> list:
    try:
        result = tg(token, "getUpdates", offset=offset, timeout=POLL_TIMEOUT)
        return result.get("result", [])
    except requests.exceptions.ReadTimeout:
        return []
    except Exception as e:
        print(f"[WARN] getUpdates error: {e}")
        return []

def send_message(token: str, chat_id: int, text: str):
    for i in range(0, len(text), MAX_MSG_LEN):
        chunk = text[i:i + MAX_MSG_LEN]
        tg(token, "sendMessage", chat_id=chat_id, text=chunk)
        if i + MAX_MSG_LEN < len(text):
            time.sleep(0.3)

def keep_typing(token: str, chat_id: int, stop_event: threading.Event):
    """Keep sending typing indicator every 4s until stop_event is set."""
    while not stop_event.is_set():
        tg(token, "sendChatAction", chat_id=chat_id, action="typing")
        stop_event.wait(4)

# ── Claude ───────────────────────────────────────────────────────────────────

def find_claude() -> str:
    """Find the claude CLI binary. Checks CLAUDE_BIN env, then PATH."""
    custom = os.getenv("CLAUDE_BIN")
    if custom:
        return custom
    # Try to find claude on PATH
    import shutil
    found = shutil.which("claude")
    if found:
        return found
    sys.exit(
        "[ERROR] claude CLI not found.\n"
        "  Install from https://claude.ai/code\n"
        "  Or set CLAUDE_BIN=/path/to/claude"
    )

def ask_claude(message: str, session_id: str | None, claude_bin: str) -> tuple[str, str]:
    """
    Send a message to Claude Code via -p (print) mode.
    Returns (response_text, new_session_id).
    """
    safe_msg = message.replace('"', '\\"')
    cmd = f'"{claude_bin}" -p "{safe_msg}" --output-format json --permission-mode acceptEdits'
    for d in EXTRA_DIRS:
        cmd += f' --add-dir "{d}"'
    if session_id:
        cmd += f" --resume {session_id}"

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(PROJECT_ROOT),
            timeout=120,
            shell=True,
        )
    except subprocess.TimeoutExpired:
        return "[timeout — Claude took too long to respond]", session_id or ""
    except Exception as e:
        return f"[Exception: {type(e).__name__}: {e}]", session_id or ""

    raw = result.stdout.strip()
    if not raw:
        err = result.stderr.strip()
        return (f"[no response from Claude]\n{err[:200]}" if err else "[no response from Claude]"), session_id or ""

    try:
        data = json.loads(raw)
        if data.get("is_error"):
            return f"[Claude error: {data.get('result', 'unknown')}]", session_id or ""
        return data.get("result", "[empty response]"), data.get("session_id", session_id or "")
    except json.JSONDecodeError:
        return raw[:MAX_MSG_LEN], session_id or ""

# ── Main loop ────────────────────────────────────────────────────────────────

def main():
    token = load_bot_token()
    state = load_state()
    claude_bin = find_claude()

    me = tg(token, "getMe")
    if not me.get("ok"):
        sys.exit(f"[ERROR] Bot not reachable: {me}")
    bot_name = me["result"]["username"]
    print(f"[OK] Connected as @{bot_name}")
    print(f"[OK] Using claude: {claude_bin}")
    print(f"[OK] Polling for messages (Ctrl+C to stop)...")
    print(f"[OK] Active sessions: {len(state['sessions'])}")

    while True:
        try:
            updates = get_updates(token, offset=state["last_update_id"] + 1)

            for update in updates:
                state["last_update_id"] = update["update_id"]

                msg = update.get("message") or update.get("edited_message")
                if not msg:
                    continue

                chat_id  = msg["chat"]["id"]
                user     = msg.get("from", {})
                username = user.get("username") or user.get("first_name", "unknown")
                text     = msg.get("text", "").strip()

                if not text:
                    continue

                print(f"[IN]  @{username} ({chat_id}): {text[:80]}")

                stop_typing = threading.Event()
                typing_thread = threading.Thread(
                    target=keep_typing, args=(token, chat_id, stop_typing), daemon=True
                )
                typing_thread.start()

                session_id = state["sessions"].get(str(chat_id))
                response, new_session_id = ask_claude(text, session_id, claude_bin)
                stop_typing.set()

                if new_session_id:
                    state["sessions"][str(chat_id)] = new_session_id
                save_state(state)

                print(f"[OUT] ({chat_id}): {response[:80]}...")
                send_message(token, chat_id, response)

            if updates:
                save_state(state)

        except KeyboardInterrupt:
            print("\n[STOP] Bridge stopped.")
            save_state(state)
            break
        except Exception as e:
            print(f"[ERR] {e} — retrying in {RETRY_DELAY}s")
            time.sleep(RETRY_DELAY)

if __name__ == "__main__":
    main()
