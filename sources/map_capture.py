"""Opt-in local Python recorder. No network, source rewriting or local-variable dump."""

import dis
import math
import hashlib
import json
import os
import re
import secrets
import sys
import time
from contextlib import contextmanager
from pathlib import Path

PRIVATE = re.compile(
    r"password|passwd|secret|session|cookie|token|auth|accesskey|privatekey|apikey|credential|signature",
    re.I,
)
MAX_STEPS = 60


def folder(repo, env=os.environ):
    root = Path(env.get("CODEMAP_HOME", os.path.expanduser("~/.codemap-studio")))
    key = hashlib.sha256(os.fsencode(Path(repo).resolve())).hexdigest()[:24]
    return root / "map" / "requests" / key


def project_value(value, fields, key="", depth=0):
    if PRIVATE.search(re.sub("[^A-Za-z]", "", key)):
        return "[hidden]"
    if depth >= 5:
        return "[depth limit]"
    if type(value) is dict:
        out = {}
        for i, (k, v) in enumerate(value.items()):
            if i == 24:
                out["…"] = "[more keys]"
                break
            if (
                type(k) is str
                and k.isidentifier()
                and len(k) <= 64
                and (k in fields or (depth == 0 and key == ""))
            ):
                out[k] = project_value(v, fields, k, depth + 1)
        return out
    if type(value) in (tuple, list):
        return [project_value(v, fields, key, depth + 1) for v in value[:8]]
    if value is None:
        return None
    if type(value) is float and not math.isfinite(value):
        return "[float]"
    if key in fields:
        if type(value) is str:
            return value[:256]
        if type(value) in (int, float, bool):
            return value
    return "[" + type(value).__name__[:40] + "]"


def _write(path, run):
    temp = path.with_suffix(".part")
    raw = json.dumps(run, ensure_ascii=True, allow_nan=False)
    if len(raw) > 512 * 1024:
        raw = json.dumps(dict(run, steps=[], incomplete=True))
    fd = os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(raw)
    os.replace(temp, path)


@contextmanager
def capture(repo, name="Request", fields=(), env=os.environ):
    """Wrap one synchronous request on the handling thread. Always restore its profiler."""
    root = Path(repo).resolve()
    prefixes = tuple(str(p) + os.sep for p in (root, Path(repo).absolute()))
    dest = folder(root, env)
    ident = secrets.token_hex(10)
    run = {
        "id": ident,
        "name": name[:90],
        "started": time.time(),
        "steps": [],
        "state": "running",
    }
    path = dest / (ident + ".json")
    fields = frozenset(fields)
    start = time.monotonic()
    last = [0.0]
    frames = {}
    returned = 0
    previous = sys.getprofile()

    def flush(force=False):
        if force or time.monotonic() - last[0] > 0.16:
            try:
                _write(path, run)
                last[0] = time.monotonic()
            except (OSError, TypeError, ValueError, OverflowError):
                run["incomplete"] = True

    def record(frame, event, value):
        nonlocal returned
        if previous:
            previous(frame, event, value)
        if event not in ("call", "return"):
            return
        try:
            if event == "return":
                item = frames.pop(frame, None)
                if item:
                    step, begin = item
                    step["ms"] = round((time.monotonic() - begin) * 1000, 3)
                    returned += 1
                    step["finished"] = returned
                    opcode = dis.opname[frame.f_code.co_code[frame.f_lasti]]
                    if value is None and opcode not in ("RETURN_VALUE", "RETURN_CONST"):
                        step["exception"] = True
                    else:
                        step["actual"] = project_value(value, fields, "return")
                        step["kind"] = "null" if value is None else type(value).__name__
                        if type(value) is dict:
                            step["types"] = {
                                k: ("null" if v is None else type(v).__name__)
                                for k, v in value.items()
                                if type(k) is str
                                and k in step["actual"]
                                and step["actual"][k] != "[hidden]"
                            }
                            step["fields"] = sorted(
                                k
                                for k in fields
                                if not PRIVATE.search(re.sub("[^A-Za-z]", "", k))
                            )
                    flush()
                return
            co = frame.f_code
            if (
                co.co_name.startswith("<")
                or co.co_filename == __file__
                or co.co_flags & 0x2A0
            ):
                return
            if not co.co_filename.startswith(
                prefixes
            ) and not co.co_filename.startswith(("/tmp/", "/var/")):
                return
            file = Path(co.co_filename).resolve()
            if not file.is_relative_to(root):
                return
            rel = file.relative_to(root)
            if any(
                p.startswith(".") or p in ("venv", "node_modules", "site-packages")
                for p in rel.parts
            ):
                return
            if len(run["steps"]) >= MAX_STEPS:
                run["incomplete"] = True
                return
            parent = frame.f_back
            while parent and parent not in frames:
                parent = parent.f_back
            args = frame.f_locals
            data = {
                k: args[k]
                for k in co.co_varnames[: co.co_argcount + co.co_kwonlyargcount]
                if k not in ("self", "cls") and k in args
            }
            step = {
                "id": len(run["steps"]),
                "parent": frames[parent][0]["id"] if parent else None,
                "name": co.co_name,
                "file": rel.as_posix(),
                "line": co.co_firstlineno,
                "input": project_value(data, fields),
            }
            step["mtime"] = file.stat().st_mtime_ns
            run["steps"].append(step)
            frames[frame] = (step, time.monotonic())
            flush()
        except Exception:
            run["incomplete"] = True

    try:
        dest.mkdir(parents=True, exist_ok=True, mode=0o700)
        for old in sorted(
            dest.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )[19:]:
            if re.fullmatch("[a-f0-9]{20}", old.stem):
                old.unlink(missing_ok=True)
    except OSError:
        run["incomplete"] = True
    sys.setprofile(record)
    try:
        yield run
    except BaseException as exc:
        run["error"] = type(exc).__name__
        raise
    finally:
        sys.setprofile(previous)
        run["state"] = "failed" if "error" in run else "complete"
        run["ms"] = round((time.monotonic() - start) * 1000, 3)
        flush(True)
