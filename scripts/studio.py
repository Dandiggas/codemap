"""Start the local CodeMap view for one or more trusted project folders."""

import argparse
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, action="append", help="Folder to inspect. Repeat to add projects. Defaults to the orders example.")
    parser.add_argument("--port", type=int, default=18376)
    parser.add_argument(
        "--allow-tests",
        type=Path,
        action="append",
        default=[],
        help="Allow approved tests in this trusted --repo folder to run as your user.",
    )
    parser.add_argument("--edit-plans", action="store_true", help="Allow explicit updates to plans in selected folders.")
    parser.add_argument("--context", type=Path, help="Private project settings for the Brief view.")
    parser.add_argument("--factory", type=Path, action="append", default=[],
                        help="Enable agent proposals and offline Docker checks for a trusted --repo.")
    args = parser.parse_args()
    if args.context:
        os.environ["CODEMAP_CONTEXT_FILE"] = str(args.context.expanduser().resolve())
    if not args.repo:
        root = Path(__file__).resolve().parents[1]
        args.repo = [root / "examples/orders-web", root / "sources/orders_lab", root / "examples/orders-demo"]
    if not 1024 <= args.port <= 65535:
        parser.error(
            "Choose a spare port above 1023."
        )
    roots = [p.expanduser().resolve() for p in args.repo]
    if any(not p.is_dir() or os.pathsep in str(p) for p in roots):
        parser.error("Choose existing project directories without a colon.")
    trusted = [p.expanduser().resolve() for p in args.allow_tests]
    if any(p not in roots for p in trusted):
        parser.error("--allow-tests must match a configured --repo folder.")
    factory_roots = [p.expanduser().resolve() for p in args.factory]
    if any(p not in roots for p in factory_roots):
        parser.error("--factory must match a configured --repo folder.")
    os.environ["CODEMAP_FACTORY_REPOS"] = os.pathsep.join(map(str, factory_roots))
    os.environ["CODEMAP_TEST_REPOS"] = os.pathsep.join(map(str, trusted))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.environ.update(
        CODEMAP_PORT=str(args.port),
        CODEMAP_REPOS=os.pathsep.join(map(str, roots)),
        CODEMAP_EDIT_PLANS="1" if args.edit_plans else "0",
    )
    import server

    with server.StudioServer(("127.0.0.1", args.port), server.build_handler()) as service:
        print(f"http://127.0.0.1:{args.port}/map?view=system", flush=True)
        try:
            service.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
