"""Run the Studio browser journeys with isolated sample data."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def history(folder):
    folder.mkdir()
    def run(*args):
        subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=folder, check=True)
    run("init", "-qb", "main")
    for n in (1, 2):
        (folder / "app.py").write_text(f"def main(): return {n}\n")
        run("add", "app.py")
        run("commit", "-qm", f"Example {n}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18407)
    parser.add_argument("--out", type=Path, default=ROOT / "verification")
    parser.add_argument("--live-factory", action="store_true", help="Run Claude and Docker on sample files only.")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as tmp:
        demo = Path(tmp) / "history-demo"
        history(demo)
        factory = Path(tmp) / "factory-demo"
        shutil.copytree(ROOT / "sources/orders_lab", factory, ignore=shutil.ignore_patterns("__pycache__"))
        note = Path(tmp) / "Order history.md"
        note.write_text("Keep the order number. <img src=x> is plain text.")
        settings = Path(tmp) / "context.json"
        settings.write_text(json.dumps({"projects": {str(demo): {"notes": {"Sample": [str(note)]}}}}))
        env = dict(os.environ, CODEMAP_HOME=tmp, CODEMAP_CONTEXT_FILE=str(settings), CODEMAP_SHOTS=str(out),
                   FACTORY_SAMPLE=str(factory), LIVE_FACTORY=str(int(args.live_factory)),
                   MAP_STUDIO_OUT=str(out/"studio"), MAP_INFRA_OUT=str(out/"infra"))
        service = subprocess.Popen(
            [sys.executable, "-I", "scripts/studio.py", "--port", str(args.port),
             "--repo", "examples/orders-web", "--repo", "examples/orders-demo",
             "--repo", "sources/orders_lab", "--repo", str(demo),
             "--repo", str(factory), "--factory", str(factory), "--allow-tests", "sources/orders_lab"], cwd=ROOT, env=env,
            stdout=subprocess.PIPE, text=True)
        try:
            url = f"http://127.0.0.1:{args.port}"
            if service.stdout.readline().strip() != url + "/map?view=system":
                raise RuntimeError("Studio did not start on the selected port.")
            env["CODEMAP_URL"] = url
            with urlopen(url+"/api/map?project=orders_lab", timeout=10) as response:
                sample = json.load(response)
                if sample.get("project") != "orders_lab" or not sample.get("plans"):
                    raise RuntimeError("Missing sample plan.")
            print(f"Ready at {url}. Sample plan loaded.", flush=True)
            for journey in ("brief", "studio", "infra", "live-studio", "checks", "factory"):
                subprocess.run(["node", f"tests/map-{journey}.cjs"], env=env,
                               cwd=ROOT, check=True, timeout=900 if journey == "factory" else 180)
            subprocess.run([sys.executable, "scripts/proof-receipt.py", "--repo", str(ROOT), "pass"],
                           cwd=ROOT, env=env, check=True)
        finally:
            service.terminate()
            service.wait(timeout=10)


if __name__ == "__main__":
    main()
