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


def test_goal_only_uses_copy_then_waits_for_approval(shop, factory_shop, monkeypatch):
    f = factory_shop
    (shop / "secrets.py").write_text("def secret_value(): pass")
    (shop / "docs.txt").write_text("irrelevant")
    calls = []

    def ask(role, instructions, packet, stop):
        calls.append((role, packet))
        if "candidates" in packet:
            return {"files": ["fulfilment.py"], "reason": "release checks status."}, {}
        return dict(
            title="Only paid orders ship",
            step="Check payment",
            does="Release only paid orders",
            payload="paid -> True",
            tests="def test_paid(): pass\ndef test_pending(): pass\n",
            cases=[
                dict(test="test_paid", input="Paid", expected="Yes"),
                dict(test="test_pending", input="Pending", expected="No"),
            ],
        ), {}

    monkeypatch.setattr(f.runner, "ask", ask)
    f.action(shop, dict(action="prepare", goal="Only ship paid orders"))
    run = wait_for_run(f, shop)
    assert run["state"] == "Awaiting approval", run["message"]
    assert map_checks.TICKET.fullmatch(run["ticket"])
    assert run["files"] == ["fulfilment.py"]
    assert run["discovery"]["reason"] == "release checks status."
    assert [c[0] for c in calls] == ["Plan", "Plan"]
    index = calls[0][1]["candidates"]
    assert set(index) == {"app.py", "fulfilment.py"}
    assert "release" in index["fulfilment.py"]
    assert "pending" not in str(index).lower()
    assert list(calls[1][1]["files"]) == ["fulfilment.py"]
    assert not f.runner.preflight.called
    assert not (shop / f"changes/plans/{run['ticket']}.json").exists()
    assert (shop / "fulfilment.py").read_bytes() == (LAB / "fulfilment.py").read_bytes()
    (shop / "app.py").write_text("# changed")
    with pytest.raises(ValueError, match="changed"):
        f.action(shop, dict(action="approve", id=run["id"], version=run["version"]))


@pytest.mark.parametrize(
    "files",
    [
        [],
        ["missing.py"],
        ["../app.py"],
        ["tests/foo.py"],
        ["secret.py"],
        ["app.py", "app.py"],
        ["app.py", "other.go"],
        [None],
        "app.py",
    ],
)
def test_discovery_blocks_invalid_selection(shop, factory_shop, monkeypatch, files):
    f = factory_shop
    (shop / "other.go").write_text("package main")
    (shop / "secret.py").write_text("pass")
    calls = []

    def ask(role, instructions, packet, stop):
        calls.append(role)
        return dict(files=files, reason="Uncertain"), {}

    monkeypatch.setattr(f.runner, "ask", ask)
    f.action(shop, dict(action="prepare", ticket="EX-5", goal="Only ship paid orders"))
    run = wait_for_run(f, shop)
    assert run["state"] == "Blocked"
    assert calls == ["Plan"]
    assert "source" not in run and not f.runner.preflight.called


def test_missing_goal_never_starts_discovery(shop, factory_shop):
    for goal in (" ", None, "x" * 4001):
        with pytest.raises(ValueError):
            factory_shop.action(shop, dict(action="prepare", goal=goal))
    assert factory_shop.status(shop)["run"] is None


def test_generated_ids_and_manual_targets(shop, factory_shop):
    f = factory_shop
    payload = dict(goal="Only ship paid orders", files=["fulfilment.py"])
    one, two = f.new_run(shop, payload), f.new_run(shop, payload)
    assert one["ticket"] != two["ticket"]
    assert one["targets"] == ["fulfilment.py"]
    assert f.new_run(shop, dict(ticket="ORD-1"))["goal"] == "Only ship paid orders"
    with pytest.raises(ValueError):
        f.new_run(shop, dict(ticket="ORD-1", goal="Replace the existing plan"))


def test_partial_search_on_unclear_request(shop, factory_shop, monkeypatch):
    from sources import factory_discovery

    monkeypatch.setattr(factory_discovery, "OUTLINE_LIMIT", 42)
    (shop / "big.py").write_text("x" * 90000)
    f = factory_shop
    monkeypatch.setattr(
        f.runner, "ask", lambda *args: ({"files": [], "reason": "Which screen?"}, {})
    )
    f.action(shop, dict(action="prepare", goal="Change release", ticket="ORD-42"))
    run = wait_for_run(f, shop)
    assert run["state"] == "Blocked" and "Which screen?" in run["message"]
    assert run["discovery"] == {"eligible": 2, "considered": 1}
    assert run["ticket"] == "ORD-42" and run["entered_ticket"] == "ORD-42"


def test_unsupported_rule_never_reaches_build(shop, factory_shop, monkeypatch):
    f = factory_shop
    monkeypatch.setattr(
        f.runner, "ask", lambda *args: ({"blocked": "This file only reads orders."}, {})
    )
    f.action(shop, dict(action="prepare", goal="Change shipping", files=["app.py"]))
    run = wait_for_run(f, shop)
    assert run["state"] == "Blocked" and "only reads" in run["message"]
    assert not f.runner.preflight.called


def test_combined_files_over_budget_stop_before_source_request(
    shop, factory_shop, monkeypatch
):
    f = factory_shop
    for name in ("app.py", "fulfilment.py"):
        (shop / name).write_text("x" * 45000)
    calls = []

    def ask(role, instructions, packet, stop):
        calls.append(packet)
        return dict(files=["app.py", "fulfilment.py"], reason="Both handle orders"), {}

    monkeypatch.setattr(f.runner, "ask", ask)
    f.action(shop, dict(action="prepare", goal="Ship orders"))
    run = wait_for_run(f, shop)
    assert run["state"] == "Blocked" and "smaller change" in run["message"]
    assert len(calls) == 1 and "candidates" in calls[0]


@pytest.mark.parametrize("web", [False, True])
def test_build_from_empty_folder(shop, factory_shop, monkeypatch, web):
    import base64
    import io
    import zipfile

    f = factory_shop
    empty = shop.parent / "empty"
    empty.mkdir()
    monkeypatch.setenv("CODEMAP_FACTORY_REPOS", str(empty))
    name = "src/discount.py"
    code = "def saving(price): return price // 2\n"
    files = {name: code}
    tests = "from src.discount import saving\ndef test_even(): assert saving(4)==2\ndef test_odd(): assert saving(3)==1\n"
    if web:
        name = "src/app.js"
        files = {
            name: "module.exports = {saving: p => Math.floor(p / 2)};\n",
            "index.html": '<script src="src/app.js"></script>\n',
            "style.css": "body { color: black; }\n",
        }
        tests = """import {test} from 'node:test';
import assert from 'node:assert/strict';
import app from '../src/app.js';
test('test_even', () => assert.equal(app.saving(4), 2));
test('test_odd', () => assert.equal(app.saving(3), 1));
"""
    roles = []

    def ask(role, instructions, packet, stop):
        roles.append(role)
        if "candidates" in packet:
            assert packet["candidates"] == {}
            return dict(files=[], create=list(files), reason="Add the calculator."), {}
        if role == "Plan":
            assert packet["create"] == list(files) and packet["files"] == {}
            return dict(
                title="Half price",
                step="Calculate savings",
                does="Halve the price",
                payload="pence to saving",
                tests=tests,
                cases=[
                    dict(test="test_even", input="4", expected="2"),
                    dict(test="test_odd", input="3", expected="1"),
                ],
            ), {}
        if role == "Build":
            return dict(files=files), {}
        return dict(verdict="pass", summary="Matches", findings=[]), {}

    monkeypatch.setattr(f.runner, "ask", ask)
    monkeypatch.setattr(
        f.runner,
        "checks",
        lambda *args: dict(statuses=["passed"] * 2, issues=[], suites=0),
    )
    f.action(empty, dict(action="prepare", goal="Halve the price"))
    r = wait_for_run(f, empty)
    assert r["state"] == "Awaiting approval", r["message"]
    assert roles == ["Plan", "Plan"] and r["source"] == {}
    candidate = f.folder(empty) / r["id"] / "candidate"
    assert not (candidate / "src").exists()
    f.action(empty, dict(action="approve", id=r["id"], version=r["version"]))
    r = wait_for_run(f, empty)
    assert r["state"] == "Ready for review", r["message"]
    assert r["replayed"] and "--- /dev/null\n+++ b/" + name in r["patch"]
    assert (candidate / name).read_text() == files[name]
    if web and shutil.which("node"):
        subprocess.run(
            ["node", "--test", *candidate.glob("tests/*.mjs")],
            cwd=candidate,
            check=True,
        )
    f.action(empty, dict(action="draft", id=r["id"], snapshot=r["snapshot"]))
    r = f.status(empty)["run"]
    assert "bundle" not in r
    request = dict(action="bundle", id=r["id"], snapshot=r["snapshot"])
    result = f.action(empty, request)
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(result["bundle"]))) as archive:
        assert {n: archive.read(n).decode() for n in archive.namelist()} == files
    assert not list(empty.iterdir())
    (empty / "src").symlink_to(shop, target_is_directory=True)
    with pytest.raises(ValueError, match="changed"):
        f.action(empty, request)


def test_mix_new_and_existing_files(factory_shop, shop):
    f = factory_shop
    files = ["app.py", "src/rules.py"]
    r = f.new_run(
        shop, dict(goal="Add rules", files=["app.py"], create=["src/rules.py"])
    )
    assert r["create"] == ["src/rules.py"]
    info = f.scope.inputs(shop, r["ticket"], files, create=r["create"])
    assert list(info["source"]) == ["app.py"]
    assert info["files"] == files
    with pytest.raises(ValueError, match="omitted"):
        f.build(
            r | info | dict(parallel=False),
            lambda *args: dict(files={"app.py": "pass"}),
            [],
            info["source"],
        )
    (shop / "src").mkdir()
    (shop / "src/rules.py").write_text("pass")
    with pytest.raises(ValueError, match="already in use"):
        f.scope.check_new_paths(shop, r)


@pytest.mark.parametrize(
    "paths",
    [
        ["foo.py", "Foo.py"],
        ["file.py", "file.py/sub.py"],
        ["app.py"],
        ["app.py/x.py"],
        ["secret.py"],
        ["../bad.py"],
        ["tests/fake.py"],
        [".git/hidden.py"],
        ["vendor/new.py"],
        ["src/bad.py"],
        ["nested/bad.py"],
        ["index.html"],
        ["script.sh"],
        ["a.js", "b.py"],
    ],
)
def test_unavailable_new_paths(shop, factory_shop, paths):
    (shop / "src").symlink_to(shop.parent, target_is_directory=True)
    (shop / "nested").symlink_to(shop.parent / "missing", target_is_directory=True)
    with pytest.raises(ValueError):
        factory_shop.scope.inputs(shop, "EX-9", paths, create=paths)


def test_web_plan_and_packages(shop, factory_shop):
    from sources import factory_discovery

    run = dict(goal="Create a web app")
    names = ["index.html", "styles/site.css", "app.js"]
    answer = dict(
        files=[], create=names, dependencies=["example@1.2.0"], reason="New page"
    )
    assert factory_discovery.select(shop, run, lambda *a: answer) == names
    assert run["dependencies"] == ["example@1.2.0"]
    assert (
        factory_shop.scope.test_target(shop, "EX-9", names)[0] == "tests/ex_9.test.mjs"
    )
    assert factory_shop.scope.inputs(shop, "EX-9", names, create=names)["source"] == {}


@pytest.mark.parametrize("attr", ["id", "name"])
def test_browser_controls_cannot_mask_form_actions(attr):
    from sources.factory_agents import browser_issues

    page = f'<form><button type="button" {attr}="reset">Clear</button></form>'
    files = {"index.html": page, "app.js": "clear.onclick = () => form.reset();"}
    assert "reset" in browser_issues(files)[0]
    files["index.html"] = page.replace("reset", "clear-price")
    assert browser_issues(files) == []


def test_pending_exempts_only_named_paths(shop):
    plan = shop / "changes/plans/ORD-1.json"
    data = json.loads(plan.read_text())
    step = next(s for s in data["steps"] if "fulfilment.py" in s["files"])
    step["files"].append("new.py")
    plan.write_text(json.dumps(data))
    assert not map_checks.snapshot(shop, "ORD-1")["complete"]
    assert map_checks.snapshot(shop, "ORD-1", pending=["new.py"])["complete"]
    assert not map_checks.snapshot(shop, "ORD-1", pending=["new.py", "app.py"])[
        "complete"
    ]
    (shop / "fulfilment.py").rename(shop / "moved.py")
    assert not map_checks.snapshot(shop, "ORD-1", pending=["new.py"])["complete"]


def test_manual_create_is_explicit(shop, factory_shop):
    with pytest.raises(ValueError, match="Missing"):
        factory_shop.new_run(shop, dict(goal="fix typo", files=["appp.py"]))
    r = factory_shop.new_run(shop, dict(goal="Add a rule", create=["src/new.py"]))
    assert not r["discover"] and r["targets"] == r["create"] == ["src/new.py"]


def test_unrelated_reset_is_allowed():
    from sources.factory_agents import browser_issues

    assert not browser_issues(
        {"index.html": '<button id="reset">Reset</button>', "app.js": "editor.reset()"}
    )
    assert not browser_issues(
        {
            "index.html": '<form><button id="reset">Reset</button></form>',
            "style.css": "/* .reset() */",
        }
    )
