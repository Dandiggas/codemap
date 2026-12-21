"""One worker owns the private copy from planning or approval until it stops."""

import threading
import time

from sources import factory_agents, factory_discovery, factory_patch, factory_record
from sources import (
    factory_runner as runner,
    factory_scope as scope,
    map_checks,
    map_store,
)
from sources.factory_snapshot import SnapshotError, copy_file


class Worker:
    def __init__(self, repo, root, run, stop):
        self.repo = repo
        self.root = root
        self.run = run
        self.copy = root / run["id"] / "candidate"
        self.stop = stop
        self.aborted = threading.Event()
        self.usage_lock = threading.Lock()

    def execute(self):
        try:
            if self.run["state"] == "Planning":
                self.plan()
            else:
                self.implement()
        except Exception as error:
            for key in ("record", "patch", "snapshot", "replayed"):
                self.run.pop(key, None)
            reason = f"{type(error).__name__} during {self.run['state']}. Check files and runner setup."
            if type(error) is ValueError or isinstance(error, SnapshotError):
                reason = str(error)
            if self.stop.is_set():
                stamp(self.run, "Cancelled", "Cancelled by operator.")
            else:
                stamp(self.run, "Blocked", reason[:900])
            save(self.root, self.run)

    def plan(self):
        repo, run, copy = self.repo, self.run, self.copy
        run["head"] = map_store.head(repo)
        run["branch"] = map_store.branch(repo)
        run["omitted"] = []
        copy.mkdir(parents=True)
        run["base"] = scope.freeze(repo, copy, omitted=run["omitted"])
        if run["discover"]:
            self.step("Planning", "Choosing files to create or edit.")
            run["targets"] = factory_discovery.select(copy, run, self.ask)
            self.step("Planning", "Preparing tests for the proposed files.")
        scope.check_new_paths(repo, run)
        run.update(
            scope.inputs(copy, run["ticket"], run["targets"], create=run["create"])
        )
        if not run["plan"]:
            factory_agents.propose(run, copy, self.ask)
        data = map_checks.snapshot(copy, run["ticket"], pending=run["create"])
        scope.check_new_paths(repo, run)
        if not data["complete"]:
            raise ValueError("Check the files listed for every step.")
        run["version"] = data["version"]
        run["approved_copy"] = scope.freeze(copy, private=True)
        if scope.freeze(repo) != run["base"]:
            raise ValueError("The project changed during planning.")
        self.step(
            "Awaiting approval",
            "Review the files and tests before starting the builder.",
        )

    def implement(self):
        run = self.run
        self.preflight()
        candidate, feedback, frozen = run["source"], [], run["approved_copy"]
        for attempt in (1, 2):
            run["attempt"] = attempt
            self.check_files(frozen)
            if attempt == 1:
                self.step("Building", "Applying edits in the private copy.")
            else:
                self.step("Correcting", "One correction for the findings.")
            candidate = factory_agents.build(
                run, self.ask, feedback, candidate, self.aborted
            )
            self.check_files(frozen)
            patch, frozen = self.apply_edits(candidate)
            feedback = factory_agents.browser_issues(candidate) or self.evaluate(
                patch, frozen, feedback
            )
            self.check_files(frozen)
            if not feedback:
                self.finish(candidate, patch, frozen)
                return
            self.step("Checking", " · ".join(feedback)[:900])
        self.step(
            "Blocked",
            "Needs a human decision after one correction. "
            + " · ".join(feedback)[:650],
        )

    def preflight(self):
        run = self.run
        self.step(
            "Building",
            "Checking the test image and existing project tests before building.",
        )
        self.check_files(run["approved_copy"])
        baseline = runner.preflight(self.copy, run["ticket"], self.stop)
        run["baseline"] = baseline
        problems = baseline["setup"] + baseline["issues"]
        if problems:
            raise ValueError("Before building: " + " ".join(problems))

    def check_files(self, expected):
        self.guard()
        scope.check_new_paths(self.repo, self.run)
        if scope.freeze(self.repo) != self.run["base"]:
            raise ValueError("The source changed. Prepare a new plan.")
        if scope.freeze(self.copy, private=True) != expected:
            raise ValueError("The private copy changed. The results no longer apply.")

    def apply_edits(self, candidate):
        for name, content in candidate.items():
            if name in self.run.get("create", []) and self.run["attempt"] == 1:
                copy_file(self.copy / name, content.encode())
            else:
                (self.copy / name).write_bytes(content.encode())
        patch = scope.diff(self.run["source"], candidate | self.run["additions"])
        return patch, scope.freeze(self.copy, private=True)

    def evaluate(self, patch, frozen, previous):
        self.step("Checking", "Running the approved cases offline.")
        problems = verify(self.run, self.copy, self.stop)
        if problems:
            return problems
        self.step(
            "Reviewing", "A separate reviewer is reading the change and test results."
        )
        return factory_agents.review(self.run, self.ask, patch, frozen, previous)

    def finish(self, candidate, patch, frozen):
        factory_patch.replay(self.repo, self.run["base"], patch, frozen)
        self.check_files(frozen)
        self.run["replayed"] = True
        factory_record.write_record(self.repo, self.root, self.run, candidate)
        self.guard()
        self.run.update(patch=patch, snapshot=frozen)
        self.step(
            "Ready for review",
            "Checks and independent review passed. Inspect the patch.",
        )

    def step(self, state, message):
        self.guard()
        stamp(self.run, state, message)
        save(self.root, self.run)

    def ask(self, role, instructions, packet):
        self.guard()
        answer, usage = runner.ask(role, instructions, packet, self)
        with self.usage_lock:
            self.run["agents"].append(usage)
        self.guard()
        return answer

    def guard(self):
        if self.is_set():
            raise ValueError("Build stopped.")

    def is_set(self):
        return self.stop.is_set() or self.aborted.is_set()


def verify(run, copy, stop):
    data = map_checks.snapshot(copy, run["ticket"])
    if data["version"] != run["version"] or not data["complete"]:
        raise ValueError("The approved cases changed.")
    image = run["baseline"]["image"]
    result = runner.checks(copy, run["ticket"], stop, image)
    statuses = result["statuses"]
    if (
        not isinstance(statuses, list)
        or len(statuses) != len(run["cases"])
        or not isinstance(result["issues"], list)
    ):
        raise ValueError("Incomplete test report.")
    run["checks"].append(
        dict(result, attempt=run["attempt"], revision=data["revision"], image=image)
    )
    if result.get("setup") or "unverified" in statuses:
        reason = (
            result.get("setup")
            or result["issues"]
            or ["Check the test runner and case names."]
        )
        raise ValueError("Checks incomplete. " + " ".join(reason))
    failed = [
        case["test"] + " · " + state
        for state, case in zip(statuses, run["cases"])
        if state != "passed"
    ]
    return failed + result["issues"]


def stamp(run, state, message):
    run.update(state=state, message=message, updated=time.time())
    run["events"].append(
        dict(at=run["updated"], state=state, message=message, attempt=run["attempt"])
    )


def save(root, run):
    map_checks.save(root / (run["id"] + ".json"), run)
