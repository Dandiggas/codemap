"""CodeMap plan-first (EST-296): scripts/map-plan.py, the one way into a plan file."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from sources import map_plan, map_plan_draw

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "map-plan.py"
SAMPLE = ROOT / "sources/orders_lab/changes/plans/ORD-1.json"


def run(*args, cwd=None):
    return subprocess.run([sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, cwd=cwd)


def block(plan):
    return "```codemap-plan\n" + json.dumps(plan, indent=2) + "\n```\n"


def demo(**over):
    p = json.loads(SAMPLE.read_text())
    p["steps"][1]["files"] = []
    p.update(over)
    return p


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    return r


def test_new_from_md_takes_the_first_codemap_plan_block(repo, tmp_path):
    md = tmp_path / "plan.md"
    md.write_text("# Plan\n\n```json\n{\"not\": \"this\"}\n```\n\n" + block(demo(ticket="EST-0", title="First"))
                  + "\n" + block(demo(ticket="EST-0", title="Second")))
    out = run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo)
    assert out.returncode == 0, out.stderr
    path = repo / "changes" / "plans" / "EST-310.json"
    assert out.stdout.splitlines()[0] == str(path)
    plan = json.loads(path.read_text())
    assert plan["ticket"] == "EST-310" and plan["title"] == "First"
    assert plan["source"]["plan_md"] and plan["source"]["plan_md"].endswith("plan.md")
    assert map_plan.check(plan) == []
    assert path.stat().st_mode & 0o777 == 0o644, "a normal repo file"


def test_new_from_md_refuses_a_bad_block(repo, tmp_path):
    md = tmp_path / "plan.md"
    bad = demo(ticket="EST-0")
    bad["hops"].append({"from": "release", "to": "nowhere", "label": "x"})
    md.write_text(block(bad))
    out = run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo)
    assert out.returncode == 2 and "unknown step" in out.stderr
    assert not (repo / "changes" / "plans" / "EST-310.json").exists()


def test_new_from_md_with_no_block(repo, tmp_path):
    md = tmp_path / "plan.md"
    md.write_text("# no block here\n")
    out = run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo)
    assert out.returncode == 2 and "codemap-plan" in out.stderr


def test_new_refuses_to_overwrite_without_force(repo, tmp_path):
    md = tmp_path / "plan.md"
    md.write_text(block(demo(ticket="EST-0")))
    assert run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo).returncode == 0
    again = run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo)
    assert again.returncode == 2 and "--force" in again.stderr
    assert run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo, "--force").returncode == 0


def test_new_future_written_at_becomes_now(repo, tmp_path):
    md = tmp_path / "plan.md"
    md.write_text(block(demo(ticket="EST-0", written_at="2999-01-01T00:00:00+00:00")))
    assert run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo).returncode == 0
    plan = json.loads((repo / "changes/plans/EST-310.json").read_text())
    assert plan["written_at"] < "2999"


def test_new_skeleton(repo):
    out = run("new", "--ticket", "EST-311", "--title", "Empty plan", "--repo", repo)
    assert out.returncode == 0, out.stderr
    plan = json.loads((repo / "changes/plans/EST-311.json").read_text())
    assert plan["title"] == "Empty plan" and plan["steps"] == [] and plan["legend"]["runs"]
    assert run("check", repo / "changes/plans/EST-311.json").returncode == 0


def _new(repo, tmp_path):
    md = tmp_path / "plan.md"
    md.write_text(block(demo(ticket="EST-0")))
    assert run("new", "--ticket", "EST-310", "--from-md", md, "--repo", repo).returncode == 0
    return repo / "changes/plans/EST-310.json"


def test_files_and_captured_keep_written_at(repo, tmp_path):
    path = _new(repo, tmp_path)
    before = json.loads(path.read_text())["written_at"]
    out = run("files", path, "read", "sources/a.py", "web/")
    assert out.returncode == 0, out.stderr
    out = run("captured", path, "read", "docs/proof/EST-310/payloads/04.json")
    assert out.returncode == 0, out.stderr
    plan = json.loads(path.read_text())
    start = next(s for s in plan["steps"] if s["id"] == "read")
    assert start["files"] == ["sources/a.py", "web/"]
    assert start["captured"] == "docs/proof/EST-310/payloads/04.json"
    assert plan["written_at"] == before


def test_files_refuses_bad_input(repo, tmp_path):
    path = _new(repo, tmp_path)
    before = path.read_text()
    assert run("files", path, "nope", "a.py").returncode == 2
    assert run("files", path, "read", "../x.py").returncode == 2
    assert path.read_text() == before


def test_check_exits_2_on_a_bad_plan_and_warns_on_a_changed_step_with_no_files(repo, tmp_path):
    path = _new(repo, tmp_path)
    ok = run("check", path)
    assert ok.returncode == 0 and "lists no files" in ok.stderr
    plan = json.loads(path.read_text())
    plan["steps"][0]["runs"] = "mars"
    path.write_text(json.dumps(plan))
    bad = run("check", path)
    assert bad.returncode == 2 and "legend" in bad.stderr


def test_check_refuses_a_file_named_wrong(repo, tmp_path):
    path = _new(repo, tmp_path)
    wrong = path.with_name("EST-999.json")
    wrong.write_text(path.read_text())
    out = run("check", wrong)
    assert out.returncode == 2 and "EST-310.json" in out.stderr


# ── Excalidraw verbs ──────────────────────────────────────



def test_new_from_excalidraw_writes_the_plan_and_copies_the_drawing(repo, tmp_path):
    scene = map_plan_draw.to_excalidraw(demo())
    scene["elements"].append({"id": "stray", "type": "text", "x": 3000, "y": 50, "width": 80, "height": 20,
                              "text": "ask about shipping", "originalText": "ask about shipping", "fontSize": 16,
                              "containerId": None, "isDeleted": False})
    src = tmp_path / "x.excalidraw"
    src.write_text(json.dumps(scene))
    out = run("new", "--ticket", "ORD-1", "--from-excalidraw", src, "--repo", repo)
    assert out.returncode == 0, out.stderr
    path = repo / "changes/plans/ORD-1.json"
    assert out.stdout.splitlines()[0] == str(path)
    assert "unplaced: text 'ask about shipping' at (3000, 50)" in out.stdout
    plan = json.loads(path.read_text())
    assert map_plan.check(plan) == []
    assert len(plan["steps"]) == 2 and len(plan["hops"]) == 1 and len(plan["changes"]) == 1
    assert plan["source"]["excalidraw"] == "changes/plans/ORD-1.excalidraw"
    assert (repo / "changes/plans/ORD-1.excalidraw").read_text() == src.read_text()


def test_new_from_excalidraw_refuses_a_drawing_that_is_not_a_plan(repo, tmp_path):
    src = tmp_path / "x.excalidraw"
    scene = map_plan_draw.to_excalidraw(demo())
    for e in scene["elements"]:                     # a hop label longer than 40 characters
        if e["id"] == "hop:read:release:label":
            e["text"] = e["originalText"] = "x" * 60
    src.write_text(json.dumps(scene))
    out = run("new", "--ticket", "ORD-1", "--from-excalidraw", src, "--repo", repo)
    assert out.returncode == 2 and "longer than 40" in out.stderr
    assert not (repo / "changes/plans").exists() or not list((repo / "changes/plans").iterdir())


def test_draw_writes_the_drawing_and_refuses_to_overwrite_original(repo, tmp_path):
    path = _new(repo, tmp_path)
    plan = json.loads(path.read_text())
    plan["source"]["excalidraw"] = None             # a plan from markdown names no drawing
    path.write_text(json.dumps(plan))
    out = run("draw", path)
    assert out.returncode == 0, out.stderr
    drawing = path.with_suffix(".excalidraw")
    assert json.loads(drawing.read_text())["type"] == "excalidraw"
    assert run("draw", path).returncode == 0, "the agent's own drawing may be redrawn"
    plan = json.loads(path.read_text())
    plan["source"]["excalidraw"] = "changes/plans/EST-310.excalidraw"   # now it is the developer's drawing
    path.write_text(json.dumps(plan))
    drawing.write_text('{"original": true}')
    again = run("draw", path)
    assert again.returncode == 2 and "--force" in again.stderr
    assert drawing.read_text() == '{"original": true}'
    assert run("draw", path, "--force").returncode == 0
    assert json.loads(drawing.read_text())["type"] == "excalidraw"
