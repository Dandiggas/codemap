"""Print a machine-readable Studio report without running the project."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources import map_delivery, map_edges, map_observe

LANGUAGES = {
    ".go": "Go",
    ".rs": "Rust",
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
}


def report(repo):
    paths, _, methods, warning, files, issues = map_observe.analyze(repo)
    if warning:
        raise ValueError(warning)
    counts = Counter(
        LANGUAGES.get(Path(f).suffix, "JavaScript")
        for f, _ in files
        if Path(f).name != "go.mod"
    )
    if not counts:
        raise ValueError("No supported source files found.")
    workflows = []
    warnings = list(issues)
    for rel, _, size, _ in map_delivery.manifest(repo):
        if rel.startswith(".codemap/"):
            continue
        try:
            if size > map_delivery.LIMIT:
                raise ValueError
            flow = map_delivery._workflow(rel, map_edges.read_source(repo, rel))
            jobs = [
                {k: j[k] for k in ("id", "needs", "stage", "line")}
                for j in flow["jobs"]
            ]
            workflows.append(dict(path=rel, provider=flow["provider"], jobs=jobs))
        except (
            AttributeError,
            TypeError,
            ValueError,
            KeyError,
            IndexError,
            RecursionError,
        ):
            warnings.append(f"Could not read workflow {rel}.")

    # Never copy whole Studio steps. An argument, annotation or route can contain literals.
    def location(step):
        return {k: step[k] for k in ("file", "line", "name")}

    possible = [
        dict(
            id=path["id"],
            state="inferred",
            steps=[
                dict(**location(step), id=step["id"], parent=step["parent"])
                for step in path["steps"]
            ],
        )
        for path in paths
    ]
    functions = [
        dict(id=key, **location(step), calls=[t for t in targets if t in methods])
        for key, (step, targets) in methods.items()
    ]
    return dict(
        version=1,
        languages=counts,
        functions=functions,
        paths=possible,
        workflows=workflows,
        warnings=warnings,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if not args.repo.is_dir():
        parser.error("Choose a project folder.")
    try:
        data = report(args.repo.resolve())
    except ValueError as exc:
        parser.error(str(exc))
    print(
        "CodeMap files:", json.dumps(data["languages"], sort_keys=True), file=sys.stderr
    )
    print(
        f"{len(data['functions'])} functions, {len(data['paths'])} possible paths, "
        f"{len(data['workflows'])} workflows",
        file=sys.stderr,
    )
    for message in data["warnings"]:
        print(message, file=sys.stderr)
    json.dump(data, sys.stdout, sort_keys=True, indent=2)
    print()


if __name__ == "__main__":
    main()
