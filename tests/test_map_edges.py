"""CodeMap live map (EST-296): arrows read from imports and fetches."""
from pathlib import Path

import pytest

from sources import map_edges, map_model

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _fresh_cache():
    map_edges._CACHE.clear()
    yield
    map_edges._CACHE.clear()


def write(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


@pytest.fixture
def repo(tmp_path):
    write(tmp_path, {
        "server.py": "import config\nfrom api import handlers, store\nfrom api.store import save\n",
        "config.py": "PORT = 1\n",
        "api/__init__.py": "",
        "api/handlers.py": "from . import store\nfrom .store import save\nimport json\n",
        "api/store.py": "def save(): pass\n",
        "web/app.js": "import { draw } from './draw.js';\nconst x = require('./util');\nfetch('/api/map?project=' + p);\n",
        "web/draw.js": "export function draw(){}\n",
        "web/util.js": "module.exports = 1\n",
        "web/index.html": '<script src="/web/app.js"></script><script>new EventSource("/api/map/stream")</script>',
        "tests/test_x.py": "import server\n",
        "node_modules/pkg/index.js": "import x from './y.js'\n",
        "broken.py": "def (:\n",
    })
    return tmp_path


def pairs(result):
    return {(e["from"], e["to"], e["kind"]) for e in result["edges"]}


def test_python_and_js_edges(repo):
    got = pairs(map_edges.scan(repo))
    assert ("server.py", "config.py", "import") in got
    assert ("server.py", "api/handlers.py", "import") in got
    assert ("server.py", "api/store.py", "import") in got
    assert ("api/handlers.py", "api/store.py", "import") in got, "relative import"
    assert ("web/app.js", "web/draw.js", "import") in got
    assert ("web/app.js", "web/util.js", "import") in got, "require without suffix"
    assert ("web/app.js", "server.py", "fetch") in got, "fetch('/api/...') points at the server"
    assert ("web/index.html", "web/app.js", "script") in got
    assert ("web/index.html", "server.py", "fetch") in got, "EventSource counts as a fetch"
    assert not any(e[0].startswith(("tests/", "node_modules/")) for e in got), "skipped folders"


def test_python_import_collapses_to_one_module_edge_with_count(repo):
    r = map_edges.scan(repo)
    names = {map_model.default_module(f) for f in r["files"]}
    got = map_model.edges(r["edges"], [], names)
    core = [{k: v for k, v in e.items() if k != "via"} for e in got]
    assert {"from": "server", "to": "api", "label": "calls", "source": "import", "count": 2} in core
    assert {"from": "web", "to": "server", "label": "fetches", "source": "import", "count": 2} in core
    via = {(e["from"], e["to"]): e["via"] for e in got}
    assert via[("web", "server")] == ["server.py"], "an arrow names the files it reaches (EST-312)"
    assert via[("server", "api")] == sorted(via[("server", "api")]) and all(n.endswith(".py") for n in via[("server", "api")])
    assert not any(e["from"] == e["to"] for e in got)


def test_second_scan_hits_the_cache_until_a_file_changes(repo):
    assert map_edges.scan(repo)["cached"] is False
    assert map_edges.scan(repo)["cached"] is True
    import os
    st = os.stat(repo / "config.py")
    (repo / "config.py").write_text("import server\n")
    os.utime(repo / "config.py", ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    again = map_edges.scan(repo)
    assert again["cached"] is False
    assert ("config.py", "server.py", "import") in pairs(again)


def test_caps_on_file_size_and_count(repo, monkeypatch):
    (repo / "big.py").write_text("import config\n" + "#" * (map_edges.MAX_BYTES + 1))
    assert "big.py" not in map_edges.scan(repo)["files"]
    map_edges._CACHE.clear()
    monkeypatch.setattr(map_edges, "MAX_FILES", 3)
    assert len(map_edges.scan(repo)["files"]) == 3


def test_scanning_this_repo_draws_server_calls_sources():
    r = map_edges.scan(ROOT)
    names = {map_model.default_module(f) for f in r["files"]}
    got = map_model.edges(r["edges"], [], names)
    assert any(e["from"] == "server" and e["to"] == "sources" and e["label"] == "calls" for e in got), got
    assert map_edges.scan(ROOT)["cached"] is True
