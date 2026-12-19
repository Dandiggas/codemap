"""Run inside the offline Linux test container. Mount the candidate read-only."""

import ctypes
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from sources import map_checks

# Keep child test processes from reopening the coordinator's output via /proc.
PR_SET_DUMPABLE = 4
if ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
    raise RuntimeError("Cannot isolate the result channel.")

repo = Path("/candidate")
deadline = time.monotonic() + 110
data = map_checks.snapshot(repo, sys.argv[1])
suite = []
languages = {Path(name).suffix for name in data["sources"]}
if ".py" in languages and any((repo / "tests").rglob("*.py")):
    suite.append(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]
    )
if ".go" in languages:
    suite.append(["go", "test", "-mod=readonly", "./..."])
if ".rs" in languages:
    suite.append(
        ["cargo", "test", "--offline", "--locked", "--target-dir", "/tmp/target"]
    )
if languages & {".js", ".ts", ".cjs", ".mjs", ".mts", ".cts"}:
    suite.append(["node", "--test"])

missing = [command[0] for command in suite if not shutil.which(command[0])]
if missing:
    print(
        json.dumps(
            dict(
                statuses=["unverified"] * len(data["rows"]),
                issues=["Missing test tools: " + ", ".join(missing)],
                suites=0,
            )
        )
    )
    sys.exit()
result = map_checks.execute(repo, data)
for command in suite:
    try:
        run = subprocess.run(
            command,
            cwd=repo,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=max(0.1, deadline - time.monotonic()),
        )
        if run.returncode:
            result["issues"].append(f"Project suite failed ({command[0]}).")
    except (OSError, subprocess.TimeoutExpired):
        result["issues"].append(
            f"Could not complete the {command[0]} suite before the deadline."
        )
print(
    json.dumps(
        dict(statuses=result["statuses"], issues=result["issues"], suites=len(suite))
    )
)
