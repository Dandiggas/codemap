import json
import os
from pathlib import Path

import pytest

from sources import map_delivery, map_stream

SAMPLE = Path(__file__).resolve().parents[1] / "examples/orders-web"


def test_orders_routes_and_pipeline():
    data = map_delivery.scan(SAMPLE)
    assert not data["invalid"]
    assert [len(j["steps"]) for j in data["journeys"]] == [7, 3]
    release = data["workflows"][1]
    assert release["run"] == "Example run"
    assert release["events"] == ["push", "workflow_dispatch"]
    assert release["jobs"][2]["needs"] == ["test", "lint"]
    assert release["jobs"][3]["status"] == "failure"
    assert release["jobs"][4]["environment"] == "production"
    assert "echo " not in json.dumps(data)


def test_indentless_steps_and_job_dependencies():
    data = map_delivery._workflow("release.yml", """jobs:
  test:
    steps:
    - name: Unit tests
      run: pytest
  deploy:
    needs: test
    runs-on: linux
""")
    assert data["jobs"][0]["steps"] == ["Unit tests"]
    assert data["jobs"][1]["needs"] == ["test"]


def test_example_privacy_and_unique_names():
    one = {"name":"A", "steps":[{"title":"read", "from":"a","to":"b",
            "actual":{"body":[{"access_token":"EXAMPLE_TOKEN", "authorization":"Bearer HIDDEN"}]}}]}
    output = json.dumps(map_delivery._journeys([one]))
    assert "EXAMPLE_TOKEN" not in output and "HIDDEN" not in output
    with pytest.raises(ValueError):
        map_delivery._journeys([one, one])


def test_gitlab_stages_and_explicit_needs():
    flow=map_delivery._workflow(".gitlab-ci.yml", """stages: [build, test, publish]
build_app:
  stage: build
  script: make
unit:
  stage: test
  script: make test
ship:
  stage: publish
  needs: [unit]
  when: manual
  script: ship
""")
    assert [j["needs"] for j in flow["jobs"]] == [[], ["build_app"], ["unit"]]
    assert flow["jobs"][-1]["manual"]


def test_no_follow_and_malformed_inputs(tmp_path):
    repo = tmp_path/"shop"
    path = repo/map_delivery.GITHUB
    path.mkdir(parents=True)
    (repo/".codemap").mkdir()
    (repo/map_delivery.JOURNEYS).write_text("not json")
    (path/"invalid.yaml").write_text("no jobs")
    (path/"symlink.yaml").symlink_to(SAMPLE/map_delivery.GITHUB/"release.yml")
    os.mkfifo(path/"fifo.yaml")
    (path/"release.yml").write_text((SAMPLE/map_delivery.GITHUB/"release.yml").read_text())
    (repo/map_delivery.RUNS).write_text(json.dumps({".github/workflows/release.yml":{"sha":"old","jobs":{"test":"success"}}}))
    data=map_delivery.scan(repo)
    assert len(data["workflows"]) == 1
    assert data["workflows"][0]["stale"]
    assert "status" not in data["workflows"][0]["jobs"][0]
    assert len(data["invalid"]) == 2


def test_stream_reloads_workflow_and_route_changes(tmp_path):
    repo = tmp_path/"shop"
    path = repo/map_delivery.GITHUB
    path.mkdir(parents=True)
    (repo/".codemap").mkdir()
    feed = map_stream.frames("shop", repos=[repo], env={"CODEMAP_HOME":str(tmp_path/"estate")},
                             sleep=lambda _:None, interval=1, keepalive=1)
    def read():
        return json.loads(next(feed).split("data: ", 1)[1])["delivery"]
    assert read()["workflows"]==[]
    file=path/"release.yml"
    file.write_text((SAMPLE/map_delivery.GITHUB/"release.yml").read_text())
    assert read()["workflows"][0]["name"]=="Release orders"
    file.write_text(file.read_text().replace("Release orders","New release"))
    assert read()["workflows"][0]["name"]=="New release"
    (repo/map_delivery.JOURNEYS).write_text((SAMPLE/map_delivery.JOURNEYS).read_text())
    assert len(read()["journeys"])==2
    file.unlink()
    assert not read()["workflows"]


def test_job_line_is_not_the_trigger():
    flow=map_delivery._workflow("release.yaml", """on:
  push:
    branches: [main]
jobs:
  push:
    name: Publish
    runs-on: linux
    steps:
      - name: Deploy
        run: echo ok
""")
    assert flow["jobs"][0]["line"]==5
