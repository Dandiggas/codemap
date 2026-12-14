"""Map local handlers without importing the target. Join requests by file and line."""

import ast
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from sources import map_edges, map_store, map_capture, map_languages

LAB = Path(__file__).parent.resolve() / "orders_lab"
TYPES = {"str", "int", "float", "bool", "dict", "list", "None"}


def label(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Subscript):
        return label(node.value)
    return getattr(node, "id", getattr(node, "attr", ""))


def route(fn):
    for deco in fn.decorator_list:
        if (
            isinstance(deco, ast.Call)
            and label(deco.func) in {"route", "get", "post", "put", "patch", "delete"}
            and deco.args
        ):
            return label(deco.func).upper() + " " + label(deco.args[0])
    if fn.name in {
        "handler",
        "lambda_handler",
        "dispatch",
        "do_GET",
        "do_POST",
        "main",
    }:
        return fn.name


def calls(root):
    if isinstance(
        root, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
    ):
        return
    for child in ast.iter_child_nodes(root):
        yield from calls(child)
    if isinstance(root, ast.Call):
        fn = root.func
        if isinstance(fn, ast.Name):
            yield fn.id
        elif isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
            yield fn.value.id + "." + fn.attr


@lru_cache(maxsize=6)
def index(repo, files):
    entries = []
    methods = {}
    contracts = {}
    warnings = []
    budget = 16000000
    for rel, mtime in files:
        text = map_edges.read_source(repo, rel)
        if text is None:
            warnings.append(f"Could not read {rel}.")
            continue
        budget -= len(text)
        if budget < 0:
            warnings.append("Reached the Python source limit.")
            break
        try:
            tree = ast.parse(text)
        except (ValueError, RecursionError, SyntaxError):
            warnings.append(f"Could not parse {rel}.")
            continue
        module = rel[:-3].replace("/", ".")
        imports = {}
        shapes = {}
        functions = []
        for item in tree.body:
            if isinstance(item, ast.ImportFrom):
                prefix = module.split(".")[: -item.level] if item.level else []
                if item.module:
                    prefix.append(item.module)
                for a in item.names:
                    imports[a.asname or a.name] = ".".join(prefix + [a.name])
            if isinstance(item, ast.Import):
                for a in item.names:
                    imports[a.asname or a.name] = a.name
            if isinstance(item, ast.ClassDef):
                if not item.keywords and any(
                    label(b) == "TypedDict" for b in item.bases
                ):
                    shapes[item.name] = {
                        v.target.id: label(v.annotation)
                        for v in item.body
                        if isinstance(v, ast.AnnAssign)
                        and isinstance(v.target, ast.Name)
                        and label(v.annotation) in TYPES
                    }
                functions.extend((item.name + ".", fn) for fn in item.body)
            else:
                functions.append(("", item))
        for cls, fn in functions:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            key = module + "." + cls + fn.name
            typ = label(fn.returns)
            expected = shapes.get(typ, typ if typ in TYPES else None)
            line = min([fn.lineno] + [d.lineno for d in fn.decorator_list])
            contracts[(rel, line, fn.name, mtime)] = expected
            step = dict(
                name=fn.name,
                file=rel,
                line=line,
                expected=expected,
                input={
                    a.arg: label(a.annotation) or "?"
                    for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs
                    if a.arg not in ("self", "cls")
                },
            )
            targets = []
            for stmt in fn.body:
                for name in calls(stmt):
                    first, sep, last = name.partition(".")
                    if first in imports:
                        targets.append(imports[first] + sep + last)
                    elif first in ("self", "cls"):
                        targets.append(module + "." + cls + last)
                    else:
                        targets.append(module + "." + name)
            methods[key] = (step, targets)
            title = route(fn)
            if title:
                entries.append((key, title))
    return paths_for(entries, methods), contracts, methods, warnings


def paths_for(entries, methods):
    paths = []
    for key, title in entries[:60]:
        steps = []

        def visit(node, parent, stack):
            if node not in methods or node in stack or len(steps) >= 60:
                return
            item, targets = methods[node]
            i = len(steps)
            steps.append(dict(item, id=i, parent=parent))
            for target in targets:
                visit(target, i, stack | {node})

        visit(key, None, set())
        paths.append(
            dict(
                id=key,
                name=title + " · " + steps[0]["file"],
                steps=steps,
                state="inferred",
            )
        )
    return paths


def difference(expected, step):
    if expected == "number" and step.get("kind") in ("float", "int"):
        return None
    if isinstance(expected, dict):
        if step.get("kind") != "dict":
            return "Expected an object"
        for key, kind in expected.items():
            if key not in step.get("fields", []):
                continue
            if key not in step["types"]:
                if "…" not in step["actual"]:
                    return key + " is missing"
            elif kind != step["types"][key]:
                return key + " · Expected " + kind + ", received " + step["types"][key]
    elif expected and step.get("kind") and expected != step["kind"]:
        return "Expected " + expected + ", received " + step["kind"]


def analyze(repo):
    """Static results only. CI must never load a developer's recorded requests."""
    files = map_edges.walk(repo, map_languages.EXTENSIONS | {".py"})
    py = tuple(
        (f, m)
        for f, m in files
        if f.endswith(".py") and not Path(f).name.startswith("test_")
    )
    others = tuple(
        (f, m)
        for f, m in files
        if not f.endswith((".py", "_test.go"))
        and not re.search(r"[.](test|spec)[.]", f)
    )
    inferred, contracts, methods, issues = index(str(repo), py)
    warning = None
    try:
        entries, other_methods, extra, _, more = map_languages.index(str(repo), others)
        issues = issues + more
        inferred = inferred + paths_for(entries, other_methods)
        methods = methods | other_methods
        contracts = contracts | extra
    except ImportError:
        warning = "Install requirements-studio.txt to discover Rust, Go, JavaScript and TypeScript."
    if len(files) >= map_edges.MAX_FILES:
        issues = issues + ["Reached the file limit."]
    return inferred, contracts, methods, warning, py + others, issues


def observe(repo, env=os.environ):
    inferred, contracts, _, warning, _, _ = analyze(repo)
    runs = []
    for f in map_capture.folder(repo, env).glob("*.json"):
        if not re.fullmatch("[a-f0-9]{20}", f.stem):
            continue
        try:
            run = json.loads(map_store.read_regular(f, 512 * 1024))
            if (
                not isinstance(run, dict)
                or run.get("id") != f.stem
                or not isinstance(run.get("started"), (float, int))
                or not isinstance(run.get("steps"), list)
                or not isinstance(run.get("name"), str)
            ):
                continue
            for step in run["steps"]:
                key = (step["file"], step["line"], step["name"], step["mtime"])
                step["expected"] = contracts.get(key)
                step["unmatched"] = key not in contracts
                if "actual" in step and run["state"] != "failed":
                    step["diff"] = difference(step["expected"], step)
            runs.append(run)
        except (ValueError, OSError, TypeError, KeyError, RecursionError):
            continue
    return dict(
        inferred=inferred,
        warning=warning,
        runs=sorted(runs, key=lambda x: x["started"], reverse=True)[:20],
        demo=Path(repo).resolve() == LAB,
    )


def source(repo, ident, number):
    """Resolve an existing step, never a user-supplied file path."""
    data = observe(repo)
    for path in data["inferred"] + data["runs"]:
        if path["id"] != ident or not 0 <= number < len(path["steps"]):
            continue
        step = path["steps"][number]
        if step.get("unmatched"):
            break
        text = map_edges.read_source(repo, step["file"])
        if not text:
            break
        if not step["file"].endswith(".py"):
            return map_languages.snippet(step, text)
        try:
            for fn in ast.walk(ast.parse(text)):
                if (
                    not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                    or fn.name != step["name"]
                ):
                    continue
                start = min([fn.lineno] + [d.lineno for d in fn.decorator_list])
                if start != step["line"]:
                    continue
                lines = text.splitlines()[start - 1 : fn.end_lineno]
                return dict(
                    text="\n".join(lines[:120])[:12000],
                    partial=len(lines) > 120 or len("\n".join(lines)) > 12000,
                )
        except (SyntaxError, RecursionError):
            break
    raise ValueError("The selected call has no matching source.")
