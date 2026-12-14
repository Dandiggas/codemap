"""CodeMap live map (EST-296): claim, touch and layout files."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from sources import map_store

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def env(tmp_path):
    return {"CODEMAP_HOME": str(tmp_path / "estate")}


def git_repo(path, name="demo"):
    repo = path / name
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-q", "-m", "init"], check=True)
    return repo


def good_claim(**over):
    c = {"schema": 1, "project": "demo", "repo": "/tmp/demo", "ticket": "EST-296",
         "module": "sources/map", "feature": "CodeMap live map", "claimed_at": 1763460000.1,
         "relations": [{"to": "server", "label": "called by"}]}
    c.update(over)
    return c


def test_write_claim_lands_under_the_env_folder(env, tmp_path):
    path = map_store.write_claim(good_claim(), env)
    assert path == tmp_path / "estate" / "map" / "demo" / "claims" / "EST-296--sources__map--21e6f39c17.json"
    assert json.loads(path.read_text())["module"] == "sources/map"
    assert not list(path.parent.glob(".tmp-*")), "atomic write leaves no temp file"


@pytest.mark.parametrize("bad, why", [
    ({"ticket": "est-1"}, "claim.ticket"),
    ({"module": "/etc"}, "claim.module"),
    ({"module": "../outside"}, "claim.module"),
    ({"module": "a/../../b"}, "claim.module"),
    ({"surprise": 1}, "claim.surprise"),
    ({"relations": [{"to": "server"}]}, "claim.relations[0].label"),
])
def test_invalid_claim_is_reported_and_not_written(env, tmp_path, bad, why):
    with pytest.raises(map_store.ClaimError) as e:
        map_store.write_claim(good_claim(**bad), env)
    assert any(why in err for err in e.value.errors), e.value.errors
    assert not (tmp_path / "estate" / "map").exists() or not list((tmp_path / "estate").rglob("*.json"))


def test_bad_claim_file_is_listed_not_raised(env):
    map_store.write_claim(good_claim(), env)
    folder = map_store.claims_dir("demo", env)
    (folder / "EST-1--broken.json").write_text("{not json")
    (folder / "EST-2--wrong.json").write_text(json.dumps({"schema": 1}))
    claims, invalid = map_store.read_claims("demo", env)
    assert [c["module"] for c in claims] == ["sources/map"]
    assert sorted(i["file"] for i in invalid) == ["EST-1--broken.json", "EST-2--wrong.json"]
    assert all(i["errors"] for i in invalid)


def test_missing_estate_folder_reads_as_empty(env):
    assert map_store.read_claims("nobody", env) == ([], [])
    assert map_store.read_touches("nobody", env) == []
    assert map_store.read_layout("nobody", env) == map_store.empty_layout()


def test_touches_append_and_rotate_at_two_mb(env, monkeypatch):
    monkeypatch.setattr(map_store, "TOUCH_ROTATE_BYTES", 300)
    for i in range(12):
        map_store.append_touch("demo", {"ts": 100.0 + i, "file": f"f{i}.py", "repo": "/r"}, env)
    cur = map_store.touches_path("demo", env)
    assert cur.with_name("touches.1.jsonl").exists(), "rotated once past the cap"
    assert cur.stat().st_size < 400
    got = map_store.read_touches("demo", env)
    assert [t["ts"] for t in got] == sorted(t["ts"] for t in got)
    assert got[-1]["file"] == "f11.py"


def test_real_cap_is_two_mb():
    assert map_store.TOUCH_ROTATE_BYTES == 2 * 1024 * 1024


def test_torn_touch_line_is_skipped(env):
    map_store.append_touch("demo", {"ts": 1.0, "file": "a.py"}, env)
    with open(map_store.touches_path("demo", env), "a") as f:
        f.write('{"ts": 2.0, "fi')
    assert [t["file"] for t in map_store.read_touches("demo", env)] == ["a.py"]


def test_layout_round_trip(env):
    layout = {"schema": 1, "lanes": ["A"], "slots": {"server": {"lane": 0, "row": 0, "x": 5, "y": 6}}}
    map_store.write_layout("demo", layout, env)
    assert map_store.read_layout("demo", env) == layout
    map_store.layout_path("demo", env).write_text("[]")
    assert map_store.read_layout("demo", env) == map_store.empty_layout()


def test_git_facts_without_git(tmp_path):
    repo = git_repo(tmp_path)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert map_store.head(repo) == sha
    assert map_store.project_name(repo) == "demo"
    assert map_store.find_repo(repo / "a.py") == repo
    subprocess.run(["git", "-C", str(repo), "pack-refs", "--all"], check=True)
    assert map_store.head(repo) == sha, "packed refs are read too"


def test_worktree_is_named_after_its_main_checkout(tmp_path):
    repo = git_repo(tmp_path)
    wt = tmp_path / "demo-feature"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "feat", str(wt)], check=True)
    assert map_store.project_name(wt) == "demo"
    assert map_store.head(wt) == map_store.head(repo)


def test_plain_folder_is_named_after_itself(tmp_path):
    (tmp_path / "sample").mkdir()
    assert map_store.project_name(tmp_path / "sample") == "sample"
    assert map_store.head(tmp_path / "sample") == ""


def test_claim_script_writes_a_valid_claim(tmp_path):
    repo = git_repo(tmp_path)
    estate = tmp_path / "estate"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "map-claim.py"), "--repo", str(repo),
                        "--ticket", "EST-296", "--module", "sources/map", "--feature", "CodeMap live map",
                        "--relates", "server:called-by"],
                       capture_output=True, text=True, env={"CODEMAP_HOME": str(estate), "PATH": "/usr/bin:/bin"})
    assert p.returncode == 0, p.stderr
    path = Path(p.stdout.strip())
    assert path.parent == estate / "map" / "demo" / "claims"
    claim = json.loads(path.read_text())
    assert claim["relations"] == [{"to": "server", "label": "called by"}]
    assert claim["head"] == map_store.head(repo)
    assert map_store.check_claim(claim) == []


def test_claim_script_reports_an_invalid_claim(tmp_path):
    repo = git_repo(tmp_path)
    estate = tmp_path / "estate"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "map-claim.py"), "--repo", str(repo),
                        "--ticket", "not-a-ticket", "--module", "sources/map"],
                       capture_output=True, text=True, env={"CODEMAP_HOME": str(estate), "PATH": "/usr/bin:/bin"})
    assert p.returncode == 2
    assert "claim.ticket" in p.stderr
    assert not estate.exists() or not list(estate.rglob("*.json"))
