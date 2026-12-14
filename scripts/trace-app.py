"""Run a trusted local app with an isolated CodeMap call recorder."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.map_events import Recorder, validate_fields  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--field", action="append", default=[])
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or not args.repo.is_dir():
        parser.error("Choose a project folder and a command.")
    try:
        validate_fields(args.field)
    except ValueError as exc:
        parser.error(str(exc))
    recorder = Recorder(args.repo, args.field, os.environ)
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "calls.jsonl"
        env = dict(
            os.environ,
            CODEMAP_TRACE_FILE=str(file),
            CODEMAP_FIELDS=",".join(args.field),
        )
        with (
            file.open("w+b") as stream,
            subprocess.Popen(command, cwd=args.repo, env=env) as proc,
        ):
            try:
                while True:
                    finished = proc.poll() is not None
                    data = stream.read(65536)
                    if data:
                        recorder.feed(data)
                    elif finished:
                        break
                    else:
                        time.sleep(0.08)
            except KeyboardInterrupt:
                if proc.poll() is None:
                    proc.terminate()
            finally:
                recorder.close()
            return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
