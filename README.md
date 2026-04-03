# Claude Code ↔ Telegram Bridge

A minimal Python sidecar that lets you chat with [Claude Code](https://claude.ai/code) via Telegram. Each chat gets its own persistent Claude session with full context.

```
You (Telegram) → Bot → telegram-bridge.py → claude -p → response → Telegram
```

## Features

- Persistent sessions per chat (conversation memory survives restarts)
- Typing indicator while Claude is thinking
- Handles long responses by splitting into chunks
- Zero dependencies beyond `requests`

## Quick Start

### 1. Create a Telegram bot

1. Message [@BotFather](https://t.me/BotFather) on Telegram
2. `/newbot` → follow prompts → copy your token

### 2. Install

```bash
git clone https://github.com/YOUR_USERNAME/claude-telegram-bridge
cd claude-telegram-bridge
pip install requests
```

Make sure `claude` CLI is installed: https://claude.ai/code

### 3. Set your bot token

**Option A — environment variable:**
```bash
export TELEGRAM_BOT_TOKEN=your_token_here
```

**Option B — file** (`~/.claude/channels/telegram/.env`):
```
TELEGRAM_BOT_TOKEN=your_token_here
```

### 4. Run

```bash
python telegram-bridge.py
```

Open Telegram, message your bot, and start chatting with Claude.

---

## Configuration

| Env var | Description |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Your bot token from BotFather |
| `CLAUDE_BIN` | Path to `claude` binary if not on PATH |
| `CLAUDE_ADD_DIRS` | Comma-separated extra directories to expose to Claude (e.g. `~/notes,~/projects`) |

## Security

- Only add trusted chat IDs if you want to restrict access (the script currently responds to anyone — add your own allowlist if needed)
- Never commit your `.env` file or the state file (`.telegram-bridge-state.json`) — both are in `.gitignore`
- The state file stores session IDs and chat IDs — treat it like a credential

## Requirements

- Python 3.10+
- `pip install requests`
- [Claude Code CLI](https://claude.ai/code)

## License

MIT
