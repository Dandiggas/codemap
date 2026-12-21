"""Freeze a source-only project copy and allow edits to named implementation files."""

import difflib
import io
import json
import re
import tomllib
from pathlib import Path

from sources import map_checks, map_store

from sources.factory_snapshot import CODE, SKIP, SENSITIVE, freeze as freeze

ALLOWED = re.compile(r"[a-zA-Z0-9_+@.-]+(?:/[a-zA-Z0-9_+@.-]+)*")
SOURCE_LIMIT = 85000


def validate_files(files):
    if not isinstance(files, list) or not 1 <= len(files) <= 12:
        raise ValueError("Choose 1 to 12 implementation files.")
    for name in files:
        if isinstance(name, str) and SENSITIVE.search(name):
            raise ValueError(f"Cannot send a sensitive file to Claude: {name}")
        if (
            not isinstance(name, str)
            or not ALLOWED.fullmatch(name)
            or any(
                p.startswith(".") or p.lower() in SKIP | {"tests", "test", "changes"}
                for p in name.split("/")
            )
            or Path(name).suffix not in CODE
            or re.search(r"(^|/)(test_|conftest\.)|(_test|\.test|\.spec)\.", name, re.I)
        ):
            raise ValueError(
                "Choose ordinary source files outside tests and hidden folders."
            )
    if len(files) != len(set(files)):
        raise ValueError("Each target must appear once.")


def test_target(repo, ticket, files):
    validate_files(files)
    base = ticket.lower().replace("-", "_")
    extensions = {Path(f).suffix for f in files}
    if extensions == {".py"}:
        return f"tests/test_{base}.py", "Python pytest, plain test_* functions"
    if extensions == {".rs"}:
        package = tomllib.loads(map_checks.read(repo, "Cargo.toml"))["package"]["name"]
        map_store.read_in_checkout(repo, "Cargo.lock", 4 * 1024**2)
        return f"tests/{base}.rs", "Rust integration tests, crate " + package.replace(
            "-", "_"
        ) + ", top-level #[test] functions"
    if extensions == {".go"}:
        module = re.search(
            r"^module\s+(\S+)", map_checks.read(repo, "go.mod"), re.MULTILINE
        )
        if not module:
            raise ValueError("The Go module needs a module name.")
        return f"tests/{base}_test.go", "Go testing, module " + module[
            1
        ] + ", top-level Test* functions"
    if extensions <= {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}:
        suffix = "mts" if extensions & {".ts", ".mts", ".cts"} else "mjs"
        return (
            f"tests/{base}.test.{suffix}",
            "Node built-in node:test, ESM imports with file extensions",
        )
    raise ValueError(
        "Use one language per generated ticket. Mixed projects need a prepared plan."
    )


def validate_ticket(ticket):
    if (
        not isinstance(ticket, str)
        or len(ticket) > 80
        or not map_checks.TICKET.fullmatch(ticket)
    ):
        raise ValueError("Use a ticket like ORD-1.")


def check_new_ticket(repo, ticket):
    validate_ticket(ticket)
    if (repo / f"changes/plans/{ticket}.json").exists() or (
        repo / f".codemap/checks/{ticket}.json"
    ).exists():
        raise ValueError("That ticket already exists. Open its plan or use another ID.")


def inputs(repo, ticket, files=None):
    if files is None:
        validate_ticket(ticket)
        plan, rows, tests, _ = map_checks.load(repo, ticket)
        files = planned_files(plan, rows, tests)
    else:
        check_new_ticket(repo, ticket)
        target, _ = test_target(repo, ticket, files)
        if (repo / target).exists():
            raise ValueError(
                "The proposed test file already exists. Use a different ticket."
            )
        plan, rows, tests = None, [], {}
    validate_files(files)
    source = {name: map_checks.read(repo, name) for name in files}
    if len(json.dumps([source, tests])) > SOURCE_LIMIT:
        raise ValueError(
            "These files exceed the planning limit. Describe a smaller change or select fewer files."
        )
    return dict(files=files, source=source, plan=plan, cases=rows, tests=tests)


def planned_files(plan, rows, tests):
    for name in tests:
        if SENSITIVE.search(name):
            raise ValueError(f"Cannot send a sensitive test to Claude: {name}")
    files = list(
        dict.fromkeys(
            name for step in plan["steps"] if step["changes"] for name in step["files"]
        )
    )
    if any(step.get("drift") for step in plan["steps"]):
        raise ValueError("Resolve plan changes before building.")
    if any(
        s["changes"] and not any(r["step"] == s["id"] for r in rows)
        for s in plan["steps"]
    ):
        raise ValueError("Link checks to each changed step.")
    return files


def diff(before, after):
    lines = []
    for name, text in after.items():
        for line in difflib.unified_diff(
            io.StringIO(before.get(name, ""), newline="\n").readlines(),
            io.StringIO(text, newline="\n").readlines(),
            fromfile="a/" + name if name in before else "/dev/null",
            tofile="b/" + name,
        ):
            lines.append(
                line
                if line.endswith("\n")
                else line + "\n\\ No newline at end of file\n"
            )
    return "".join(lines)
