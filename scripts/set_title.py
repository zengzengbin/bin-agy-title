#!/usr/bin/env python3
"""Update or manage Antigravity conversation titles via ConversationService.

Usage:
  python set_title.py "🧩 对象｜目标"
  python set_title.py --status
  python set_title.py --stats
  python set_title.py --pin | --unpin
  python set_title.py --pause | --resume
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.path.dirname(SCRIPT_DIR)
STATE_DIR = os.path.join(PLUGIN_DIR, "state")
INJECT_LOG_PATH = os.path.join(STATE_DIR, "inject_log.jsonl")
PAUSED_FILE = os.path.join(PLUGIN_DIR, "paused")
# "emoji subject｜goal": emoji run, one space, exactly one full-width bar with no spaces around it
TITLE_RE = re.compile(r"^[^\s\w｜]+ [^\s｜][^｜]*(?<!\s)｜(?!\s)[^｜]+$")


def print_inject_stats() -> int:
    entries = []
    if os.path.isfile(INJECT_LOG_PATH):
        with open(INJECT_LOG_PATH, encoding="utf-8", errors="ignore") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        entries.append(json.loads(ln))
                    except Exception:
                        pass
    by_kind = {}
    sessions = set()
    total_tokens = 0
    total_chars = 0
    for e in entries:
        k = e.get("kind", "unknown")
        by_kind[k] = by_kind.get(k, 0) + 1
        if e.get("cid"):
            sessions.add(e["cid"])
        total_tokens += int(e.get("tokensEst", 0))
        total_chars += int(e.get("chars", 0))
    summary = {
        "logFile": INJECT_LOG_PATH,
        "rollingCap": 200,
        "loggedInjections": len(entries),
        "uniqueSessionsInLog": len(sessions),
        "byKind": by_kind,
        "totalChars": total_chars,
        "totalTokensEst": total_tokens,
        "avgTokensPerSessionEst": round(total_tokens / len(sessions), 1) if sessions else 0,
        "recent10": entries[-10:],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def call_conversation_api(method: str, payload: dict) -> dict:
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr or not token:
        raise RuntimeError(
            "Missing ANTIGRAVITY_LS_ADDRESS or ANTIGRAVITY_CSRF_TOKEN (must run inside Antigravity shell)."
        )
    url = f"http://{addr}/product.v1.ConversationService/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": token,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sanitize_title(raw: str) -> str:
    title = raw.replace("\r", " ").replace("\n", " ").strip()
    if (title.startswith('"') and title.endswith('"')) or (title.startswith("'") and title.endswith("'")):
        title = title[1:-1].strip()
    title = title.replace('"', "").strip()
    if len(title) > 48:
        title = title[:48].rstrip()
    return title


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Antigravity conversation title helper")
    parser.add_argument("title", nargs="?", help="New title in 'emoji subject｜goal' format")
    parser.add_argument("--id", dest="cid", default="", help="Override conversation ID (defaults to current)")
    parser.add_argument("--pin", action="store_true", help="Pin current conversation title")
    parser.add_argument("--unpin", action="store_true", help="Unpin current conversation title")
    parser.add_argument("--pause", action="store_true", help="Pause automatic naming globally")
    parser.add_argument("--resume", action="store_true", help="Resume automatic naming globally")
    parser.add_argument("--status", action="store_true", help="Show current conversation naming status")
    parser.add_argument("--stats", action="store_true", help="Show rolling injection log statistics")
    parser.add_argument("--force", action="store_true", help="Allow renaming even if locally pinned or unformatted")
    args = parser.parse_args()

    os.makedirs(STATE_DIR, exist_ok=True)

    if args.stats:
        return print_inject_stats()

    if args.pause:
        open(PAUSED_FILE, "w", encoding="utf-8").close()
        print(f"paused: {PAUSED_FILE}")
        return 0

    if args.resume:
        if os.path.exists(PAUSED_FILE):
            os.remove(PAUSED_FILE)
        print("resumed")
        return 0

    cid = (args.cid or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or "").strip()
    if not cid:
        print("error: missing conversation ID (ANTIGRAVITY_CONVERSATION_ID not set)", file=sys.stderr)
        return 1

    pin_file = os.path.join(STATE_DIR, f"{cid}.pinned")
    if args.pin:
        open(pin_file, "w", encoding="utf-8").close()
        print(f"pinned: {cid}")
        return 0

    if args.unpin:
        if os.path.exists(pin_file):
            os.remove(pin_file)
        print(f"unpinned: {cid}")
        return 0

    try:
        conv = call_conversation_api("GetConversation", {"conversationId": cid})
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print("skipped: side-question (/btw) or non-top-level conversation")
            return 0
        raise
    meta = conv.get("metadata") or {}
    ann = conv.get("annotations") or {}
    state_obj = conv.get("state") or {}

    if args.status:
        local_state = {}
        sp = os.path.join(STATE_DIR, f"{cid}.json")
        if os.path.exists(sp):
            try:
                local_state = json.load(open(sp, encoding="utf-8"))
            except Exception:
                pass
        print(
            json.dumps(
                {
                    "conversationId": cid,
                    "title": ann.get("title") or "",
                    "summary": state_obj.get("summary") or "",
                    "uiPinned": bool(ann.get("pinned")),
                    "localPinned": os.path.exists(pin_file),
                    "paused": os.path.exists(PAUSED_FILE),
                    "isChildConversation": bool(meta.get("parentConversationId")),
                    "turnCount": local_state.get("n", 0),
                    "fullRuleSent": bool(local_state.get("full_sent", False)),
                    "lastReviewTurn": local_state.get("last_review", 0),
                    "injectCount": local_state.get("inject_count", 0),
                    "injectChars": local_state.get("inject_chars", 0),
                    "injectTokensEst": local_state.get("inject_tokens_est", 0),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not args.title:
        parser.print_help()
        return 1

    # Whitelist check: only top-level interactive conversations (no parent, root == self, not automation)
    root_id = (meta.get("rootConversationId") or "").strip()
    tags = meta.get("tags") or []
    if meta.get("parentConversationId") or (root_id and root_id != cid) or "automation" in tags:
        print("skipped: non-top-level or automated conversation")
        return 0

    if not args.force and (ann.get("pinned") or ann.get("archived") or os.path.exists(pin_file)):
        print("skipped: conversation is pinned or archived")
        return 0

    new_title = sanitize_title(args.title)
    if not new_title:
        print("skipped: empty title")
        return 0

    if not args.force and not TITLE_RE.match(new_title):
        print(
            f"error: invalid title format: {new_title!r} "
            "(expected 'emoji 对象｜目标': emoji + one space + subject｜goal, "
            "with exactly one '｜' and no spaces around it)",
            file=sys.stderr,
        )
        return 1

    if ann.get("title") == new_title:
        print(f"unchanged: {new_title}")
        return 0

    updated = call_conversation_api(
        "UpdateConversation",
        {"conversationId": cid, "annotations": {"title": new_title}},
    )
    final_title = (updated.get("annotations") or {}).get("title", new_title)
    print(f"updated: {final_title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
