"""CodeMap live map (EST-296): the files the map reads and writes.

Every map file is plain JSON under the Studio storage folder, one folder per
project:

    $CODEMAP_HOME/map/<project>/claims/<TICKET>--<module>.json   one per claim
    $CODEMAP_HOME/map/<project>/touches.jsonl                    one line per edit
    $CODEMAP_HOME/map/<project>/touches.newest/<digest>.json     newest edit of one file in one checkout
    $CODEMAP_HOME/map/<project>/layout.json                      box slots and drags

Writers (scripts/map-claim.py, adapters/map_touch.py, the drag action) write
files, never HTTP: a file write cannot stall an agent when the server is down.
The server only reads, apart from layout.json.

This module also reads git facts without running git (repo root, project
name, HEAD), because the touch hook has a 20 ms budget.

Proof stamps (review r7): freeze(record) fixes the checkout that holds the
record, its file rows and each file's fingerprint before the proof runs.
The proof command runs inside that checkout and writes a receipt naming
the checkout it tested (scripts/proof-receipt.py). certify() writes
proof.verified_at and proof.tested only when the run passed, the receipt
names the same checkout, no frozen file changed, and the record still
lists the same files. It writes the frozen fingerprints, never the disk.
"""
import fcntl
import hashlib
import json
import os
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple, Optional

from sources import storage as contract

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "map-claim.schema.json"
TOUCH_ROTATE_BYTES = 2 * 1024 * 1024     # touches.jsonl is renamed touches.1.jsonl past this
TOUCH_LOCK_WAIT = 0.01                   # the hook waits this long for another hook's lock
MAX_NEWEST_BYTES = 8 * 1024              # one touches.newest entry
NEWEST_FIELDS = ("ts", "repo", "file", "agent", "session", "tool")
MAX_TESTED_BYTES = 16 * 1024 * 1024      # a bigger file has no content id and never matches proof
MAX_CLAIM_BYTES = 64 * 1024
PACKED_REFS_MAX = 256 * 1024             # read no more than this of packed-refs on an edit
MAX_WORKTREES = 64
GIT_META_MAX = 4096
MAX_LAYOUT_BYTES = 1024 * 1024
MAX_TOUCH_FILE_BYTES = 4 * TOUCH_ROTATE_BYTES


# ── the one way map files are opened ──────────────────────
def open_regular(path, flags, mode=0o644):
    """Open a file that must be a regular file (EST-296 review r3). Every map
    file goes through here: touches, the rotation lock, claims, layout and
    its lock, Git metadata. Never follows a link (O_NOFOLLOW). Never waits on
    a named pipe (O_NONBLOCK: a pipe with no reader fails at once, one with a
    reader opens at once). Anything but a regular file is closed and refused,
    so the edit hook and the server cannot stall on a damaged estate."""
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{Path(path).name} is not a regular file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_regular(path, limit):
    """The bytes of a regular file, read through open_regular, at most limit
    bytes. Raises OSError for a link, a pipe, a folder, or a bigger file."""
    return _read_fd(open_regular(path, os.O_RDONLY), limit, Path(path).name)


def open_in_checkout(repo, rel):
    """Open a repo-relative file for reading. Each folder is opened relative
    to its parent with O_NOFOLLOW, so a link at ANY hop is refused, not only
    at the last name (EST-296 review r6: a linked folder exposed the hash of
    a file outside the checkout). A folder replaced during the walk cannot
    redirect the read. Raises FileNotFoundError when a hop is missing,
    OSError for a link, a pipe, a folder or a path that leaves the repo.
    The import scanner (map_edges) reads source files through here too."""
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or ".." in parts:
        raise OSError("not a repo-relative file")
    folders = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(os.path.realpath(repo), folders)
    try:
        for name in parts[:-1]:
            child = os.open(name, folders, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{parts[-1]} is not a regular file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_in_checkout(repo, rel, limit):
    """The bytes of a repo-relative regular file, opened through
    open_in_checkout (no link at any hop), at most limit bytes."""
    return _read_fd(open_in_checkout(repo, rel), limit, Path(rel).name)


def _read_fd(fd, limit, name):
    """At most limit bytes from fd; OSError past it. Closes fd."""
    try:
        chunks, size = [], 0
        while size <= limit:
            data = os.read(fd, min(65536, limit + 1 - size))
            if not data:
                break
            chunks.append(data)
            size += len(data)
        if size > limit:
            raise OSError(f"{name} is larger than {limit} bytes")
        return b"".join(chunks)
    finally:
        os.close(fd)


def _git_text(path, limit=GIT_META_MAX):
    """Optional Git metadata: bounded regular-file reads, never a pipe or link."""
    try:
        return read_regular(path, limit).decode("utf-8")
    except (OSError, UnicodeError, ValueError):
        return ""


class ClaimError(ValueError):
    """A claim that fails the schema. .errors holds the plain reasons."""

    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


# ── git facts, no subprocess ──────────────────────────────
def _git_dir(repo):
    """The repo's git folder: .git itself, or the folder a worktree's .git file names."""
    dot = Path(repo) / ".git"
    if dot.is_dir():
        return dot
    text = _git_text(dot).strip()
    if text.startswith("gitdir:"):
        g = Path(text[len("gitdir:"):].strip())
        return g if g.is_absolute() else (Path(repo) / g).resolve()
    return None


def _common_dir(git_dir):
    """Where refs live. A worktree's git folder points at it in 'commondir'."""
    f = git_dir / "commondir"
    if f.exists():
        text = _git_text(f).strip()
        if not text:
            return None
        c = Path(text)
        return c if c.is_absolute() else (git_dir / c).resolve()
    return git_dir


def find_repo(path):
    """Walk up from a file or folder to the folder that holds .git. None if none."""
    p = Path(path)
    if not p.is_dir():
        p = p.parent
    for cand in (p, *p.parents):
        if (cand / ".git").exists():
            return cand
    return None


def project_name(repo):
    """The repo's name. For a git worktree, the main checkout's folder name, so
    codemap-studio maps to codemap. A folder that is not a
    git repo is named after itself."""
    repo = Path(repo)
    try:
        g = _git_dir(repo)
        if g is not None:
            common = _common_dir(g)
            if common is not None and common.name == ".git":
                return common.parent.name
    except OSError:
        pass
    return repo.name


def head(repo):
    """The commit HEAD points at, read from the files, or '' if it cannot be read."""
    try:
        g = _git_dir(repo)
        if g is None:
            return ""
        text = _git_text(g / "HEAD").strip()
        if not text.startswith("ref:"):
            return text if _is_sha(text) else ""
        ref = text[4:].strip()
        if not ref.startswith("refs/") or any(p in ("", ".", "..") for p in ref.split("/")):
            return ""
        common = _common_dir(g)
        if common is None:
            return ""
        for base in (g, common):
            f = base / ref
            if f.exists():
                sha = _git_text(f).strip()
                return sha if _is_sha(sha) else ""
        return _packed_ref(common / "packed-refs", ref)
    except OSError:
        pass
    return ""


def branch(repo):
    """The branch HEAD points at (refs/heads/<name>, read from the files like
    head()), or '' when HEAD is detached or cannot be read."""
    try:
        g = _git_dir(repo)
        if g is None:
            return ""
        text = _git_text(g / "HEAD").strip()
    except OSError:
        return ""
    if not text.startswith("ref: refs/heads/"):
        return ""
    name = text[len("ref: refs/heads/"):].strip()
    return "" if not name or any(p in ("", ".", "..") for p in name.split("/")) else name


def _packed_ref(packed, ref):
    """The commit a ref has in packed-refs, or ''. A repo with many tags or
    remote branches has a large packed-refs file, and the touch hook has a
    20 ms budget: past PACKED_REFS_MAX bytes the optional commit id is left
    out instead of reading and splitting the whole file on every edit."""
    data = _git_text(packed, PACKED_REFS_MAX).encode()
    want = b" " + ref.encode() + b"\n"
    at = (data if data.endswith(b"\n") else data + b"\n").find(want)
    if at < 0:
        return ""
    start = data.rfind(b"\n", 0, at) + 1
    sha = data[start:at].decode(errors="replace")
    return sha if _is_sha(sha) else ""


def checkouts(repo):
    """Every checkout that shares this repo's git store, resolved: the main
    checkout, then each linked worktree (git worktree add) that still exists
    and whose .git file points back at its entry. Read from the files, no
    git command. A worktree of codemap is the same project, so the map
    reads its touches and change records too (EST-296 review: the dashboard
    is configured for the main checkout, agents edit in worktrees)."""
    out = []
    try:
        g = _git_dir(Path(repo).expanduser())
        if g is None:
            return out
        common = _common_dir(g)
        if common is None:
            return out
        common = common.resolve()
        if common.name == ".git" and (common.parent / ".git").is_dir():
            out.append(common.parent)
        wt = common / "worktrees"
        entries = sorted(wt.iterdir())[:MAX_WORKTREES] if wt.is_dir() else []
        for entry in entries:
            try:
                text = _git_text(entry / "gitdir").strip()
                if not text:
                    continue
                dotgit = Path(text)
                if not dotgit.is_absolute():
                    dotgit = entry / dotgit
                checkout = dotgit.parent
                back = _git_dir(checkout)
                if back is not None and back.resolve() == entry.resolve():
                    out.append(checkout.resolve())
            except OSError:
                continue
    except OSError:
        return out
    return out


def _is_sha(s):
    return 7 <= len(s) <= 40 and all(c in "0123456789abcdef" for c in s)


# ── folders ───────────────────────────────────────────────
def map_root(env=os.environ):
    return contract.root(env) / "map"


def project_dir(project, env=os.environ):
    return map_root(env) / contract._slug(project)


def claims_dir(project, env=os.environ):
    return project_dir(project, env) / "claims"


def touches_path(project, env=os.environ):
    return project_dir(project, env) / "touches.jsonl"


def layout_path(project, env=os.environ):
    return project_dir(project, env) / "layout.json"


def module_slug(module):
    return contract._slug(str(module).strip("/").replace("/", "__"))


def claim_path(project, ticket, module, env=os.environ):
    """<TICKET>--<module slug>--<digest>.json. The slug alone is lossy
    (src/x.py and src/x_py share one, and it is cut at 120 characters), so a
    digest of the full module name keeps two claims from replacing each other."""
    module = str(module).strip("/")
    digest = hashlib.sha1(module.encode()).hexdigest()[:10]
    return claims_dir(project, env) / f"{contract._slug(ticket)}--{module_slug(module)[:80]}--{digest}.json"


def _legacy_claim_path(project, ticket, module, env=os.environ):
    """The name claims had before the digest (first EST-296 build)."""
    return claims_dir(project, env) / f"{contract._slug(ticket)}--{module_slug(module)}.json"


# ── claims ────────────────────────────────────────────────
def _schema():
    from sources import changes          # lazy: the touch hook never needs it
    schema = json.loads(SCHEMA_PATH.read_text())
    changes.check_schema(schema)
    return schema


def check_claim(claim):
    """Plain error strings; an empty list means the claim is valid."""
    from sources import changes
    errs = changes.validate(claim, _schema(), at="claim")
    if not errs and ".." in str(claim["module"]).split("/"):
        errs.append("claim.module: must stay inside the repo")
    return errs


def write_claim(claim, env=os.environ):
    """Check the claim, then write it atomically. Returns the path.
    Raises ClaimError, and writes nothing, if the claim is invalid."""
    errs = check_claim(claim)
    if errs:
        raise ClaimError(errs)
    path = claim_path(claim["project"], claim["ticket"], claim["module"], env)
    path.parent.mkdir(parents=True, exist_ok=True)
    contract._atomic_write(path, claim)
    # a claim written under the old name for this exact ticket and module is
    # replaced, so a re-claim does not leave two files for one box
    old = _legacy_claim_path(claim["project"], claim["ticket"], claim["module"], env)
    try:
        prev = json.loads(old.read_text(encoding="utf-8")) if old.is_file() and not old.is_symlink() else None
        if isinstance(prev, dict) and (prev.get("ticket"), prev.get("module")) == (claim["ticket"], claim["module"]):
            old.unlink()
    except (OSError, ValueError):
        pass
    return path


def read_claims(project, env=os.environ):
    """(claims, invalid). A bad file goes in invalid as {file, errors}; it never
    stops the other claims from showing."""
    folder = claims_dir(project, env)
    claims, invalid = [], []
    if not folder.is_dir():
        return claims, invalid
    for p in sorted(folder.glob("*.json")):
        try:
            if p.lstat().st_size > MAX_CLAIM_BYTES:
                invalid.append({"file": p.name, "errors": ["file is too large to be a claim"]})
                continue
            data = json.loads(read_regular(p, MAX_CLAIM_BYTES).decode("utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            invalid.append({"file": p.name, "errors": [f"could not read the file: {e}"]})
            continue
        except ValueError as e:
            invalid.append({"file": p.name, "errors": [f"not valid JSON: {e}"]})
            continue
        errs = check_claim(data) if isinstance(data, dict) else ["claim: should be object"]
        if errs:
            invalid.append({"file": p.name, "errors": errs})
        else:
            claims.append(data)
    # one claim per ticket and module: the newest wins (an old-name file and
    # a new-name file for the same claim count once)
    newest = {}
    for c in claims:
        key = (c["ticket"], c["module"].strip("/"))
        if key not in newest or c["claimed_at"] >= newest[key]["claimed_at"]:
            newest[key] = c
    claims = sorted(newest.values(), key=lambda c: c["claimed_at"])
    return claims, invalid


# ── touches ───────────────────────────────────────────────
def newest_dir(project, env=os.environ):
    """touches.newest/: one small file per (checkout, file) with that file's
    newest touch."""
    return project_dir(project, env) / "touches.newest"


def _newest_key(touch):
    return f"{touch.get('repo', '')}\0{touch.get('file', '')}"


def newest_entry(project, touch, env=os.environ):
    """The touches.newest file for this touch's (checkout, file)."""
    return newest_dir(project, env) / (hashlib.sha1(_newest_key(touch).encode()).hexdigest() + ".json")


def append_touch(project, touch, env=os.environ):
    """Add one line to touches.jsonl, and keep the newest-touch ledger.

    The line: one write() of one short line, opened in append mode, so two
    sessions writing at once never interleave a line.

    Rotation, under the lock file (touches.lock): past TOUCH_ROTATE_BYTES,
    touches.jsonl becomes touches.1.jsonl. The size is checked again once
    the lock is held, so two hooks that both saw a full log rotate once.
    A second rotation drops the oldest log for good: the log is activity
    history, and it is bounded.

    The ledger (touches.newest/) keeps each (checkout, file)'s newest touch
    for good, so an "edited since proof" warning never goes away because of
    rotation (review r4) or edits to other files (review r5). Two kinds of
    entry:
      <digest>.json         the main entry. Only a hook that holds the lock
                            writes it: read, keep the larger ts, replace.
      <digest>.side.<id>.json  one per hook that did NOT get the lock in
                            TOUCH_LOCK_WAIT. It is a new file, so it never
                            replaces anything (review r6: a hook without the
                            lock replaced a newer main entry with an older
                            touch). The next hook that holds the lock folds
                            each side entry into its main entry by the
                            larger ts, then deletes it.
    A reader takes the largest ts over both kinds, so no order of hooks can
    lose the newest edit. Each entry is written whole (temp file, rename).

    Every file is opened through open_regular, so a link or a named pipe in
    the estate cannot stall the hook."""
    path = touches_path(project, env)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = _lock(path.with_name("touches.lock"))
    try:
        try:
            if lock is not None:
                _rotate_if_full(path)
                _fold_side_entries(project, env)
                _merge_main(project, touch, env)
            else:
                _write_side(project, touch, env)
        except (OSError, ValueError, TypeError):
            pass                                 # the line below still lands
        line = json.dumps(touch, separators=(",", ":")) + "\n"
        fd = open_regular(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)
    finally:
        if lock is not None:
            fcntl.flock(lock, fcntl.LOCK_UN)
            os.close(lock)
    return path


def _lock(path):
    """An exclusive lock on path, as an open fd, or None after TOUCH_LOCK_WAIT.
    None too when the lock file cannot be opened (a link or a pipe in its
    place): the touch line must still land."""
    try:
        fd = open_regular(path, os.O_WRONLY | os.O_CREAT)
    except OSError:
        return None
    deadline = time.monotonic() + TOUCH_LOCK_WAIT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(0.001)


def _rotate_if_full(path):
    """Rename a full touches.jsonl to touches.1.jsonl. Call with the lock held."""
    try:
        if os.lstat(path).st_size < TOUCH_ROTATE_BYTES:
            return False
        os.replace(path, path.with_name("touches.1.jsonl"))
        return True
    except FileNotFoundError:
        return False


def _good_touch(t):
    return isinstance(t, dict) and isinstance(t.get("ts"), (int, float)) and bool(t.get("file"))


def _read_entry(path):
    try:
        t = json.loads(read_regular(path, MAX_NEWEST_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return None
    return t if _good_touch(t) else None


def read_newest(project, env=os.environ):
    """Every ledger entry, as a list of touches; [] when the folder is missing.
    Side entries are read before main entries: a fold writes the main entry
    before it deletes the side entry, so a reader that finds a side entry
    gone reads a main entry that already holds its ts."""
    folder = newest_dir(project, env)
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            return []
        names = [n for n in os.listdir(folder) if n.endswith(".json")]
    except OSError:
        return []
    names.sort(key=lambda n: (".side." not in n, n))
    return [t for t in (_read_entry(folder / n) for n in names) if t is not None]


def _ledger_folder(project, env):
    folder = newest_dir(project, env)
    folder.mkdir(exist_ok=True)
    if not stat.S_ISDIR(os.lstat(folder).st_mode):   # a link in its place: write nothing
        raise OSError("touches.newest is not a folder")
    return folder


def _write_entry(path, touch):
    data = json.dumps({k: touch[k] for k in NEWEST_FIELDS if k in touch}, separators=(",", ":")).encode()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    fd = open_regular(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def _merge_main(project, touch, env):
    """Lock held: the main entry keeps the larger of its ts and touch's."""
    _ledger_folder(project, env)
    path = newest_entry(project, touch, env)
    old = _read_entry(path)
    if old is not None and old["ts"] >= touch["ts"]:
        return
    _write_entry(path, touch)


def _write_side(project, touch, env):
    """No lock: a new side entry that replaces nothing."""
    _ledger_folder(project, env)
    main = newest_entry(project, touch, env)
    side = main.with_name(f"{main.stem}.side.{os.getpid()}-{time.time_ns()}-{os.urandom(4).hex()}.json")
    _write_entry(side, touch)


def _fold_side_entries(project, env, limit=64):
    """Lock held: merge up to limit side entries into their main entries,
    then delete each one. A crash between the two leaves a side entry that
    a reader still counts, and the next fold merges again: no loss."""
    folder = newest_dir(project, env)
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            return
        sides = sorted(n for n in os.listdir(folder) if ".side." in n and n.endswith(".json"))[:limit]
    except OSError:
        return
    for name in sides:
        t = _read_entry(folder / name)
        if t is not None:
            _merge_main(project, t, env)
        try:
            os.unlink(folder / name)
        except OSError:
            pass


# ── proof binding (EST-296 review r7) ─────────────────────
# freeze -> run -> certify. One ProofRun freezes the checkout, the file list
# and each file's fingerprint before the proof command runs. The command
# runs inside that checkout and hands back a receipt naming the checkout it
# tested. certify is the only writer of proof.verified_at and proof.tested,
# and it writes the frozen fingerprints, never the bytes on disk at stamp time.
class Fingerprint(NamedTuple):
    content: str      # map_model.content_id: sha256 hex, 'absent' for no file, '' for unreadable
    size: int         # -1 when absent or unreadable
    mtime_ns: int     # -1 when absent or unreadable


class ProofRun(NamedTuple):           # everything frozen before the command runs
    checkout: Path                    # resolved folder that holds changes/
    record: str                       # "changes/<name>.json", repo-relative
    files: tuple                      # eligible file rows, sorted, own record excluded
    before: dict                      # path -> Fingerprint taken before the run
    started: datetime                 # UTC; becomes proof.verified_at
    commit: str = ""                  # HEAD before the run; becomes proof.at_commit (review 3)


class RunResult(NamedTuple):
    exit_code: int
    tested_in: Optional[Path]         # the checkout the run says it tested; None = it did not say


class ProofRefused(ValueError):
    """Nothing was stamped. .exit_code is the command's exit code, or 1."""

    def __init__(self, reason, exit_code=1):
        super().__init__(reason)
        self.exit_code = exit_code


def eligible_files(record, own):
    """The file rows a proof run tests: map_model.eligible_files, the one
    list builder. freeze(), certify() and map rule 5 all use it, so all
    three see the same rule (the record's own file is left out)."""
    from sources import map_model          # lazy: the touch hook never needs it
    return map_model.eligible_files(record, own)


def fingerprint_now(checkout, paths):
    """{path: Fingerprint} for repo-relative paths in one checkout, as the
    files are now. Read through open_in_checkout: a link at any hop, a pipe,
    a folder, or a file past MAX_TESTED_BYTES gets Fingerprint('', -1, -1),
    which never matches proof. A missing file is Fingerprint('absent', -1, -1).
    Size and mtime come from fstat on the same open file as the bytes."""
    from sources import map_model
    out = {}
    for p in paths:
        try:
            fd = open_in_checkout(checkout, p)
        except FileNotFoundError:
            out[p] = Fingerprint(map_model.content_id(None), -1, -1)
            continue
        except OSError:
            out[p] = Fingerprint("", -1, -1)
            continue
        try:
            st = os.fstat(fd)
        except OSError:
            os.close(fd)
            out[p] = Fingerprint("", -1, -1)
            continue
        try:
            data = _read_fd(fd, MAX_TESTED_BYTES, p)
        except OSError:
            out[p] = Fingerprint("", -1, -1)
            continue
        out[p] = Fingerprint(map_model.content_id(data), st.st_size, st.st_mtime_ns)
    return out


def content_now(checkout, paths):
    """{path: content id} for repo-relative paths in one checkout, as the
    files are now (map_model.content_id: sha256 of the bytes, or 'absent';
    '' when unreadable, which never matches proof). The map compares these
    ids with proof.tested (map_model rule 4)."""
    return {p: fp.content for p, fp in fingerprint_now(checkout, paths).items()}


def freeze(record_path):
    """Freeze one proof run before its command starts: the checkout that
    holds the record, the record's eligible file rows, and each file's
    fingerprint. Raises ValueError when the record is not in a changes/
    folder, or when a listed file cannot be read (a link, a pipe, too large)."""
    path = Path(record_path).resolve()
    if path.parent.name != "changes":
        raise ValueError(f"{path} is not in a changes/ folder")
    checkout = path.parent.parent
    record = json.loads(path.read_text(encoding="utf-8"))
    own = f"changes/{path.name}"
    files = eligible_files(record, own)
    before = fingerprint_now(checkout, files)
    unreadable = [p for p in files if before[p].content == ""]
    if unreadable:
        raise ValueError(f"cannot read the bytes of {', '.join(unreadable)} (a link, a pipe, or too large)")
    return ProofRun(checkout, own, files, before, datetime.now(timezone.utc), head(checkout))


def certify(run, result, when=None):
    """The only writer of proof.verified_at and proof.tested. In this order:
    1. the command exited non-zero: refuse with its exit code;
    2. the run did not name the checkout it tested, or named another one: refuse;
    3. a frozen file's content, size or mtime changed while it ran: refuse;
    3b. HEAD moved while it ran (a commit, a checkout): refuse, so
       proof.at_commit is the commit the run started on (review 3);
    4. under the record lock (change_state.rewrite_record, the same lock as
       the Reviewed button), the record's eligible file list must equal the
       frozen one, or refuse; then write the two proof fields from the
       frozen fingerprints. A raise inside the lock writes nothing, and a
       Reviewed click during the run survives (review r6).
    Returns the record. Raises ProofRefused (nothing stamped) or ValueError
    (the record could not be written)."""
    from sources import change_state
    if result.exit_code != 0:
        raise ProofRefused(f"the proof command exited {result.exit_code}; nothing stamped", result.exit_code)
    if result.tested_in is None:
        raise ProofRefused("the proof run did not say which checkout it tested")
    tested_in = Path(result.tested_in).resolve()
    if tested_in != run.checkout:
        raise ProofRefused(f"the proof run tested {tested_in}, the record is in {run.checkout}")
    after = fingerprint_now(run.checkout, run.files)
    moved = [p for p in run.files if after[p] != run.before[p]]
    if moved:
        raise ProofRefused(f"{', '.join(moved)} changed while the proof ran; run it again")
    now_at = head(run.checkout)
    if now_at != run.commit:                 # a commit during the run never gets its credit (review 3)
        raise ProofRefused(f"HEAD moved from {run.commit[:7] or 'none'} to {now_at[:7] or 'none'} "
                           "while the proof ran; run it again")

    def change(record):
        now = eligible_files(record, run.record)
        if now != run.files:
            added = sorted(set(now) - set(run.files))
            removed = sorted(set(run.files) - set(now))
            raise ProofRefused("the record's file list changed during the run "
                               f"(added: {', '.join(added) or 'none'}, removed: {', '.join(removed) or 'none'}); run it again")
        proof = record.setdefault("proof", {})
        proof["verified_at"] = (when or run.started).isoformat(timespec="milliseconds")
        proof["tested"] = [{"path": p, "sha256": run.before[p].content} for p in run.files]
        at = run.commit[:7]
        if at:
            proof["at_commit"] = at              # the Map's "Proven at" (CodeMap hybrid, D9)
        else:
            proof.pop("at_commit", None)

    out = change_state.rewrite_record(run.checkout / run.record, change)
    if "ok" in out:
        raise ValueError(out["error"])
    return out


def prove(record_path, run, when=None):
    """Freeze, run, certify (EST-296 review r7). run receives the checkout
    and must return a RunResult. There is no other way in: no function
    accepts hashes from a caller. Returns the stamped record; raises
    ProofRefused when nothing was stamped."""
    frozen = freeze(record_path)
    result = run(frozen.checkout)
    return certify(frozen, result, when)


def read_touches(project, env=os.environ):
    """Every touch, oldest first: the rotated file, then the current one,
    then each ledger entry newer than what the logs hold for its file.
    A torn or bad line is skipped."""
    out = []
    cur = touches_path(project, env)
    for p in (cur.with_name("touches.1.jsonl"), cur):
        try:
            text = read_regular(p, MAX_TOUCH_FILE_BYTES).decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                t = json.loads(line)
            except ValueError:
                continue
            if _good_touch(t):
                out.append(t)
    newest = {}
    for t in out:
        k = _newest_key(t)
        newest[k] = max(newest.get(k, t["ts"]), t["ts"])
    for t in read_newest(project, env):
        if t["ts"] > newest.get(_newest_key(t), float("-inf")):
            out.append(t)
    out.sort(key=lambda t: t["ts"])
    return out


# ── layout ────────────────────────────────────────────────
def empty_layout():
    return {"schema": 1, "lanes": [], "slots": {}, "plans": {}}


def _plan_slots(raw):
    """layout["plans"] as {ticket: {step id: slot dict}}; anything malformed
    is dropped, the rest kept (EST-296 plan-first)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for ticket, steps in raw.items():
        if not isinstance(ticket, str) or not isinstance(steps, dict):
            continue
        good = {k: v for k, v in steps.items() if isinstance(k, str) and isinstance(v, dict)}
        if good:
            out[ticket] = good
    return out


def read_layout(project, env=os.environ):
    try:
        data = json.loads(read_regular(layout_path(project, env), MAX_LAYOUT_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("slots"), dict) or not isinstance(data.get("lanes"), list):
        return empty_layout()
    if "plans" in data:                  # optional: a layout from before plan-first has none
        data["plans"] = _plan_slots(data["plans"])
    return data


def write_layout(project, layout, env=os.environ):
    path = layout_path(project, env)
    path.parent.mkdir(parents=True, exist_ok=True)
    contract._atomic_write(path, layout)
    return path


def new_claim(repo, ticket, module, feature="", title="", agent="", relations=(), now=None):
    """The claim dict for a module in a repo, with project and head read from git."""
    repo = Path(repo).expanduser().resolve()
    claim = {"schema": 1, "project": project_name(repo), "repo": str(repo), "ticket": ticket,
             "module": str(module).strip().strip("/"), "claimed_at": time.time() if now is None else now}
    for k, v in (("title", title), ("feature", feature), ("agent", agent), ("head", head(repo))):
        if v:
            claim[k] = v
    if relations:
        claim["relations"] = list(relations)
    return claim
