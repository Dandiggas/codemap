"""Read named functions without loading the project. Only connect resolvable calls."""

from collections import defaultdict
from functools import lru_cache
from dataclasses import dataclass, field as factory
import posixpath
from pathlib import Path
import re
import sys
from sources import map_edges

EXTENSIONS = {
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rs",
}
FUNCTIONS = {
    "function_item",
    "function_declaration",
    "method_declaration",
    "method_definition",
    "arrow_function",
    "function_expression",
}
TYPES = {
    "bool": "bool",
    "boolean": "bool",
    "string": "str",
    "String": "str",
    "&str": "str",
    "number": "number",
    "int": "int",
    "float64": "float",
    "float32": "float",
    "void": "null",
    **{f"{p}{i}": "int" for p in "iu" for i in (8, 16, 32, 64, 128)},
}
ENTRY = {
    "main",
    "handler",
    "lambda_handler",
    "LambdaHandler",
    "Handler",
    "ServeHTTP",
    "GET",
    "POST",
    "PUT",
    "DELETE",
    "PATCH",
    "dispatch",
}


@lru_cache
def grammar(ext):
    bundled = Path(__file__).resolve().parents[1] / ".studio-deps"
    if bundled.is_dir() and str(bundled) not in sys.path:
        sys.path.append(str(bundled))
    from tree_sitter import Language

    if ext == ".go":
        from tree_sitter_go import language
    elif ext == ".rs":
        from tree_sitter_rust import language
    elif ext == ".tsx":
        from tree_sitter_typescript import language_tsx as language
    elif ext in {".ts", ".mts", ".cts"}:
        from tree_sitter_typescript import language_typescript as language
    else:
        from tree_sitter_javascript import language
    return Language(language())


def text(node):
    return node.text[:180].decode("utf8", "replace") if node else ""


def field(node, key):
    return node.child_by_field_name(key) if node else None


def nodes(root, skip=()):
    stack = [(root, False)]
    while stack:
        n, done = stack.pop()
        if done:
            yield n
        elif n.type not in skip:
            stack.append((n, True))
            stack.extend((c, False) for c in reversed(n.named_children))


@dataclass
class Scope:
    package: str = ""
    malformed: bool = False
    receivers: set = factory(default_factory=set)
    declarations: set = factory(default_factory=set)
    modules: dict = factory(default_factory=dict)
    symbols: dict = factory(default_factory=dict)


def rust_module(rel, path):
    """Resolve ordinary file modules, without expanding macros or path attributes."""
    parts = path.split("::")
    parent = Path(rel).parent
    base = (
        parent
        if Path(rel).stem in {"main", "lib", "mod"}
        else Path(rel).with_suffix("")
    )
    if parts[0] == "crate":
        parts.pop(0)
        base = next((d for d in (parent, *parent.parents) if d.name == "src"), parent)
    elif parts[0] == "self":
        parts.pop(0)
    while parts and parts[0] == "super":
        parts.pop(0)
        base = base.parent
    return str(base.joinpath(*parts))


def parse(rel, source):
    lang = grammar(Path(rel).suffix)
    from tree_sitter import Parser

    root = Parser(lang).parse(source.encode()).root_node
    routes = {}
    functions = []
    scope = Scope(malformed=root.has_error)
    for n in nodes(root):
        if n.type == "package_clause" and n.named_children:
            scope.package = text(n.named_children[0])
        elif n.type == "import_spec":
            path = text(field(n, "path"))[1:-1]
            alias = text(field(n, "name")) or path.split("/")[-1]
            if alias not in {"_", "."}:
                scope.modules[alias] = path
        elif n.type == "mod_item" and not field(n, "body") and n.parent == root:
            name = text(field(n, "name"))
            scope.modules[name] = rust_module(rel, name)
            scope.declarations.add(scope.modules[name])
        elif n.type == "use_declaration" and n.parent == root:
            arg = field(n, "argument")
            if not arg:
                continue
            path = text(field(arg, "path") if arg.type == "use_as_clause" else arg)
            if re.fullmatch(r"\w+(?:::\w+)+", path):
                prefix, name = path.rsplit("::", 1)
                alias = text(field(arg, "alias")) or name
                scope.symbols[alias] = (rust_module(rel, prefix), name)
                scope.modules[alias] = rust_module(rel, path)
        if n.type == "import_statement":
            path = text(field(n, "source"))[1:-1]
            if path.startswith("."):
                base = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
                for item in nodes(n):
                    if item.type == "import_specifier":
                        name = text(field(item, "name"))
                        scope.symbols[text(field(item, "alias")) or name] = (base, name)
        if n.type == "call_expression":
            method = text(field(n, "function")).split(".")[-1]
            if method not in {
                "get",
                "post",
                "put",
                "delete",
                "patch",
                "Handle",
                "HandleFunc",
                "GET",
                "POST",
            }:
                continue
            args = field(n, "arguments")
            if not args or len(args.named_children) < 2:
                continue
            path, fn = args.named_children[0], args.named_children[-1]
            if path.type in {
                "string",
                "interpreted_string_literal",
                "string_literal",
            } and fn.type in {"identifier", "field_identifier"}:
                routes[text(fn)] = method.upper() + " " + text(path)[1:-1]
        if n.type not in FUNCTIONS or n.has_error:
            continue
        decl = n.parent if n.parent.type == "variable_declarator" else n
        name = text(field(decl, "name"))
        body = field(n, "body")
        if not name.replace("$", "_").isidentifier() or not body:
            continue
        if n.type == "method_declaration":
            scope.receivers.add((name, decl.start_point.row + 1))
        params = field(n, "parameters")
        args = {}
        for p in params.named_children if params else [field(n, "parameter")]:
            key = text(field(p, "pattern") or field(p, "name") or p)
            if key and key != "self":
                args[key] = text(field(p, "type")).lstrip(": ") or "?"
        ret = text(field(n, "return_type") or field(n, "result")).lstrip(": ")
        if ret.startswith("Promise<"):
            ret = ret[8:-1]
        expected = TYPES.get(ret)
        calls = []
        for child in nodes(body, FUNCTIONS):
            if child.type != "call_expression":
                continue
            fn = text(field(child, "function"))
            if re.fullmatch(r"(?:self[.]|this[.]|Self::)?\w+", fn):
                calls.append(re.split(r"::|[.]", fn)[-1])
            elif rel.endswith(".go") and re.fullmatch(r"\w+[.]\w+", fn):
                calls.append(fn)
            elif rel.endswith(".rs") and re.fullmatch(r"\w+(?:::\w+)+", fn):
                calls.append(fn)
        step = dict(
            file=rel,
            name=name,
            line=decl.start_point.row + 1,
            input=args,
            expected=expected,
        )
        functions.append((step, decl.end_point.row + 1, calls[:60]))
    return functions, routes, scope


def go_modules(repo, files):
    roots = {}
    for rel, _ in files:
        if Path(rel).name == "go.mod":
            source = map_edges.read_source(repo, rel) or ""
            match = re.search(r'^\s*module\s+"?([^"\s]+)', source, re.M)
            roots[Path(rel).parent] = match[1] if match else ""
    return roots


def go_directory(rel, path, roots):
    for folder in Path(rel).parents:
        if folder in roots:
            module = roots[folder]
            if module and (path == module or path.startswith(module + "/")):
                target = folder / path[len(module) :].lstrip("/")
                owner = next(d for d in (target, *target.parents) if d in roots)
                if owner == folder:
                    return str(target)
            break


def candidates(rel, call, scope, roots, packages, known):
    """Return (file, symbol) pairs. Only one matching declaration can win."""
    if rel.endswith(".go"):
        qualifier, dot, name = call.rpartition(".")
        if dot:
            path = scope.modules.get(qualifier)
            folder = go_directory(rel, path, roots) if path else None
            if not folder or not name[0].isupper():
                return
            files = packages.get(folder, {})
            if len(files) == 1:
                for f in next(iter(files.values())):
                    yield f, name
        else:
            for f in packages[str(Path(rel).parent)].get(scope.package, []):
                yield f, name
        return
    if "::" in call:
        prefix, name = call.rsplit("::", 1)
        base = scope.modules.get(prefix)
        if not base and prefix.startswith(("crate::", "self::", "super::")):
            base = rust_module(rel, prefix)
        if not base:
            return
    elif call in scope.symbols:
        base, name = scope.symbols[call]
    else:
        yield rel, call
        return
    if rel.endswith(".rs"):
        for path in (base + ".rs", base + "/mod.rs"):
            if path in known:
                yield path, name
    else:
        path = map_edges.script_file(base, known)
        if path:
            yield path, name


@lru_cache(maxsize=5)
def index(repo, files):
    methods = {}
    names = defaultdict(list)
    contracts = {}
    entries = []
    pending = []
    roots = go_modules(repo, files)
    packages = defaultdict(lambda: defaultdict(list))
    known = {f for f, _ in files}
    links = set()
    warnings = []
    budget = 16000000
    for rel, mtime in files:
        if Path(rel).name == "go.mod":
            continue
        source = map_edges.read_source(repo, rel)
        if source is None:
            warnings.append(f"Could not read {rel}.")
            continue
        budget -= len(source)
        if budget < 0:
            warnings.append("Reached the script, Rust and Go source limit.")
            break
        funcs, routes, scope = parse(rel, source)
        if scope.malformed:
            warnings.append(f"Incomplete parse of {rel}.")
        if scope.package:
            packages[str(Path(rel).parent)][scope.package].append(rel)
        if rel.endswith(".rs"):
            for base in scope.declarations:
                for path in (base + ".rs", base + "/mod.rs"):
                    if path in known:
                        links.add((rel, path))
        for step, end, calls in funcs:
            name = step["name"]
            key = f"{rel}:{step['line']}:{name}"
            if (name, step["line"]) not in scope.receivers:
                names[rel, name].append(key)
            contracts[rel, step["line"], name, mtime] = step["expected"]
            methods[key] = (step, [])
            if name in routes or name in ENTRY:
                entries.append((key, routes.get(name, name)))
            pending.append((key, rel, calls, scope))
    for key, rel, calls, scope in pending:
        for call in calls:
            targets = [
                key
                for pair in candidates(rel, call, scope, roots, packages, known)
                for key in names.get(pair, [])
            ]
            if len(targets) == 1:
                methods[key][1].append(targets[0])
                target = methods[targets[0]][0]["file"]
                if rel != target:
                    links.add((rel, target))
    return entries, methods, contracts, sorted(links), warnings


def snippet(step, source):
    for fn, end, _ in parse(step["file"], source)[0]:
        if fn["name"] == step["name"] and fn["line"] == step["line"]:
            lines = source.splitlines()[fn["line"] - 1 : end]
            text = "\n".join(lines[:120])
            return dict(
                text=text[:12000], partial=len(lines) > 120 or len(text) > 12000
            )
    raise ValueError("No matching source.")
