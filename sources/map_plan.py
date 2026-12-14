"""CodeMap plan-first (EST-296): the developer's change drawing as the map.

A plan is one JSON file per ticket, changes/plans/<TICKET>.json, in the repo
next to the change record it becomes (schema/map-plan.schema.json). It holds
numbered steps, the hops between them, the legend and THE CHANGES list.
scripts/map-plan.py writes it, from the developer's Excalidraw drawing or from a
codemap-plan block in the planner's markdown.

Each step lights up from the same facts the module map uses, through the
same functions (map_model). Only a step that lists files can light up: a
touch reaches a step through a file path.

    planned   no edit on the step's files since the plan was written
    building  an edit on them after written_at, no record lists them yet
    built     the ticket's newest record lists one of them
    tested    that record lists proof
    done      that record passed review, and no edit is outside its proof

built, tested and done come from map_model.ticket_view, so the five proof
rules apply to a step exactly as to a box. Nothing here can clear a warning.
"""
import contextlib
import fcntl
import json
import os
import re
import secrets
import stat
import tempfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from sources import map_model, map_store

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "map-plan.schema.json"
MAX_PLAN_BYTES = 256 * 1024
MAX_PLANS = 30
MAX_STEP_TOUCHES = 20
MAX_FOLDER_EDITED = 200  # edited files per listed folder in the snapshot, newest first; the drawer asks for older ones
MAX_FOLDER_FETCH = 2000  # edited files one /api/map/edited answer lists
LADDER = ("planned", "building", "built", "tested", "done")
# legend colour -> Excalidraw pastel fill
FILLS = {"blue": "#a5d8ff", "purple": "#d0bfff", "grey": "#e9ecef", "green": "#b2f2bb",
         "yellow": "#ffec99", "red": "#ffc9c9"}
_SCHEMA = None


def _schema():
    global _SCHEMA
    if _SCHEMA is None:
        from sources import changes
        schema = json.loads(SCHEMA_PATH.read_text())
        changes.check_schema(schema)
        _SCHEMA = schema
    return _SCHEMA


# ── check ─────────────────────────────────────────────────
def check(plan):
    """Plain error strings; an empty list means the plan is valid. The schema
    first, then what its keywords cannot say: unique ids, references between
    steps, hops, the legend and the changes list, number ranges, file rows."""
    from sources import changes
    errs = changes.validate(plan, _schema(), at="plan")
    if errs:
        return errs
    if parse_written_at(plan.get("written_at")) is None:   # the pattern passes 2026-02-31, +25:00 or +01:60
        errs.append(f"plan.written_at: {plan['written_at']!r} is not a real date and time with a time zone")
    version = (plan.get("source") or {}).get("version")
    if version is not None and version < 1:
        errs.append(f"plan.source.version: {version} is not a version (1 or more)")
    committed = (plan.get("source") or {}).get("committed_at")
    if committed is not None and parse_written_at(committed) is None:
        errs.append(f"plan.source.committed_at: {committed!r} is not a real date and time with a time zone")
    runs = [r["id"] for r in plan["legend"]["runs"]]
    for rid in sorted({r for r in runs if runs.count(r) > 1}):   # one id draws one swatch (review r5, LOW 2)
        errs.append(f"plan.legend.runs: duplicate run id {rid!r}")
    runs = set(runs)
    numbers = [c["n"] for c in plan["changes"]]
    if len(set(numbers)) != len(numbers):
        errs.append("plan.changes: duplicate change number")
    ids, main = set(), set()
    for i, s in enumerate(plan["steps"]):
        at = f"plan.steps[{i}]"
        if s["id"] in ids:
            errs.append(f"{at}.id: duplicate step id {s['id']!r}")
        ids.add(s["id"])
        if s["n"] is not None:
            main.add(s["id"])
    for i, s in enumerate(plan["steps"]):
        at = f"plan.steps[{i}]"
        if s["n"] is not None:
            if not 1 <= s["n"] <= 99:
                errs.append(f"{at}.n: a main step is numbered 1 to 99")
            if s["under"] is not None:
                errs.append(f"{at}.under: a main step (with n) has under: null")
        elif s["under"] not in main:
            errs.append(f"{at}.under: a side step (n: null) sits under a main step id, got {s['under']!r}")
        if s["runs"] not in runs:
            errs.append(f"{at}.runs: {s['runs']!r} is not a legend run")
        for n in s["changes"]:
            if n not in numbers:
                errs.append(f"{at}.changes: change {n} is not in the changes list")
        for f in s["files"]:
            if not map_model.in_checkout(f.rstrip("/")):
                errs.append(f"{at}.files: {f!r} is not a path inside the checkout")
        drift = s.get("drift")
        if drift:
            if drift.get("file") is not None and not map_model.in_checkout(drift["file"]):
                errs.append(f"{at}.drift.file: {drift['file']!r} is not a path inside the checkout")
            if parse_written_at(drift.get("at")) is None:
                errs.append(f"{at}.drift.at: {drift.get('at')!r} is not a real date and time with a time zone")
    pairs = set()
    for i, h in enumerate(plan["hops"]):
        for end in ("from", "to"):
            if h[end] not in ids:
                errs.append(f"plan.hops[{i}].{end}: unknown step {h[end]!r}")
        if (h["from"], h["to"]) in pairs:
            errs.append(f"plan.hops[{i}]: at most one hop from {h['from']} to {h['to']}")
        pairs.add((h["from"], h["to"]))
    return errs


def warnings(plan):
    """Things check() allows that a plan should still fix: a changed step with
    no files (it can never light up), a change with no 'Who benefits'."""
    out = [f"step {s['id']!r} carries change {', '.join(map(str, s['changes']))} but lists no files: "
           f"it stays planned (scripts/map-plan.py files ...)"
           for s in plan["steps"] if s["changes"] and not s["files"]]
    out += [f"change {c['n']} has no 'Who benefits'" for c in plan["changes"] if not c["benefit"]]
    out += [f"step {s['id']!r} notes a drift but lists no files: the drift cannot point at its code"
            for s in plan["steps"] if s.get("drift") and not s["files"]]
    return out


# ── ownership ─────────────────────────────────────────────
def owns(listed, path):
    """True if a file a step lists owns a path: the path itself, or a file
    under it when it is a folder (slash-delimited). Unlike map_model.owns
    (module names), 'a.py' never owns 'a.py.bak' or 'a.py-old': this rule
    decides which files /api/map/source may serve, so it is exact
    (EST-296 plan-first review r1)."""
    listed, path = str(listed).strip("/"), str(path).strip("/")
    return bool(listed) and (path == listed or path.startswith(listed + "/"))


# ── files ─────────────────────────────────────────────────
PLANS_REL = ("changes", "plans")


def plans_dir(checkout):
    return Path(checkout).joinpath(*PLANS_REL)


def plan_names(checkout):
    """The plan file names in a checkout's changes/plans, or [] when either
    folder is missing or is a link (a linked folder could hand the server a
    plan from outside the checkout, and a plan decides which files the
    source endpoint serves)."""
    here = Path(checkout)
    for depth in range(1, len(PLANS_REL) + 1):
        try:
            st = here.joinpath(*PLANS_REL[:depth]).lstat()
        except OSError:
            return []
        if not stat.S_ISDIR(st.st_mode):
            return []
    try:
        return sorted(p.name for p in plans_dir(checkout).iterdir()
                      if p.suffix == ".json" and not p.name.startswith("."))
    except OSError:
        return []


_OFFSET = re.compile(r"[+-][0-9]{2}:([0-9]{2})$")


def parse_written_at(raw):
    """written_at as epoch seconds, or None when it is not a string, has no
    time zone, or is not a real date and time. None, not 0: the Unix epoch
    is a real time (review r2 on plan-first, LOW 1). The offset minutes are
    checked here because the parser turns +01:60 into +02:00."""
    if not isinstance(raw, str):
        return None
    m = _OFFSET.search(raw)
    if m and int(m.group(1)) > 59:
        return None
    try:
        when = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return when.timestamp() if when.tzinfo else None


def written_at(plan):
    """written_at as epoch seconds, or 0 when it cannot be read: the sort key
    and the planned cut. check() refuses an unreadable one (parse_written_at)."""
    when = parse_written_at(plan.get("written_at"))
    return 0.0 if when is None else when


def read(path, repo=None):
    """(plan, errors) for one plan file. Regular files only, capped; the file
    name must be <ticket>.json. Never raises for a bad file. With repo, path
    is read relative to that checkout and a link at ANY folder on the way is
    refused (map_store.open_in_checkout); the loader and the source endpoint
    always pass it. Without repo (the CLI, on a path the developer typed) only the last
    name must not be a link."""
    path = Path(path)
    try:
        if repo is None:
            raw = map_store.read_regular(path, MAX_PLAN_BYTES)
        else:
            rel = path.relative_to(repo) if path.is_absolute() else path
            raw = map_store.read_in_checkout(repo, str(rel), MAX_PLAN_BYTES)
    except OSError as e:
        return None, [f"could not read the file: {e}"]
    return parse(raw, path.name)


def parse(raw, name):
    """(plan, errors) for the bytes of a plan file called name."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError, RecursionError) as e:
        return None, [f"not JSON: {e}"]
    if not isinstance(data, dict):
        return None, ["plan: should be object"]
    errs = check(data)
    if not errs and name != f"{data['ticket']}.json":
        errs = [f"the file name must be {data['ticket']}.json"]
    return (None, errs) if errs else (data, [])


class TooLarge(ValueError):
    """The encoded plan is over the reader's cap; nothing was written."""


def encode(data):
    """The exact bytes write() puts on disk."""
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write(path, data, limit=None):
    """Write a plan (or a drawing) atomically: a temp file in the same folder,
    then replace, the way sources.storage._atomic_write writes claims.
    Indented, so the plan reads as a diff in the PR. With limit, the encoded
    bytes are measured first and TooLarge is raised before anything is
    written, so a plan the map would refuse never replaces one it reads."""
    blob = encode(data)
    if limit is not None and len(blob) > limit:
        raise TooLarge(f"the plan is {len(blob)} bytes; the map reads at most {limit}")
    return write_bytes(path, blob)


def write_bytes(path, blob):
    """write()'s temp-file-then-replace, for bytes already encoded."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        os.chmod(tmp, 0o644)              # a normal repo file, not mkstemp's private 0600
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


class PlanFolder:
    """One folder the CLI writes plans and drawings into, opened as a file
    descriptor. base is opened as given (the checkout the developer named); each name
    in rel is opened relative to its parent with O_NOFOLLOW, so a linked
    changes or changes/plans folder can never send a write outside the
    checkout (review r2 on plan-first, MEDIUM 4; the reader refuses the same
    links, plan_names). Every read, write, rename and delete is relative to
    that descriptor. create=True makes the missing folders, also relative.
    Raises OSError (ELOOP for a link) when a folder cannot be opened."""

    _DIR = os.O_RDONLY | os.O_DIRECTORY

    def __init__(self, base, rel=(), create=False):
        self.path = Path(base).joinpath(*rel)
        fd = os.open(str(base), self._DIR)
        try:
            for name in rel:
                try:
                    child = os.open(name, self._DIR | os.O_NOFOLLOW, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise
                    try:
                        os.mkdir(name, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass
                    child = os.open(name, self._DIR | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def stat(self, name):
        """os.stat of name in the folder, not following a link; None if missing."""
        try:
            return os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            return None

    def exists(self, name):
        return self.stat(name) is not None

    def read(self, name, limit):
        """The bytes of a regular file in the folder (no link), at most limit."""
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(f"{name} is not a regular file")
        except BaseException:
            os.close(fd)
            raise
        return map_store._read_fd(fd, limit, name)

    def temp(self, blob, suffix=""):
        """A new temp file in the folder holding blob (0644); its name."""
        while True:
            name = f".tmp-{secrets.token_hex(6)}{suffix}"
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=self.fd)
                break
            except FileExistsError:
                continue
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(blob)
                os.fchmod(f.fileno(), 0o644)     # a normal repo file, whatever the umask
        except BaseException:
            self.unlink(name)
            raise
        return name

    def rename(self, src, dst):
        os.replace(src, dst, src_dir_fd=self.fd, dst_dir_fd=self.fd)

    def unlink(self, name):
        try:
            os.unlink(name, dir_fd=self.fd)
        except FileNotFoundError:
            pass

    def write(self, name, blob):
        """blob into name: a temp file in the same folder, then replace."""
        tmp = self.temp(blob, Path(name).suffix)
        try:
            self.rename(tmp, name)
        except BaseException:
            self.unlink(tmp)
            raise
        return self.path / name

    @contextlib.contextmanager
    def lock(self):
        """An exclusive lock on this plans folder, held across read, change
        and replace (review r2 on plan-first, MEDIUM 3). The lock is flock on
        a new descriptor of the folder itself, so every writer of this folder
        meets the same lock whatever its TMPDIR, cwd or spelling of the path
        (review r3, MEDIUM 1: a lock file under TMPDIR let two writers with
        different TMPDIR values both run). It makes no file, so git status
        stays clean. One lock covers every plan in the folder; a write takes
        milliseconds, so the wait is short."""
        fd = os.open(".", self._DIR, dir_fd=self.fd)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)                     # closing drops the lock


def folder_of(path, create=False):
    """(PlanFolder, file name) for a plan path. A path of the form
    <checkout>/changes/plans/<name> opens changes and plans with link
    checks under the checkout; any other path (a scratch plan the map never
    reads) opens its own folder as given."""
    p = Path(path).expanduser().absolute()
    if p.parent.name == PLANS_REL[1] and p.parent.parent.name == PLANS_REL[0]:
        return PlanFolder(p.parents[2], PLANS_REL, create=create), p.name
    return PlanFolder(p.parent), p.name


def load(checkouts):
    """(plans, invalid) from every checkout's changes/plans/*.json. The same
    ticket in two checkouts: the copy written last (newest mtime) wins, as a
    plan is one document. Each plan carries _source {repo, file}, _checkout,
    _checkout_name and _mtime. An invalid file is listed in invalid with
    kind 'plan'; it never stops the others."""
    found, invalid = {}, []
    for repo in checkouts:
        folder = plans_dir(repo)
        for name in plan_names(repo):
            p = folder / name
            plan, errs = read(Path(*PLANS_REL, name), repo)
            if errs:
                invalid.append({"kind": "plan", "file": p.name, "repo": str(repo), "errors": errs[:6]})
                continue
            try:
                mtime = p.lstat().st_mtime
            except OSError:
                mtime = 0
            real = _real(repo)
            plan.update(_source={"repo": str(repo), "file": p.name}, _checkout=real,
                        _checkout_name=Path(real or repo).name, _mtime=mtime)
            have = found.get(plan["ticket"])
            if have is None or mtime > have["_mtime"]:
                found[plan["ticket"]] = plan
    plans = sorted(found.values(), key=lambda p: (written_at(p), p["ticket"]), reverse=True)
    return plans[:MAX_PLANS], invalid


def _real(path):
    try:
        return str(Path(path).expanduser().resolve())
    except (OSError, ValueError):
        return ""


# ── live state ────────────────────────────────────────────
def _newest_copies(plan, records):
    """Every copy (one per checkout) of the plan ticket's newest record file."""
    mine = sorted((r for r in records if r.get("ticket") == plan["ticket"]), key=map_model.record_order)
    if not mine:
        return []
    name = mine[-1]["_source"]["file"]
    return [r for r in mine if r["_source"]["file"] == name]


def record_ref(rec, keep=lambda p: True):
    """The per-record ref the drawer uses, as map_model._box builds it."""
    return {"ticket": rec["ticket"], "title": rec.get("title", ""), "date": rec.get("date", ""),
            "repo": rec["_source"]["repo"], "file": rec["_source"]["file"], "draft": bool(rec.get("_draft")),
            "checkout": rec.get("_checkout_name") or PurePosixPath(str(rec["_source"]["repo"])).name,
            "state": map_model.record_state(rec),
            "files": [p for p in map_model.record_files(rec) if keep(p)]}


def step_states(plan, records, touches, now):
    """{step id: live fields} for every step of one plan.
    The plan's written_at cuts what counts as building, the pulse and the
    touch rows. It never cuts what the proof rules see: ticket_view gets
    every edit on the step's files, so an edit the proof missed warns even
    when it is older than a newer plan (EST-296 plan-first review r1)."""
    cut = written_at(plan)
    copies = _newest_copies(plan, records)
    out = {}
    for s in plan["steps"]:
        files = [f.strip("/") for f in s.get("files") or []]

        def mine_file(p, files=files):
            return any(owns(f, p) for f in files)

        owned = sorted((t for t in touches if files and mine_file(t["file"])), key=lambda t: t["ts"])
        mine = [t for t in owned if t["ts"] >= cut]
        listed = bool(files) and any(mine_file(p) for c in copies for p in map_model.record_files(c))
        if copies and listed:
            state, warned = map_model.ticket_view(copies, owned, mine_file)
        elif mine:
            state, warned = "building", False
        else:
            state, warned = "planned", False
        last = mine[-1] if mine else None
        out[s["id"]] = {
            "state": state,
            "edited_after_proof": bool(warned),
            "last_touch": last["ts"] if last else None,
            "pulse": bool(last and 0 <= now - last["ts"] < map_model.PULSE_SECONDS),
            "pulse_agent": (last.get("agent") or "an agent") if last else None,
            "touches": [{"ts": t["ts"], "file": t["file"], "agent": t.get("agent") or "", "tool": t.get("tool") or "",
                         "checkout": Path(str(map_model.checkout(t) or "")).name,
                         "repo": str(map_model.checkout(t) or "")}     # where the edit was made: the Code tab reads it there
                        for t in reversed(mine[-MAX_STEP_TOUCHES:])],
            **edited_paths(mine, files),
            "records": [record_ref(r, mine_file) for r in reversed(copies) if files
                        and any(mine_file(p) for p in map_model.record_files(r))],
        }
    return out


def edited_rows(touches):
    """One row per edited path, newest edit first: {file, ts, checkout, repo}
    of that path's newest edit. touches: oldest first."""
    newest = {}
    for t in touches:
        newest[t["file"]] = t
    return [{"file": t["file"], "ts": t["ts"],
             "checkout": Path(str(map_model.checkout(t) or "")).name,
             "repo": str(map_model.checkout(t) or "")}
            for t in sorted(newest.values(), key=lambda t: t["ts"], reverse=True)]


def edited_paths(touches, files):
    """{"edited": rows, "edited_more": {folder: n}} for one step. The Code tab
    reads a file from its row's checkout and lists a folder's files from
    these rows, apart from the 20 touch rows (review r4, MEDIUM 1).
    Every file the step lists by name keeps its row. Each listed folder
    keeps its own newest MAX_FOLDER_EDITED files, so edits under another
    entry never drop a row (review r5, MEDIUM 1). A file under two listed
    folders counts for the deeper one. edited_more says how many older
    files a folder left out: the drawer reads them from /api/map/edited.
    touches: oldest first, each owned by one of files."""
    named = {f.strip("/") for f in files}
    folders = sorted(named, key=len, reverse=True)
    rows, per, more = [], {}, {}
    for row in edited_rows(touches):
        if row["file"] in named:
            rows.append(row)
            continue
        folder = next((f for f in folders if owns(f, row["file"])), None)
        if folder is None:
            continue
        if per.get(folder, 0) < MAX_FOLDER_EDITED:
            per[folder] = per.get(folder, 0) + 1
            rows.append(row)
        else:
            more[folder] = more.get(folder, 0) + 1
    return {"edited": rows, "edited_more": more}


def _lowest(states):
    order = {s: i for i, s in enumerate(LADDER)}
    return min(states, key=order.__getitem__) if states else "planned"


def change_states(plan, states):
    """{change n: the lowest state of the steps that carry it}; planned when no step does."""
    return {c["n"]: _lowest([states[s["id"]]["state"] for s in plan["steps"] if c["n"] in s["changes"]])
            for c in plan["changes"]}


def plan_state(plan, states):
    """The lowest state over the changed steps (every step when none is changed)."""
    changed = [s for s in plan["steps"] if s["changes"]] or plan["steps"]
    return _lowest([states[s["id"]]["state"] for s in changed])


def live(plan, records, touches, now):
    """A copy of the plan with each step's live fields, each change's state,
    plan_state, and records (refs of every copy of the ticket's newest record)."""
    states = step_states(plan, records, touches, now)
    out = dict(plan)
    out["steps"] = [dict(s, **states[s["id"]]) for s in plan["steps"]]
    per_change = change_states(plan, states)
    out["changes"] = [dict(c, state=per_change[c["n"]]) for c in plan["changes"]]
    out["plan_state"] = plan_state(plan, states)
    copies = list(reversed(_newest_copies(plan, records)))
    out["records"] = [record_ref(r) for r in copies]
    out["source"] = source_of(plan)
    out["unplanned"], out["unplanned_more"] = unplanned(plan, copies)
    return out


MAX_UNPLANNED = 50


def source_of(plan):
    """plan.source with the hybrid page's fields filled (CodeMap hybrid, D5):
    version (default 1), committed_at (default written_at), committed_by
    (default written_by), kind (excalidraw, plan_md or cli: which source is
    set) and file (the drawing's or the markdown's file name, or "")."""
    src = dict(plan.get("source") or {})
    src.setdefault("excalidraw", None)
    src.setdefault("plan_md", None)
    src["version"] = src.get("version") or 1
    src["committed_at"] = src.get("committed_at") or plan.get("written_at")
    src["committed_by"] = src.get("committed_by") if src.get("committed_by") is not None else (plan.get("written_by") or "")
    kind = "excalidraw" if src["excalidraw"] else "plan_md" if src["plan_md"] else "cli"
    src["kind"] = kind
    src["file"] = PurePosixPath(str(src[kind])).name if kind != "cli" else ""
    return src


def unplanned(plan, copies):
    """([{file, change, reason, checkout}], more): the file rows of the
    ticket's newest record (each copy, newest checkout first, as copies come)
    that no step owns (D6). The record's own file and the plan's own files
    are machinery, never drift. At most MAX_UNPLANNED rows; more counts the rest."""
    listed = [f for s in plan["steps"] for f in s.get("files") or []]
    machinery = {f"changes/plans/{plan['ticket']}.json", f"changes/plans/{plan['ticket']}.excalidraw"}
    rows, seen = [], set()
    for rec in copies:
        own = map_model.own_record(rec)
        checkout = rec.get("_checkout_name") or PurePosixPath(str(rec["_source"]["repo"])).name
        for f in rec.get("files") or []:
            path = f.get("path") if isinstance(f, dict) else None
            if not map_model.in_checkout(path) or path == own or path in machinery:
                continue
            if any(owns(x, path) for x in listed) or (path, checkout) in seen:
                continue
            seen.add((path, checkout))
            rows.append({"file": path, "change": f.get("change") or "", "reason": f.get("reason") or "",
                         "checkout": checkout})
    return rows[:MAX_UNPLANNED], max(0, len(rows) - MAX_UNPLANNED)


def now_iso():
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


MAX_NOTE = 160          # schema steps[].note maxLength


class DriftError(ValueError):
    """accept_drift refused: no such step, the step notes no drift, the
    drift or version is not the one the caller saw, or the note would not fit."""


def accept_drift(folder, name, step_id, expect=None):
    """Fold one step's drift into the plan (D7): the drift text is added to
    the step's note, the drift is cleared, the version goes up by one and
    committed_at is now. Read, change and write all happen under the plans
    folder's lock (folder: a PlanFolder). Returns the new version.

    expect: {"text", "file", "version"} the caller showed, or None (the CLI
    reads the plan it is about to change). With expect, a drift text, drift
    file or version that changed since is refused, so a click never accepts
    a drift nobody saw (review 2: the same text on another file passed).

    A note that would pass MAX_NOTE is refused, never cut: a cut would drop
    the accepted text, and the drift would be gone with it (review 1).
    A plan whose bytes on disk would pass MAX_PLAN_BYTES is refused with
    TooLarge: the map would refuse to read it (review 2).
    Raises DriftError for each refusal, and ValueError when the plan on
    disk is not valid. Nothing is written on any refusal."""
    with folder.lock():
        plan, errs = parse(folder.read(name, MAX_PLAN_BYTES), name)
        if errs:
            raise ValueError("the plan is not valid: " + "; ".join(errs[:3]))
        step = next((s for s in plan["steps"] if s["id"] == step_id), None)
        if step is None:
            raise DriftError(f"no step {step_id!r} in {name}")
        if not step.get("drift"):
            raise DriftError(f"step {step_id!r} notes no drift")
        src = plan.setdefault("source", {})
        if expect is not None:
            if (expect.get("text") != step["drift"]["text"] or expect.get("file") != step["drift"].get("file")
                    or expect.get("version") != (src.get("version") or 1)):
                raise DriftError(f"step {step_id!r} changed since the page showed it: reload and look again")
        added = "Accepted from drift: " + step["drift"]["text"]
        note = ((step["note"] + " ") if step.get("note") else "") + added
        if len(note) > MAX_NOTE:
            raise DriftError(f"step {step_id!r}: the note with the drift would be {len(note)} characters; "
                             f"at most {MAX_NOTE}. Shorten the step's note or the drift, then accept it")
        step["note"] = note
        step["drift"] = None
        src["version"] = (src.get("version") or 1) + 1
        src["committed_at"] = now_iso()
        src["committed_by"] = "accepted drift"
        errs = check(plan)
        if errs:
            raise ValueError("the accepted plan would not be valid: " + "; ".join(errs[:3]))
        blob = encode(plan)             # measured as written: the indent can push a valid plan past the limit
        if len(blob) > MAX_PLAN_BYTES:
            raise TooLarge(f"the accepted plan would be {len(blob)} bytes; the map reads at most {MAX_PLAN_BYTES}. "
                           "Nothing was written")
        folder.write(name, blob)
        return src["version"]


def fill(colour):
    return FILLS.get(colour, FILLS["grey"])


def slug(text, taken=()):
    """'Hourly sweeper' -> 'hourly-sweeper', made unique against taken with -2, -3."""
    base = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40].strip("-") or "step"
    out, i = base, 2
    while out in taken:
        tail = f"-{i}"
        out = base[:40 - len(tail)] + tail
        i += 1
    return out
