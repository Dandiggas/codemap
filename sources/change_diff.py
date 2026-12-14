"""Read the changes to a file between two local revisions."""
import threading
import os
import re
import shutil
import subprocess
from pathlib import Path

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # git's id for "no files"
class DiffError(Exception):
    """A reason the diff cannot be opened, written for the developer to read."""


# ── git ───────────────────────────────────────────────────
def _git(repo, *args, check=True):
    git = shutil.which("git") or "/usr/bin/git"
    p = subprocess.run([git, "-C", str(repo), *args], capture_output=True, timeout=20)
    if check and p.returncode != 0:
        raise DiffError(f"git {' '.join(args[:2])} failed: {p.stderr.decode(errors='replace').strip()[:200]}")
    return p


def _commit(repo, ref):
    """Full commit id for a ref, or None if the repo does not have it."""
    p = _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    return p.stdout.decode().strip() or None


def _is_ancestor(repo, a, b):
    return _git(repo, "merge-base", "--is-ancestor", a, b, check=False).returncode == 0


def _main_branch(repo):
    p = _git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", check=False)
    name = p.stdout.decode().strip().rsplit("/", 1)[-1]
    for ref in ([name] if name else []) + ["main", "master"]:
        if _commit(repo, ref):
            return ref
    raise DiffError("could not find the main branch (main or master)")


def _parent(repo, commit):
    return _commit(repo, f"{commit}^") or EMPTY_TREE


_RANGES = {}          # (real repo, commits) -> (before, after): commit ids never change
_RANGES_LOCK = threading.Lock()
MAX_RANGES = 256


def diff_range(repo, rec):
    """(before, after) commit ids for a record. Raises DiffError.
    A range from listed commits is worked out once and kept: the Map's Files
    tab asks for one diff per file, and each used to resolve and compare
    every commit again (EST-296 review)."""
    commits = rec.get("commits") or []
    if commits:
        key = (os.path.realpath(repo), tuple(commits))
        with _RANGES_LOCK:
            hit = _RANGES.get(key)
            if hit:
                return hit
            # Parallel file requests must share the first lookup too.
            found = _range_of_commits(repo, commits)
            if len(_RANGES) >= MAX_RANGES:
                _RANGES.clear()
            _RANGES[key] = found
        return found
    return _range_of_branch(repo, rec)


def _range_of_commits(repo, commits):
    """Two git questions, not one per pair of commits (EST-296 review r3):
    newest = the one listed commit no other listed commit contains
             (merge-base --independent leaves exactly one);
    oldest = the common ancestor of them all, which must be a listed commit."""
    bad = next((c for c in commits if not isinstance(c, str) or not re.fullmatch(r"[0-9a-f]{4,40}", c)), None)
    if bad is not None:
        raise DiffError(f"commit {bad} is not a commit id")
    p = _git(repo, "rev-parse", *(f"{c}^{{commit}}" for c in commits), check=False)
    ids = p.stdout.decode().split()
    if p.returncode != 0 or len(ids) != len(commits):
        missing = next((c for c in commits if not _commit(repo, c)), commits[0])
        raise DiffError(f"commit {missing} is not in {Path(repo).name}")
    ids = list(dict.fromkeys(ids))
    tips = _git(repo, "merge-base", "--independent", *ids, check=False).stdout.decode().split()
    base = _git(repo, "merge-base", "--octopus", *ids, check=False).stdout.decode().split()
    if len(tips) != 1 or base[:1] == [] or base[0] not in ids:
        raise DiffError("the record's commits are not on one line of history")
    return _parent(repo, base[0]), tips[0]


def _range_of_branch(repo, rec):
    branch = rec.get("branch")
    if not branch:
        raise DiffError("the record names no commits and no branch")
    tip = _commit(repo, branch) or _commit(repo, f"origin/{branch}")
    if not tip:
        raise DiffError(f"branch {branch} is not in {Path(repo).name}")
    main = _main_branch(repo)
    if not _is_ancestor(repo, tip, main):
        base = _git(repo, "merge-base", main, tip).stdout.decode().strip()
        return base, tip
    # already merged: main before the merge -> the merge commit itself, so
    # work that landed on main meanwhile does not show up as part of the change
    log = _git(repo, "log", main, "--merges", "--format=%H %P").stdout.decode()
    for line in log.splitlines():
        merge, *parents = line.split()
        if tip in parents[1:]:
            return parents[0], merge
    raise DiffError(f"branch {branch} was merged without a merge commit; "
                    "list its commits in the record so the diff can be found")


def unified_diff(repo, rec, path):
    """The record's diff of one file, as unified diff text (the Map page's
    Files tab, EST-296). Same two commits as the Cursor diff; no Cursor call.
    Raises DiffError when the record cannot be diffed."""
    if not safe_rel_path(path):
        raise DiffError(f"{path} is not a path inside the repo")
    before, after = diff_range(repo, rec)
    for commit in (before, after):
        kind = _git(repo, "cat-file", "-t", f"{commit}:{path}", check=False).stdout.strip()
        if kind and kind != b"blob":
            raise DiffError(f"{path} is a directory, not one file")
    # :(literal) - git would otherwise read a[1].py or *.py as a pattern and
    # diff other files than the one the record lists
    p = _git(repo, "diff", "--no-color", "--no-ext-diff", "-M", before, after, "--", ":(literal)" + path)
    return p.stdout.decode("utf-8", errors="replace")


def safe_rel_path(path):
    """A plain repo-relative file path (the one rule: map_model.in_checkout)."""
    from sources import map_model
    return map_model.in_checkout(path)
