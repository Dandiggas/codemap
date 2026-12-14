"""The dashboard runs ordinary trusted project tests only after an explicit review."""

import json
import shutil
from pathlib import Path

import pytest

import server
from sources import map_checks as checks

LAB = Path(__file__).resolve().parents[1] / "sources" / "orders_lab"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "shop"
    shutil.copytree(LAB, root, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("CODEMAP_HOME", str(tmp_path / "estate"))
    monkeypatch.setenv("CODEMAP_TEST_REPOS", str(root.resolve()))
    monkeypatch.setenv("CODEMAP_REPOS", str(root))
    return root


def current(root):
    return checks.view(root, "ORD-1")


def act(root, key, data=None):
    return checks.action(root, dict(data or current(root), action=key))


def test_approval_and_recheck(repo):
    with pytest.raises(ValueError, match="Approve"):
        act(repo, "run")
    approved = act(repo, "approve")
    assert approved["approved"] and "last" not in approved
    assert act(repo, "run")["last"]["statuses"] == [
        "passed",
        "failed",
        "passed",
        "passed",
    ]
    (repo / "fulfilment.py").write_text(
        'def release(order):return order.get("status")=="paid"\n'
    )
    stale = current(repo)
    assert stale["stale"] and stale["approved"] and "last" not in stale
    with pytest.raises(ValueError):
        act(repo, "run", approved)
    assert act(repo, "run")["last"]["statuses"] == ["passed"] * 4
    assert not act(repo, "revoke")["approved"]
    with pytest.raises(ValueError):
        act(repo, "run")


@pytest.mark.parametrize(
    "rel",
    [
        "changes/plans/ORD-1.json",
        ".codemap/checks/ORD-1.json",
        ".codemap/tests/test_release.py",
    ],
)
def test_new_test_or_expectation_cancels_approval(repo, rel):
    old = act(repo, "approve")
    file = repo / rel
    file.write_text(file.read_text().replace("Block", "Prevent") + "\n")
    assert not current(repo)["approved"]
    with pytest.raises(ValueError):
        act(repo, "run", old)


def test_only_allowlisted_project(repo, monkeypatch):
    monkeypatch.delenv("CODEMAP_TEST_REPOS")
    assert not current(repo)["enabled"]
    with pytest.raises(ValueError, match="disabled"):
        act(repo, "approve")


def test_origin_and_action(repo):
    path = "/api/map/checks?project=shop&ticket=ORD-1"
    origin = next(iter(server._ALLOWED_ORIGINS))
    headers = {
        "Host": origin.split("//")[1],
        "Origin": origin,
        "Content-Type": "application/json",
        "X-CodeMap": "checks",
    }
    body = json.dumps(dict(current(repo), action="approve")).encode()
    for bad in [
        {},
        {**headers, "Origin": "https://example.org"},
        {**headers, "Sec-Fetch-Site": "cross-site"},
        {**headers, "Host": "example.org"},
        {**headers, "X-CodeMap": ""},
    ]:
        assert server.dispatch("POST", path, body, bad)[0] == 403
    assert server.dispatch("POST", path, body, headers)[1]["approved"]
    assert server.dispatch("GET", path, b"", headers)[1]["approved"]
    assert server.dispatch("POST", path, b"[]", headers)[0] == 400


def test_refuses_link_or_command(repo, tmp_path):
    file = repo / ".codemap/checks/ORD-1.json"
    doc = json.loads(file.read_text())
    doc["command"] = "touch flag"
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        current(repo)
    del doc["command"]
    doc["checks"][0]["file"] = "tests/../other.py"
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        current(repo)
    (tmp_path / "other.py").write_text("pass")
    (repo / "tests").mkdir()
    (repo / "tests/test_bad.py").symlink_to(tmp_path / "other.py")
    doc["checks"][0]["file"] = "tests/test_bad.py"
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        current(repo)


@pytest.mark.parametrize("extension", ["js", "ts"])
def test_node_tests(repo, extension):
    name = "tests/payment.test." + extension
    (repo / "tests").mkdir()
    (repo / name).write_text(
        'import {test} from "node:test";\n'
        + ('const order: string = "paid";\n' if extension == "ts" else "")
        + 'test("paid",()=>{});test("pending",()=>{throw Error("failure")});test.skip("missing",()=>{});'
    )
    file = repo / ".codemap/checks/ORD-1.json"
    doc = json.loads(file.read_text())
    for row, test in zip(doc["checks"], ["paid", "pending", "missing", "unknown"]):
        row.update(file=name, test=test)
    file.write_text(json.dumps(doc))
    act(repo, "approve")
    assert act(repo, "run")["last"]["statuses"] == [
        "passed",
        "failed",
        "unverified",
        "unverified",
    ]


def test_changed_midrun(repo, monkeypatch):
    act(repo, "approve")

    def alter(*_):
        (repo / "app.py").write_text("pass")
        return {}

    monkeypatch.setattr(checks, "run_file", alter)
    with pytest.raises(ValueError, match="discarded"):
        act(repo, "run")
    assert "last" not in current(repo)


def test_timeout(repo, monkeypatch):
    act(repo, "approve")
    monkeypatch.setattr(checks, "TIMEOUT", 0.005)
    assert act(repo, "run")["last"]["statuses"] == ["unverified"] * 4


def test_checked_step_must_name_its_files(repo):
    file = repo / "changes/plans/ORD-1.json"
    plan = json.loads(file.read_text())
    plan["steps"][1]["files"] = []
    file.write_text(json.dumps(plan))
    assert not current(repo)["complete"]


def test_never_reuse_stale_bytecode(repo):
    import os
    import py_compile

    code = repo / "fulfilment.py"
    code.write_text('def release(order):return order.get("status")=="paid"\n')
    ts = code.stat().st_mtime_ns
    py_compile.compile(
        str(code), invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
    )
    code.write_text(code.read_text().replace("==", "!="))
    os.utime(code, ns=(ts, ts))
    act(repo, "approve")
    assert act(repo, "run")["last"]["statuses"] == ["failed"] * 4


def test_empty_node_file_never_passes(repo):
    import time

    name = "tests/empty.test.js"
    (repo / "tests").mkdir()
    (repo / name).write_text("void 0;")
    assert checks.run_file(repo, name, [name], time.monotonic() + 10) == {
        name: "unverified"
    }


def test_changing_pytest_setup_revokes_approval(repo):
    act(repo, "approve")
    (repo / ".codemap/tests/conftest.py").write_text("pass")
    assert not current(repo)["approved"]


def test_previous_failure_and_field_approval(repo):
    act(repo, "approve")
    last = act(repo, "run")["last"]
    detail = last["details"][1]
    assert detail["line"] == 10 and detail["calls"][0]["file"] == "fulfilment.py"
    assert detail["calls"][0]["actual"] is True
    assert current(repo)["last"] == last
    path = repo / ".codemap/checks/ORD-1.json"
    proposal = json.loads(path.read_text())
    proposal["fields"] = []
    path.write_text(json.dumps(proposal))
    assert not current(repo)["approved"]
    act(repo, "approve")
    call = act(repo, "run")["last"]["details"][1]["calls"][0]
    assert "pending" not in str(call["input"]) and call["actual"] == "[bool]"
