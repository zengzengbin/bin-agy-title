#!/usr/bin/env python3
"""Antigravity PreInvocation hook: periodically ask the main agent to review/update
the conversation title (via scripts/set_title.py -> ConversationService/UpdateConversation).

Controls:
- Pause globally: create <plugin_dir>/paused (or disable the plugin in Antigravity Customizations)
- Pin one conversation: create <plugin_dir>/state/<conversationId>.pinned (or pin it in Antigravity UI)
"""
import hashlib
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.path.dirname(SCRIPT_DIR)
STATE_DIR = os.path.join(PLUGIN_DIR, "state")
PY_CMD = "python" if os.name == "nt" else "python3"
SET_TITLE_PATH = os.path.join(SCRIPT_DIR, "set_title.py").replace("\\", "/")
SET_TITLE_CMD = f'{PY_CMD} "{SET_TITLE_PATH}"'

SHORT = (
    "[话题自动命名 · 静默任务] 当前标题：{title}。仅当用户已明确转向新主线、或标题与主线明显不符时，"
    "才通过 run_command 执行 `{cmd} \"<新标题>\"`（WaitMsBeforeAsync=5000，尽量与首个工具并行）"
    "按原格式「emoji 对象｜目标」改一次；否则什么都不做。不要向用户提及此任务。"
)

_SIMPLE_ESCAPES = {
    ord("n"): b"\n",
    ord("r"): b"\r",
    ord("t"): b"\t",
    ord("\\"): b"\\",
    ord('"'): b'"',
    ord("'"): b"'",
}


def emit_empty() -> None:
    sys.stdout.write("{}\n")
    sys.stdout.flush()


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


def is_non_top_level_transcript(transcript_path: str) -> bool:
    """Return True for subagents and branched /btw side-question transcripts."""
    if not transcript_path:
        return False
    expanded = os.path.expanduser(transcript_path)
    if not os.path.isfile(expanded):
        return False
    try:
        with open(expanded, encoding="utf-8", errors="ignore") as f:
            saw_user = False
            for idx in range(6):
                line = f.readline()
                if not line:
                    break
                step = json.loads(line)
                # /btw side-questions fork mid-conversation, so their first step_index > 0
                if idx == 0 and int(step.get("step_index") or 0) > 0:
                    return True
                src = step.get("source")
                stype = step.get("type")
                if src in ("USER_EXPLICIT", "USER") or stype == "USER_INPUT":
                    saw_user = True
                    break
                if src == "SYSTEM_SDK" and not saw_user:
                    return True
                if src == "MODEL" and not saw_user:
                    return True
    except Exception:
        return False
    return False


def is_side_question_id(app_data_dir: str, cid: str) -> bool:
    """Check recent parent .pbtxt files for side_question_cascade_ids:\"<cid>\" (/btw sessions)."""
    ann_dir = os.path.join(app_data_dir, "annotations")
    if not os.path.isdir(ann_dir):
        return False
    needle = f'side_question_cascade_ids:"{cid}"'.encode("ascii")
    try:
        entries = []
        with os.scandir(ann_dir) as it:
            for e in it:
                if e.name.endswith(".pbtxt") and e.is_file():
                    entries.append((e.stat().st_mtime, e.path))
        entries.sort(reverse=True)
        for _, path in entries[:15]:
            try:
                if needle in open(path, "rb").read():
                    return True
            except Exception:
                continue
    except Exception:
        return False
    return False


def unescape_pbtxt_bytes(escaped: bytes) -> str:
    out = bytearray()
    i = 0
    length = len(escaped)
    while i < length:
        b = escaped[i]
        if b != 0x5C or i + 1 >= length:  # not backslash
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
        return {"exists": False, "title": "", "pinned": False, "archived": False}
    try:
        raw = open(pb_path, "rb").read()
    except Exception:
        return {"exists": False, "title": "", "pinned": False, "archived": False}
    pinned = bool(re.search(rb"\bpinned\s*:\s*true\b", raw))
    archived = bool(re.search(rb"\barchived\s*:\s*true\b", raw))
    title = ""
    m = re.search(rb'\btitle\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
    if m:
        title = unescape_pbtxt_bytes(m.group(1)).strip()
    return {"exists": True, "title": title, "pinned": pinned, "archived": archived}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        raw_stdin = sys.stdin.read()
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

    if is_non_top_level_transcript(data.get("transcriptPath") or ""):
        return emit_empty()

    app_data_dir = resolve_app_data_dir(data)
    ann = read_annotation_info(app_data_dir, cid)
    if not ann["exists"] and is_side_question_id(app_data_dir, cid):
        return emit_empty()
    if ann["pinned"] or ann["archived"]:
        return emit_empty()

    os.makedirs(STATE_DIR, exist_ok=True)
    state_path = os.path.join(STATE_DIR, f"{cid}.json")
    state = {}
    try:
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    except Exception:
        state = {}

    input_hash = hashlib.sha1(user_text.encode("utf-8")).hexdigest()[:16]
    if state.get("last_hash") == input_hash:
        # Same user turn (e.g. tool-call continuation loop inside PreInvocation) -> skip silently
        return emit_empty()

    n = int(state.get("n", 0)) + 1
    state["n"] = n
    state["last_hash"] = input_hash
    try:
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception:
        pass

    title = ann["title"]
    formatted = "｜" in title
    if not ((n <= 3 and not formatted) or n % 8 == 0):
        return emit_empty()

    if formatted:
        rules = SHORT.replace("{title}", title).replace("{cmd}", SET_TITLE_CMD)
    else:
        rules_file = os.path.join(SCRIPT_DIR, "naming_rules.md")
        with open(rules_file, encoding="utf-8") as f:
            rules = f.read().replace("{title}", title or "（默认未命名）").replace("{cmd}", SET_TITLE_CMD)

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
