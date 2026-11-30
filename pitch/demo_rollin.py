"""Fallback for the demo's fog roll-in, if live Claude Code is too slow on stage.

  python pitch/demo_rollin.py          # add the prepared function and send the hook event
  python pitch/demo_rollin.py --undo   # take it out again

It makes the same small edit the live demo asks Claude for, then feeds the
PostToolUse event to the real hook, so the map reacts exactly as it does for
Claude. It is a prepared edit, not a live one: say so if you use it.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fogofwar import hook  # noqa: E402

FILE = ROOT / "fogofwar" / "authorship.py"
BLOCK = '''

def is_bot_account(identity: str) -> bool:
    """True when the identity belongs to a known coding agent."""
    return detect_agent(identity) is not None
'''


def main() -> None:
    text = FILE.read_text(encoding="utf-8")
    if "--undo" in sys.argv:
        if BLOCK not in text:
            print("nothing to undo")
            return
        FILE.write_text(text.replace(BLOCK, ""), encoding="utf-8")
        hook.start_rebuild(ROOT)
        print("removed is_bot_account; the map rebuilds in a few seconds")
        return
    if BLOCK in text:
        print("already added; run with --undo first")
        return
    FILE.write_text(text.rstrip("\n") + "\n" + BLOCK, encoding="utf-8")
    rec = hook.handle({"tool_name": "Edit", "cwd": str(ROOT),
                       "tool_input": {"file_path": str(FILE), "old_string": "", "new_string": BLOCK}})
    print(f"added is_bot_account to {FILE.relative_to(ROOT)}; hook recorded {rec and rec['fingerprints']} lines; "
          "fog rolls in on the open map in a few seconds")


if __name__ == "__main__":
    main()
