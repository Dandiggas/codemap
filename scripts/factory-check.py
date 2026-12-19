"""Run project checks inside the offline container with a read-only candidate."""

import ctypes
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from sources import map_checks

CANDIDATE = Path("/candidate")
NODE = {".js", ".ts", ".cjs", ".mjs", ".mts", ".cts"}


def main():
    # Keep test processes from reopening the coordinator's output via /proc.
    if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) != 0:  # PR_SET_DUMPABLE
        raise RuntimeError("Cannot isolate the result channel.")
    deadline = time.monotonic() + 110
    data = map_checks.snapshot(CANDIDATE, sys.argv[1])
    languages = {Path(name).suffix for name in data["sources"]}
    baseline = sys.argv[2:] == ["--baseline"]
    report = dict(
        statuses=[], issues=[], setup=[], suites=0, diagnostics=[], baseline=baseline
    )
    missing = missing_tools(languages)
    if missing:
        report["setup"].append("Missing test tools: " + ", ".join(missing))
        report["statuses"] = ["unverified"] * len(data["rows"])
    elif baseline:
        with tempfile.TemporaryDirectory() as directory:
            copy_baseline(Path(directory), data["sources"])
            run_suites(Path(directory), languages, report, deadline)
    else:
        run_candidate(data, report, languages, deadline)
    print(json.dumps(report))


def run_candidate(data, report, languages, deadline):
    named = map_checks.execute(CANDIDATE, data)
    report.update(
        statuses=named["statuses"], setup=named["issues"], details=named["details"]
    )
    if not report["setup"]:
        run_suites(CANDIDATE, languages, report, deadline)


def missing_tools(languages):
    tools = []
    if ".go" in languages:
        tools.append("go")
    if ".rs" in languages:
        tools.extend(["cargo", "rustc", "cc"])
    if languages & NODE:
        tools.append("node")
    return [tool for tool in tools if not shutil.which(tool)]


def copy_baseline(folder, approved_tests):
    # The new rule can fail before the build. Run only the other project tests.
    for path in CANDIDATE.rglob("*"):
        relative = path.relative_to(CANDIDATE)
        if path.is_file() and relative.as_posix() not in approved_tests:
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def run_suites(repo, languages, report, deadline):
    for command in project_commands(repo, languages):
        report["suites"] += 1
        with tempfile.TemporaryFile() as log:
            try:
                run = subprocess.run(
                    command,
                    cwd=repo,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    timeout=max(0.1, deadline - time.monotonic()),
                )
            except (OSError, subprocess.TimeoutExpired):
                report["setup"].append(
                    f"Could not complete {command[0]} before the deadline."
                )
                return
            if run.returncode:
                log.seek(max(0, log.tell() - 3000))
                report["diagnostics"].append(log.read(3000).decode(errors="replace"))
                report["issues"].append(f"Project suite failed ({command[0]}).")


def project_commands(repo, languages):
    if ".py" in languages and has_python_tests(repo):
        yield [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            ".",
        ]
    if ".go" in languages:
        yield ["go", "test", "-mod=readonly", "./..."]
    if ".rs" in languages:
        yield ["cargo", "test", "--offline", "--locked", "--target-dir", "/tmp/target"]
    if languages & NODE:
        yield ["node", "--test"]


def has_python_tests(repo):
    for file in repo.rglob("*.py"):
        if ".codemap" in file.parts:
            continue
        if file.name.startswith("test_") or file.name.endswith("_test.py"):
            return True
    return False


if __name__ == "__main__":
    main()
