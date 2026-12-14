#!/usr/bin/env python3
"""Write the proof receipt for scripts/proof-stamp.py (EST-296 review r7).

    proof-receipt.py --repo <path> pass|fail

The receipt names the checkout a proof run tested and its verdict. The
stamp certifies a record only when the receipt names the record's own
checkout and says pass.

When CODEMAP_PROOF_RECEIPT is unset (a run with no stamp around it), it writes
nothing and exits 0, so scripts/verify.py runs the same with or without a stamp.
Otherwise it writes, atomically, to that path:

    {"schema": 1, "repo": "<resolved repo>", "verdict": "pass"|"fail",
     "head": "<git HEAD or ''>", "written_at": "<iso utc>"}
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def git_head(repo):
    try:
        out = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", required=True, help="the checkout this run tested")
    ap.add_argument("verdict", choices=["pass", "fail"])
    args = ap.parse_args(argv)
    target = os.environ.get("CODEMAP_PROOF_RECEIPT")
    if not target:
        return 0
    repo = Path(args.repo).expanduser().resolve()
    receipt = {"schema": 1, "repo": str(repo), "verdict": args.verdict, "head": git_head(repo),
               "written_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
    path = Path(target)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
