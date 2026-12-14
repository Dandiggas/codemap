"""CodeMap live map (EST-296): the touch line the edit hook writes."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from adapters import map_touch
from sources import map_store

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def env(tmp_path):
    return {"CODEMAP_HOME": str(tmp_path / "estate")}


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "demo"
    (r / "sources").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    (r / "sources" / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(r), "add", "."], check=True)
    subprocess.run(["git", "-C", str(r), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "i"], check=True)
    return r


def edit(repo, tool="Edit", name="PostToolUse", **inp):
    return {"hook_event_name": name, "session_id": "sess1", "cwd": str(repo), "tool_name": tool,
            "tool_input": inp or {"file_path": str(repo / "sources" / "a.py")}}


def lines(env, project="demo"):
    p = map_store.touches_path(project, env)
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_edit_appends_one_line(env, repo):
    t = map_touch.record(edit(repo), env, agent="Claude Code (Opus 5.5)")
    got = lines(env)
    assert got == [t]
    assert got[0]["file"] == "sources/a.py" and got[0]["tool"] == "Edit"
    assert got[0]["repo"] == str(repo) and got[0]["session"] == "sess1"
    assert got[0]["head"] == map_store.head(repo) and len(got[0]["head"]) == 40
    assert got[0]["agent"] == "Claude Code (Opus 5.5)"


@pytest.mark.parametrize("tool, inp", [
    ("Write", {"file_path": "sources/a.py"}),          # relative to cwd
    ("MultiEdit", {"file_path": "SRC"}),
    ("NotebookEdit", {"notebook_path": "SRC"}),
])
def test_every_edit_tool_is_recorded(env, repo, tool, inp):
    inp = {k: (str(repo / "sources" / "a.py") if v == "SRC" else v) for k, v in inp.items()}
    map_touch.record(edit(repo, tool, **inp), env)
    assert [t["tool"] for t in lines(env)] == [tool]
    assert lines(env)[0]["file"] == "sources/a.py"


@pytest.mark.parametrize("tool", ["Read", "Bash", "Grep", "Glob"])
def test_non_edit_tools_write_nothing(env, repo, tool):
    assert map_touch.record(edit(repo, tool), env) is None
    assert lines(env) == []


def test_edit_outside_any_repo_writes_nothing(env, tmp_path):
    (tmp_path / "loose").mkdir()
    ev = edit(tmp_path / "loose", file_path=str(tmp_path / "loose" / "x.py"))
    assert map_touch.record(ev, env) is None
    assert not (tmp_path / "estate").exists()


@pytest.mark.parametrize("ev", [
    {"tool_name": "Edit", "tool_input": {"file_path": "rel.py"}, "cwd": None},
    {"tool_name": "Edit", "tool_input": {"file_path": "rel.py"}, "cwd": "/no/such/dir"},
    {"tool_name": "Edit", "tool_input": None},
    {"tool_name": "Edit", "tool_input": {"file_path": "\0bad"}, "cwd": "/"},
    {},
])
def test_bad_events_are_swallowed(env, ev):
    assert map_touch.record(ev, env) is None


def test_unwritable_estate_is_swallowed(repo, tmp_path):
    blocker = tmp_path / "file-not-folder"
    blocker.write_text("x")
    assert map_touch.record(edit(repo), {"CODEMAP_HOME": str(blocker)}) is None


def test_every_call_under_twenty_ms_and_writes_its_touch(env, repo, monkeypatch):
    """Review r4 (LOW): every timed call counts, the first one too (it makes
    the folders and the index), and the call that rotates the log. Each
    call must have written its own line and its index entry."""
    monkeypatch.setattr(map_store, "TOUCH_ROTATE_BYTES", 2048)
    times = []
    for n in range(40):                               # about 10 rotations of a 2 KB log
        ev = edit(repo, file_path=str(repo / "sources" / f"f{n}.py"))
        t = time.perf_counter()
        got = map_touch.record(ev, env)
        times.append(time.perf_counter() - t)
        assert got is not None and got["file"] == f"sources/f{n}.py", f"call {n} wrote no touch"
        assert map_store.read_touches("demo", env)[-1]["file"] == got["file"], f"call {n}: line missing"
        ledger = map_store.read_newest("demo", env)
        assert any(e["file"] == got["file"] for e in ledger), f"call {n}: ledger entry missing"
    assert map_store.touches_path("demo", env).with_name("touches.1.jsonl").exists(), "the log rotated"
    worst = max(times)
    assert worst < 0.020, f"slowest touch took {worst * 1000:.1f} ms (first {times[0] * 1000:.1f} ms)"


def test_large_ledger_stays_under_twenty_ms(env, repo):
    """The touches.newest ledger has no cap (review r5). An edit reads and
    writes only its own entry, so 2000 other entries must not slow it."""
    base = time.time()
    for n in range(2000):
        map_store.append_touch("demo", {"ts": base + n, "session": "s", "repo": str(repo),
                                        "file": f"sources/deep/folder/name_{n:04d}.py", "tool": "Edit",
                                        "agent": "Claude Code (Opus 5.5)"}, env)
    times = []
    for _ in range(5):
        t = time.perf_counter()
        assert map_touch.record(edit(repo), env) is not None
        times.append(time.perf_counter() - t)
    assert max(times) < 0.020, f"slowest touch took {max(times) * 1000:.1f} ms"


def test_script_reads_the_hook_event_on_stdin(env, repo):
    p = subprocess.run([sys.executable, str(ROOT / "adapters" / "map_touch.py")],
                       input=json.dumps(edit(repo)), capture_output=True, text=True,
                       env={**env, "PATH": "/usr/bin:/bin"})
    assert p.returncode == 0 and p.stdout == ""
    assert [t["agent"] for t in lines(env)] == ["Claude Code"]
    p = subprocess.run([sys.executable, str(ROOT / "adapters" / "map_touch.py")],
                       input="not json", capture_output=True, text=True, env={**env, "PATH": "/usr/bin:/bin"})
    assert p.returncode == 0
