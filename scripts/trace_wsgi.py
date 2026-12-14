"""Run a trusted local WSGI application with one CodeMap recording per request."""

import argparse
import importlib
import os
import sys
from pathlib import Path
from wsgiref.simple_server import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.map_capture import capture


def recorded(application, root, fields):
    def wrapper(environ, start_response):
        method = environ.get("REQUEST_METHOD", "HTTP")
        if method not in {"GET", "POST", "PUT", "HEAD", "PATCH", "DELETE", "OPTIONS"}:
            method = "HTTP"
        with capture(root, method + " request", fields):
            result = application(environ, start_response)
            try:
                for block in result:
                    yield block
            finally:
                if hasattr(result, "close"):
                    result.close()

    return wrapper


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--app", required=True, help="Python module:callable")
    parser.add_argument("--field", action="append", default=[])
    parser.add_argument("--port", type=int, default=18376)
    args = parser.parse_args()
    root = args.repo.expanduser().resolve()
    module, _, name = args.app.partition(":")
    if (
        not name
        or not module
        or not root.is_dir()
        or args.port == 8765
        or not 1024 <= args.port <= 65535
    ):
        parser.error(
            "Use a local folder, module:callable and a spare port above 1023. Reserve 8765 for the dashboard."
        )
    os.chdir(root)
    sys.path.insert(0, str(root))
    application = getattr(importlib.import_module(module), name)
    with make_server(
        "127.0.0.1", args.port, recorded(application, root, args.field)
    ) as server:
        print(f"http://127.0.0.1:{args.port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
