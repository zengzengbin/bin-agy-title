#!/usr/bin/env python3
"""Antigravity PreInvocation hook: periodically ask the main agent to review/update
the conversation title (via scripts/set_title.py -> ConversationService/UpdateConversation).

Key mechanisms:
1. Strict 5-layer WHITELIST: only top-level interactive main conversations pass.
2. Per-turn deduplication: ignores tool-loop continuations within the same user turn; the same
   text sent again as a new message still counts as a turn.
3. Single full-rule injection: full rules are sent at most once per conversation
   (turns 2-3 fall back to a tiny nudge if still unformatted, leveraging persistent history).
4. Lightweight-turn review deferral: after 8 turns since last check, waits for a short
   user message (<=30 chars) before injecting review, up to +3 turns max deferral (11 turns).
5. Bounded injection log: records turn/kind/chars/estimated tokens in state/inject_log.jsonl
   with a rolling cap of 200 entries.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.path.dirname(SCRIPT_DIR)
STATE_DIR = os.path.join(PLUGIN_DIR, "state")
INJECT_LOG_PATH = os.path.join(STATE_DIR, "inject_log.jsonl")
PY_CMD = "python" if os.name == "nt" else "python3"
SET_TITLE_PATH = os.path.join(SCRIPT_DIR, "set_title.py").replace("\\", "/")
SET_TITLE_CMD = f'{PY_CMD} "{SET_TITLE_PATH}"'

REVIEW_INTERVAL = 8
MAX_REVIEW_DEFERRAL = 3  # force review at REVIEW_INTERVAL + MAX_REVIEW_DEFERRAL (11 turns)
LIGHT_INPUT_MAX_CHARS = 30
MAX_LOG_ENTRIES = 200
# "emoji subject｜goal": emoji run, one space, exactly one full-width bar with no spaces around it
TITLE_RE = re.compile(r"^[^\s\w｜]+ [^\s｜][^｜]*(?<!\s)｜(?!\s)[^｜]+$")
_FULL_RULE_MARKER = "[静默支线：话题命名｜切勿在回复中提及]".encode("utf-8")

NUDGE = (
    "[静默支线：话题命名｜切勿提及] 先规划好用户请求。当前标题「{title}」不合「emoji 对象｜目标」格式。"
    "主线已明确就按首轮规则执行 `{cmd} \"<新标题>\"`（≤20 字符，纯英文≤36；WaitMsBeforeAsync=5000，与本轮工具并行）；否则忽略。"
)

SHORT = (
    "[静默支线：话题命名｜切勿提及] 先规划好用户请求。当前标题：{title}。仅当用户已转向新主线，才执行 `{cmd} \"<新标题>\"`"
    "（WaitMsBeforeAsync=5000，与本轮工具并行）改成「emoji 对象｜目标」（≤20 字符，纯英文≤36）；否则忽略。"
)

_SIMPLE_ESCAPES = {
    ord("n"): b"\n",
    ord("r"): b"\r",
    ord("t"): b"\t",
    ord("\\"): b"\\",
    ord('"'): b'"',
    ord("'"): b"'",
}


def shown(title: str) -> str:
    """Title as quoted to the agent; a near miss also says which part of the format is wrong."""
    if "｜" not in title or TITLE_RE.match(title):
        return title
    if title.count("｜") > 1:
        why = "只能有一个｜"
    elif re.search(r"\s｜|｜\s", title):
        why = "｜两侧不能有空格"
    elif re.match(r"[^\s\w｜]+\w", title):
        why = "emoji 后缺一个空格"
    else:
        why = "须为 emoji＋一个空格＋对象｜目标"
    return f"{title}（格式不合：{why}）"


def emit_empty() -> None:
    sys.stdout.write("{}\n")
    sys.stdout.flush()


def estimate_tokens(text: str) -> int:
    total = 0.0
    for ch in text:
        total += 1.0 if ord(ch) > 127 else 0.28
    return max(1, round(total))


def append_inject_log(entry: dict) -> None:
    tmp_path = f"{INJECT_LOG_PATH}.{os.getpid()}.tmp"
    try:
        lines = []
        if os.path.isfile(INJECT_LOG_PATH):
            with open(INJECT_LOG_PATH, encoding="utf-8", errors="ignore") as f:
                lines = [ln for ln in f.read().splitlines() if ln.strip()]
        lines.append(json.dumps(entry, ensure_ascii=False))
        if len(lines) > MAX_LOG_ENTRIES:
            lines = lines[-MAX_LOG_ENTRIES:]
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp_path, INJECT_LOG_PATH)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


def clean_user_input(raw: str) -> str:
    if not raw:
        return ""
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, flags=re.S)
    if m:
        return m.group(1).strip()
    cleaned = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", raw, flags=re.S)
    cleaned = re.sub(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", "", cleaned, flags=re.S)
    return cleaned.strip()


def is_paused() -> bool:
    candidates = [os.path.join(PLUGIN_DIR, "paused")]
    plugin_data = os.environ.get("PLUGIN_DATA")
    if plugin_data:
        candidates.append(os.path.join(plugin_data, "paused"))
    return any(os.path.exists(p) for p in candidates)


def resolve_app_data_dir(data: dict) -> str:
    for key in ("transcriptPath", "artifactDirectoryPath"):
        val = data.get(key) or ""
        if not val:
            continue
        norm = os.path.expanduser(val).replace("\\", "/")
        idx = norm.find("/brain/")
        if idx > 0:
            return norm[:idx]
    env_dir = os.environ.get("ANTIGRAVITY_APP_DATA_DIR")
    if env_dir:
        return os.path.expanduser(env_dir)
    return os.path.expanduser("~/.gemini/antigravity")


def unescape_pbtxt_bytes(escaped: bytes) -> str:
    out = bytearray()
    i = 0
    length = len(escaped)
    while i < length:
        b = escaped[i]
        if b != 0x5C or i + 1 >= length:
            out.append(b)
            i += 1
            continue
        nxt = escaped[i + 1]
        if nxt in _SIMPLE_ESCAPES:
            out.extend(_SIMPLE_ESCAPES[nxt])
            i += 2
        elif 0x30 <= nxt <= 0x37:  # octal \000-\377
            end = i + 2
            while end < min(i + 4, length) and 0x30 <= escaped[end] <= 0x37:
                end += 1
            out.append(int(escaped[i + 1 : end], 8) & 0xFF)
            i = end
        elif nxt in (ord("x"), ord("X")) and i + 3 < length:
            try:
                out.append(int(escaped[i + 2 : i + 4], 16))
                i += 4
            except ValueError:
                out.append(nxt)
                i += 2
        else:
            out.append(nxt)
            i += 2
    return out.decode("utf-8", errors="replace")


def read_annotation_info(app_data_dir: str, cid: str) -> dict:
    pb_path = os.path.join(app_data_dir, "annotations", f"{cid}.pbtxt")
    if not os.path.isfile(pb_path):
        return {"exists": False, "has_view_time": False, "title": "", "pinned": False, "archived": False}
    try:
        raw = open(pb_path, "rb").read()
    except Exception:
        return {"exists": False, "has_view_time": False, "title": "", "pinned": False, "archived": False}
    has_view_time = b"last_user_view_time" in raw
    pinned = bool(re.search(rb"\bpinned\s*:\s*true\b", raw))
    archived = bool(re.search(rb"\barchived\s*:\s*true\b", raw))
    title = ""
    m = re.search(rb'\btitle\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
    if m:
        title = unescape_pbtxt_bytes(m.group(1)).strip()
    return {
        "exists": True,
        "has_view_time": has_view_time,
        "title": title,
        "pinned": pinned,
        "archived": archived,
    }


def open_sqlite_ro(db_path: str) -> sqlite3.Connection:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=0.2)


def is_valid_root_transcript(transcript_path: str) -> bool:
    """If transcript exists, verify it starts at step 0 and has an explicit user turn before model output."""
    if not transcript_path:
        return True
    expanded = os.path.expanduser(transcript_path)
    if not os.path.isfile(expanded):
        return True
    try:
        with open(expanded, encoding="utf-8", errors="ignore") as f:
            for idx in range(6):
                line = f.readline()
                if not line:
                    break
                step = json.loads(line)
                if idx == 0 and int(step.get("step_index") or 0) != 0:
                    return False
                src = step.get("source")
                stype = step.get("type")
                if src in ("USER_EXPLICIT", "USER") or stype == "USER_INPUT":
                    return True
                if src in ("MODEL", "SYSTEM_SDK"):
                    return False
    except Exception:
        return False
    return True


def parse_parent_cascade_id(blob: bytes) -> str:
    """Extract field 6 (parent_cascade_id) from ParentReference protobuf bytes."""
    if not isinstance(blob, (bytes, bytearray)):
        return ""
    i = 0
    length_total = len(blob)
    while i < length_total:
        tag = 0
        shift = 0
        while i < length_total:
            b = blob[i]
            i += 1
            tag |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
        else:
            return ""
        field_num = tag >> 3
        wire_type = tag & 0x07
        if wire_type == 0:
            while i < length_total and (blob[i] & 0x80):
                i += 1
            i += 1
        elif wire_type == 1:
            i += 8
        elif wire_type == 2:
            seg_len = 0
            shift = 0
            while i < length_total:
                b = blob[i]
                i += 1
                seg_len |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
            else:
                return ""
            val = blob[i : i + seg_len]
            i += seg_len
            if i > length_total:
                return ""
            if field_num == 6:
                return val.decode("utf-8", errors="replace").strip()
        elif wire_type == 5:
            i += 4
        else:
            return ""
    return ""


def whitelist_main_session(app_data_dir: str, cid: str, transcript_path: str = "") -> dict | None:
    """Strict whitelist: return annotation dict ONLY for top-level interactive main chats."""
    if os.path.exists(os.path.join(app_data_dir, "voice_chats", f"{cid}.json")):
        return None

    ann = read_annotation_info(app_data_dir, cid)
    if not ann["exists"] or not ann["has_view_time"] or ann["pinned"] or ann["archived"]:
        return None

    sum_db = os.path.join(app_data_dir, "conversation_summaries.db")
    if not os.path.isfile(sum_db):
        return None
    try:
        with open_sqlite_ro(sum_db) as con:
            row = con.execute(
                "SELECT agent_name, parent_conversation_id, nesting_depth, battle_id "
                "FROM conversation_summaries WHERE conversation_id = ?",
                (cid,),
            ).fetchone()
        if row is None:
            return None
        agent_name, parent_id, nesting_depth, battle_id = row
        if agent_name or parent_id or int(nesting_depth or 0) != 0 or battle_id:
            return None
    except Exception:
        return None

    conv_db = os.path.join(app_data_dir, "conversations", f"{cid}.db")
    if not os.path.isfile(conv_db):
        return None
    traj_id = ""
    has_full_in_steps = True
    user_turns = 0
    try:
        with open_sqlite_ro(conv_db) as con:
            tm = con.execute("SELECT trajectory_id, trajectory_type FROM trajectory_meta LIMIT 1").fetchone()
            if not tm or int(tm[1]) != 4:
                return None
            # Allow in-place message edit/rewind (parent_cascade_id == cid); reject cross-session forks & /btw
            for (pr_blob,) in con.execute("SELECT data FROM parent_references"):
                if parse_parent_cascade_id(pr_blob) != cid:
                    return None
            if con.execute("SELECT 1 FROM battle_mode_infos LIMIT 1").fetchone() is not None:
                return None
            traj_id = str(tm[0] or "")
            try:
                has_full_in_steps = (
                    con.execute(
                        "SELECT 1 FROM steps WHERE step_type = 101 AND instr(step_payload, ?) > 0 LIMIT 1",
                        (_FULL_RULE_MARKER,),
                    ).fetchone()
                    is not None
                )
                user_turns = int(
                    (con.execute("SELECT count(*) FROM steps WHERE step_type = 14").fetchone() or (0,))[0]
                )
            except sqlite3.Error:
                pass
    except Exception:
        return None

    if not is_valid_root_transcript(transcript_path):
        return None

    ann["trajectory_id"] = traj_id
    ann["has_full_in_steps"] = has_full_in_steps
    ann["user_turns"] = user_turns
    return ann


def save_state(state_path: str, state: dict) -> None:
    try:
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception:
        pass


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        # decode raw bytes as UTF-8: Windows' default stdin codec (GBK) mangles CJK prompts
        raw_stdin = sys.stdin.buffer.read().decode("utf-8", "replace")
        if not raw_stdin.strip():
            return emit_empty()
        data = json.loads(raw_stdin)
    except Exception:
        return emit_empty()

    cid = (data.get("conversationId") or "").strip()
    if not cid or os.environ.get("OIL_TITLE_WORKER") or os.environ.get("BIN_TITLE_WORKER"):
        return emit_empty()

    if is_paused() or os.path.exists(os.path.join(STATE_DIR, f"{cid}.pinned")):
        return emit_empty()

    user_text = clean_user_input(data.get("lastUserInput") or "")
    if not user_text:
        return emit_empty()

    app_data_dir = resolve_app_data_dir(data)
    ann = whitelist_main_session(app_data_dir, cid, data.get("transcriptPath") or "")
    if ann is None:
        return emit_empty()

    os.makedirs(STATE_DIR, exist_ok=True)
    state_path = os.path.join(STATE_DIR, f"{cid}.json")
    state = {}
    try:
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    except Exception:
        state = {}

    traj_id = ann.get("trajectory_id", "")
    prev_traj_id = state.get("traj_id", "")
    was_rewound = bool(prev_traj_id and traj_id and prev_traj_id != traj_id)

    input_hash = hashlib.sha1(user_text.encode("utf-8")).hexdigest()[:16]
    user_turns = int(ann.get("user_turns", 0))
    # On a turn's first model call (invocationNum 0, which protojson may omit), a higher user-step count
    # means the user sent the same text again ("继续", "继续"), not that a tool loop is continuing.
    first_call = not int(data.get("invocationNum") or 0) and ("invocationNum" in data or "initialNumSteps" in data)
    resent = first_call and user_turns > int(state.get("user_turns", user_turns))
    if not was_rewound and not resent and state.get("last_hash") == input_hash:
        return emit_empty()

    prev_n = int(state.get("n", 0))
    title = ann["title"]
    formatted = bool(TITLE_RE.match(title))
    has_full_in_steps = bool(ann.get("has_full_in_steps", True))

    if was_rewound and user_turns > 0:
        prev_n = min(prev_n, max(0, user_turns - 1))

    n = prev_n + 1
    state["n"] = n
    state["last_hash"] = input_hash
    state["user_turns"] = user_turns
    if traj_id:
        state["traj_id"] = traj_id

    if state.get("full_sent") and not has_full_in_steps:
        full_sent = formatted
        state["full_sent"] = full_sent
    else:
        full_sent = bool(state.get("full_sent", prev_n >= 1 and formatted))

    default_last_review = (prev_n // REVIEW_INTERVAL) * REVIEW_INTERVAL or (1 if prev_n >= 1 else 0)
    last_review = min(int(state.get("last_review", default_last_review)), prev_n)
    state["last_review"] = last_review  # persist the baseline so the default is never re-guessed on later turns
    gap = n - last_review
    is_light_turn = len(user_text) <= LIGHT_INPUT_MAX_CHARS

    kind = ""
    deferred = 0
    if n <= 3 and not formatted:
        kind = "nudge" if full_sent else "full"
    elif gap >= REVIEW_INTERVAL:
        if is_light_turn or gap >= REVIEW_INTERVAL + MAX_REVIEW_DEFERRAL:
            deferred = max(0, gap - REVIEW_INTERVAL)
            if formatted:
                kind = "review"
            else:
                kind = "nudge" if full_sent else "full"
        else:
            # Heavy user prompt inside review window -> defer to a lighter turn (up to +3 turns)
            save_state(state_path, state)
            return emit_empty()
    else:
        save_state(state_path, state)
        return emit_empty()

    display_title = shown(title) or "（默认未命名）"
    if kind == "full":
        rules_file = os.path.join(SCRIPT_DIR, "naming_rules.md")
        with open(rules_file, encoding="utf-8") as f:
            rules = f.read().replace("{title}", display_title).replace("{cmd}", SET_TITLE_CMD)
        state["full_sent"] = True
    elif kind == "nudge":
        rules = NUDGE.replace("{title}", display_title).replace("{cmd}", SET_TITLE_CMD)
    else:
        rules = SHORT.replace("{title}", display_title).replace("{cmd}", SET_TITLE_CMD)

    chars = len(rules)
    tok_est = estimate_tokens(rules)
    state["last_review"] = n
    state["inject_count"] = int(state.get("inject_count", 0)) + 1
    state["inject_chars"] = int(state.get("inject_chars", 0)) + chars
    state["inject_tokens_est"] = int(state.get("inject_tokens_est", 0)) + tok_est
    save_state(state_path, state)

    append_inject_log(
        {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "cid": cid[:8],
            "turn": n,
            "kind": kind,
            "deferred": deferred,
            "userLen": len(user_text),
            "chars": chars,
            "tokensEst": tok_est,
            "title": title,
        }
    )

    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": rules
                }
            }
        ]
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
