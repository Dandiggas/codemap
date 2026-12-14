"""CodeMap plan-first (EST-296): plans in the snapshot and the feed, and /api/map/source."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import server
from sources import map_edges, map_plan, map_store, map_stream

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "map-plan.py"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def plan(**over):
    p = {
        "schema": 1, "ticket": "DEMO-1", "title": "Demo app: real items",
        "written_at": "2026-11-19T00:00:00+00:00",
        "legend": {"runs": [{"id": "web", "label": "the browser", "colour": "blue"},
                            {"id": "server", "label": "server.py (Python)", "colour": "green"}]},
        "steps": [
            {"id": "page", "n": 1, "under": None, "title": "The page asks for items", "runs": "web",
             "changes": [], "files": ["web/app.js"]},
            {"id": "items", "n": 2, "under": None, "title": "The items endpoint", "runs": "server",
             "changes": [1], "files": ["api/items.py"]}],
        "hops": [{"from": "page", "to": "items", "label": "GET /api/items"}],
        "changes": [{"n": 1, "text": "Real data.", "benefit": "the developer."}],
    }
    p.update(over)
    return p


@pytest.fixture
def world(tmp_path, monkeypatch):
    map_edges._CACHE.clear()
    repo = tmp_path / "demo"
    (repo / "api").mkdir(parents=True)
    (repo / "web").mkdir()
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "server.py").write_text("from api import items\n")
    (repo / "api" / "__init__.py").write_text("")
    (repo / "api" / "items.py").write_text("def get():\n    return []\n")
    (repo / "web" / "app.js").write_text("fetch('/api/items')\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    d = map_plan.plans_dir(repo)
    d.mkdir(parents=True)
    (d / "DEMO-1.json").write_text(json.dumps(plan()))
    estate = tmp_path / "estate"
    monkeypatch.setenv("CODEMAP_REPOS", str(repo))
    monkeypatch.setenv("CODEMAP_HOME", str(estate))
    yield {"repo": repo, "estate": estate, "plan": d / "DEMO-1.json"}
    map_edges._CACHE.clear()


def get(path):
    return server.dispatch("GET", path, b"")


def touch(repo, file, ts):
    map_store.append_touch("demo", {"ts": ts, "repo": str(repo), "file": file, "agent": "Claude Code",
                                    "tool": "Edit", "session": "s"})


def test_snapshot_carries_the_plan_with_live_fields(world):
    touch(world["repo"], "api/items.py", time.time())
    d = get("/api/map?project=demo")[1]
    assert d["ok"] is True and [p["ticket"] for p in d["plans"]] == ["DEMO-1"]
    p = d["plans"][0]
    steps = {s["id"]: s for s in p["steps"]}
    assert steps["items"]["state"] == "building" and steps["items"]["pulse"] is True
    assert steps["page"]["state"] == "planned"
    assert {"x", "y", "col", "row", "dragged"} <= set(steps["items"])
    assert p["plan_state"] == "building" and p["changes"][0]["state"] == "building"
    assert p["_source"] == {"repo": str(world["repo"]), "file": "DEMO-1.json"}
    assert p["_checkout_name"] == "demo"
    assert {"legend", "changes"} <= set(p["layout"])
    json.dumps(d)


def test_plans_newest_first(world):
    d = map_plan.plans_dir(world["repo"])
    (d / "DEMO-2.json").write_text(json.dumps(plan(ticket="DEMO-2", written_at="2026-11-19T05:00:00+00:00")))
    assert [p["ticket"] for p in get("/api/map")[1]["plans"]] == ["DEMO-2", "DEMO-1"]


def test_plan_edit_and_files_verb_change_the_watch_key(world):
    repos = map_stream.checkouts([str(world["repo"])])
    map_stream.snapshot("demo")
    a = map_stream.watch_key("demo", repos)
    assert map_stream.watch_key("demo", repos) == a
    world["plan"].write_text(json.dumps(plan(title="Edited")))
    b = map_stream.watch_key("demo", repos)
    assert b > a
    out = subprocess.run([sys.executable, str(CLI), "files", str(world["plan"]), "page", "web"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert map_stream.watch_key("demo", repos) > b
    (map_plan.plans_dir(world["repo"]) / "DEMO-1.excalidraw").write_text("{}")
    c = map_stream.watch_key("demo", repos)
    assert c > b


def test_invalid_plan_reaches_invalid(world):
    (map_plan.plans_dir(world["repo"]) / "DEMO-9.json").write_text(json.dumps(plan(ticket="DEMO-9", steps="no")))
    d = get("/api/map")[1]
    bad = [i for i in d["invalid"] if i["kind"] == "plan"]
    assert bad and bad[0]["file"] == "DEMO-9.json" and bad[0]["repo"] == str(world["repo"])
    assert [p["ticket"] for p in d["plans"]] == ["DEMO-1"]


def test_snapshot_with_no_repos_has_plans_key(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEMAP_REPOS", str(tmp_path / "missing"))
    monkeypatch.setenv("CODEMAP_HOME", str(tmp_path / "estate"))
    d = get("/api/map")[1]
    assert d["plans"] == []


def test_dragged_step_keeps_its_place(world):
    get("/api/map")
    status, d = server.dispatch("POST", "/api/action/map/layout", json.dumps(
        {"repo": str(world["repo"]), "plan": "DEMO-1", "step": "items", "x": 900, "y": 700}).encode())
    assert d["ok"] is True, d
    items = next(s for s in get("/api/map")[1]["plans"][0]["steps"] if s["id"] == "items")
    assert (items["x"], items["y"], items["dragged"]) == (900, 700, True)


# ── /api/map/source ───────────────────────────────────────
def src(repo, path, step="items", ticket="DEMO-1"):
    return get(f"/api/map/source?repo={repo}&ticket={ticket}&step={step}&path={path}")


def test_source_returns_the_file_as_it_is_now(world):
    status, d = src(world["repo"], "api/items.py")
    assert status == 200 and d == {"ok": True, "path": "api/items.py", "text": "def get():\n    return []\n", "cut": False}


def test_source_folder_step_owns_its_files(world):
    world["plan"].write_text(json.dumps(plan(steps=[dict(plan()["steps"][0]), dict(plan()["steps"][1], files=["api"])])))
    assert src(world["repo"], "api/items.py")[1]["ok"] is True


@pytest.mark.parametrize("case", ["repo", "not owned", "other step", "unknown step", "unknown ticket", "outside"])
def test_source_refuses(world, tmp_path, case):
    repo = world["repo"]
    if case == "repo":
        other = tmp_path / "other"
        other.mkdir()
        status, d = src(other, "api/items.py")
    elif case == "not owned":
        status, d = src(repo, "server.py")
    elif case == "other step":
        status, d = src(repo, "web/app.js")
    elif case == "unknown step":
        status, d = src(repo, "api/items.py", step="nope")
    elif case == "unknown ticket":
        status, d = src(repo, "api/items.py", ticket="DEMO-7")
    else:
        status, d = src(repo, "../../etc/passwd")
    assert d["ok"] is False and status in (403, 404), (case, status, d)


def test_source_refuses_a_symlink(world, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("private")
    target = world["repo"] / "api" / "items.py"
    target.unlink()
    os.symlink(secret, target)
    status, d = src(world["repo"], "api/items.py")
    assert d["ok"] is False and "private" not in json.dumps(d)


def test_source_cuts_at_200_kb(world):
    (world["repo"] / "api" / "items.py").write_text("x" * (250 * 1024))
    status, d = src(world["repo"], "api/items.py")
    assert d["ok"] is True and d["cut"] is True
    assert len(d["text"].encode()) < 201 * 1024 and d["text"].endswith("(cut: the file is longer than 200 KB)")


def test_new_static_script_is_served():
    status, body = get("/static/map-plan.js")
    assert status == 200 and body["__type__"].startswith("text/javascript")
    assert "const Plan" in body["__bytes__"].decode()


def test_project_views_are_served():
    for name, mime in (("map-views.js", "text/javascript"), ("map-views.css", "text/css")):
        status, body = get("/static/" + name)
        assert status == 200 and body["__type__"].startswith(mime)
        assert b"ov-infra" in body["__bytes__"]


def test_infra_assets_are_served():
    for name, mime in (("map-infra.js", "text/javascript"), ("map-infra.css", "text/css")):
        status, body = get("/static/" + name)
        assert status == 200 and body["__type__"].startswith(mime)
        assert b"ic-wire" in body["__bytes__"]


def test_step_flow_assets_are_served():
    for name, mime in (("map-flow.js", "text/javascript"), ("map-flow.css", "text/css")):
        status, body = get("/static/" + name)
        assert status == 200 and body["__type__"].startswith(mime)
        assert b"step-flow" in body["__bytes__"]
