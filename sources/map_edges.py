"""CodeMap live map (EST-296): arrows read from the code.

scan(repo) reads Python imports with ast, Rust and Go with the optional
Studio readers and script imports with regexes (import ... from, require(), <script src>,
fetch("/api/...") which points at the server file). It returns file-level
edges; map_model.edges() collapses them to boxes, once the claims say which
box owns which file.

Heuristic, like codemap v1: a data-only import is still drawn as "calls".
Capped at MAX_FILES files and MAX_BYTES per file. Cached per repo on HEAD plus
the path and modified time of every scanned file. Changing an older file
therefore refreshes the arrows too.
"""
import ast
import os
import posixpath
import re
import stat
import threading
from pathlib import Path

from sources import map_store

MAX_FILES = 2000
MAX_BYTES = 1024 * 1024
PY = {".py"}
SCRIPT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
JS = {*SCRIPT, ".html"}
NATIVE = {".go", ".rs"}
# not code that runs: proof runs, docs, fixtures, vendored and built trees
SKIP_DIRS = {"node_modules", "__pycache__", "docs", "tests", "test", "fixtures", "dist", "build",
             "venv", "site-packages", "concepts"}
SERVER_FILES = ("server.py", "app.py", "main.py", "server.js")

_CACHE = {}
_LOCK = threading.Lock()

JS_IMPORT = re.compile(r"""(?:\bimport\s+(?:[^'"`;]*?\s+from\s+)?|\brequire\(\s*)['"]([^'"\n]+)['"]""")
SCRIPT_SRC = re.compile(r"""<script[^>]*\bsrc=["']([^"']+)["']""", re.I)
FETCH = re.compile(r"""\b(?:fetch|EventSource)\(\s*['"`](/api/[^'"`\s]*)""")


def walk(repo, extensions=None):
    """[(relpath, mtime_ns)] of the code files, sorted, at most MAX_FILES.
    Only regular files count: a symlink (it can point outside the repo) or a
    named pipe with a .py name (opening it would block the snapshot) is
    skipped. os.walk does not follow folder symlinks."""
    repo = Path(repo)
    out = []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS and d not in {"target", "vendor"})
        for name in sorted(filenames):
            suffix = os.path.splitext(name)[1].lower()
            if suffix not in (extensions or PY | JS | NATIVE) and not (name == "go.mod" and (not extensions or ".go" in extensions)):
                continue
            p = os.path.join(dirpath, name)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
                continue
            out.append((Path(p).relative_to(repo).as_posix(), st.st_mtime_ns))
            if len(out) >= MAX_FILES:
                return out
    return out


def read_source(repo, rel):
    """The text of one scanned file, or None. Opened without following a
    symlink and without blocking, checked to be a regular file inside the
    repo, and read to at most MAX_BYTES (a file that grew past the cap since
    walk() saw it is skipped, not read whole)."""
    try:
        fd = _source_fd(repo, rel)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks, size = [], 0
        while size <= MAX_BYTES:
            b = os.read(fd, min(65536, MAX_BYTES + 1 - size))
            if not b:
                break
            chunks.append(b)
            size += len(b)
        if size > MAX_BYTES:
            return None
        return b"".join(chunks).decode("utf-8", errors="replace")
    except OSError:
        return None
    finally:
        os.close(fd)


def _source_fd(repo, rel):
    """Open each folder relative to its parent, refusing links at every hop
    (map_store.open_in_checkout, shared with proof hashing)."""
    return map_store.open_in_checkout(repo, rel)


def scan(repo):
    """{"files": [...], "edges": [{"from", "to", "kind"}], "cached": bool}."""
    repo = Path(repo)
    files = walk(repo)
    key = (map_store.head(repo), tuple(files))
    with _LOCK:
        hit = _CACHE.get(str(repo))
        if hit and hit[0] == key:
            return dict(hit[1], cached=True)
    known = {f for f, _ in files if Path(f).name != "go.mod"}
    server = next((s for s in SERVER_FILES if s in known), None)
    edges = []
    native = tuple((f, m) for f, m in files if f.endswith((".go", ".rs", "/go.mod")) or f == "go.mod")
    if native:
        from sources import map_languages
        try:
            _, _, _, links, _ = map_languages.index(str(repo), native)
            edges.extend({"from": src, "to": dst, "kind": "import"} for src, dst in links if src != dst)
        except ImportError:
            pass  # The basic map also works without the optional Studio readers.
    for rel, _ in files:
        if rel not in known or rel.endswith((".go", ".rs")):
            continue
        text = read_source(repo, rel)
        if text is None:
            continue
        if rel.endswith(".py"):
            targets = [(t, "import") for t in _py_targets(rel, text, known)]
        else:
            targets = _js_targets(rel, text, known, server)
        seen = set()
        for to, kind in targets:
            if to != rel and (to, kind) not in seen:
                seen.add((to, kind))
                edges.append({"from": rel, "to": to, "kind": kind})
    result = {"files": sorted(known), "edges": edges}
    with _LOCK:
        _CACHE[str(repo)] = (key, result)
    return dict(result, cached=False)


# ── Python ────────────────────────────────────────────────
def _py_module_file(dotted, base, known):
    """The repo file for a dotted module name, tried from the repo root then
    from the importing file's folder (scripts run with their folder on the path)."""
    rel = dotted.replace(".", "/")
    for root in ("", base):
        stem = posixpath.join(root, rel) if root else rel
        for cand in (stem + ".py", stem + "/__init__.py"):
            if cand in known:
                return cand
    return None


def _py_targets(rel, text, known):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    base = posixpath.dirname(rel)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                f = _py_module_file(a.name, base, known)
                if f:
                    out.append(f)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                pkg = base
                for _ in range(node.level - 1):
                    pkg = posixpath.dirname(pkg)
                mod = posixpath.join(pkg, (node.module or "").replace(".", "/")).strip("/").replace("/", ".")
                search_base = ""
            else:
                mod, search_base = node.module or "", base
            for a in node.names:
                sub = _py_module_file(f"{mod}.{a.name}" if mod else a.name, search_base, known)
                f = sub or (_py_module_file(mod, search_base, known) if mod else None)
                if f:
                    out.append(f)
    return out


# ── JavaScript and HTML ───────────────────────────────────
def _js_file(spec, rel, known):
    spec = spec.split("?", 1)[0].split("#", 1)[0]
    if spec.startswith(("http:", "https:", "//", "data:")):
        return None
    if spec.startswith("/"):
        path = spec.lstrip("/")
    elif spec.startswith("."):
        path = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec))
    else:
        return None                        # a package, not a repo file
    return script_file(path, known)


def script_file(path, known):
    if path in known:
        return path
    stem, ext = posixpath.splitext(path)
    if ext in (".js", ".mjs", ".cjs"):
        for suffix in {".js": (".ts", ".tsx"), ".mjs": (".mts",), ".cjs": (".cts",)}[ext]:
            if stem + suffix in known:
                return stem + suffix
    for base in (path, path + "/index"):
        matches = [base + ext for ext in SCRIPT if base + ext in known]
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def _js_targets(rel, text, known, server):
    out = []
    for m in JS_IMPORT.finditer(text):
        f = _js_file(m.group(1), rel, known)
        if f:
            out.append((f, "import"))
    if rel.endswith(".html"):
        for m in SCRIPT_SRC.finditer(text):
            f = _js_file(m.group(1), rel, known)
            if f:
                out.append((f, "script"))
    if server and FETCH.search(text):
        out.append((server, "fetch"))
    return out
