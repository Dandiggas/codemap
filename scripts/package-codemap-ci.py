"""Package only the static readers and two job templates for another checkout."""

from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
READERS = (
    "sources/storage.py",
    "requirements-studio.txt",
    "scripts/codemap-ci.py",
    "sources/__init__.py",
    "sources/codemap_iac/__init__.py",
    "sources/codemap_iac/iac.py",
    "sources/map_capture.py",
    "sources/map_delivery.py",
    "sources/map_edges.py",
    "sources/map_languages.py",
    "sources/map_observe.py",
    "sources/map_store.py",
)


def package(output):
    with ZipFile(output, "x", compression=ZIP_DEFLATED) as archive:
        for rel in READERS:
            archive.write(ROOT / rel, ".codemap-ci/" + rel)
        for rel in (".github/workflows/codemap.yml", ".gitlab-ci.yml"):
            job = (ROOT / rel).read_text()
            for path in ("requirements-studio.txt", "scripts/codemap-ci.py"):
                if job.count(path) != 1:
                    raise ValueError(f"Check the tool path for {path} in {rel}.")
                job = job.replace(path, ".codemap-ci/" + path)
            archive.writestr(rel, job)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Supply a new archive path, for example codemap-ci.zip.")
    package(sys.argv[1])
