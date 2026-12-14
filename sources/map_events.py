"""Join explicit local call events. Only source locations from the scanned project qualify."""

from collections import OrderedDict
import json
import re
import secrets
import time
from sources import map_capture, map_edges, map_languages

KEY = re.compile(r"[\w .:/-]{1,90}")
MAX_LINE = 16384


def validate_fields(fields):
    if (
        not isinstance(fields, list)
        or len(fields) > 16
        or any(
            not isinstance(f, str)
            or not re.fullmatch(r"[a-zA-Z_]\w{0,39}", f)
            or map_capture.PRIVATE.search(f.replace("_", ""))
            for f in fields
        )
    ):
        raise ValueError("Choose up to 16 non-sensitive field names.")


class Recorder:
    def __init__(self, repo, fields, env=None):
        self.fields = set(fields)
        self.runs = OrderedDict()
        self.dest = map_capture.folder(repo, env) if env is not None else None
        if self.dest:
            self.dest.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.files = dict(map_edges.walk(repo, map_languages.EXTENSIONS | {".py"}))
        self.spans = {}
        self.buffer = b""
        self.skip = False
        self.repo = repo
        self.locations = {}

    def location(self, file, name):
        if file not in self.files:
            return None
        if file not in self.locations:
            source = map_edges.read_source(self.repo, file)
            if not source:
                return None
            if file.endswith(".py"):
                import ast

                funcs = [
                    (f.name, min([f.lineno] + [d.lineno for d in f.decorator_list]))
                    for f in ast.walk(ast.parse(source))
                    if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
            else:
                funcs = [
                    (s["name"], s["line"])
                    for s, _, _ in map_languages.parse(file, source)[0]
                ]
            self.locations[file] = funcs
        lines = [n for label, n in self.locations[file] if label == name]
        if len(lines) == 1:
            return lines[0]

    def feed(self, chunk):
        chunks = (self.buffer + chunk).split(b"\n")
        self.buffer = chunks.pop()
        dirty = set()
        for raw in chunks:
            if self.skip or len(raw) > MAX_LINE:
                self.skip = False
                continue
            try:
                key = self.event(json.loads(raw))
                if key:
                    dirty.add(key)
            except (
                ValueError,
                KeyError,
                TypeError,
                ImportError,
                RecursionError,
                OverflowError,
                SyntaxError,
            ):
                continue
        if len(self.buffer) > MAX_LINE:
            self.skip = True
            self.buffer = b""
        if self.dest:
            for key in self.runs.keys() & dirty:
                if key in self.runs:
                    self.publish(self.runs[key])

    def event(self, e):
        request, span = e["request"], e["span"]
        if not KEY.fullmatch(request) or not KEY.fullmatch(span):
            return
        run = self.runs.get(request)
        if "file" in e:
            file, name = e["file"], e["name"]
            line = self.location(file, name)
            parent = e.get("parent")
            if not line or (parent and (not run or parent not in self.spans[request])):
                if run:
                    run["incomplete"] = True
                return request
            if not run:
                if len(self.runs) >= 20:
                    key, previous = self.runs.popitem(last=False)
                    if previous["state"] == "running":
                        previous.update(incomplete=True, state="interrupted")
                        if self.dest:
                            self.publish(previous)
                    del self.spans[key]
                run = dict(
                    id=secrets.token_hex(10),
                    name=request,
                    state="running",
                    started=time.time(),
                    steps=[],
                )
                self.runs[request] = run
                self.spans[request] = {}
            spans = self.spans[request]
            if (
                span in spans
                or (parent and "finished" in spans[parent])
                or len(spans) >= map_capture.MAX_STEPS
                or (not parent and spans)
            ):
                run["incomplete"] = True
                return request
            item = dict(
                id=len(spans),
                parent=spans[parent]["id"] if parent else None,
                name=name,
                file=file,
                line=line,
                mtime=self.files[file],
                input=map_capture.project_value(e.get("input", {}), self.fields),
            )
            spans[span] = item
            run["steps"].append(item)
        elif run:
            item = self.spans[request][span]
            if "finished" in item:
                return
            ms = e["ms"]
            if type(ms) not in (int, float) or not 0 <= ms < 86400000:
                return
            if e.get("exception"):
                item["exception"] = True
            elif "return" not in self.fields:
                item["actual"] = "[hidden]"
            else:
                value = e["result"]
                item.update(
                    actual=map_capture.project_value(value, self.fields, "return"),
                    kind="null" if value is None else type(value).__name__,
                )
                if type(value) is dict:
                    item["types"] = {
                        k: ("null" if v is None else type(v).__name__)
                        for k, v in value.items()
                        if k in item["actual"] and item["actual"][k] != "[hidden]"
                    }
                    item["fields"] = sorted(
                        k
                        for k in self.fields
                        if not map_capture.PRIVATE.search(k.replace("_", ""))
                    )
            item.update(
                ms=round(ms, 3), finished=1 + sum("finished" in c for c in run["steps"])
            )
            if item["parent"] is None:
                run["ms"] = item["ms"]
                run["state"] = "failed" if item.get("exception") else "complete"
                if item.get("exception"):
                    run["error"] = "Exception"
                if not all("finished" in c for c in run["steps"]):
                    run["incomplete"] = True
        return request

    def publish(self, run):
        map_capture._write(self.dest / (run["id"] + ".json"), run)
        paths = sorted(
            self.dest.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        for path in paths[20:]:
            if re.fullmatch("[a-f0-9]{20}", path.stem):
                path.unlink(missing_ok=True)

    def close(self):
        for run in self.runs.values():
            if run["state"] == "running":
                run.update(incomplete=True, state="interrupted")
                if self.dest:
                    self.publish(run)
