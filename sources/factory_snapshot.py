"""Use the same file selection for the working copy and its fingerprint."""

import hashlib
import os
import re
from pathlib import Path

from sources import map_checks, map_store

CODE = {".py", ".rs", ".ts", ".js", ".go", ".mjs", ".cjs", ".mts", ".cts"}
SUPPORT = {
    ".toml",
    ".lock",
    ".ini",
    ".mod",
    ".sum",
    ".cfg",
    ".json",
    ".html",
    ".css",
    ".sql",
    ".txt",
    ".yaml",
    ".yml",
    ".md",
    ".tsx",
    ".jsx",
    ".csv",
}
SKIP = {
    "node_modules",
    "target",
    "dist",
    "build",
    "venv",
    "__pycache__",
    "vendor",
    "coverage",
}
SENSITIVE = re.compile(
    r"(^|[._/-])(secrets?|credentials?|passwords?|private[-_]?key|token|auth\.json)([._/-]|$)",
    re.I,
)


class SnapshotError(OSError):
    """Safe to show in the panel. Includes only the relative path and the cause."""


def freeze(repo, dest=None, *, omitted=None, private=False):
    hashes = {}
    total = 0
    if not repo.is_dir() or repo.is_symlink():
        raise SnapshotError("Project or private copy unavailable. Start a new run.")
    for root, dirs, files in os.walk(repo, onerror=walk_error):
        folder = Path(root).relative_to(repo)
        select_folders(repo, folder, dirs, omitted, private)
        for file in files:
            path = folder / file
            name = path.as_posix()
            if skip_file(path):
                omit(name, omitted, private)
                continue
            data = read_source(repo, name)
            total += len(data)
            if total > 64 * 1024**2 or len(hashes) >= 5000:
                raise ValueError("The source snapshot exceeds 64 MiB or 5,000 files.")
            hashes[name] = hashlib.sha256(data).hexdigest()
            if dest:
                copy_file(dest / name, data)
    return map_checks.digest(
        [map_store.head(repo), map_store.branch(repo), sorted(hashes.items())]
    )


def select_folders(repo, folder, dirs, omitted, private):
    for directory in dirs.copy():
        path = folder / directory
        if skip_directory(path) or (repo / path).is_symlink():
            dirs.remove(directory)
            omit(path.as_posix() + "/", omitted, private)


def walk_error(error):
    name = Path(error.filename).name if error.filename else "folder"
    raise SnapshotError(f"Cannot read folder {name}. Check permissions.") from error


def skip_directory(path):
    if path.name in SKIP or (path.name.startswith(".") and path.name != ".codemap"):
        return True
    if path.parent == Path(".codemap"):
        return path.name not in ("tests", "checks")
    return path.parent == Path("changes") and path.name != "plans"


def skip_file(path):
    if path.name.startswith(".") or path.parent == Path("changes"):
        return True
    # A module can be needed offline even when its name prevents sending it to Claude.
    if path.suffix in CODE | {".tsx", ".jsx"}:
        return False
    return path.suffix not in SUPPORT or bool(SENSITIVE.search(path.as_posix()))


def omit(name, omitted, private):
    if private:
        raise SnapshotError(f"Unexpected file or folder in the private copy: {name}")
    if omitted is not None:
        if len(omitted) >= 5000:
            raise ValueError("More than 5,000 paths omitted. Select a smaller folder.")
        omitted.append(name)


def read_source(repo, name):
    try:
        return map_store.read_in_checkout(repo, name, 4 * 1024**2)
    except OSError as error:
        raise SnapshotError(
            f"Cannot copy {name}. Check for a link, missing permissions or a file over 4 MiB."
        ) from error


def copy_file(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as output:
        output.write(data)
    target.chmod(0o644)
