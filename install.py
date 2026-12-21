#!/usr/bin/env python3
"""Install bin-agy-title into ~/.gemini/config/plugins/bin-agy-title (idempotent).
Preserves runtime state/ and paused files on re-runs.
"""
import json
import os
import shutil

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
GEMINI_HOME = os.environ.get("GEMINI_HOME") or os.path.expanduser("~/.gemini")
DEST_DIR = os.path.join(GEMINI_HOME, "config", "plugins", "bin-agy-title")
PY_CMD = "python" if os.name == "nt" else "python3"

FILES_TO_COPY = [
    "plugin.json",
    "LICENSE",
    "README.md",
    "README.zh-CN.md",
    os.path.join("assets", "logo.svg"),
    os.path.join("scripts", "title_hook.py"),
    os.path.join("scripts", "set_title.py"),
    os.path.join("scripts", "naming_rules.md"),
]


def main() -> None:
    os.makedirs(DEST_DIR, exist_ok=True)
    for rel in FILES_TO_COPY:
        src = os.path.join(SRC_DIR, rel)
        dst = os.path.join(DEST_DIR, rel)
        if not os.path.exists(src):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    hooks_cfg = {
        "bin-agy-title": {
            "PreInvocation": [
                {
                    "type": "command",
                    "command": f"{PY_CMD} scripts/title_hook.py",
                    "timeout": 5,
                }
            ],
            "Stop": [
                {
                    "type": "command",
                    "command": f"{PY_CMD} scripts/title_hook.py --stop",
                    "timeout": 5,
                }
            ],
        }
    }
    hooks_path = os.path.join(DEST_DIR, "hooks.json")
    with open(hooks_path, "w", encoding="utf-8") as f:
        json.dump(hooks_cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Installed bin-agy-title to: {DEST_DIR}")
    print("Plugin is auto-discovered by Antigravity. Start a new conversation (or continue chatting) to use it.")


if __name__ == "__main__":
    main()
