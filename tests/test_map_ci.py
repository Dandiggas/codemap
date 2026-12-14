"""Exercise the same four-language project in Studio and in an isolated CI process."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from sources import map_edges, map_observe

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/codemap-ci.py"
WORKFLOWS = (".github/workflows/codemap.yml", ".gitlab-ci.yml")
FILES = {
    "app.py": "from billing import pay as charge\ndef handler(): return charge()",
    "billing.py": "def pay(): return True\nraise RuntimeError('never import me')",
    "index.ts": 'import { pay } from "./pay.js"; export function handler() {return pay()}',
    "pay.ts": "export function pay(): boolean {return true}",
    "src/main.rs": "mod billing;\nfn main(){billing::pay();}",
    "src/billing.rs": "pub fn pay() -> bool {true}",
    "go.mod": "module shop",
    "main.go": 'package main\nimport "shop/pay"\nfunc Handler() bool {return pay.Charge()}',
    "pay/pay.go": "package pay\nfunc Charge() bool {return true}",
}
PAIRS = {
    ("app.py", "billing.py"),
    ("index.ts", "pay.ts"),
    ("src/main.rs", "src/billing.rs"),
    ("main.go", "pay/pay.go"),
}


@pytest.fixture
def shop(tmp_path):
    for name, text in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def pairs(paths):
    return {tuple(step["file"] for step in path["steps"]) for path in paths}


def test_four_languages_in_studio(shop):
    data = map_observe.observe(shop)
    assert pairs(data["inferred"]) == PAIRS
    for path in data["inferred"]:
        assert (
            path["steps"][1]["name"] in map_observe.source(shop, path["id"], 1)["text"]
        )


def test_file_map(shop):
    graph = map_edges.scan(shop)
    assert {(e["from"], e["to"]) for e in graph["edges"]} == PAIRS
    assert set(graph["files"]) == FILES.keys() - {"go.mod"}


def test_package_boundaries(shop):
    (shop / "main.go").write_text(
        'package main\nimport p "shop/pay"\nfunc Handler(){local(); p.Charge()}'
    )
    (shop / "more.go").write_text("package main\nfunc local() {}")
    (shop / "other.go").write_text("package other\nfunc local() {}")
    (shop / "src/main.rs").write_text(
        "mod billing; use crate::billing::pay as send; fn main(){send();}"
    )
    paths = pairs(map_observe.observe(shop)["inferred"])
    assert ("main.go", "more.go", "pay/pay.go") in paths
    assert ("src/main.rs", "src/billing.rs") in paths
    (shop / "go.mod").write_text("module unrelated")
    assert ("main.go", "more.go") in pairs(map_observe.observe(shop)["inferred"])


def test_ci_report(shop):
    for name in WORKFLOWS:
        f = shop / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes((ROOT / name).read_bytes())
    (shop / ".codemap").mkdir()
    (shop / ".codemap/journeys.json").write_text('[{"name":"private data","steps":[]}]')
    (shop / "library.rs").write_text("pub fn helper() {}")
    (shop / "outside.go").symlink_to(shop / "main.go")
    result = subprocess.run(
        [sys.executable, "-I", CLI, "--repo", shop],
        cwd=shop,
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(result.stdout)
    assert report["languages"] == {"Go": 2, "Python": 2, "Rust": 3, "TypeScript": 2}
    assert pairs(report["paths"]) == PAIRS
    assert "helper" in {f["name"] for f in report["functions"]}
    assert {w["provider"] for w in report["workflows"]} == {"GitLab", "GitHub Actions"}
    assert all(w["jobs"][0]["id"] == "codemap" for w in report["workflows"])
    for value in [
        "never import",
        "outside.go",
        "private data",
        "pip install",
        str(shop),
    ]:
        assert value not in result.stdout


def test_no_empty_success(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-I", CLI, "--repo", tmp_path], capture_output=True
    )
    assert proc.returncode and b"No supported source" in proc.stderr


def test_unrelated_receivers_and_ambiguous_imports(shop):
    (shop / "pay/pay.go").write_text(
        "package pay\ntype Card struct{}\nfunc (c Card) Charge() bool {return true}"
    )
    (shop / "index.ts").write_text(
        'import {pay} from "./pay"; export function handler(){pay()}'
    )
    (shop / "pay.tsx").write_text("export function pay(){return false}")
    paths = pairs(map_observe.observe(shop)["inferred"])
    assert ("main.go",) in paths
    assert ("index.ts",) in paths


def test_ci_reports_incomplete_input(shop):
    (shop / "broken.py").write_text("def invalid(")
    (shop / "broken.go").write_text("package main\nfunc broken(")
    (shop / ".gitlab-ci.yml").write_text("not a workflow")
    result = subprocess.run(
        [sys.executable, "-I", CLI, "--repo", shop],
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(result.stdout)
    assert pairs(report["paths"]) == PAIRS
    warnings = " ".join(report["warnings"])
    assert all(f in warnings for f in ("broken.py", "broken.go", ".gitlab-ci.yml"))


def test_ci_omits_parameter_values_and_route_literals(shop):
    (shop / "api.ts").write_text(
        'export function handler({token="FAKE_SECRET"}: {token:string}) {return token}\nconst obj = { ["FAKE_SECRET"]() {return 1} };'
    )
    (shop / "api.py").write_text(
        '@app.get("/FAKE_SECRET")\ndef handler(x: "FAKE_SECRET"): pass'
    )
    result = subprocess.run(
        [sys.executable, "-I", CLI, "--repo", shop],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "FAKE_SECRET" not in result.stdout


def test_nested_module_and_rust_function_are_not_imports(shop):
    (shop / "pay/go.mod").write_text("module independent")
    (shop / "src/main.rs").write_text(
        "mod billing; use crate::billing::pay; fn main(){pay();}"
    )
    (shop / "src/billing").mkdir()
    (shop / "src/billing/pay.rs").write_text("fn other(){}")
    assert ("main.go",) in pairs(map_observe.observe(shop)["inferred"])
    assert "src/billing/pay.rs" not in {e["to"] for e in map_edges.scan(shop)["edges"]}


def test_portable_jobs_exclude_their_own_readers(shop, tmp_path_factory):
    from zipfile import ZipFile

    archive = tmp_path_factory.mktemp("kit") / "codemap.zip"
    subprocess.run(
        [sys.executable, ROOT / "scripts/package-codemap-ci.py", archive], check=True
    )
    with ZipFile(archive) as kit:
        kit.extractall(shop)
    for file in WORKFLOWS:
        yaml = (shop / file).read_text()
        assert "python -I .codemap-ci/scripts/codemap-ci.py --repo ." in yaml
        assert "-r .codemap-ci/requirements-studio.txt" in yaml
    # Keep the host parser packages available as they would be after the CI install.
    bundled = ROOT / ".studio-deps"
    if bundled.is_dir():
        (shop / ".codemap-ci/.studio-deps").symlink_to(bundled)
    proc = subprocess.run(
        [sys.executable, "-I", ".codemap-ci/scripts/codemap-ci.py", "--repo", "."],
        cwd=shop,
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(proc.stdout)
    assert pairs(report["paths"]) == PAIRS
    assert set(report["languages"].values()) == {2}
    assert len(report["functions"]) == 8
