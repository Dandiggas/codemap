"""Read infrastructure declarations in the project's primary checkout.

Reuse CodeMap's format parsers. Never run a build, a repo script or a cloud
query. The stream compares the same manifest that keys the parsed result.
"""
import json
import os
import re
import stat
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from sources import map_edges
from sources.codemap_iac import iac, iac_cdk, iac_cfn, iac_k8s

SKIP = map_edges.SKIP_DIRS | {"target", "out", "coverage", "vendor", "release", "changes"}
FORMATS = (".tf", ".yml", ".yaml", ".json", ".ts", ".py")
MAX_TOTAL = 24 * 1024 * 1024


def manifest(repo):
    root = Path(repo)
    candidates = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP)
        for name in sorted(names):
            if name.startswith(".") or not name.lower().endswith(FORMATS):
                continue
            if name.lower().startswith(("credentials.", "secrets.", "package-lock.", "tsconfig.")):
                continue
            p = Path(folder) / name
            try:
                s = p.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(s.st_mode) or not s.st_size:
                continue
            candidates.append((p.relative_to(root).as_posix(), s.st_mtime_ns, s.st_size, s.st_ino))
            if len(candidates) > map_edges.MAX_FILES:
                return tuple(candidates)
    return tuple(candidates)


# Preserve line numbers and quoted paths such as "${bucket.arn}/*".
_STRINGS = r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"""
_COMMENTS = re.compile(_STRINGS + r"|(?P<comment>//[^\n]*|\#[^\n]*|/\*.*?(?:\*/|\Z))", re.S)


def _uncomment(text):
    return _COMMENTS.sub(lambda m: re.sub(r"[^\n]", " ", m[0]) if m.lastgroup else m[0], text)


def _parse(rel, text):
    path = Path(rel)
    suffix = path.suffix.lower()
    if suffix in (".py", ".ts"):
        text = _uncomment(text)
        if suffix == ".py" and iac_cdk.is_cdk_py(text):
            return iac_cdk.parse_cdk_py(text, rel)
        if suffix == ".ts" and iac_cdk.is_cdk_ts(text):
            return iac_cdk.parse_cdk_ts(text, rel)
        return None
    parsed = json.loads(text) if suffix == ".json" else iac.parse_yaml_lite(text)
    doc = parsed if isinstance(parsed, dict) else {}
    if iac_cfn.is_serverless_doc(doc):
        return iac_cfn.parse_serverless_doc(doc, text, rel)
    if iac_cfn.is_cfn_doc(doc):
        return iac_cfn.parse_cfn_doc(doc, text, rel)
    if suffix != ".json":
        return iac_k8s.parse_doc(path.name, rel, text, doc)


def _actions(row):
    return [a for a in row.get("actions", []) if isinstance(a, str)
            and re.fullmatch(r"[\w*:?. -]+(?: \(cdk\))?", a) and len(a) <= 120]


def _display(model):
    # Exclude attributes, policy documents, arbitrary ARN strings and environment values.
    nodes = {}
    edges = []
    for row in model["resources"]:
        node = {k: row[k] for k in ("id", "rtype", "name", "source_file", "line")}
        if not all(isinstance(node[k], str) for k in ("id", "rtype", "name", "source_file")):
            continue
        node["group"] = iac.group_of(node["id"])
        nodes[node["id"]] = node
    for row in model["connections"]:
        if row["src"] not in nodes or row["dst"] not in nodes:
            continue
        edge = {k: row.get(k) for k in ("src", "dst", "mechanism", "role", "evidence")}
        edge["effect"] = row.get("effect") if row.get("effect") in ("Allow", "Deny") else None
        edge["actions"] = _actions(row)
        edges.append(edge)
    for role in model["roles"]:
        grants = []
        for g in role["grants"]:
            target = g.get("on")
            local = isinstance(target, str) and target in nodes
            kind = (role["id"].startswith("k8s:") and isinstance(target, str)
                    and re.fullmatch(r"[a-z0-9.*-]*/[a-z0-9.*/-]+", target))
            grants.append({"target": target if local else None, "kind": target if kind else None,
                           "actions": _actions(g),
                           "effect": g.get("effect") if g.get("effect") in ("Allow", "Deny") else None})
        for identity in set([role["id"], *role["attached_to"]]):
            if identity in nodes:
                nodes[identity].setdefault("roles", []).append({"name": role["name"], "grants": grants})
    return list(nodes.values()), edges


def scan(repo):
    return _scan(str(repo), manifest(repo))


@lru_cache(maxsize=8)
def _scan(repo, files):
    result = {"resources": [], "connections": [], "partial": len(files) > map_edges.MAX_FILES}
    tf = defaultdict(list)
    budget = MAX_TOTAL

    def add(parser, *args):
        try:
            model = parser(*args)
            if model:
                nodes, edges = _display(model)
                result["resources"].extend(nodes)
                result["connections"].extend(edges)
        except Exception:
            # One malformed stack must not take down the other stacks or the live map.
            result["partial"] = True

    for rel, _, size, _ in files[:map_edges.MAX_FILES]:
        if rel.lower().endswith((".ts", ".py")) and size > iac_cdk.MAX_BYTES:
            continue
        if size > min(budget, map_edges.MAX_BYTES):
            result["partial"] = True
            continue
        budget -= size
        text = map_edges.read_source(repo, rel)
        if text is None:
            result["partial"] = True
        elif rel.lower().endswith(".tf"):
            tf[str(Path(rel).parent)].append((rel, _uncomment(text)))
        else:
            add(_parse, rel, text)
    for files_in_module in tf.values():
        add(iac.parse_terraform_files, files_in_module)
    return result
