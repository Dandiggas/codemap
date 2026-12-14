"""Local configuration, source boundaries and live updates for Studio."""
import json
import os
import subprocess
from pathlib import Path

from sources import map_infra, map_stream

FIXTURE = Path(__file__).resolve().parents[1] / "examples/orders-demo"
ORDERS = (FIXTURE / "envs/prod/main.tf").read_text()


def test_environments_and_policy_lines():
    model = map_infra.scan(FIXTURE)
    assert not model["partial"]
    assert len(model["resources"]) == 9
    assert {r["group"] for r in model["resources"]} == {"envs/dev", "envs/prod"}
    assert len(model["connections"]) == 3
    for e in model["connections"]:
        assert e["src"].split("::")[0] == e["dst"].split("::")[0]
    edge = next(e for e in model["connections"] if e["dst"].endswith(".uploads"))
    assert edge["effect"] == "Allow" and edge["actions"] == ["s3:GetObject"]
    assert edge["role"] == "lambda_exec" and edge["evidence"] == "envs/prod/main.tf:50"


def test_deny_and_unknown_are_never_displayed_as_allow(tmp_path):
    for effect, expected in [('"Deny"', 'Deny'), ('var.effect', None)]:
        (tmp_path / "main.tf").write_text(ORDERS.replace('"Allow"', effect))
        model = map_infra.scan(tmp_path)
        assert [e["effect"] for e in model["connections"]] == [expected, expected]
        fn = next(r for r in model["resources"] if r["name"] == "process_order")
        assert fn["roles"][0]["grants"][1]["effect"] == expected


def test_bounded_regular_files_and_no_config_values(tmp_path):
    repo = tmp_path / "demo"
    repo.mkdir()
    (tmp_path / "external.tf").write_text(ORDERS)
    (repo / "link.tf").symlink_to(tmp_path / "external.tf")
    (repo / "nested").symlink_to(tmp_path, target_is_directory=True)
    os.mkfifo(repo / "pipe.tf")
    (repo / ".claude").mkdir()
    (repo / ".claude/demo.tf").write_text(ORDERS)
    (repo / "bad.json").write_text("{")
    (repo / "docker-compose.yml").write_text(
        "services:\n  api:\n    image: local\n    environment:\n      PORT: PRIVATE_VALUE\n    depends_on:\n      - db\n  db:\n    image: local\n")
    m = map_infra.scan(repo)
    assert m["partial"] and {r["name"] for r in m["resources"]} == {"api", "db"}
    assert "PRIVATE_VALUE" not in json.dumps(m)
    assert any(c["mechanism"] == "depends on" for c in m["connections"])


def test_local_pull_and_uncommitted_changes_refresh_stream(tmp_path):
    def git(repo, *args):
        subprocess.run(["git", "-C", str(repo), "-c", "user.email=test@example.invalid",
                        "-c", "user.name=test", "-c", "commit.gpgsign=false", *args],
                       check=True, capture_output=True)
    origin = tmp_path / "source"
    repo = tmp_path / "orders"
    origin.mkdir()
    git(origin, "init", "-b", "main")
    git(origin, "commit", "--allow-empty", "-m", "base")
    git(tmp_path, "clone", str(origin), str(repo))
    feed = map_stream.frames("orders", repos=[repo], env={"CODEMAP_HOME": str(tmp_path / "estate")},
                             sleep=lambda _: None, interval=1, keepalive=1)
    def read():
        frame = next(feed)
        assert "data: " in frame
        return json.loads(frame.split("data: ", 1)[1])["infra"]

    assert read()["resources"] == []
    (origin / "main.tf").write_text(ORDERS)
    git(origin, "add", "main.tf")
    git(origin, "commit", "-m", "orders")
    git(repo, "pull", "--ff-only")
    assert len(read()["resources"]) == 6
    (repo / "main.tf").write_text(ORDERS.replace("GetObject", "PutObject"))
    assert ["s3:PutObject"] in [e["actions"] for e in read()["connections"]]
    (repo / "main.tf").unlink()
    assert not read()["resources"]


def test_policy_exclusions_comments_and_inline_deny(tmp_path):
    file = tmp_path / "main.tf"
    for keyword in ("Action", "Resource"):
        file.write_text(ORDERS.replace(keyword+" ", "Not"+keyword+" "))
        assert not map_infra.scan(tmp_path)["connections"]
    file.write_text(ORDERS.replace('Action   = "s3:GetObject"', '# Action = "s3:DeleteObject"\n        Action = "s3:GetObject"')
                    .replace('{\n        Effect   = "Allow"', '{ Effect = "Deny",'))
    edge = next(e for e in map_infra.scan(tmp_path)["connections"] if e["dst"].endswith(".uploads"))
    assert edge["effect"] == "Deny" and edge["actions"] == ["s3:GetObject"]
    file.write_text(ORDERS.replace('resource "aws_iam_role_policy"', '/* resource "aws_iam_role_policy"')
                    .replace('resource "aws_sqs_queue"', '*/ resource "aws_sqs_queue"'))
    assert not map_infra.scan(tmp_path)["connections"]


def test_cdk_skips_commented_grants(tmp_path):
    src = """import * as cdk from 'aws-cdk-lib';
const fn = new lambda.Function(this, "Worker", {});
const bucket = new s3.Bucket(this, "Uploads");
// bucket.grantRead(fn);
bucket.grantWrite(fn);
"""
    (tmp_path / "stack.ts").write_text(src)
    model = map_infra.scan(tmp_path)
    assert [e["mechanism"] for e in model["connections"]] == ["cdk grant: grantWrite"]


def test_kubernetes_role_preserves_resource_kind(tmp_path):
    (tmp_path / "app.yaml").write_text("""apiVersion: v1
kind: ServiceAccount
metadata:
  name: viewer
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: reader
rules:
  - resources:
      - configmaps
    verbs:
      - get
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: binding
subjects:
  - kind: ServiceAccount
    name: viewer
roleRef:
  kind: Role
  name: reader
""")
    sa = map_infra.scan(tmp_path)["resources"][0]
    assert sa["roles"][0]["grants"][0]["kind"] == "/configmaps"
