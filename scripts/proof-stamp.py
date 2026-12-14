#!/usr/bin/env python3
"""Run a proof and stamp a change record with the bytes it tested (EST-296).

Give it the record and the proof command, after "--". Run it from any
folder: the command runs inside the record's checkout.

    python3 scripts/proof-stamp.py changes/2026-11-19-EST-296.json -- \\
        python3 scripts/verify.py

What it does (map_store.prove, review r7):
  1. freeze: the checkout that holds the record, the files the record
     lists (not the record itself), and each file's content id, size and
     mtime, before the run
  2. run: the command runs with its working directory set to that
     checkout, with CODEMAP_PROOF_CHECKOUT and CODEMAP_VERIFY_REPO set to it, and
     CODEMAP_PROOF_RECEIPT set to a temp file. The command must write a receipt
     there (scripts/proof-receipt.py) that names the checkout it tested
  3. certify: nothing is written when the command exits non-zero, when the
     receipt is missing, says fail, or names another checkout, when a
     frozen file changed while it ran, or when the record's file list
     changed. Otherwise it writes two fields into the record's proof,
     under the same lock as the Reviewed button:
       verified_at  the moment the run started, with a time zone (rule 1)
       tested       each file with its content id from step 1 (rule 4)

The stamp holds the bytes the run tested, never the bytes on disk when the
stamp is written. Exit codes: 0 stamped; the command's own code when it
failed; 1 for any other refusal; 2 for a usage error.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sources import map_store  # noqa: E402
from sources.map_store import RunResult  # noqa: E402


def read_receipt(path):
    """The checkout a passing receipt names, or None. Missing, unreadable,
    malformed, or a fail verdict: None. Never raises."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != 1 or data.get("verdict") != "pass" \
            or not isinstance(data.get("repo"), str) or not data["repo"]:
        return None
    return Path(data["repo"])


def run_command(command):
    """The run() for map_store.prove: the command runs inside the checkout."""
    def run(checkout):
        if os.environ.get("CODEMAP_VERIFY_REPO") not in (None, str(checkout)):
            print(f"proof-stamp: CODEMAP_VERIFY_REPO pointed elsewhere; using {checkout}", file=sys.stderr)
        # the receipt folder goes on every exit path; verify keeps its own copy (review r8)
        with tempfile.TemporaryDirectory(prefix="cc-proof-") as folder:
            receipt = Path(folder) / "receipt.json"
            env = {**os.environ, "CODEMAP_PROOF_CHECKOUT": str(checkout), "CODEMAP_VERIFY_REPO": str(checkout),
                   "CODEMAP_PROOF_RECEIPT": str(receipt)}
            code = subprocess.run(command, cwd=checkout, env=env).returncode
            return RunResult(code, read_receipt(receipt))
    return run


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--" not in argv:
        print("proof-stamp: give the proof command after --", file=sys.stderr)
        return 2
    cut = argv.index("--")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("record", help="changes/<date>-<ticket>.json; the command runs in its checkout")
    args = ap.parse_args(argv[:cut])
    command = argv[cut + 1:]
    if not command:
        print("proof-stamp: the proof command after -- is empty", file=sys.stderr)
        return 2
    try:
        rec = map_store.prove(args.record, run_command(command))
    except map_store.ProofRefused as e:
        print(f"proof-stamp: {e}", file=sys.stderr)
        return e.exit_code
    except (OSError, ValueError) as e:
        print(f"proof-stamp: {e}", file=sys.stderr)
        return 1
    checkout = Path(args.record).resolve().parent.parent
    print(f"stamped {args.record} in {checkout}: verified_at {rec['proof']['verified_at']}, "
          f"{len(rec['proof']['tested'])} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
