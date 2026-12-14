"""Check the recorded data as Studio reads it, including failure paths."""

import json
import subprocess
import sys
import pytest
import server
from sources import map_history, map_capture, map_observe
from sources.orders_lab import app


def run(tmp_path, source, fields=()):
    root = tmp_path / "service"
    root.mkdir()
    path = root / "api.py"
    path.write_text(source)
    scope = {}
    exec(compile(source, str(path), "exec"), scope)
    env = {"CODEMAP_HOME": str(tmp_path)}
    with map_capture.capture(root, fields=fields, env=env):
        scope["handler"]()
    return map_observe.observe(root, env)["runs"][0]["steps"]


def test_orders(tmp_path):
    env = {"CODEMAP_HOME": str(tmp_path)}
    before = sys.getprofile()
    for number in ["42", "43"]:
        with map_capture.capture(
            map_observe.LAB, fields=["status", "order_id"], env=env
        ):
            app.handler(number)
    assert sys.getprofile() == before
    data = map_observe.observe(map_observe.LAB, env)
    assert [step["name"] for step in data["inferred"][0]["steps"]] == [
        "handler",
        "read_order",
        "lookup",
        "read_row",
    ]
    failed, good = data["runs"]
    assert all(not step["diff"] for step in good["steps"])
    assert (
        min(
            (step for step in failed["steps"] if step["diff"]),
            key=lambda s: s["finished"],
        )["name"]
        == "read_row"
    )
    assert failed["steps"][-1]["actual"] == {"status": None, "order_id": "43"}
    assert good["steps"][1]["input"] == {"order_id": "42"}


def test_exception_is_not_null(tmp_path):
    steps = run(
        tmp_path,
        """def handler():
    try: call()
    except LookupError: pass
def call() -> str:
    raise LookupError()
""",
    )
    assert steps[1].get("exception") and "actual" not in steps[1]


def test_optional_fields(tmp_path):
    steps = run(
        tmp_path,
        """from typing import TypedDict
class Maybe(TypedDict,total=False):
    value:str
def handler()->Maybe:return {}
""",
    )
    assert not steps[0].get("diff")


def test_literal_string(tmp_path):
    steps = run(tmp_path, 'def handler()->str:return "[ok]"', ["return"])
    assert not steps[0].get("diff")


def test_private_data(tmp_path):
    steps = run(
        tmp_path,
        'def handler():return {"status":"paid","api_key":"private","contacts":{"private_name":"abc"}}',
        ["api_key", "status"],
    )
    raw = json.dumps(steps)
    assert "paid" in raw and "private" not in raw and "abc" not in raw


def test_bad_record(tmp_path):
    env = {"CODEMAP_HOME": str(tmp_path)}
    folder = map_capture.folder(tmp_path, env)
    folder.mkdir(parents=True)
    (folder / ("a" * 20 + ".json")).write_text('{"steps":[]}')
    assert not map_observe.observe(tmp_path, env)["runs"]


def test_multiple_files_and_no_execution(tmp_path):
    (tmp_path / "store.py").write_text("raise RuntimeError()\ndef read(): pass")
    (tmp_path / "app.py").write_text(
        'from store import read as fetch\n@app.get("/order")\ndef get_order():return fetch()'
    )
    route = map_observe.observe(tmp_path)["inferred"][0]
    assert route["name"].startswith("GET /order")
    assert route["steps"][1]["file"] == "store.py"


def test_history(tmp_path):
    def git(*args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.org",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=tmp_path,
            check=True,
        )

    git("init", "-b", "main")
    changes = tmp_path / "changes"
    (changes / "plans").mkdir(parents=True)
    (changes / "plans/123.json").write_text('{"ticket":"A","title":"Original plan"}')
    git("add", "changes")
    git("commit", "-m", "plan")
    git("switch", "-c", "feature")
    (changes / "test.json").write_text(
        '{"ticket":"A","title":"Change report","branch":"feature"}'
    )
    (tmp_path / "storage.tf").write_text('resource "aws_s3_bucket" "orders" {}\n')
    (tmp_path / "alias.tf").symlink_to("storage.tf")
    git("add", ".")
    git("commit", "-m", "storage")
    refs = map_history.refs(tmp_path)
    diff = map_history.compare(tmp_path, refs["main"], refs["feature"], "feature")
    assert len(diff["added"]) == 1 and "orders" in diff["added"][0]
    assert diff["plans"][0]["plan"]
    with pytest.raises(ValueError):
        map_history.compare(tmp_path, "--help", refs["feature"], "feature")


def test_api_scope(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEMAP_REPOS", str(tmp_path))
    path = "/api/map/live?kind=observe&project=" + tmp_path.name
    assert server.dispatch("GET", path, b"", {"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert server.dispatch("GET", path + "x", b"")[0] == 404
    assert server.dispatch("GET", path, b"")[0] == 200
    assert server.dispatch("GET", path.replace("observe", "order&id=42"), b"")[0] != 200


def test_wsgi_stream(tmp_path, monkeypatch):
    from scripts.trace_wsgi import recorded

    monkeypatch.setenv("CODEMAP_HOME", str(tmp_path))

    def application(environ, start_response):
        row = app.handler("42")
        start_response("200 OK", [])
        return [row["status"].encode()]

    wrapper = recorded(application, map_observe.LAB, ["status"])
    assert b"".join(wrapper({"REQUEST_METHOD": "GET"}, lambda *_: None)) == b"paid"
    run = map_observe.observe(map_observe.LAB)["runs"][0]
    assert run["state"] == "complete"
    assert run["steps"][-1]["actual"] == {"status": "paid"}


def test_standalone_mode():
    html = server.dispatch("GET", "/map", b"")[1]["__html__"]
    assert "<title>CodeMap Studio</title>" in html
    assert 'href="/changes"' not in html
    assert server.dispatch("GET", "/api/overview", b"")[0] == 404


def test_code_for_call():
    data = map_observe.source(map_observe.LAB, "app.handler", 3)
    assert "def read_row(" in data["text"] and "def handler(" not in data["text"]
    with pytest.raises(ValueError):
        map_observe.source(map_observe.LAB, "../server.py", 0)
