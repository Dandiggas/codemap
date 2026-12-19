import json
import shutil
import subprocess
from pathlib import Path

import pytest

import server
from sources import map_checks

LAB = Path(__file__).resolve().parents[1] / "sources/orders_lab"
HOST = "127.0.0.1:" + str(server.config.PORT)


@pytest.fixture
def shop(tmp_path, monkeypatch):
    root = tmp_path / "shop"
    shutil.copytree(LAB, root, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("CODEMAP_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CODEMAP_REPOS", str(root))
    monkeypatch.setenv("CODEMAP_TEST_REPOS", str(root))
    return root


def test_selected_worktree_and_untrusted_sibling(shop, monkeypatch):
    def git(*args):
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

    git("init", "-qb", "main")
    git("add", "-f", ".")
    git("commit", "-qm", "Sample")
    other = shop.parent / "builder"
    git("worktree", "add", "-qb", "build", str(other))
    (other / "fulfilment.py").write_text(
        'def release(order): return order.get("status") == "paid"\n'
    )
    monkeypatch.setenv("CODEMAP_REPOS", f"{shop}:{other}")
    url = "/api/map/checks?project=shop&ticket=ORD-1&checkout="
    headers = {"Host": HOST}
    status, data = server.dispatch("GET", url + str(other), None, headers)
    assert status == 200
    assert data["revision"] == map_checks.view(other, "ORD-1")["revision"]
    assert not data["enabled"]
    assert server.dispatch("GET", url + str(shop.parent), None, headers)[0] == 403
    monkeypatch.setenv("CODEMAP_TEST_REPOS", f"{shop}:{other}")
    headers.update(
        {
            "Origin": "http://" + HOST,
            "Content-Type": "application/json",
            "X-CodeMap": "checks",
        }
    )
    for action in ("approve", "run"):
        status, data = server.dispatch(
            "POST", url + str(other), json.dumps(dict(data, action=action)), headers
        )
        assert status == 200
    assert data["last"]["statuses"] == ["passed"] * 4
    assert not map_checks.view(shop, "ORD-1")["approved"]


def test_simulation_is_identified():
    assert "Simulate build" in server._page()
    assert 'id="factory-open"' in server._page()


def test_long_planner_headline_keeps_the_full_rule(shop):
    from sources import factory

    rule = "Change release() in fulfilment.py to return True only when order status equals 'paid'"
    answer = dict(
        title="Only paid orders can ship",
        step=rule,
        does=rule,
        payload="paid -> True",
        tests="def test_paid(): pass\ndef test_pending(): pass\n",
        cases=[
            dict(test="test_paid", input="Paid", expected="Yes"),
            dict(test="test_pending", input="Pending", expected="No"),
        ],
    )
    run = dict(ticket="ORD-2", goal=rule, source={}, files=["fulfilment.py"])
    factory.propose(run, shop, lambda *args: answer)
    step = run["plan"]["steps"][0]
    assert len(step["title"]) <= 80 and step["does"] == rule


@pytest.fixture
def factory_shop(shop, monkeypatch):
    from sources import factory

    from unittest.mock import Mock
    monkeypatch.setenv("CODEMAP_FACTORY_REPOS", str(shop))
    baseline = dict(image="sha256:" + "a" * 64, setup=[], issues=[], suites=0)
    monkeypatch.setattr(factory.runner, "preflight", Mock(return_value=baseline))
    monkeypatch.setattr(
        factory.runner,
        "checks",
        lambda *args: dict(statuses=["passed"] * 4, issues=[], suites=0),
    )
    return factory


def wait_for_run(factory, shop):
    import time

    for _ in range(500):
        data = factory.status(shop)["run"]
        if (
            data
            and data["state"] not in factory.ACTIVE
            and data["id"] not in factory.STOPS
        ):
            return data
        time.sleep(0.01)
    pytest.fail("Run did not stop")


def prepare(factory, shop):
    factory.action(shop, dict(action="prepare", ticket="ORD-1"))
    run = wait_for_run(factory, shop)
    assert run["state"] == "Awaiting approval"
    return dict(action="approve", id=run["id"], version=run["version"])


def test_factory_requires_opt_in_and_same_origin(shop):
    url = "/api/map/factory?project=shop"
    h = {
        "Host": HOST,
        "Origin": "http://" + HOST,
        "Content-Type": "application/json",
        "X-CodeMap": "factory",
    }
    assert server.dispatch("GET", url, None, h)[1] == {"enabled": False}
    assert server.dispatch("POST", url, "{}", h)[0] == 400
    for key in ("Origin", "X-CodeMap", "Host"):
        assert server.dispatch("POST", url, "{}", {**h, key: "other"})[0] == 403


def test_reject_changed_source_and_wrong_version(shop, factory_shop):
    f = factory_shop
    a = prepare(f, shop)
    with pytest.raises(ValueError, match="latest proposal"):
        f.action(shop, dict(a, version="stale"))
    (shop / "app.py").write_text("# changed")
    assert f.status(shop)["run"]["stale"]
    with pytest.raises(ValueError, match="changed"):
        f.action(shop, a)


def test_review_rejection_rebuilds_and_checks_new_snapshot(
    shop, factory_shop, monkeypatch
):
    f = factory_shop
    a = prepare(f, shop)
    calls = []

    def ask(role, instructions, packet, stop):
        calls.append(role)
        if role == "Build":
            edit = (
                'def release(order): return order.get("status") == "paid"\n'
                + "\n" * len(calls)
            )
            return {"files": {"fulfilment.py": edit}}, dict(model="sonnet")
        if len(calls) == 4:
            assert packet["previous_findings"] == ["Check again"]
        return dict(
            verdict="pass" if len(calls) == 4 else "fail",
            summary="Check again",
            findings=[],
        ), dict(model="opus")

    monkeypatch.setattr(f.runner, "ask", ask)
    f.action(shop, a)
    r = wait_for_run(f, shop)
    assert r["state"] == "Ready for review"
    assert r["record"]["review_state"] == "waiting"
    assert r["record"]["review"]["verdict"] == "pass"
    assert calls == ["Build", "Review", "Build", "Review"]
    assert (
        len(r["checks"]) == 2
        and r["checks"][0]["revision"] != r["checks"][1]["revision"]
    )
    assert (shop / "fulfilment.py").read_bytes() == (LAB / "fulfilment.py").read_bytes()
    f.action(shop, dict(action="draft", id=r["id"], snapshot=r["snapshot"]))
    assert "draft" in f.status(shop)["run"]
    (shop / "fulfilment.py").write_text("# edited")
    assert "draft" not in f.status(shop)["run"]


def test_failed_checks_stop_after_one_correction(shop, factory_shop, monkeypatch):
    f = factory_shop
    calls = []

    def ask(role, *args):
        calls.append(role)
        return {"files": {"fulfilment.py": "# broken " + str(len(calls))}}, {}

    monkeypatch.setattr(f.runner, "ask", ask)
    monkeypatch.setattr(
        f.runner,
        "checks",
        lambda *args: dict(statuses=["failed"] * 4, issues=[], suites=0),
    )
    f.action(shop, prepare(f, shop))
    r = wait_for_run(f, shop)
    assert calls == ["Build", "Build"] and r["state"] == "Blocked"
    assert len(r["checks"]) == 2 and "patch" not in r


def test_unauthorised_edit_cannot_touch_files(shop, factory_shop, monkeypatch):
    f = factory_shop
    monkeypatch.setattr(
        f.runner, "ask", lambda *args: ({"files": {"../surprise.py": "bad"}}, {})
    )
    f.action(shop, prepare(f, shop))
    run = wait_for_run(f, shop)
    assert run["state"] == "Blocked" and "outside" in run["message"]
    assert not list(shop.parent.rglob("surprise.py"))


def test_duplicate_cancel_and_restart(shop, factory_shop, monkeypatch):
    f = factory_shop

    def ask(role, instructions, packet, stop):
        import time

        for _ in range(100):
            if stop.is_set():
                break
            time.sleep(0.01)
        return {}, {}

    monkeypatch.setattr(f.runner, "ask", ask)
    a = prepare(f, shop)
    f.action(shop, a)
    with pytest.raises(ValueError, match="active"):
        f.action(shop, a)
    f.action(shop, dict(action="cancel", id=a["id"]))
    r = wait_for_run(f, shop)
    assert r["state"] == "Cancelled"
    r["state"] = "Building"
    f.save(f.folder(shop), r)
    assert f.status(shop)["run"]["state"] == "Interrupted"


def test_parallel_files_have_exclusive_ownership(factory_shop):
    import threading

    f = factory_shop
    barrier = threading.Barrier(2)

    def builder(role, prompt, packet):
        barrier.wait(timeout=3)
        return {"files": {packet["allowed"][0]: "updated"}}

    source = {"a.py": "a", "b.py": "b"}
    run = dict(
        source=source,
        files=list(source),
        parallel=True,
        goal="both",
        plan={},
        cases=[],
        tests={},
    )
    assert f.build(run, builder, [], source) == {"a.py": "updated", "b.py": "updated"}
    with pytest.raises(ValueError, match="outside"):
        f.build(run, lambda *args: {"files": dict(source)}, [], source)


def test_linked_sources_refused(shop, factory_shop):
    (shop / "foreign.py").symlink_to(shop.parent / "outside")
    with pytest.raises(OSError):
        factory_shop.scope.freeze(shop)


@pytest.mark.parametrize(
    "file",
    [
        "../x.py",
        ".hidden/a.py",
        "tests/a.py",
        "foo_test.py",
        "secrets.py",
        "changes/plans/a.py",
    ],
)
def test_invalid_target(factory_shop, file):
    with pytest.raises(ValueError):
        factory_shop.scope.validate_files([file])


def test_reject_existing_test_before_calling_agent(shop, factory_shop):
    (shop / "tests").mkdir()
    (shop / "tests/test_ord_2.py").write_text("pass")
    with pytest.raises(ValueError, match="already exists"):
        factory_shop.action(
            shop, dict(action="prepare", ticket="ORD-2", files=["app.py"], goal="Test")
        )


def test_canonical_checkout(shop):
    url = "/api/map/checks?project=shop&ticket=ORD-1"
    for q in ("", "&checkout=" + str(shop) + "/"):
        status, data = server.dispatch("GET", url + q, None, {"Host": HOST})
        assert status == 200 and data["enabled"]


def test_stop_parallel_siblings_on_first_failure(factory_shop):
    import threading

    f = factory_shop
    stop = threading.Event()
    barrier = threading.Barrier(2)

    def builder(role, prompt, packet):
        barrier.wait(timeout=2)
        if packet["allowed"] == ["b.py"]:
            raise ValueError("Failed builder")
        assert stop.wait(1)
        return {"files": {}}

    source = {"a.py": "a", "b.py": "b"}
    run = dict(
        source=source,
        files=list(source),
        parallel=True,
        goal="both",
        plan={},
        cases=[],
        tests={},
    )
    with pytest.raises(ValueError, match="Failed builder"):
        f.build(run, builder, [], source, stop)


def test_draft_invalid_when_copy_changes(shop, factory_shop, monkeypatch):
    f = factory_shop

    def ask(role, *args):
        if role == "Build":
            return {"files": {"fulfilment.py": "# original proposal"}}, {}
        return dict(verdict="pass", summary="ok", findings=[]), {}

    monkeypatch.setattr(f.runner, "ask", ask)
    f.action(shop, prepare(f, shop))
    r = wait_for_run(f, shop)
    copy = f.folder(shop) / r["id"] / "candidate"
    (copy / "fulfilment.py").write_text("# changed")
    assert "patch" not in f.status(shop)["run"]
    with pytest.raises(ValueError, match="snapshot"):
        f.action(shop, dict(id=r["id"], action="draft", snapshot=r["snapshot"]))


def test_container_supports_native_test_binaries(monkeypatch, tmp_path):
    import threading
    from sources import factory_runner

    seen = []
    monkeypatch.setattr(
        factory_runner, "process", lambda args, *a, **k: seen.extend(args)
    )
    image = "sha256:" + "a" * 64
    factory_runner.checks(tmp_path, "ORD-1", threading.Event(), image)
    assert image in seen and "codemap-checks:local" not in seen
    assert "exec" in seen[seen.index("--tmpfs") + 1].split(",")
    assert seen[seen.index("--network") + 1] == "none"
    assert "--read-only" in seen and "readonly" in seen[seen.index("--mount") + 1]
