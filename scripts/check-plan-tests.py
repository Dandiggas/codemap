"""Validate the proposed checks without importing project code or granting approval."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources import map_checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("ticket")
    args = parser.parse_args()
    try:
        data = map_checks.snapshot(args.repo.expanduser().resolve(), args.ticket)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        parser.error(str(error))
    for row in data["rows"]:
        print(
            f"{row['title']} · {row['input']} → {row['expected']} · {row['file']} / {row['test']}"
        )
    if not data["complete"]:
        print(
            "Source files are missing or unreadable. Review is available. Running is disabled."
        )
    print(f"{len(data['rows'])} proposed checks. No project tests executed.")


if __name__ == "__main__":
    main()
