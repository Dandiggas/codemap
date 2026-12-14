"""Studio groups selected folders and discovers their linked Git worktrees."""
import os
from pathlib import Path

PORT = int(os.environ.get("CODEMAP_PORT", "18376"))


def changes_repos():
    paths = os.environ.get("CODEMAP_REPOS", "")
    return [Path(p).expanduser() for p in paths.split(os.pathsep) if p]


def evidence_roots():
    return []
