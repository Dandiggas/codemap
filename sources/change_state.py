"""Update a change record under its file lock."""
import contextlib
import fcntl
import json
import os
from pathlib import Path

from sources import changes

@contextlib.contextmanager
def record_lock(path):
    """An exclusive lock for every record in path's changes/ folder, shared
    by every process: the server's Reviewed click and scripts/proof-stamp.py
    (EST-296 review r6: the stamp wrote back an old copy of the record and
    undid a Reviewed click). It is flock on the folder itself, so it adds no
    file to the repo, and a rename inside the folder does not move it. Each
    call opens its own descriptor, so threads in one server queue too."""
    fd = os.open(Path(path).parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)                  # closing the descriptor releases the lock


def rewrite_record(path, change):
    """Under record_lock: read the record, apply change(record), check the
    schema, and write it back to a temp file then os.replace, so a reader
    never sees a half file. The read happens under the lock, so change()
    always edits the newest copy. Returns the record, or an error dict."""
    with record_lock(path):
        text = path.read_text(encoding="utf-8")
        try:
            record = json.loads(text)
        except json.JSONDecodeError as e:
            return {"ok": False, "error": f"record is not valid JSON: {e.msg}"}
        change(record)
        errs = changes.validate(record, changes.load_schema())
        if errs:
            return {"ok": False, "error": "record fails the schema: " + "; ".join(errs[:3])}
        new = json.dumps(record, indent=_indent(text), ensure_ascii=False) + _ending(text)
        if new != text:
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")    # no .json: never read as a record
            tmp.write_text(new, encoding="utf-8")
            os.replace(tmp, path)
        return record


class Refused(Exception):
    """A change the click is not allowed to make."""


def _indent(text):
    """The record's own indent width (2 by default), so a rewrite keeps its layout."""
    for line in text.splitlines()[1:]:
        stripped = line.lstrip(" ")
        if stripped and stripped != line:
            return len(line) - len(stripped)
    return 2


def _ending(text):
    return "\n" if text.endswith("\n") else ""
