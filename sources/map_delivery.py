"""Read local workflow definitions and optional project-owned journey examples.

Configuration is data only. Never run a command from a checkout or forward
command bodies, environment variables, logs or workflow inputs to the map.
"""
import json
import os
import re
import stat
from functools import lru_cache
from pathlib import Path

from sources import map_edges, map_store
from sources.codemap_iac.iac import parse_yaml_lite

JOURNEYS = ".codemap/journeys.json"
RUNS = ".codemap/workflow-runs.json"
GITHUB = ".github/workflows"
LIMIT = 256 * 1024


def manifest(repo):
    root = Path(repo)
    paths = [JOURNEYS, RUNS, ".gitlab-ci.yml"]
    if not (root / ".github").is_symlink() and not (root / GITHUB).is_symlink():
        try:
            names = sorted(n for n in os.listdir(root / GITHUB) if n.endswith((".yml", ".yaml")))
            paths.extend(f"{GITHUB}/{n}" for n in names[:65])
        except OSError:
            pass
    out = []
    for rel in paths:
        if rel.startswith(".codemap/") and (root / ".codemap").is_symlink():
            continue
        try:
            s = (root / rel).lstat()
            if stat.S_ISREG(s.st_mode):
                out.append((rel, s.st_mtime_ns, s.st_size, s.st_ino))
        except OSError:
            pass
    return tuple(out)


def _label(value, limit=120):
    return value[:limit] if isinstance(value, str) else ""


def _names(value):
    if isinstance(value, str):
        value = value.strip("[]").split(",")
    if isinstance(value, dict):
        value = list(value)
    if not isinstance(value, list):
        return []
    return [n.strip(" '\"") for n in value if isinstance(n, str) and n.strip()][:100]


def _job_lines(text, gitlab):
    """Only workflow job keys count, even if a trigger shares the job name."""
    lines = {}
    inside, depth = gitlab, 0 if gitlab else None
    for line, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        key = raw.strip().partition(":")[0].strip(" '\"")
        if not gitlab and indent == 0:
            inside = key == "jobs"
            continue
        if inside:
            if depth is None:
                depth = indent
            if indent == depth:
                lines[key] = line
    return lines


def _workflow(rel, text):
    doc = parse_yaml_lite(text)
    gitlab = rel == ".gitlab-ci.yml"
    jobs = doc if gitlab else doc.get("jobs")
    if not isinstance(jobs, dict):
        raise ValueError("missing jobs")
    stages = _names(doc.get("stages")) or ["build", "test", "deploy"]
    lines = _job_lines(text, gitlab)
    rows = []
    for name, job in jobs.items():
        if not isinstance(job, dict) or not re.fullmatch(r"[\w .:-]{1,100}", name) or name.startswith("."):
            continue
        if gitlab and not any(k in job for k in ("script", "trigger", "extends")):
            continue
        steps = []
        for i, step in enumerate(job.get("steps") or [], 1):
            if isinstance(step, dict):
                steps.append(_label(step.get("name")) or _label(step.get("uses")) or f"Step {i}")
        needs = job.get("needs")
        if isinstance(needs, list):
            needs = [x.get("job") if isinstance(x, dict) else x for x in needs]
        env = job.get("environment")
        line = lines.get(name)
        rows.append({"id": name, "name": _label(job.get("name")) or name, "line": line,
                     "environment": _label(env.get("name") if isinstance(env, dict) else env),
                     "stage": _label(job.get("stage")) or ("test" if gitlab else ""),
                     "manual": job.get("when") == "manual", "steps": steps[:100],
                     "needs": None if gitlab and "needs" not in job else _names(needs)})
    if not rows or len(rows)>100:
        raise ValueError("unsupported jobs")
    for job in rows:
        if job["needs"] is None:
            if job["stage"] not in stages:
                raise ValueError("unknown stage")
            earlier = stages[:stages.index(job["stage"])]
            job["needs"] = [r["id"] for r in rows if r["stage"] in earlier]
    return {"path": rel, "name": _label(doc.get("name")) or Path(rel).name,
            "provider": "GitLab" if gitlab else "GitHub Actions",
            "events": [] if gitlab else _names(doc.get("on")), "jobs": rows}


_SENSITIVE = re.compile(r"authorization|cookie|passw(or)?d|secret|token|privatekey|apikey|accesskey|credential|sessionid", re.I)


def _public(value):
    if isinstance(value, list):
        return [_public(item) for item in value]
    if isinstance(value, dict):
        return {k: "[hidden]" if _SENSITIVE.search(re.sub("[^a-zA-Z]", "", k)) else _public(v)
                for k, v in value.items()}
    return value


def _journeys(data):
    if not isinstance(data, list) or len(data)>50:
        raise ValueError("expected journeys")
    result = []
    for item in data:
        name, steps = item["name"], item["steps"]
        if not _label(name) or not isinstance(steps, list) or not 1<=len(steps)<=50:
            raise ValueError("invalid journey")
        if any(j["name"] == _label(name) for j in result):
            raise ValueError("duplicate journey")
        row = {"name": _label(name), "steps": []}
        for step in steps:
            hop = {k:_label(step.get(k), 260) for k in ("from","to","title","code")}
            if not all(hop[k] for k in ("from","to","title")):
                raise ValueError("invalid step")
            for k in ("input","expected","actual"):
                if k in step:
                    value = json.dumps(_public(step[k]), ensure_ascii=False, sort_keys=True, allow_nan=False)
                    if len(value)>4000:
                        raise ValueError("example too large")
                    hop[k] = value
            row["steps"].append(hop)
        result.append(row)
    return result


def scan(repo):
    files = manifest(repo)
    return _read(str(repo), files, map_store.head(repo) if any(p[0]==RUNS for p in files) else "")


@lru_cache(maxsize=8)
def _read(repo, files, head):
    out = {"workflows": [], "journeys": [], "invalid": []}
    runs = {}
    for rel, _, size, _ in files:
        try:
            if size>LIMIT or len(out["workflows"])>=64:
                raise ValueError("file limit")
            text = map_edges.read_source(repo, rel)
            if rel == JOURNEYS:
                out["journeys"] = _journeys(json.loads(text))
            elif rel == RUNS:
                data = json.loads(text)
                if not isinstance(data, dict):
                    raise ValueError("invalid runs")
                runs = data
            else:
                out["workflows"].append(_workflow(rel, text))
        except (AttributeError, TypeError, ValueError, KeyError, IndexError, RecursionError):
            out["invalid"].append(rel)
    for flow in out["workflows"]:
        run = runs.get(flow["path"])
        if not isinstance(run, dict) or not isinstance(run.get("jobs"), dict):
            continue
        example = run.get("example") is True
        if not example and (not head or head != run.get("sha")):
            flow["stale"] = True
            continue
        flow["run"] = "Example run" if example else "Saved run · "+head[:8]
        for job in flow["jobs"]:
            status = run["jobs"].get(job["id"])
            if status in ("success", "failure", "cancelled", "skipped", "in_progress", "waiting"):
                job["status"] = status
    return out
