"""Start the public service with only bundled samples, an empty state folder and no dashboard."""

import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    folder = tmp_path_factory.mktemp("standalone")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-I", str(ROOT / "scripts/studio.py"), "--port", str(port)],
        cwd=folder, env={"PATH": os.environ["PATH"], "HOME": str(folder)},
        stdout=subprocess.PIPE, text=True,
    )
    try:
        assert process.stdout.readline().strip() == f"http://127.0.0.1:{port}/map?view=system"

        def request(path, method="GET", headers=None):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                connection.request(method, path, headers=headers or {})
                response = connection.getresponse()
                return response.status, response.read()
            finally:
                connection.close()

        yield request
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_fresh_start(service):
    status, page = service("/")
    assert status == 200 and b"CodeMap Studio" in page
    assert service("/static/map-live.js")[0] == 200
    assert service("/static/fonts/hanken-grotesk-400.woff2")[0] == 200
    for name in ("orders-web", "orders-demo", "orders_lab"):
        status, body = service("/api/map?project=" + name)
        snapshot = json.loads(body)
        assert status == 200 and snapshot["project"] == name and snapshot["ok"]
    assert snapshot["plans"][0]["ticket"] == "ORD-1"


def test_project_and_write_boundaries(service):
    for path in ("/api/overview", "/api/changes", "/static/../config.py", "/static/server.py"):
        assert service(path)[0] == 404
    assert service("/api/map", headers={"Host": "example.org"})[0] == 403
    assert service("/api/map", headers={"Origin": "https://example.org"})[0] == 403
    assert service("/api/map/checks", "POST")[0] == 403
    assert service("/api/action/map/plan-accept", "POST")[0] == 403
    assert service("/api/map/live?kind=observe&project=unknown")[0] == 404


def test_factory_motion_is_local_and_supports_seeking(service):
    def asset(name):
        path = "/static/" + name
        blob = (ROOT / "static" / name).read_bytes()
        assert 0 < len(blob) <= 1024 * 1024
        assert service(path) == (200, blob)
        assert service(path, headers={"Origin": "https://example.org"})[0] == 403
        return path, blob

    asset("factory.webp")
    url, blob = asset("factory.mp4")
    assert service(url, headers={"Range": "bytes=0-31"}) == (206, blob[:32])
    assert service(url, headers={"Range": "bytes=-80"}) == (206, blob[-80:])
    assert service(url, headers={"Range": f"bytes={len(blob)}-"})[0] == 416
    assert service("/static/other.mp4")[0] == 404


def test_brief_rejects_foreign_host_and_origin(service):
    path = "/api/map/brief?project=orders-web"
    for headers in [{"Host": "other.invalid"}, {"Origin": "https://other.invalid"}, {"Sec-Fetch-Site": "cross-site"}]:
        assert service(path, headers={"X-CodeMap": "brief", **headers})[0] == 403
    assert service(path, headers={"X-CodeMap": "brief"})[0] == 200
