#!/usr/bin/env python3
"""CodeMap live map (EST-296): one touch line per file edit.

claude_hook.handle calls record() on PostToolUse for the edit tools. It finds
the repo by walking up from the edited file to a .git, reads HEAD from the git
files (no subprocess), and appends one line to
$CODEMAP_HOME/map/<project>/touches.jsonl. The Map page pulses the box
that owns the file.

Budget: 20 ms. Never raises: a broken map must not break the agent.

Run as a script it reads one hook event (JSON) on stdin and records it, so a
project-level hook can call it without the rest of claude_hook.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sources import map_store  # noqa: E402

TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def _edited_path(ev):
    inp = ev.get("tool_input") or {}
    raw = inp.get("file_path") or inp.get("notebook_path")
    if not raw:
        return None
    p = Path(str(raw)).expanduser()
    if not p.is_absolute():
        cwd = ev.get("cwd")
        if not cwd:
            return None
        p = Path(cwd) / p
    return Path(os.path.normpath(p))


def touch_for(ev, agent=None, now=None):
    """(project, touch) for an edit event, or None when the event is not an
    edit inside a git repo."""
    if ev.get("tool_name") not in TOOLS:
        return None
    path = _edited_path(ev)
    if path is None:
        return None
    repo = map_store.find_repo(path)
    if repo is None:
        return None
    try:
        rel = path.relative_to(repo).as_posix()
    except ValueError:
        return None
    touch = {"ts": time.time() if now is None else now, "session": str(ev.get("session_id") or ""),
             "repo": str(repo), "file": rel, "tool": ev["tool_name"], "head": map_store.head(repo)}
    if agent:
        touch["agent"] = agent
    return map_store.project_name(repo), touch


def record(ev, env=os.environ, agent=None):
    """Append the touch for this event. Returns the touch, or None."""
    try:
        found = touch_for(ev, agent=agent)
        if found is None:
            return None
        project, touch = found
        map_store.append_touch(project, touch, env)
        return touch
    except Exception:
        return None


def main():
    try:
        ev = json.loads(sys.stdin.read())
        if ev.get("hook_event_name", "PostToolUse") == "PostToolUse":
            record(ev, agent=os.environ.get("MAP_TOUCH_AGENT", "Claude Code"))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
