import json
import os
import subprocess
import sys
from pathlib import Path

import server

HEADERS = {"X-CodeMap": "brief"}


def configure(tmp_path, monkeypatch):
    repo = tmp_path / "alpha"
    repo.mkdir()
    other = tmp_path / "alpha-old"
    other.mkdir()
    note = tmp_path / "decision.md"
    note.write_text("---\ndescription: Keep file history\n---\n# History\n\nWe need the original date.\n")
    config = tmp_path / "context.json"
    config.write_text(json.dumps({"projects": {str(repo): {"notes": {"Vault": [str(note)]}}}}))
    monkeypatch.setenv("CODEMAP_CONTEXT_FILE", str(config))
    monkeypatch.setenv("CODEMAP_REPOS", str(repo))
    return repo, other, note


def test_only_registered_projects_and_local_clients(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    route = "/api/map/brief?project="
    assert server.dispatch("GET", route+"alpha", b"", {})[0] == 403
    assert server.dispatch("GET", route+"alpha", b"", dict(HEADERS, Origin="https://example.org"))[0] == 403
    assert server.dispatch("GET", route+"alpha-old", b"", HEADERS)[0] == 404
    code, brief = server.dispatch("GET", route+"alpha", b"", HEADERS)
    assert code == 200
    assert brief["notes"][0]["excerpt"] == "We need the original date."
    monkeypatch.delenv("CODEMAP_CONTEXT_FILE")
    assert not server.dispatch("GET", route+"alpha", b"", HEADERS)[1]["notes"]


def test_hook_is_scoped(tmp_path, monkeypatch):
    repo, other, _ = configure(tmp_path, monkeypatch)
    def invoke(path):
        return subprocess.check_output([sys.executable, "-I", "sources/project_brief.py"],
                                       input=json.dumps({"cwd": str(path)}), text=True)
    assert invoke(other) == ""
    assert "We need the original date." in invoke(repo)


def test_sessions_are_scoped_and_minimal(tmp_path, monkeypatch):
    from sources import project_brief as pb
    repo, other, _ = configure(tmp_path, monkeypatch)
    (repo / "src").mkdir()
    rows = [{"project": str(path), "title": title, "body": "PRIVATE", "harness": "Claude"}
            for path, title in [(repo / "src", "Update"), (other, "Wrong"), ("", "Unknown")]]
    monkeypatch.setattr(pb, "inventory", lambda port, timeout: {"conversations": rows, "window_days": 14})
    data = pb.build(repo, {"estate_port": 8767})
    assert [s["title"] for s in data["sessions"]] == ["Update"]
    assert "PRIVATE" not in json.dumps(data)
    assert "Update" not in data["brief"]


def test_isolated_source_failure(tmp_path, monkeypatch):
    from sources import project_brief as pb
    repo, _, note = configure(tmp_path, monkeypatch)
    def offline(port, timeout):
        raise TimeoutError
    monkeypatch.setattr(pb, "inventory", offline)
    data = pb.build(repo, {"estate_port": 8767, "notes": {"Vault": [str(note), str(tmp_path / "gone.md")]}})
    assert len(data["notes"]) == 1 and len(data["warnings"]) == 2
    assert data["session_count"] is None


def test_slow_estate_listing_can_finish_in_browser(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    import time

    repo, _, _ = configure(tmp_path, monkeypatch)
    class SlowEstate(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/api/conversations"
            time.sleep(1.8)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"conversations": [{"project": str(repo), "title": "Known work"}]}).encode())

    with HTTPServer(("127.0.0.1", 0), SlowEstate) as service:
        worker = Thread(target=service.handle_request, daemon=True)
        worker.start()
        path = Path(os.environ["CODEMAP_CONTEXT_FILE"])
        path.write_text(json.dumps({"projects": {str(repo): {"estate_port": service.server_port}}}))
        code, data = server.dispatch("GET", "/api/map/brief?project=alpha", b"", HEADERS)
        worker.join(4)
    assert code == 200 and data["session_count"] == 1


def test_nested_folder_and_bad_settings(tmp_path, monkeypatch):
    repo, _, note = configure(tmp_path, monkeypatch)
    inner = repo / "child"
    inner.mkdir()
    path = Path(os.environ["CODEMAP_CONTEXT_FILE"])
    settings = json.loads(path.read_text())
    settings["projects"][str(inner)] = {"notes": {}}
    path.write_text(json.dumps(settings))
    result = subprocess.check_output([sys.executable, "-I", "sources/project_brief.py"],
                                     input=json.dumps({"cwd": str(inner)}), text=True)
    assert "CodeMap · child" in result and "original date" not in result
    path.write_text('{"projects":{')
    code, data = server.dispatch("GET", "/api/map/brief?project=alpha", b"", HEADERS)
    assert code == 200 and data["warnings"] and not data["notes"]
    path.write_text(json.dumps({"projects": {str(repo): {"notes": {"Vault": str(note)}}}}))
    code, data = server.dispatch("GET", "/api/map/brief?project=alpha", b"", HEADERS)
    assert code == 200 and len(data["warnings"]) == 1


def test_untrusted_labels_and_nested_sessions(tmp_path, monkeypatch):
    from sources import project_brief as pb
    repo, _, note = configure(tmp_path, monkeypatch)
    inner = repo / "child"
    inner.mkdir()
    rows = [{"project": str(folder), "title": folder.name, "harness": "INJECT", "status": "INJECT",
             "updated_at": "INJECT"} for folder in (repo, inner)]
    monkeypatch.setattr(pb, "inventory", lambda port, timeout: {"conversations": rows})
    config = Path(os.environ["CODEMAP_CONTEXT_FILE"])
    config.write_text(json.dumps({"projects": {str(repo): {"estate_port": 8767}, str(inner): {}}}))
    code, data = server.dispatch("GET", "/api/map/brief?project=alpha", b"", HEADERS)
    assert code == 200 and data["session_count"] == 1 and "INJECT" not in data["brief"]
    (inner / ".git").mkdir()
    assert not pb.matches(str(inner), repo)
    link = tmp_path / "alias.md"
    link.symlink_to(note)
    assert not pb.build(repo, {"notes": {"Vault": [str(link), "relative.md", str(config)]}})["notes"]


def test_merge_shows_first_parent_changes(tmp_path):
    from sources import project_brief as pb
    def run(*args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", *args], check=True, cwd=tmp_path)
    run("init", "-qb", "main")
    run("commit", "--allow-empty", "-qm", "start")
    run("switch", "-qc", "topic")
    (tmp_path / "app.py").write_text("pass")
    run("add", "app.py")
    run("commit", "-qm", "a\u2028b")
    run("switch", "-q", "main")
    run("merge", "--no-ff", "-qm", "merge", "topic")
    assert pb.history(tmp_path)[0]["files"] == ["app.py"]


def test_large_listing_is_not_reported_as_offline(tmp_path, monkeypatch):
    from sources import project_brief as pb
    from io import BytesIO
    repo, _, _ = configure(tmp_path, monkeypatch)
    response = BytesIO(b"x" * 2_000_001)
    response.status = 200
    monkeypatch.setattr(pb.HTTPConnection, "request", lambda *a: None)
    monkeypatch.setattr(pb.HTTPConnection, "getresponse", lambda self: response)
    result = pb.build(repo, {"estate_port": 8767})
    assert "2 MB" in result["warnings"][0]


def test_mixed_registration_and_foreign_git(tmp_path, monkeypatch):
    repo, other, _ = configure(tmp_path, monkeypatch)
    monkeypatch.setenv("CODEMAP_REPOS", os.pathsep.join([str(repo), str(other)]))
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    route = "/api/map/brief?project="
    code, data = server.dispatch("GET", route+"alpha-old", b"", HEADERS)
    assert code == 200 and not data["notes"]
    (other / ".git").write_text("gitdir: " + str(repo / ".git") + "\n")
    # The map groups both checkouts under alpha and rejects this ambiguous selection.
    assert server.dispatch("GET", route+"alpha", b"", HEADERS)[0] == 404
    assert server.dispatch("GET", route+"alpha-old", b"", HEADERS)[0] == 404
    from sources import project_brief as pb
    assert pb.build(other, {})["warnings"] == ["Could not read recent commits."]


def test_broken_child_cannot_read_parent_history(tmp_path, monkeypatch):
    repo, _, _ = configure(tmp_path, monkeypatch)
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c",
                    "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                    "commit", "-q", "--allow-empty", "-m", "Parent only"], check=True)
    (repo / ".git").mkdir()
    code, data = server.dispatch("GET", "/api/map/brief?project=alpha", b"", HEADERS)
    assert code == 200 and "Parent only" not in json.dumps(data)
    assert data["warnings"] == ["Could not read recent commits."]
    assert data["notes"]
