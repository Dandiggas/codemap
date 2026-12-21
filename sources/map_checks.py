"""Review agent-written test cases. Only a trusted checkout can launch its own tests."""

from contextlib import nullcontext
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from xml.etree import ElementTree

from sources import map_plan, map_store, map_diagnostics, map_capture, map_events

MAX_FILE = 96 * 1024
TIMEOUT = 45
LOCK = threading.Lock()
TICKET = re.compile(r"[A-Z][A-Z0-9]*-[0-9]+")
TEST_PATH = re.compile(
    r"(?:tests|[.]codemap/tests)/(?:[\w-]+/)*[\w-][\w.-]*[.](?:py|[mc]?[jt]s|go|rs)"
)
UNVERIFIED = "unverified"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def read(repo, name, limit=MAX_FILE):
    try:
        return map_store.read_in_checkout(repo, name, limit).decode("utf-8")
    except (UnicodeError, OSError) as exc:
        raise ValueError(
            "Missing, linked, oversized or unreadable file: " + name
        ) from exc


def load(repo, ticket):
    if not isinstance(ticket, str) or len(ticket) > 80 or not TICKET.fullmatch(ticket):
        raise ValueError("Choose a valid plan.")
    plan = json.loads(
        read(repo, f"changes/plans/{ticket}.json", map_plan.MAX_PLAN_BYTES)
    )
    if (
        not isinstance(plan, dict)
        or plan.get("ticket") != ticket
        or map_plan.check(plan)
    ):
        raise ValueError("The plan is invalid.")
    data = json.loads(read(repo, f".codemap/checks/{ticket}.json"))
    if (
        not isinstance(data, dict)
        or set(data) - {"fields"} != {"version", "ticket", "checks"}
        or data["version"] != 1
        or data["ticket"] != ticket
    ):
        raise ValueError("The check list does not match this plan.")
    fields = data.get("fields", [])
    map_events.validate_fields(fields)
    steps = {s["id"]: s for s in plan["steps"]}
    cases = data["checks"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= 60:
        raise ValueError("A plan needs 1 to 60 checks.")
    seen = set()
    sources = {}
    rows = []
    for i, case in enumerate(cases, 1):
        if (
            not isinstance(case, dict)
            or set(case) != {"step", "input", "expected", "file", "test"}
            or any(
                not isinstance(v, str) or not v.strip() or len(v) > 240
                for v in case.values()
            )
        ):
            raise ValueError(
                f"Check {i} needs a step, input, expected result, file and test name."
            )
        path = case["file"]
        key = (path, case["test"])
        if case["step"] not in steps or not TEST_PATH.fullmatch(path) or key in seen:
            raise ValueError(
                f"Check {i} has an unknown step, an invalid test path or a duplicate test."
            )
        if path.endswith(".rs") and (
            not re.fullmatch(r"tests/[\w-]+[.]rs", path)
            or not re.fullmatch(r"\w+(?:::\w+)*", case["test"])
        ):
            raise ValueError("Use a Rust integration test in tests/.")
        if path.endswith(".go") and (
            not path.endswith("_test.go")
            or path.startswith(".")
            or not re.fullmatch(r"Test\w*", case["test"])
        ):
            raise ValueError("Use a named Go test in tests/.")
        seen.add(key)
        if path not in sources:
            if len(sources) >= 12:
                raise ValueError("Use at most 12 test files per plan.")
            sources[path] = read(repo, path)
        step = steps[case["step"]]
        rows.append(
            dict(
                case,
                title=step["title"],
                number=step["n"],
                component=next(
                    x["label"]
                    for x in plan["legend"]["runs"]
                    if x["id"] == step["runs"]
                ),
            )
        )
    return plan, rows, sources, fields


def snapshot(repo, ticket, *, pending=()):
    plan, rows, sources, fields = load(repo, ticket)
    # These files can change collection or skip cases without editing the test.
    setup = {
        str(parent / name)
        for test in sources
        for parent in Path(test).parents
        for name in (
            "conftest.py",
            "pytest.ini",
            "pyproject.toml",
            "setup.cfg",
            "tox.ini",
            "package.json",
            "pytest.toml",
            ".pytest.ini",
        )
    }
    for filename in sources:
        if filename.endswith(".go"):
            setup.update(["go.mod", "go.sum", "go.work", "go.work.sum"])
            setup.update(
                str(f.relative_to(repo))
                for f in (Path(repo) / filename).parent.glob("*.go")
            )
        if filename.endswith(".rs"):
            setup.update(
                [
                    "Cargo.toml",
                    "Cargo.lock",
                    "build.rs",
                    ".cargo/config",
                    ".cargo/config.toml",
                ]
            )
    configs = map_store.fingerprint_now(repo, sorted(setup))
    if any(not stamp[0] for stamp in configs.values()):
        raise ValueError("Test setup contains a linked or unreadable file.")
    version = digest([plan, rows, sources, {k: v[0] for k, v in configs.items()}])
    if fields:
        version = digest([version, fields])
    checked = {row["step"] for row in rows}
    covered = all(step["files"] for step in plan["steps"] if step["id"] in checked)
    files = sorted({path for step in plan["steps"] for path in step["files"]})
    fingerprints = map_store.fingerprint_now(repo, files)
    head = map_store.head(repo)
    revision = digest([version, head, {k: v[0] for k, v in fingerprints.items()}])
    return dict(
        ticket=ticket,
        title=plan["title"],
        rows=rows,
        fields=fields,
        sources=sources,
        version=version,
        revision=revision,
        head=head,
        complete=covered
        and bool(files)
        and set(pending).issubset(fingerprints)
        and all(stamp[0] and (stamp[1] < 0 if name in pending else stamp[1] >= 0)
                for name, stamp in fingerprints.items()),
    )


def state_path(repo, ticket):
    home = Path(os.environ.get("CODEMAP_HOME", Path.home() / ".codemap-studio"))
    return (
        home
        / "map"
        / "check-results"
        / digest(str(Path(repo).resolve()))
        / (ticket + ".json")
    )


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        json.dump(data, stream)
    os.replace(stream.name, path)


def view(repo, ticket):
    data = snapshot(repo, ticket)
    try:
        state = json.loads(
            map_store.read_regular(state_path(repo, ticket), 2 * 1024 * 1024)
        )
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    data["enabled"] = str(Path(repo).resolve()) in os.getenv(
        "CODEMAP_TEST_REPOS", ""
    ).split(os.pathsep)
    data["approved"] = data["version"] == state.get("approved")
    data["changed"] = bool(state) and not data["approved"]
    last = state.get("last")
    if last and data["approved"]:
        data["stale"] = not data["complete"] or last["revision"] != data["revision"]
        if not data["stale"]:
            data["last"] = last
    return data


def command(repo, filename, report, names):
    if filename.endswith(".go"):
        return [
            "go",
            "test",
            "-json",
            "-count=1",
            "-run",
            "^(" + "|".join(sorted(names)) + ")$",
            "./" + str(Path(filename).parent),
        ]
    if filename.endswith(".rs"):
        return [
            "cargo",
            "test",
            "--offline",
            "--locked",
            "--test",
            Path(filename).stem,
            "--",
            "--exact",
            "--test-threads=1",
            *sorted(names),
        ]
    if filename.endswith(".py"):
        python = Path(repo) / ".venv/bin/python"
        return [
            str(python) if python.is_file() else sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "codemap_pytest",
            "--junitxml=" + str(report),
            filename,
        ]
    return [
        "node",
        "--test",
        "--test-reporter=junit",
        "--test-reporter-destination=" + str(report),
        filename,
    ]


def results(report, exit_code, required, filename="", details=None):
    """Never count a missing, ambiguous, skipped or interrupted test as passing."""
    raw = map_store.read_regular(report, 2 * 1024 * 1024)
    if b"<!" in raw.replace(b"<!--", b""):
        raise ValueError("Unsupported test report.")
    root = ElementTree.fromstring(raw)
    found = {}
    for item in root.iter("testcase"):
        name = item.get("name")
        if (
            name in found
            or item.find("error") is not None
            or item.find("skipped") is not None
        ):
            found[name] = UNVERIFIED
        elif item.find("failure") is not None:
            found[name] = "failed"
            if details is not None and name in required:
                details[name] = map_diagnostics.failure(
                    filename, item.findtext("failure") or ""
                )
        else:
            found[name] = "passed"
    selected = {k: found.get(k, UNVERIFIED) for k in required}
    if exit_code and (
        exit_code != 1
        or "failed" not in selected.values()
        or any(v == "failed" and k not in selected for k, v in found.items())
    ):
        return {k: UNVERIFIED for k in required}
    return selected


def recordings(repo, filename, env, fields):
    if filename.endswith(".py"):
        for path in map_capture.folder(repo, env).glob("*.json"):
            yield json.loads(map_store.read_regular(path, 512 * 1024))
    path = Path(env["CODEMAP_TRACE_FILE"])
    if path.is_file():
        recorder = map_events.Recorder(repo, fields)
        recorder.feed(map_store.read_regular(path, 2 * 1024 * 1024))
        recorder.close()
        yield from recorder.runs.values()


def same_target(repo, filename, names, env, deadline):
    """A named package test or Cargo target can come from another file."""
    file = Path(filename)
    go = file.suffix == ".go"
    args = (
        ["go", "list", "-json", "./" + str(file.parent)]
        if go
        else [
            "cargo",
            "metadata",
            "--offline",
            "--locked",
            "--format-version",
            "1",
            "--no-deps",
        ]
    )
    result = subprocess.run(
        args,
        cwd=repo,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=max(0, deadline - time.monotonic()),
    )
    if result.returncode:
        return False
    data = json.loads(result.stdout)
    if not go:
        paths = [
            Path(t["src_path"]).resolve()
            for pkg in data["packages"]
            for t in pkg["targets"]
            if t["name"] == file.stem and "test" in t["kind"]
        ]
        return paths == [(Path(repo) / file).resolve()]
    active = data.get("TestGoFiles", []) + data.get("XTestGoFiles", [])
    if (
        file.name not in active
        or Path(data["Dir"]).resolve() != (Path(repo) / file.parent).resolve()
    ):
        return False
    try:
        from sources.map_languages import grammar

        lang = grammar(".go")
        from tree_sitter import Parser
    except ImportError:
        return False
    parser = Parser(lang)
    owners = {name: [] for name in names}
    for part in active:
        root = parser.parse(read(repo, str(file.parent / part)).encode()).root_node
        for fn in root.named_children:
            if fn.type == "function_declaration" and not fn.has_error:
                name = fn.child_by_field_name("name").text.decode()
                if name in owners:
                    owners[name].append(part)
    return all(v == [file.name] for v in owners.values())


def run_file(repo, filename, names, deadline, details=None, fields=()):
    if details is None:
        details = {}
    native = filename.endswith((".go", ".rs"))
    env = {
        k: os.environ[k]
        for k in ("PATH", "LANG", "LC_ALL", "TMPDIR", "HOME")
        if k in os.environ
    }
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    with tempfile.TemporaryDirectory() as folder:
        # -B stops writes but can still load stale project bytecode.
        env["PYTHONPYCACHEPREFIX"] = str(Path(folder) / "cache")
        report = Path(folder) / "results.xml"
        env.update(
            CODEMAP_HOME=folder,
            CODEMAP_FIELDS=",".join(fields),
            CODEMAP_TRACE_FILE=str(Path(folder) / "calls.jsonl"),
            PYTHONPATH=str(Path(__file__).resolve().parent),
            GOPROXY="off",
            GOTOOLCHAIN="local",
            GOFLAGS="-mod=readonly",
            GOWORK="off",
            CARGO_TARGET_DIR=str(Path(folder) / "target"),
        )
        if native and not same_target(repo, filename, names, env, deadline):
            return dict.fromkeys(names, UNVERIFIED)
        args = command(repo, filename, report, names)
        with (
            report.open("wb") if native else nullcontext(subprocess.DEVNULL) as output,
            subprocess.Popen(
                args,
                cwd=repo,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            ) as process,
        ):
            try:
                code = process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise
        if native:
            raw = map_store.read_regular(report, 2097152)
            selected = map_diagnostics.native(
                filename, raw.decode(), code, names, details
            )
        else:
            selected = results(report, code, names, filename, details)
        try:
            calls = recordings(repo, filename, env, fields)
            for run in calls:
                if selected.get(run["name"]) != "failed":
                    continue
                detail = details.setdefault(run["name"], {})
                detail["calls"] = []
                for step in run["steps"]:
                    if step["file"] == filename:
                        continue
                    if len(json.dumps(step)) > 2048 or len(detail["calls"]) >= 10:
                        detail["partial"] = True
                        break
                    detail["calls"].append(step)
                if run.get("incomplete"):
                    detail["partial"] = True
        except (ValueError, OSError, KeyError, TypeError, RecursionError):
            for detail in details.values():
                detail["partial"] = True
        # Node reports an empty file as a synthetic test named after its path.
        if not filename.endswith(".py"):
            for name in (filename, str(Path(repo) / filename)):
                if name in selected:
                    selected[name] = UNVERIFIED
        return selected


def execute(repo, data):
    deadline = time.monotonic() + TIMEOUT
    statuses = [UNVERIFIED] * len(data["rows"])
    issues = []
    evidence = [None] * len(statuses)
    for filename in data["sources"]:
        if time.monotonic() >= deadline:
            issues.append("Time limit reached. Remaining checks did not run.")
            break
        names = {
            r["test"]: i for i, r in enumerate(data["rows"]) if r["file"] == filename
        }
        if snapshot(repo, data["ticket"])["revision"] != data["revision"]:
            raise ValueError("Files changed before the run. Review the latest version.")
        try:
            details = {}
            result = run_file(repo, filename, names, deadline, details, data["fields"])
            for name, status in result.items():
                statuses[names[name]] = status
                if status == "failed":
                    evidence[names[name]] = details.get(name)
            if UNVERIFIED in result.values():
                issues.append(
                    filename + " · Check the test name, skipped cases and runner setup."
                )
        except subprocess.TimeoutExpired:
            issues.append(filename + " · Time limit reached.")
            break
        except (OSError, ValueError, ElementTree.ParseError):
            issues.append(filename + " · No readable report. Check your test runner.")
    if snapshot(repo, data["ticket"])["revision"] != data["revision"]:
        raise ValueError("Files changed during the run. Results discarded.")
    return dict(
        revision=data["revision"],
        statuses=statuses,
        details=evidence,
        issues=issues,
        at=time.time(),
    )


def action(repo, payload):
    if not LOCK.acquire(blocking=False):
        raise ValueError("A check is already running. Try again when it finishes.")
    try:
        ticket = payload.get("ticket")
        data = view(repo, ticket)
        if not data["enabled"]:
            raise ValueError("Tests are disabled for this project.")
        if data["version"] != payload.get("version") or data["revision"] != payload.get(
            "revision"
        ):
            raise ValueError("Files changed. Review the latest version.")
        target = state_path(repo, ticket)
        if payload.get("action") == "approve":
            save(target, dict(approved=data["version"]))
        elif payload.get("action") == "revoke":
            save(target, {})
        elif payload.get("action") == "run" and data["approved"]:
            if not data["complete"]:
                raise ValueError(
                    "List individual project files on this plan before running checks."
                )
            save(target, dict(approved=data["version"]))
            last = execute(repo, data)
            save(target, dict(approved=data["version"], last=last))
        else:
            raise ValueError("Approve these checks before running them.")
        return view(repo, ticket)
    finally:
        LOCK.release()
