"""Read committed trees and GitHub results. Never check out files or run a build."""

import json
import re
import os
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from sources import map_infra, map_delivery, map_edges, map_store


def git(repo, *args, data=None):
    if not (Path(repo) / ".git").exists():
        raise ValueError("No Git history for this folder.")
    return subprocess.run(
        [
            "git",
            "--no-optional-locks",
            "--no-replace-objects",
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(repo),
            *args,
        ],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
        timeout=8,
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"),
    ).stdout


def refs(repo):
    head = map_store.head(repo)
    if not head:
        return {}
    lines = (
        git(
            repo,
            "for-each-ref",
            "--format=%(refname:short) %(objectname)",
            "refs/heads",
            "refs/remotes/origin",
        )
        .decode(errors="replace")
        .splitlines()
    )
    result = dict(line.rsplit(" ", 1) for line in lines)
    result["HEAD"] = head
    parents = git(repo, "rev-list", "--parents", "-n", "1", head).decode().split()
    if len(parents) > 1:
        result["HEAD^"] = parents[1]
    return {k: v for k, v in result.items() if re.fullmatch("[a-f0-9]{40,64}", v)}


def origin(repo):
    if not map_store.head(repo):
        return ""
    try:
        url = (
            git(
                repo, "config", "--local", "--no-includes", "--get", "remote.origin.url"
            )
            .decode()
            .strip()
        )
    except (subprocess.SubprocessError, UnicodeError):
        return ""
    m = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w-]+/[\w-][\w.-]*?)(?:\.git)?/?",
        url,
        re.ASCII,
    )
    return m[1] if m else ""


@lru_cache(maxsize=64)
def github(remote, path, interval):
    if not remote:
        raise ValueError("No GitHub origin for this project.")
    data = subprocess.run(
        ["gh", "api", "--hostname", "github.com", "repos/" + remote + "/" + path],
        cwd="/",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=12,
        check=True,
    )
    return json.loads(data.stdout)


def read(remote, path):
    return github(remote, path, int(time.time() // 30))


def pulls(remote):
    return [
        dict(
            number=p["number"],
            name=p["title"],
            head=p["head"]["sha"],
            base=p["base"]["sha"],
            branch=p["head"]["ref"],
            state="merged" if p.get("merged_at") else p["state"],
        )
        for p in read(remote, "pulls?state=all&per_page=50")
    ]


def runs(remote):
    return [
        dict(
            id=r["id"],
            name=r["name"] or r["path"],
            sha=r["head_sha"],
            branch=r["head_branch"],
            date=r["created_at"],
            state=r["conclusion"] or r["status"],
        )
        for r in read(remote, "actions/runs?per_page=30")["workflow_runs"]
    ]


def jobs(remote, ident):
    if not ident.isdecimal():
        raise ValueError("Invalid run.")
    return [
        dict(
            name=j["name"],
            state=j["conclusion"] or j["status"],
            steps=[
                dict(name=s["name"], state=s.get("conclusion") or s["status"])
                for s in j.get("steps", [])
            ],
        )
        for j in read(remote, "actions/runs/" + ident + "/jobs?per_page=100")["jobs"]
    ]


def deployments(remote):
    rows = []
    for d in read(remote, "deployments?per_page=5"):
        states = read(remote, f"deployments/{int(d['id'])}/statuses?per_page=1")
        rows.append(
            dict(
                name=d["environment"],
                sha=d["sha"],
                date=d["created_at"],
                state=states[0]["state"] if states else "No status",
            )
        )
    return rows


def blobs(repo, sha):
    raw = git(repo, "ls-tree", "-rlz", sha)
    files = []
    size = 0
    partial = False
    for item in raw.split(b"\0"):
        if not item.startswith(b"100"):
            continue
        info, rawpath = item.split(b"\t", 1)
        rel = rawpath.decode(errors="replace")
        parts = rel.split("/")
        workflow = rel.startswith(".github/workflows/") or rel == ".gitlab-ci.yml"
        if not rel.lower().endswith(map_infra.FORMATS) or any(
            p in ("", ".", "..") for p in parts
        ):
            continue
        if not workflow and any(
            p.startswith(".") or p in map_edges.SKIP_DIRS for p in parts
        ):
            continue
        if parts[0] == "changes" and not rel.endswith(".json"):
            continue
        _, _, oid, n = info.split()
        if (
            int(n) > map_edges.MAX_BYTES
            or size + int(n) > map_infra.MAX_TOTAL
            or len(files) >= map_edges.MAX_FILES
        ):
            partial = True
            continue
        size += int(n)
        files.append((rel, oid, int(n)))
    batch = git(
        repo, "cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid, _ in files)
    )
    pos = 0
    contents = {}
    for rel, oid, n in files:
        header = oid + b" blob " + str(n).encode() + b"\n"
        if not batch.startswith(header, pos):
            raise ValueError("Incomplete Git tree.")
        pos += len(header)
        contents[rel] = batch[pos : pos + n]
        pos += n + 1
    return contents, partial


@lru_cache(maxsize=12)
def tree(repo, sha):
    files, partial = blobs(repo, sha)
    plans = {}
    with tempfile.TemporaryDirectory() as tmp:
        for rel, data in files.items():
            if rel.startswith("changes/"):
                try:
                    row = json.loads(data)
                    if (
                        isinstance(row, dict)
                        and isinstance(row.get("ticket"), str)
                        and isinstance(row.get("title"), str)
                    ):
                        plans[rel] = dict(
                            ticket=row["ticket"],
                            title=row["title"],
                            branch=row.get("branch"),
                            plan=rel.startswith("changes/plans/"),
                        )
                except (ValueError, RecursionError):
                    pass
                continue
            dest = Path(tmp) / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        infra = map_infra.scan(tmp)
        workflows = map_delivery.scan(tmp)
    names = {
        r["id"]: r["rtype"] + " · " + r["name"] + " (" + r["source_file"] + ")"
        for r in infra["resources"]
    }
    items = set(names.values())
    for edge in infra["connections"]:
        items.add(
            names[edge["src"]]
            + " → "
            + names[edge["dst"]]
            + " "
            + str(edge["mechanism"] or "")
            + " "
            + str(edge["effect"] or "")
            + " "
            + ",".join(edge["actions"])
        )
    for w in workflows["workflows"]:
        for job in w["jobs"]:
            items.add(
                w["path"]
                + " · "
                + job["id"]
                + " ← "
                + (", ".join(job["needs"]) or "start")
            )
    return items, plans, partial or infra["partial"] or bool(workflows["invalid"])


def compare(repo, base, head, branch, pr=None):
    local = refs(repo)
    if not pr and (
        base not in local.values()
        or head not in local.values()
        or local.get(branch) != head
    ):
        raise ValueError("Branch changed. Refresh history.")
    if pr:
        try:
            base = git(repo, "merge-base", base, head).decode().strip()
        except subprocess.CalledProcessError:
            files = [
                f["filename"]
                for f in read(origin(repo), f"pulls/{pr}/files?per_page=100")
            ]
            return dict(
                files=files,
                plans=[],
                added=[],
                removed=[],
                notice="The commits are unavailable locally. Showing up to 100 files from GitHub.",
            )
    files = (
        git(
            repo,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--name-only",
            "-z",
            base,
            head,
        )
        .decode(errors="replace")
        .strip("\0")
        .split("\0")
    )
    files = [x for x in files if x]
    before, _, limited = tree(repo, base)
    after, records, partial = tree(repo, head)
    plans = {}
    for path, row in records.items():
        if path in files or row["branch"] == branch:
            plans[row["ticket"]] = row
    for row in records.values():
        if row["plan"] and row["ticket"] in plans:
            plans[row["ticket"]] = row
    return dict(
        files=files[:250],
        total=len(files),
        plans=list(plans.values()),
        added=sorted(after - before),
        removed=sorted(before - after),
        notice="Partial scan. Some files exceed the limits or could not be read."
        if limited or partial
        else "",
    )


def request(repo, params):
    mode = params.get("kind")
    remote = origin(repo)
    if mode == "refs":
        return dict(refs=refs(repo), branch=map_store.branch(repo), remote=remote)
    if mode == "compare":
        return compare(
            repo, params.get("base"), params.get("head"), params.get("branch")
        )
    if mode == "pulls":
        return dict(pulls=pulls(remote))
    if mode == "pr":
        for p in pulls(remote):
            if str(p["number"]) == params.get("id"):
                return compare(repo, p["base"], p["head"], p["branch"], p["number"])
    if mode == "runs":
        return dict(runs=runs(remote))
    if mode == "jobs":
        return dict(jobs=jobs(remote, params.get("id", "")))
    if mode == "deployments":
        return dict(deployments=deployments(remote))
    raise ValueError("Unknown selection.")
