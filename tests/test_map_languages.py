"""Exercise the real compilers and local recorders on a single checkout."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import pytest

from sources import map_checks, map_observe, map_events, map_diagnostics

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sources/orders_lab"
native = pytest.mark.skipif(
    not all(shutil.which(t) for t in ["node", "go", "cargo", "rustc"]),
    reason="Needs Node, Go and Rust",
)


def put(repo, name, code):
    file = repo / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(code)


def test_five_readers(tmp_path):
    for file, source in {
        "main.py": "def handler(x): return work(x)\ndef work(x): return False",
        "main.ts": "import {check as work} from './lib'; export const handler=(x:string): boolean=>work(x);",
        "lib.ts": "export function check(x:string):boolean {return false}",
        "main.js": "app.get('/orders', list); function list(x){return work(x)} function work(x){return true}",
        "main.rs": "pub fn handler(x:bool)->bool {work(x)} fn work(x:bool)->bool {x}",
        "main.go": "package shop\nfunc Handler(x bool) bool {return work(x)}\nfunc work(x bool) bool {return x}",
        "ignore_test.go": "package shop\nfunc Handler(){}",
        "target/hide.rs": "fn main(){}",
        "test.spec.js": "function handler(){}",
    }.items():
        put(tmp_path, file, source)
    paths = map_observe.observe(tmp_path)["inferred"]
    assert len(paths) == 5
    for p in paths:
        assert [s["parent"] for s in p["steps"]] == [None, 0]
        assert p["steps"][1]["name"] in ("work", "check")
        assert p["steps"][1]["name"] in map_observe.source(tmp_path, p["id"], 1)["text"]
    put(tmp_path, "main.ts", "export const handler=()=>42")
    assert (
        len(
            next(
                p
                for p in map_observe.observe(tmp_path)["inferred"]
                if "main.ts" in p["name"]
            )["steps"]
        )
        == 1
    )


def project(repo):
    shutil.copytree(
        SAMPLE, repo, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(
        ROOT / "adapters/codemap",
        repo / "codemap",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    put(repo, "go.mod", "module shop\n\ngo 1.22\n")
    put(repo, "Cargo.toml", '[package]\nname="shop"\nversion="0.1.0"\nedition="2021"\n')
    put(
        repo,
        "src/lib.rs",
        """#[path="../codemap/trace.rs"] mod trace;
pub fn handler() -> bool {
    let end = trace::start("test_pending","ship","","src/lib.rs","handler",&[("status","pending")]);
    end("true");
    true
}""",
    )
    put(
        repo,
        "tests/shipping.rs",
        "#[test]\nfn test_pending(){\n assert_eq!(shop::handler(), false);\n}\n#[test]\nfn ignored_by_filter(){panic!()}\n",
    )
    put(
        repo,
        "order.go",
        """package shop
import "shop/codemap"
func Handler() bool {
    finish:=codemap.Start("TestPending","order","","order.go","Handler",map[string]any{"status":"pending"})
    finish(true)
    return true
}""",
    )
    put(
        repo,
        "tests/order_test.go",
        """package shop_test
import ("testing";"shop")
func TestPending(t *testing.T){
 if got:=shop.Handler(); got {t.Errorf("expected false, got %t",got)}
}""",
    )
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=repo, check=True)
    cases = [
        (".codemap/tests/test_release.py", "test_pending", "Python"),
        ("tests/shipping.rs", "test_pending", "Rust"),
        ("tests/order_test.go", "TestPending", "Go"),
    ]
    for ext, title in [("mjs", "JavaScript"), ("mts", "TypeScript")]:
        name = "pending_" + ext
        put(
            repo,
            "order." + ext,
            f"""import trace from './codemap/trace.cjs';
export function handler(status{": string" if ext == "mts" else ""}){": boolean" if ext == "mts" else ""} {{
  const finish=trace.start('{name}','order','','order.{ext}','handler',{{status}});
  return finish(true);
}}""",
        )
        file = f"tests/payment.test.{ext}"
        put(
            repo,
            file,
            f"""import test from 'node:test';
import assert from 'node:assert/strict';
import {{handler}} from '../order.{ext}';
test('{name}',()=>assert.equal(handler('pending'),false));""",
        )
        cases.append((file, name, title))
    path = repo / ".codemap/checks/ORD-1.json"
    data = json.loads(path.read_text())
    data["checks"] = [
        dict(data["checks"][1], file=file, test=name, input=f"Pending · {title}")
        for file, name, title in cases
    ]
    path.write_text(json.dumps(data))
    path = repo / "changes/plans/ORD-1.json"
    plan = json.loads(path.read_text())
    plan["steps"][1]["files"] += ["order.go", "src/lib.rs", "order.mjs", "order.mts"]
    path.write_text(json.dumps(plan))


@native
def test_five_runners(tmp_path, monkeypatch):
    repo = tmp_path / "shop"
    project(repo)
    monkeypatch.setenv("CODEMAP_HOME", str(tmp_path / "estate"))
    monkeypatch.setenv("CODEMAP_TEST_REPOS", str(repo.resolve()))
    data = map_checks.view(repo, "ORD-1")
    map_checks.action(repo, dict(data, action="approve"))
    last = map_checks.action(repo, dict(data, action="run"))["last"]
    assert last["statuses"] == ["failed"] * 5, last
    for detail, line in zip(last["details"], [10, 3, 4, 4, 4]):
        assert (detail["line"], detail["left"], detail["right"]) == (
            line,
            "true",
            "false",
        )
        assert detail["calls"][0]["actual"] is True
        assert "pending" in str(detail["calls"][0]["input"])
    put(repo, "tests/another_test.go", "package shop_test")
    assert not map_checks.view(repo, "ORD-1")["approved"]


def test_parser_privacy_and_skipped_runs():
    proof = map_diagnostics.failure(
        "tests/f.py", "ValueError: PRIVATE_DATA\ntests/f.py:44: ValueError"
    )
    assert proof == {"reason": "ValueError", "line": 44}
    for path in ("tests/f.rs", "tests/f_test.go"):
        assert map_diagnostics.native(path, "", 1, ["missing"], {}) == {
            "missing": "unverified"
        }


def test_event_limits(tmp_path):
    put(tmp_path, "order.ts", "function handler():boolean {return true;}")
    recorder = map_events.Recorder(tmp_path, ["status", "password"])
    event = dict(
        request="a",
        span="b",
        file="order.ts",
        name="handler",
        input=dict(status="ok", password="private"),
    )
    for value in [
        None,
        [],
        dict(event, file="../order.ts"),
        dict(event, parent="other"),
        event,
        dict(request="a", span="b", result=True, ms=5),
    ]:
        line = (json.dumps(value) + "\n").encode()
        recorder.feed(line[:8])
        recorder.feed(line[8:])
    assert list(recorder.runs) == ["a"]
    run = recorder.runs["a"]
    assert len(run["steps"]) == 1 and run["steps"][0]["actual"] == "[hidden]"
    assert "private" not in str(run)


def chain(repo):
    shutil.copytree(
        ROOT / "adapters/codemap",
        repo / "codemap",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    put(
        repo,
        "web.mjs",
        """import trace from "./codemap/trace.cjs";
import {check} from "./order.mts";
export function handler(status){
  const finish=trace.start("Pending order","web","","web.mjs","handler",{status});
  return finish(check(status));
}
handler("pending");""",
    )
    put(
        repo,
        "order.mts",
        """import trace from "./codemap/trace.cjs";
import {execFileSync} from "node:child_process";
export function check(status: string): boolean {
  const finish=trace.start("Pending order","api","web","order.mts","check",{status});
  return finish(execFileSync("./orders").toString().trim()==="true");
}""",
    )
    put(repo, "go.mod", "module shop\n\ngo 1.22\n")
    put(
        repo,
        "main.go",
        """package main
import ("shop/codemap";"os/exec";"fmt";"strings")
func release() bool {
 finish:=codemap.Start("Pending order","ship","api","main.go","release",map[string]any{"status":"pending"})
 out,err:=exec.Command("./rules").Output()
 if err!=nil {panic(err)}
 allowed:=strings.TrimSpace(string(out))=="true"
 finish(allowed)
 return allowed
}
func main(){fmt.Println(release())}""",
    )
    put(
        repo,
        "rules.rs",
        """#[path="codemap/trace.rs"] mod trace;
fn paid() -> bool {
    let end=trace::start("Pending order","rules","ship","rules.rs","paid",&[("status","pending")]);
    let out=std::process::Command::new("python3").arg("lookup.py").output().unwrap();
    let value=String::from_utf8(out.stdout).unwrap();
    end(value.trim());
    value.trim()=="true"
}
fn main(){println!("{}",paid());}""",
    )
    put(
        repo,
        "lookup.py",
        """from codemap.trace import start
def lookup() -> bool:
    finish=start("Pending order","db","rules","lookup.py","lookup",{"status":"pending"})
    return finish(True)
print(str(lookup()).lower())""",
    )
    for args in (
        ["go", "build", "-o", "orders", "main.go"],
        ["rustc", "rules.rs", "-o", "rules"],
        [
            sys.executable,
            str(ROOT / "scripts/trace-app.py"),
            "--repo",
            str(repo),
            "--field",
            "status",
            "--field",
            "return",
            "--",
            "node",
            "web.mjs",
        ],
    ):
        subprocess.run(
            args, cwd=repo, check=True, timeout=45, env=dict(os.environ, GOPROXY="off")
        )


@native
def test_one_request_five_languages(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEMAP_HOME", str(tmp_path / "estate"))
    chain(tmp_path)
    run = map_observe.observe(tmp_path)["runs"][0]
    assert run["state"] == "complete"
    assert [s["parent"] for s in run["steps"]] == [None, 0, 1, 2, 3]
    assert [s["finished"] for s in run["steps"]] == [5, 4, 3, 2, 1]
    for s in run["steps"]:
        assert s["actual"] is True and s["input"] == {"status": "pending"}
        assert s["name"] in map_observe.source(tmp_path, run["id"], s["id"])["text"]


@native
@pytest.mark.parametrize("ext", ["rs", "go"])
def test_wrong_test_file(tmp_path, ext):
    import time

    project(tmp_path)
    if ext == "rs":
        path = "tests/shipping.rs"
        test = "test_pending"
        put(tmp_path, "tests/other.rs", "#[test] fn test_pending(){}")
        with (tmp_path / "Cargo.toml").open("a") as f:
            f.write('[[test]]\nname="shipping"\npath="tests/other.rs"\n')
    else:
        path = "tests/approved_test.go"
        test = "TestOther"
        put(tmp_path, path, "package shop_test\n")
        put(
            tmp_path,
            "tests/other_test.go",
            'package shop_test\nimport "testing"\nfunc TestOther(t *testing.T){}',
        )
    assert map_checks.run_file(tmp_path, path, [test], time.monotonic() + 25) == {
        test: "unverified"
    }


def test_cargo_output_is_not_a_test():
    report = """running 1 test
test check ... FAILED

failures:

---- check stdout ----
test missing ... ok

failures:
    check

test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out
"""
    assert map_diagnostics.native(
        "tests/sample.rs", report, 101, ["missing", "check"], {}
    ) == {"check": "failed", "missing": "unverified"}
    assert map_diagnostics.failure("tests/a.py", "assert 1 == 2")["operands"]


def test_incomplete_and_typed_events(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEMAP_HOME", str(tmp_path / "state"))
    put(
        tmp_path,
        "view.py",
        """class Order(TypedDict):
    status: str
@app.get("/orders")
def handler() -> Order:
    return {"status":False}
""",
    )
    recorder = map_events.Recorder(tmp_path, ["return", "status"], os.environ)
    first = dict(request="one", file="view.py", span="call", name="handler")
    for e in (
        first,
        dict(first, span="unknown", parent="missing"),
        dict(request="one", span="call", result={"status": False}, ms=42),
    ):
        recorder.feed((json.dumps(e) + "\n").encode())
    run = map_observe.observe(tmp_path)["runs"][0]
    assert run["incomplete"]
    assert not run["steps"][0]["unmatched"]
    assert "received bool" in run["steps"][0]["diff"]
    assert map_observe.source(tmp_path, run["id"], 0)["text"].startswith("@app")
    for i in range(24):
        recorder.feed((json.dumps(dict(first, request=str(i))) + "\n").encode())
    assert len(recorder.runs) == 20
    recorder.close()
    assert all(
        r["state"] == "interrupted" for r in map_observe.observe(tmp_path)["runs"]
    )


@native
def test_limits_before_writing(tmp_path):
    for field in ["private_key", "password", "api-key", "bad,token"]:
        with pytest.raises(ValueError):
            map_events.validate_fields([field])
    shutil.copytree(ROOT / "adapters/codemap", tmp_path / "codemap")
    put(tmp_path, "go.mod", "module shop\n\ngo 1.22\n")
    put(
        tmp_path,
        "main.go",
        """package main
import "shop/codemap"
func main(){
 x:=map[string]any{"status":"pending","password":"HIDDEN"}
 codemap.Start("req","go","","a.go","test",map[string]any{"order":x})(x)
}""",
    )
    output = tmp_path / "raw"
    env = dict(
        os.environ,
        CODEMAP_FIELDS="return,order,status",
        CODEMAP_TRACE_FILE=str(output),
        GOPROXY="off",
    )
    for command in (
        ["go", "run", "main.go"],
        [
            sys.executable,
            "-c",
            "from codemap.trace import start;from collections import OrderedDict;x=OrderedDict(token='HIDDEN');start('req','py2','','a.py','test',{'order':x})(x)",
        ],
        [
            "node",
            "-e",
            "const x={get status(){throw Error('lazy')}};require('./codemap/trace.cjs').start('req','js2','','a.js','test',{order:x})(x)",
        ],
        [
            "node",
            "-e",
            "const x={status:'pending',token:'HIDDEN'};require('./codemap/trace.cjs').start('req','js','','a.js','test',{order:x})(x)",
        ],
        [
            sys.executable,
            "-c",
            "from codemap.trace import start;x={'status':'pending','cookie':'HIDDEN'};start('req','py','','a.py','test',{'order':x})(x)",
        ],
    ):
        subprocess.run(command, cwd=tmp_path, env=env, check=True, timeout=30)
    assert output.read_text().count("pending") == 6
    assert "HIDDEN" not in output.read_text()
