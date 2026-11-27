# bin-agy-title

**English** | [简体中文](README.zh-CN.md)

Keep your **Google Antigravity** (App / IDE / CLI) conversation titles in step with what you are actually doing. Conversations are auto-named as `category emoji + subject｜goal`, making them easy to scan and retrieve.

| Before | After |
| --- | --- |
| Antigravity Adaptation Issue | 🧩 bin-agy-title｜Antigravity port |
| Email Verification Issue | 🧩 Email verification｜Fix expiry |

## Acknowledgements

This project is a **Google Antigravity native plugin port** of [oil-oil/oil-codex-title](https://github.com/oil-oil/oil-codex-title) and [zengzengbin/bin-claude-title](https://github.com/zengzengbin/bin-claude-title).  
**Heartfelt thanks to the original author, [oil](https://github.com/oil-oil)**: the naming convention (`emoji subject｜goal`, category taxonomy, main-thread stability, and language-following rules) and overall design come from the original project under the [MIT License](LICENSE).

## How It Works

1. **`PreInvocation` Hook (`scripts/title_hook.py`)**:
   - Deduplicates invocations per user turn (ignoring tool-loop continuations within the same turn so prompt caching stays intact and `systemMessage` history is not spammed);
   - Skips subagents, `/btw` side-question threads, archived conversations, and pinned conversations automatically;
   - Reads the current title read-only from `<app_data_dir>/annotations/<conversationId>.pbtxt`: injects full naming rules during the first 3 user turns if unformatted, and a short review prompt every 8th user turn thereafter.
2. **Official `ConversationService` Rename Script (`scripts/set_title.py`)**:
   - When an update is needed, the main agent invokes `set_title.py "<new title>"` (in parallel with its first tool call when applicable), verifying top-level status via `GetConversation` and updating `annotations.title` via `UpdateConversation`.

## Install

Requirements: Google Antigravity (App / IDE / CLI) and Python 3 (Windows, macOS, and Linux).

```bash
git clone https://github.com/zengzengbin/bin-agy-title
cd bin-agy-title
python3 install.py   # or `python install.py` on Windows
```

The installer copies the plugin bundle to `~/.gemini/config/plugins/bin-agy-title/` while preserving `state/` and `paused`. Antigravity discovers it automatically.

## Controls

- **UI Toggle**: Enable or disable `bin-agy-title` under **Customizations → Installed → Plugins**.
- **Pause / Resume globally**: create or remove `~/.gemini/config/plugins/bin-agy-title/paused` (or run `set_title.py --pause` / `--resume`).
- **Pin a conversation**: pin the conversation in the Antigravity sidebar, or create `~/.gemini/config/plugins/bin-agy-title/state/<conversation-id>.pinned` (`set_title.py --pin` / `--unpin`).

## License

[MIT](LICENSE). Copyright is shared by the original author oil and the author of this port.
