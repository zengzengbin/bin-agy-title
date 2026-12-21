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
   - **Strict main-session whitelist** (unknown sessions are skipped by default, matching `bin-claude-title`): a session must simultaneously have a user-viewed desktop annotation (`annotations/<id>.pbtxt` with `last_user_view_time`), be indexed in `conversation_summaries.db` as a root non-agent chat (`agent_name=""`, `parent_conversation_id=""`, `nesting_depth=0`, `battle_id=""`), and be a main Cascade trajectory in `conversations/<id>.db` (`trajectory_type=4`, no cross-conversation `parent_references`, empty `battle_mode_infos`, not in `voice_chats/`). Subagents, `/swarm` workers (even UI-viewed or forked), `/boost` workers, workflows, `/btw` side-question threads, forked chats, Arena/Battle sessions, Voice Mode, headless/background tasks, and archived conversations are all excluded automatically (UI-pinned conversations remain eligible; use `set_title.py --pin` to lock a title);
   - Reads the current title read-only from `<app_data_dir>/annotations/<conversationId>.pbtxt`: injects full rules at most once (`full`), falls back to a tiny `nudge` on turns 2–3 if still unformatted, defers the 8-turn `review` to lightweight prompts (`<=30` chars, up to +3 turns max deferral), and maintains a rolling 200-entry ledger in `state/inject_log.jsonl` (`set_title.py --stats`). The 20 category emoji live in `scripts/naming_rules.md`; edit that file and reinstall to use your own.
   - **`Stop` Hook fallback (`scripts/title_hook.py --stop`)**: on normal turn completion (`NO_TOOL_CALL`, `fullyIdle`, not already continuing), if an early turn (`n<=3`) injected `full`/`nudge` on a non-trivial prompt and the title is still unformatted, triggers one silent continuation (`decision: "continue"`) so missed renames are caught automatically without looping.
2. **Official `ConversationService` Rename Script (`scripts/set_title.py`)**:
   - When an update is needed, the main agent invokes `set_title.py "<new title>"` (in parallel with its first tool call when applicable), verifying top-level status via `GetConversation` and updating `annotations.title` via `UpdateConversation`.

### Staying out of your way

Naming is a side task, so it is kept from pulling the main agent off your request:

- **Your request first**: the injected prompt tells the agent to focus on and plan your request first, and only then consider the title, without mentioning it.
- **At most one injection per turn**: `PreInvocation` fires on every tool-loop step, so injections are deduplicated by a hash of your input; sending the same text again (such as "continue") still counts as a new turn.
- **Full rules once**: the full rules are injected at most once; turns 2–3 get a one-line nudge that relies on the rules already in history.
- **Reviews wait for a quiet turn**: the 8-turn review is deferred past long prompts to a light one (30 characters or fewer), forced after 3 more turns at most.
- **Missed-rename safety net**: if an early non-trivial turn (`n<=3`) still ends unformatted, the `Stop` hook triggers at most one silent retry (compliant or greeting-only turns exit with zero overhead).
- **Renames piggyback**: when a rename is needed, `set_title.py` runs in parallel with the turn's other tool calls where possible.
- **Prompt cache intact**: injections are appended to the end of the current turn, so earlier cache stays valid.
- **Compliant titles are left alone**: commits, pushes, tests, "continue" and quick debugging do not count as a new thread.
- **Top-level conversations only**: the 5-layer whitelist skips subagents, /swarm workers, /btw threads, forks and more.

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
- **Pin a title**: create `~/.gemini/config/plugins/bin-agy-title/state/<conversation-id>.pinned` (`set_title.py --pin` / `--unpin`). Sidebar-pinned conversations are still auto-renamed unless locally locked.

## License

[MIT](LICENSE). Copyright is shared by the original author oil and the author of this port.
