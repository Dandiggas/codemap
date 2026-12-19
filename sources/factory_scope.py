"""Freeze a source-only project copy and allow edits to named implementation files."""

import difflib
import hashlib
import json
import os
import re
import tomllib
from pathlib import Path

from sources import map_checks, map_store

CODE = {".py", ".rs", ".ts", ".js", ".go", ".mjs", ".cjs", ".mts", ".cts"}
SUPPORT = {
    ".toml",
    ".lock",
    ".ini",
    ".mod",
    ".sum",
    ".cfg",
    ".json",
    ".html",
    ".css",
    ".sql",
    ".txt",
    ".yaml",
    ".yml",
    ".md",
    ".tsx",
    ".jsx",
    ".csv",
}
SKIP = {
    "node_modules",
    "target",
    "dist",
    "build",
    "venv",
    "__pycache__",
    "vendor",
    "coverage",
}
SENSITIVE = re.compile(
    r"(^|[._/-])(secrets?|credentials?|passwords?|private[-_]?key|token|auth\.json)([._/-]|$)",
    re.I,
)
ALLOWED = re.compile(r"[a-zA-Z0-9_+@.-]+(?:/[a-zA-Z0-9_+@.-]+)*")


def validate_files(files):
    if not isinstance(files, list) or not 1 <= len(files) <= 12:
        raise ValueError("Choose 1 to 12 implementation files.")
    for name in files:
        if (
            not isinstance(name, str)
            or not ALLOWED.fullmatch(name)
            or any(
                p.startswith(".") or p.lower() in SKIP | {"tests", "test", "changes"}
                for p in name.split("/")
            )
            or Path(name).suffix not in CODE
            or SENSITIVE.search(name)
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


def inputs(repo, ticket, files=None):
    if (
        not isinstance(ticket, str)
        or len(ticket) > 80
        or not map_checks.TICKET.fullmatch(ticket)
    ):
        raise ValueError("Use a ticket like ORD-1.")
    if files is None:
        plan, rows, tests, _ = map_checks.load(repo, ticket)
        files = list(
            dict.fromkeys(
                name
                for step in plan["steps"]
                if step["changes"]
                for name in step["files"]
            )
        )
        if any(step.get("drift") for step in plan["steps"]):
            raise ValueError("Resolve plan changes before building.")
        if any(
            s["changes"] and not any(r["step"] == s["id"] for r in rows)
            for s in plan["steps"]
        ):
            raise ValueError("Link checks to each changed step.")
    else:
        if (repo / f"changes/plans/{ticket}.json").exists() or (
            repo / f".codemap/checks/{ticket}.json"
        ).exists():
            raise ValueError(
                "That ticket already exists. Open its plan or use another ID."
            )
        target, _ = test_target(repo, ticket, files)
        if (repo / target).exists():
            raise ValueError(
                "The proposed test file already exists. Use a different ticket."
            )
        plan, rows, tests = None, [], {}
    validate_files(files)
    source = {name: map_checks.read(repo, name) for name in files}
    if len(json.dumps([source, tests])) > 85000:
        raise ValueError("Choose a smaller ticket with less source and test code.")
    return dict(files=files, source=source, plan=plan, cases=rows, tests=tests)


def freeze(repo, dest=None):
    """Same walk for copying and invalidation. Never follow links, copy credentials or run Git."""
    total = 0
    hashes = {}

    def fail(error):
        raise error

    for root, dirs, files in os.walk(repo, onerror=fail):
        folder = Path(root).relative_to(repo)
        dirs[:] = [
            d
            for d in dirs
            if d not in SKIP
            and (not d.startswith(".") or d == ".codemap")
            and (folder != Path(".codemap") or d in ("tests", "checks"))
        ]
        for file in files:
            name = (folder / file).as_posix()
            if (
                file.startswith(".")
                or Path(file).suffix not in CODE | SUPPORT
                or SENSITIVE.search(name)
                or name.startswith("changes/")
                and not name.startswith("changes/plans/")
            ):
                continue
            data = map_store.read_in_checkout(repo, name, 4 * 1024**2)
            total += len(data)
            if total > 64 * 1024**2 or len(hashes) >= 5000:
                raise ValueError("The source snapshot exceeds 64 MiB or 5,000 files.")
            hashes[name] = hashlib.sha256(data).hexdigest()
            if dest:
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                target.chmod(0o644)
    return map_checks.digest(
        [map_store.head(repo), map_store.branch(repo), sorted(hashes.items())]
    )


def diff(before, after):
    lines = []
    for name, text in after.items():
        for line in difflib.unified_diff(
            before.get(name, "").splitlines(True),
            text.splitlines(True),
            fromfile="a/" + name if name in before else "/dev/null",
            tofile="b/" + name,
        ):
            lines.append(
                line
                if line.endswith("\n")
                else line + "\n\\ No newline at end of file\n"
            )
    return "".join(lines)
