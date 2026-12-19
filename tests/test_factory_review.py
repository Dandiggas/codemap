"""Reproduce the six review findings through the local Factory service."""

import hashlib
import subprocess
from unittest.mock import Mock

import pytest

from test_factory import HOST, prepare, server, wait_for_run

pytest_plugins = ["test_factory"]

EDIT = 'def release(order): return order.get("status") == "paid"\n'
BUILD = ({"files": {"fulfilment.py": EDIT}}, {})
PASS = (dict(verdict="pass", summary="ok", findings=[]), {})
FAIL = (dict(verdict="fail", summary="Check again", findings=["Missing rule"]), {})


@pytest.fixture
def agents(factory_shop, monkeypatch):
    ask = Mock(side_effect=[BUILD, PASS])
    monkeypatch.setattr(factory_shop.runner, "ask", ask)
    return ask


def test_build_stops_identical_correction(shop, factory_shop, agents):
    agents.side_effect = [BUILD, FAIL, BUILD, PASS]
    factory_shop.action(shop, prepare(factory_shop, shop))
    run = wait_for_run(factory_shop, shop)
    assert run["state"] == "Blocked" and "patch" not in run
    assert [c.args[0] for c in agents.call_args_list] == ["Build", "Review", "Build"]
    assert "unchanged" in run["message"]


def test_freeze_copies_modules_and_lists_omissions(shop, factory_shop, agents):
    (shop / "password_reset.py").write_text("def reset(): pass\n")
    (shop / "secrets.json").write_text("{}")
    (shop / "fixture.bin").write_bytes(b"ignored")
    approval = prepare(factory_shop, shop)
    copy = factory_shop.folder(shop) / approval["id"] / "candidate"
    assert (copy / "password_reset.py").is_file()
    assert not (copy / "secrets.json").exists()
    omitted = factory_shop.status(shop)["run"]["omitted"]
    assert {"secrets.json", "fixture.bin"} <= set(omitted)
    with pytest.raises(ValueError, match="sensitive"):
        factory_shop.scope.validate_files(["password_reset.py"])
    factory_shop.action(shop, approval)
    assert wait_for_run(factory_shop, shop)["state"] == "Ready for review"
    assert "password_reset" not in str(agents.call_args_list)


def test_verify_setup_failure_does_not_retry(shop, factory_shop, agents, monkeypatch):
    agents.side_effect = [BUILD, BUILD]
    checks = Mock(
        return_value=dict(
            statuses=["unverified"] * 4, issues=["Missing test tools: go"], suites=0
        )
    )
    monkeypatch.setattr(factory_shop.runner, "checks", checks)
    factory_shop.action(shop, prepare(factory_shop, shop))
    run = wait_for_run(factory_shop, shop)
    assert run["state"] == "Blocked" and "Missing test tools" in run["message"]
    assert agents.call_count == 1


def test_setup_blocks_before_builder(shop, factory_shop, agents, monkeypatch):
    probe = Mock(side_effect=ValueError("Test image missing"))
    monkeypatch.setattr(factory_shop.runner, "preflight", probe, raising=False)
    factory_shop.action(shop, prepare(factory_shop, shop))
    run = wait_for_run(factory_shop, shop)
    assert run["state"] == "Blocked" and "image missing" in run["message"]
    agents.assert_not_called()


def test_draft_names_working_files_and_image(shop, factory_shop, agents):
    for args in (
        ["init", "-qb", "main"],
        ["add", "-f", "."],
        ["commit", "-qm", "sample"],
    ):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=shop,
            check=True,
        )
    path = shop / "fulfilment.py"
    path.write_text(path.read_text() + "# local edit\n")
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    factory_shop.action(shop, prepare(factory_shop, shop))
    r = wait_for_run(factory_shop, shop)
    factory_shop.action(shop, dict(action="draft", id=r["id"], snapshot=r["snapshot"]))
    draft = factory_shop.status(shop)["run"]["draft"]
    assert "working" in draft.lower() and original in draft and r["head"] in draft
    assert r["checks"][0]["image"] == "sha256:" + "a" * 64
    assert r["checks"][0]["image"] in draft


def test_status_explains_link_and_allows_new_run(shop, factory_shop, agents):
    factory_shop.action(shop, prepare(factory_shop, shop))
    r = wait_for_run(factory_shop, shop)
    assert r["state"] == "Ready for review"
    (shop / "foreign.py").symlink_to(shop / "app.py")
    status, data = server.dispatch(
        "GET",
        "/api/map/factory?project=shop",
        None,
        {"Host": HOST, "X-CodeMap": "factory"},
    )
    assert status == 200 and data["run"]["stale"]
    assert "foreign.py" in data["run"]["message"] and "patch" not in data["run"]
    factory_shop.action(shop, dict(action="prepare", ticket="ORD-1", id=r["id"]))
    blocked = wait_for_run(factory_shop, shop)
    assert blocked["state"] == "Blocked" and "foreign.py" in blocked["message"]


def test_diff_preserves_page_breaks_and_final_bytes(shop, factory_shop):
    name = "sample.py"
    original = "a = 1\n\x0c\nb = 2\n"
    changed = "a = 1\n\x0c\nb = 3"
    (shop / name).write_text(original)
    patch = factory_shop.scope.diff({name: original}, {name: changed})
    subprocess.run(["git", "apply", "-"], cwd=shop, input=patch.encode(), check=True)
    assert (shop / name).read_bytes() == changed.encode()


def test_replay_blocks_unrelated_edit(shop, factory_shop, agents, monkeypatch):
    approval = prepare(factory_shop, shop)
    copy = factory_shop.folder(shop) / approval["id"] / "candidate"
    monkeypatch.setattr(factory_shop.runner, "ask", EditDuringBuild(copy))
    factory_shop.action(shop, approval)
    run = wait_for_run(factory_shop, shop)
    assert run["state"] == "Blocked" and "patch" not in run


class EditDuringBuild:
    def __init__(self, copy):
        self.copy = copy

    def __call__(self, role, *args):
        if role == "Review":
            return PASS
        (self.copy / "app.py").write_text("# extra edit\n")
        return BUILD
