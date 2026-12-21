"""Coordinate one durable, explicitly approved run per project copy."""

import fcntl
import json
import os
import re
import threading
import time
import uuid

from sources import factory_patch, factory_scope as scope, map_checks, map_store
from sources import factory_runner as runner  # noqa: F401 - public test seam
from sources.factory_agents import build as build, propose as propose, require
from sources.factory_work import Worker, save, stamp

ACTIVE = {"Planning", "Building", "Checking", "Reviewing", "Correcting"}
LOCK = threading.RLock()
STOPS = {}


def folder(repo):
    return map_store.map_root() / "factory" / map_checks.digest(str(repo))


def enabled(repo):
    return str(repo) in os.getenv("CODEMAP_FACTORY_REPOS", "").split(os.pathsep)


def action(repo, payload):
    if not enabled(repo) or not isinstance(payload, dict):
        raise ValueError("Enable Factory for this folder first.")
    root = folder(repo)
    if root.resolve().is_relative_to(repo):
        raise ValueError("Store Factory results outside the project.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    op = payload.get("action")
    with LOCK:
        run = current(root)
        if payload.get("id") != (run and run["id"]):
            raise ValueError("A newer run exists. Refresh Factory.")
        if op == "bundle":
            if not run or run["state"] != "Draft prepared" or not run.get("create"):
                raise ValueError("Prepare a draft with new files first.")
            check_status(repo, root, run)
            if run["stale"] or payload.get("snapshot") != run["snapshot"]:
                raise ValueError("The reviewed files changed.")
            return {"bundle": factory_patch.bundle(root / run["id"] / "candidate", run)}
        if op == "cancel":
            if not run or run["id"] not in STOPS:
                raise ValueError("This run cannot be cancelled.")
            STOPS[run["id"]].set()
            return {"ok": True}
        start_action(repo, root, run, payload)
    return {"ok": True}


def start_action(repo, root, run, payload):
    op = payload.get("action")
    handle = lease(root)
    try:
        if op == "prepare":
            run = new_run(repo, payload)
        elif run and op in ("approve", "draft"):
            update_run(repo, root, run, payload)
        else:
            raise ValueError("Choose an available action.")
        launch(repo, root, run, handle)
    except BaseException:
        handle.close()
        raise


def new_run(repo, payload):
    key = uuid.uuid4()
    ticket = payload.get("ticket")
    targets = payload.get("files")
    create = payload.get("create", [])
    if not isinstance(create, list):
        raise ValueError("List the new file paths.")
    if create:
        if targets is not None and not isinstance(targets, list):
            raise ValueError("List the existing file paths.")
        targets = (targets or []) + create
    if "goal" in payload:
        goal = require(payload["goal"]).strip()
        if ticket is None:
            ticket = f"CM-{key.int % 10**12:012d}"
        if targets is None:
            scope.check_new_ticket(repo, ticket)
        else:
            scope.inputs(repo, ticket, targets, create=create)
    else:
        if targets is not None:
            raise ValueError("Describe what should change.")
        goal = scope.inputs(repo, ticket)["plan"]["title"]
    run = dict(
        id=key.hex,
        entered_ticket=payload.get("ticket") if "goal" in payload else None,
        discover="goal" in payload and targets is None,
        created=time.time(),
        ticket=ticket,
        goal=goal,
        targets=targets,
        create=create,
        dependencies=[],
        attempt=0,
        events=[],
        checks=[],
        agents=[],
        reviews=[],
        additions={},
        branch=map_store.branch(repo),
        head=map_store.head(repo),
    )
    stamp(run, "Planning", "Preparing the plan and checks.")
    return run


def update_run(repo, root, run, payload):
    op = payload["action"]
    expected = "Awaiting approval" if op == "approve" else "Ready for review"
    if run["state"] != expected:
        raise ValueError("This action is unavailable for the current run.")
    scope.check_new_paths(repo, run)
    if scope.freeze(repo) != run["base"]:
        raise ValueError("Project changed. Prepare a fresh proposal.")
    fingerprint = scope.freeze(root / run["id"] / "candidate", private=True)
    if op == "draft":
        if fingerprint != run["snapshot"] or payload.get("snapshot") != fingerprint:
            raise ValueError("The reviewed snapshot is unavailable.")
        run["draft"] = factory_patch.draft(run)
        stamp(run, "Draft prepared", "Local draft only. Nothing was published.")
        return
    if payload.get("version") != run["version"] or fingerprint != run["approved_copy"]:
        raise ValueError("Review the latest proposal before starting.")
    run["parallel"] = payload.get("parallel") is True and len(run["files"]) > 1
    run["approved_at"] = time.time()
    stamp(run, "Building", "Approved. Checking the test environment.")


def launch(repo, root, run, handle):
    save(root, run)
    if run["state"] == "Draft prepared":
        handle.close()
        return
    temp = root / "latest.tmp"
    temp.write_text(run["id"])
    temp.replace(root / "latest")
    stop = STOPS[run["id"]] = threading.Event()
    worker = Worker(repo, root, run, stop)
    try:
        threading.Thread(target=work, args=(worker, handle), daemon=True).start()
    except BaseException:
        STOPS.pop(run["id"], None)
        raise


def work(worker, handle):
    try:
        worker.execute()  # next: factory_work.py Worker.execute
    finally:
        with LOCK:
            STOPS.pop(worker.run["id"], None)
            handle.close()


def status(repo):
    if not enabled(repo):
        return {"enabled": False}
    root = folder(repo)
    with LOCK:
        run = current(root)
        if run and run["state"] in ACTIVE and run["id"] not in STOPS:
            run = recover(root, run)
        history = recent_runs(root)
    if run and run["state"] in (
        "Awaiting approval",
        "Ready for review",
        "Draft prepared",
    ):
        check_status(repo, root, run)
    if run and run["state"] in ACTIVE:
        for key in ("source", "tests", "additions", "cases", "plan"):
            run.pop(key, None)
    return dict(enabled=True, run=run, history=history, checkout=str(repo))


def check_status(repo, root, run):
    copy = root / run["id"] / "candidate"
    try:
        if "snapshot" in run and not run.get("replayed"):
            raise ValueError("Older run without a verified patch. Start a new run.")
        scope.check_new_paths(repo, run)
        expected = run.get("snapshot", run["approved_copy"])
        run["stale"] = (
            scope.freeze(repo) != run["base"]
            or scope.freeze(copy, private=True) != expected
        )
        if run["stale"]:
            run["message"] = (
                "Start a new run. The previous evidence applies to an older version."
            )
    except (ValueError, OSError) as error:
        run.update(stale=True, message=str(error))
    run.pop("bundle", None)
    if run["stale"]:
        run.pop("draft", None)
        run.pop("patch", None)
        run.pop("record", None)


def recover(root, run):
    try:
        handle = lease(root)
    except ValueError:
        return run
    with handle:
        run = current(root)
        if run["state"] in ACTIVE:
            stamp(
                run,
                "Interrupted",
                "Studio stopped. Start a fresh proposal to continue.",
            )
            save(root, run)
    return run


def recent_runs(root):
    keys = ("ticket", "id", "state", "updated", "attempt", "agents", "created")
    history = []
    for path in sorted(
        root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )[:10]:
        old = read(root, path.stem)
        history.append({key: old[key] for key in keys})
    return history


def read(root, key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("Choose a run.")
    return json.loads((root / (key + ".json")).read_text())


def current(root):
    return (
        read(root, (root / "latest").read_text().strip())
        if (root / "latest").exists()
        else None
    )


def lease(root):
    handle = (root / "lock").open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise ValueError("Another run is active for this folder.") from None
    return handle
