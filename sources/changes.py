"""Read local change records and serve their evidence within configured folders."""
import copy
import json
import os
import re
import stat
from pathlib import Path

import config

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "change-record.schema.json"
MAX_BYTES = 512 * 1024          # a record is a few KB; anything this big is not a record
NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-([A-Z][A-Z0-9]*-\d+)\.json$")


# ── schema check ──────────────────────────────────────────
# A small JSON Schema reader (stdlib only, like the rest of this server). It
# covers the keywords change-record.schema.json uses: type, const, enum,
# required, properties, additionalProperties, items, min/maxItems,
# min/maxLength, pattern, $ref to #/$defs, and if/then/else. A keyword the
# schema uses but this reader does not know is an error, so the two cannot
# drift apart quietly (tests/test_changes.py checks this).
KNOWN = {"$schema", "$id", "title", "description", "$defs", "type", "const", "enum",
         "required", "properties", "additionalProperties", "items", "minItems",
         "maxItems", "minLength", "maxLength", "pattern", "$ref", "if", "then", "else"}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def load_schema():
    schema = json.loads(SCHEMA_PATH.read_text())
    check_schema(schema)
    return schema


SUBSCHEMA_MAPS = ("properties", "$defs")     # keyword -> {name: schema}
SUBSCHEMAS = ("items", "if", "then", "else")  # keyword -> schema


def check_schema(schema, at="schema"):
    """Raise ValueError if any part of the schema uses a keyword validate()
    does not know. Runs on the whole schema up front, so a keyword on a field
    a record leaves out cannot slip through unchecked."""
    if not isinstance(schema, dict):
        raise ValueError(f"{at}: a schema must be an object")
    unknown = set(schema) - KNOWN
    if unknown:
        raise ValueError(f"{at}: schema keyword not supported: {sorted(unknown)}")
    for key in SUBSCHEMA_MAPS:
        for name, sub in schema.get(key, {}).items():
            check_schema(sub, f"{at}.{key}.{name}")
    for key in SUBSCHEMAS:
        if key in schema:
            check_schema(schema[key], f"{at}.{key}")
    if isinstance(schema.get("additionalProperties"), dict):
        raise ValueError(f"{at}: additionalProperties must be false or left out")


def _same(a, b):
    """JSON equality: true is not 1, and 1 is 1.0 (Python's == says True == 1)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return False
    return a == b


def _type_ok(value, name):
    if name in ("integer", "number"):
        ok = isinstance(value, int) if name == "integer" else isinstance(value, (int, float))
        return ok and not isinstance(value, bool)
    return isinstance(value, TYPES[name])


def validate(value, schema, root=None, at="record"):
    """Return a list of plain error strings; an empty list means valid."""
    root = schema if root is None else root
    unknown = set(schema) - KNOWN
    if unknown:
        raise ValueError(f"schema keyword not supported: {sorted(unknown)}")
    errs = []
    if "$ref" in schema:
        # 2020-12: $ref is one more check; keywords beside it still apply
        if not schema["$ref"].startswith("#/"):
            raise ValueError(f"only local $ref is supported: {schema['$ref']}")
        node = root
        for part in schema["$ref"][2:].split("/"):
            node = node[part]
        errs += validate(value, node, root, at)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(value, n) for n in names):
            return errs + [f"{at}: should be {' or '.join(names)}"]
    if "const" in schema and not _same(value, schema["const"]):
        errs.append(f"{at}: should be {json.dumps(schema['const'])}")
    if "enum" in schema and not any(_same(value, e) for e in schema["enum"]):
        errs.append(f"{at}: should be one of {', '.join(map(str, schema['enum']))}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errs.append(f"{at}: is empty" if schema["minLength"] == 1 else f"{at}: too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{at}: longer than {schema['maxLength']} characters")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{at}: does not match {schema['pattern']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errs.append(f"{at}: needs at least {schema['minItems']} item(s)")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{at}: allows at most {schema['maxItems']} item(s)")
        if "items" in schema:
            for i, item in enumerate(value):
                errs += validate(item, schema["items"], root, f"{at}[{i}]")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errs.append(f"{at}.{key}: missing")
        props = schema.get("properties", {})
        for key, sub in value.items():
            if key in props:
                errs += validate(sub, props[key], root, f"{at}.{key}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{at}.{key}: not a known field")
    if "if" in schema:
        branch = "then" if not validate(value, schema["if"], root, at) else "else"
        if branch in schema:
            errs += validate(value, schema[branch], root, at)
    return errs


# ── loader ────────────────────────────────────────────────
# Records read once per (file, mtime, size): the page, the tile, every proof
# request and the Review all brief all call load_all, and re-parsing and
# re-checking every record in every repo each time added up (2026-11-06).
_INDEX = {}      # str(path) -> (mtime_ns, size, inode, record or None, errors or None)


def _read_one(path, schema):
    """(record, None) for a valid file, or (None, [errors]) for a bad one.
    Served from _INDEX while the file is unchanged."""
    try:
        fd = record_fd(path)
        st = os.fstat(fd)
    except OSError as e:
        return None, [f"could not read the file: {e}"]
    try:
        hit = _INDEX.get(str(path))
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        if hit and hit[:3] == stamp:
            return copy.deepcopy(hit[3]), hit[4]
        rec, errs = _parse_one(path, schema, _record_text(fd))
        _INDEX[str(path)] = (*stamp, rec, errs)
        return copy.deepcopy(rec), errs
    except (OSError, UnicodeDecodeError) as e:
        return None, [f"could not read the file: {e}"]
    finally:
        os.close(fd)


def record_fd(path):
    """Open the repo, changes folder and record without following links at any hop."""
    folders = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.parent.parent.resolve(), folders)
    fd = None
    try:
        child = os.open("changes", folders, dir_fd=parent)
        os.close(parent)
        parent = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("record must be a regular file")
        if st.st_size > MAX_BYTES:
            raise OSError(f"file is larger than {MAX_BYTES // 1024} KB")
        return fd
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise
    finally:
        os.close(parent)


def _record_text(fd):
    chunks, size = [], 0
    while size <= MAX_BYTES:
        data = os.read(fd, min(65536, MAX_BYTES + 1 - size))
        if not data:
            break
        chunks.append(data)
        size += len(data)
    if size > MAX_BYTES:
        raise OSError("record grew past the read limit")
    return b"".join(chunks).decode("utf-8")


def read_record_text(path):
    """Drafts use the same opened-file containment and size check as complete records."""
    fd = record_fd(path)
    try:
        return _record_text(fd)
    finally:
        os.close(fd)


def _parse_one(path, schema, text):
    if not text.strip():
        return None, ["file is empty"]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        return None, [f"not valid JSON (line {e.lineno}, column {e.colno}): {e.msg}"]
    except (ValueError, RecursionError) as e:   # e.g. a 5,000-digit number, or nesting too deep
        return None, [f"not valid JSON: {str(e)[:160] or type(e).__name__}"]
    try:
        errs = validate(data, schema)
    except RecursionError:
        return None, ["record is nested too deeply"]
    if not errs:
        m = NAME_RE.match(path.name)
        if not m:
            errs.append("file name should be <YYYY-MM-DD>-<TICKET>.json")
        elif (m.group(1), m.group(2)) != (data["date"], data["ticket"]):
            errs.append(f"file name says {m.group(1)} {m.group(2)}, record says {data['date']} {data['ticket']}")
    # A file row outside the checkout (a shared skill, EST-283) or naming a
    # folder does not make the record invalid: the card and its reasons still
    # show. Each action checks its own row: the diff and Cursor routes refuse
    # a row that is not one file inside the checkout (map_model.in_checkout,
    # change_diff.unified_diff). EST-296 review r3.
    return (None, errs) if errs else (data, None)


def inside_changes(folder, path):
    """True if a record file really sits in this changes/ folder: a symlink
    to a record-shaped file elsewhere must not supply a card, a map box or a
    diff lookup (EST-296 review)."""
    try:
        expected = folder.parent.resolve() / folder.name
        return folder.resolve() == expected and path.resolve().parent == expected and path.is_file()
    except (OSError, ValueError):
        return False


def repo_allowed(repo, repos=None):
    """True for a configured CodeMap repo (exact string, as before), or a
    linked git worktree of one: an agent's worktree is the same project, and
    the Map shows its draft records and proof (EST-296 review). Worktrees
    are found from the configured repo's own git metadata, so an unrelated
    repo with the same folder name is refused."""
    repos = config.changes_repos() if repos is None else repos
    if not repo:
        return False
    configured = {str(Path(r).expanduser()) for r in repos}
    if repo in configured:
        return True
    from sources import map_store          # lazy: map_store imports this module lazily too
    try:
        real = Path(repo).expanduser().resolve()
    except (OSError, ValueError):
        return False
    return any(real == c for r in configured for c in map_store.checkouts(r))


def load_all(repos=None, schema=None, keep=None):
    """Read every changes/*.json in the configured repos.

    keep: when given, a test on the file name; a file it refuses is never
    opened (the map reads only the plan tickets' records from an idle
    worktree, review r3 on plan-first, LOW 1).
    Returns {"records": [...], "invalid": [...], "repos": [...]}. Records are
    newest first (date, then file name). Each record carries "_source"
    (repo and file) so the page can say where it came from.
    """
    repos = config.changes_repos() if repos is None else repos
    schema = load_schema() if schema is None else schema
    records, invalid, seen = [], [], []
    for repo in repos:
        repo = Path(repo).expanduser()
        folder = repo / "changes"
        entry = {"path": str(repo), "name": repo.name, "exists": repo.is_dir(),
                 "has_changes": folder.is_dir(), "records": 0, "invalid": 0}
        seen.append(entry)
        if not entry["has_changes"]:
            continue
        for path in sorted(folder.glob("*.json")):
            if keep is not None and not keep(path.name):
                continue
            rec, bad = load_one(repo, path.name, schema)
            if rec is None:
                entry["invalid"] += 1
                invalid.append(bad)
            else:
                entry["records"] += 1
                records.append(rec)
    records.sort(key=lambda r: (r["date"], r["_source"]["file"]), reverse=True)
    return {"records": records, "invalid": invalid, "repos": seen}


def load_one(repo, file, schema=None):
    """One record file of one repo, by name, with the same checks as
    load_all: (record with _source, None), or (None, invalid entry).
    A diff request reads its one record this way, not every record."""
    repo = Path(repo).expanduser()
    folder, schema = repo / "changes", load_schema() if schema is None else schema
    source = {"repo": str(repo), "repo_name": repo.name, "file": file}
    path = folder / file
    if "/" in file or not inside_changes(folder, path):
        return None, dict(source, errors=["the file links outside the repo's changes folder"], outside=True)
    rec, errs = _read_one(path, schema)
    return (None, dict(source, errors=errs)) if rec is None else (dict(rec, _source=source), None)


IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".gif": "image/gif"}
TEXT_SUFFIXES = {".log", ".txt", ".out", ".check", ".md", ".json", ".jsonl", ".xml", ".tap"}
VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
               ".webm": "video/webm"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TEXT_BYTES = 64 * 1024     # logs are shown from the end; this much is plenty
MAX_VIDEO_BYTES = 500 * 1024 * 1024   # streamed in ranges, never read whole


def _inside(target, root):
    return target == root or root in target.parents


def _listed_as_proof(repo, target):
    """True if a valid record in this repo lists target as a proof item. Text
    files are served only then, so a stray notes file or config in the repo
    is never readable through this route; screenshots need no listing."""
    root = Path(repo).resolve()
    for rec in load_all(repos=[repo])["records"]:
        for item in rec["proof"]["items"]:
            try:
                raw = Path(item["ref"]).expanduser()
                if (raw if raw.is_absolute() else root / raw).resolve() == target:
                    return True
            except (OSError, ValueError, RuntimeError):   # RuntimeError: ~name for an unknown account
                continue
    return False


def proof_path(repo, ref, repos=None):
    """The real file a proof ref points at, or None. repo must be a configured
    CodeMap repo; the file must resolve (symlinks followed) inside that
    repo or an evidence root. Shared by the proof route and Quick Look."""
    if not ref or not repo_allowed(repo, repos):
        return None
    try:
        root = Path(repo).resolve()
        raw = Path(ref).expanduser()
        target = (raw if raw.is_absolute() else root / raw).resolve()
        roots = [root] + [r.expanduser().resolve() for r in config.evidence_roots()]
        if not any(_inside(target, r) for r in roots) or not target.is_file():
            return None
        return target
    except (OSError, ValueError, RuntimeError):   # NUL byte; ~name for an unknown account
        return None


def proof_file(repo, ref, repos=None):
    """Bytes and content type of a proof file a record points at, or None.

    The page uses this to show screenshots and logs on the card. repo must
    match a configured entry exactly. ref is a path relative to that repo, or
    an absolute (or ~) path. Either way the file must resolve, symlinks
    followed, inside that repo or inside an evidence root (config.evidence_roots).
    Images come back whole. Text files (logs, test output) must also be
    listed as proof in one of the repo's records; they come back as their
    last MAX_TEXT_BYTES, cut at a line start. Clips (screen recordings) must
    be listed too; they come back as a Path, for the server to stream in
    byte ranges, because a video player asks for it piece by piece."""
    target = proof_path(repo, ref, repos)
    if target is None:
        return None
    try:
        suffix = target.suffix.lower()
        if suffix in IMAGE_TYPES:
            if target.stat().st_size > MAX_IMAGE_BYTES:
                return None
            return target.read_bytes(), IMAGE_TYPES[suffix]
        if suffix in TEXT_SUFFIXES:
            if not _listed_as_proof(repo, target):
                return None
            size = target.stat().st_size
            with target.open("rb") as f:
                f.seek(max(0, size - MAX_TEXT_BYTES))
                data = f.read()
            if size > MAX_TEXT_BYTES and b"\n" in data:
                data = data[data.index(b"\n") + 1:]
            return data, "text/plain; charset=utf-8"
        if suffix in VIDEO_TYPES:
            if not _listed_as_proof(repo, target) or target.stat().st_size > MAX_VIDEO_BYTES:
                return None
            return target, VIDEO_TYPES[suffix]
        return None
    except (OSError, ValueError, RuntimeError):   # NUL byte; ~name for an unknown account
        return None
