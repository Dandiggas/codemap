"""CodeMap hybrid (D8): the test counts a proof log holds, for the Proof column.

A change record says which log a test run wrote (proof.items[].ref) but not
what the log says. This module reads the end of one log and finds:

    pytest   the summary line ("3 passed, 1 failed in 0.42s"), the -v rows
             ("tests/x.py::test_y PASSED") and the --durations block
             ("0.12s call tests/x.py::test_y")
    node     the verify proofs' own lines ("PASS name", "FAIL name - why")

summary(path) -> {passed, failed, seconds, rows, source} or None when nothing
parses. Nothing is guessed: no summary line and no rows means None, and the
page then says the counts are not in this log.

Only the last TAIL_BYTES of a file are read, so a long log costs one seek.
A log cut by that read shows counts only when its tail holds a whole-run
summary line: rows alone would count only the tail (review 3: one failure
then 7,000 passes read "0 failed").
Answers are cached by (path, mtime_ns, size), at most CACHE_MAX entries.
"""
import os
import re
import stat
import threading

TAIL_BYTES = 64 * 1024
CACHE_MAX = 256
MAX_ROWS = 200
SUFFIXES = (".log", ".txt", ".out", ".tap")
KINDS = ("test_run", "log")

_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped)\b")
# a pytest summary is a whole line of counts and a time, nothing else:
# "3 passed, 1 failed in 0.42s", "=== 1 error in 0.30s ===", "no tests ran in 0.01s".
# A count inside any other line (a FAIL message saying "3 passed expected")
# is not a summary.
_SUMMARY = re.compile(r"^=*\s*(?:no tests ran|\d+ [a-z]+(?:, \d+ [a-z]+)*)"
                      r" in (\d+(?:\.\d+)?)s(?: \([^)]*\))?\s*=*$")
_PY_ROW = re.compile(r"^(\S+::\S+) (PASSED|FAILED|ERROR|SKIPPED)\b")
_PY_DUR = re.compile(r"^(\d+(?:\.\d+)?)s (call|setup|teardown) +(\S+::\S+)")
_NODE_ROW = re.compile(r"^(PASS|FAIL) (.+)$")
_RESULT = {"PASSED": "pass", "FAILED": "fail", "ERROR": "fail", "SKIPPED": "skip", "PASS": "pass", "FAIL": "fail"}

_CACHE = {}
_LOCK = threading.Lock()


def wants(item):
    """True for a proof item this module reads: a test run or log whose ref
    ends in a text-log suffix."""
    return (isinstance(item, dict) and item.get("kind") in KINDS
            and isinstance(item.get("ref"), str) and item["ref"].lower().endswith(SUFFIXES))


def _tail(path):
    """(text, cut) of the last TAIL_BYTES of a regular file, or (None, False).
    cut is True when the read dropped the start of the file. A link or
    anything not a regular file reads as nothing."""
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None, False
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, False
        start = max(0, st.st_size - TAIL_BYTES)
        os.lseek(fd, start, os.SEEK_SET)
        blob = b""
        while len(blob) < st.st_size - start:
            chunk = os.read(fd, st.st_size - start - len(blob))
            if not chunk:
                break
            blob += chunk
    except OSError:
        return None, False
    finally:
        os.close(fd)
    if b"\0" in blob[:4096]:
        return None, False                  # a binary file is not a log
    text = blob.decode("utf-8", errors="replace")
    if start:                               # drop the partial first line
        text = text.split("\n", 1)[1] if "\n" in text else ""
    return text, start > 0


def parse(text, whole=True):
    """The summary of one log's text, or None. Pure: no file access.

    A log can hold more than one pytest run (a rerun appends). The last
    summary line is the answer, and the rows and durations come from that
    same run only: the lines after the summary before it (review 2: a rerun
    that failed showed "1 failed" beside the first run's pass row). With no
    summary line, the last row for each test wins, and only when whole:
    text cut from a longer log has no summary line to trust (review 3)."""
    if not text:
        return None
    raw = text.splitlines()
    lines = [l.strip() for l in raw]
    ends = [i for i, l in enumerate(lines) if _SUMMARY.match(l)]
    summary = None
    if ends:
        l = lines[ends[-1]]
        m = _SUMMARY.match(l)
        counts = dict((k.rstrip("s") if k.startswith("error") else k, int(n)) for n, k in
                      ((c.group(1), c.group(2)) for c in _COUNT.finditer(l)))
        summary = {"passed": counts.get("passed", 0), "failed": counts.get("failed", 0) + counts.get("error", 0),
                   "seconds": float(m.group(1))}
        run = lines[(ends[-2] + 1 if len(ends) > 1 else 0):ends[-1] + 1]
    elif not whole:
        return None
    else:
        run = lines
    durations = {}
    for l in run:
        m = _PY_DUR.match(l)
        if m and m.group(2) == "call":
            durations[m.group(3)] = float(m.group(1))
    last = {}                               # name -> result; a later row of the same test replaces it
    for m in (_PY_ROW.match(l) for l in run):
        if m:
            last.pop(m.group(1), None)
            last[m.group(1)] = _RESULT[m.group(2)]
    if last or summary:
        rows = [{"name": n, "result": r, "seconds": durations.get(n)} for n, r in last.items()]
        if summary is None:
            summary = {"passed": sum(r["result"] == "pass" for r in rows),
                       "failed": sum(r["result"] == "fail" for r in rows), "seconds": None}
        return dict(summary, rows=rows[:MAX_ROWS], source="pytest")
    node = [m for m in (_NODE_ROW.match(l.rstrip()) for l in raw) if m]
    if node:
        rows = [{"name": m.group(2).split(" - ", 1)[0].strip(), "result": _RESULT[m.group(1)], "seconds": None}
                for m in node]
        return {"passed": sum(r["result"] == "pass" for r in rows), "failed": sum(r["result"] == "fail" for r in rows),
                "seconds": None, "rows": rows[:MAX_ROWS], "source": "node"}
    return None


def summary(path):
    """parse() of one log file's tail, cached by (path, mtime_ns, size)."""
    try:
        st = os.stat(str(path), follow_symlinks=False)
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]
    text, cut = _tail(path)
    try:
        out = parse(text, whole=not cut)
    except (ValueError, OverflowError):     # one odd log never stops the snapshot (D8: show the log)
        out = None
    with _LOCK:
        if len(_CACHE) >= CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = out
    return out
