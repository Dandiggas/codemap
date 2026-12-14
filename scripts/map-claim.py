#!/usr/bin/env python3
"""Claim a module for a ticket, so the Map page draws a planned box for it.

Run it as the first step of any ticket that adds or changes a module:

    scripts/map-claim.py --repo . --ticket EST-296 --module sources/map \
        --feature "CodeMap live map" --title "Map data and stream" --relates server:called-by

It writes $CODEMAP_HOME/map/<project>/claims/<TICKET>--<module>.json (a file,
never an HTTP call) and prints the path. A claim that fails
schema/map-claim.schema.json is reported and nothing is written (exit 2).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sources import map_store  # noqa: E402


def relation(text):
    """'server:called-by' -> {'to': 'server', 'label': 'called by'}."""
    to, sep, label = text.partition(":")
    if not sep or not to.strip() or not label.strip():
        raise argparse.ArgumentTypeError(f"--relates wants module:label, got {text!r}")
    return {"to": to.strip().strip("/"), "label": label.strip().replace("-", " ")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Claim a module for a ticket on the CodeMap live map.")
    ap.add_argument("--repo", default=".", help="the checkout the work happens in (default: here)")
    ap.add_argument("--ticket", required=True, help="Linear id, for example EST-296")
    ap.add_argument("--module", required=True, help="repo-relative folder, or a file path without suffix")
    ap.add_argument("--feature", default="", help="the lane the box goes in")
    ap.add_argument("--title", default="", help="one line: what the ticket does to this module")
    ap.add_argument("--agent", default="", help="who claims it, for example 'Claude Code (claude-opus-5-5)'")
    ap.add_argument("--relates", action="append", type=relation, default=[],
                    help="module:label, for example server:called-by (repeatable)")
    args = ap.parse_args(argv)
    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"map-claim: {repo} is not a folder", file=sys.stderr)
        return 2
    claim = map_store.new_claim(repo, args.ticket, args.module, feature=args.feature,
                                title=args.title, agent=args.agent, relations=args.relates)
    try:
        path = map_store.write_claim(claim)
    except map_store.ClaimError as e:
        print("map-claim: invalid claim, nothing written:", file=sys.stderr)
        for err in e.errors:
            print("  - " + err, file=sys.stderr)
        return 2
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
