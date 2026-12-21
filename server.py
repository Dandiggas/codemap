"""Loopback-only HTTP service for CodeMap Studio."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from urllib.parse import parse_qs

import config
from sources import changes, change_thumbs, map_edges, map_stream, map_summary


def _page():
    html = (Path(__file__).parent / "static/map.html").read_text()
    if os.environ.get("CODEMAP_EDIT_PLANS") != "1":
        html = html.replace("<head>", "<head><style>[data-accept]{display:none!important}</style>", 1)
    return html


_ALLOWED_ORIGINS = {f"http://localhost:{config.PORT}", f"http://127.0.0.1:{config.PORT}"}
_ALLOWED_SEC_FETCH_SITE = {"same-origin", "none"}

def _is_cross_site(headers):
    """True if browser-supplied headers indicate a cross-site request.

    Localhost binding does not stop a cross-site page's browser from
    reaching this server, so the guard relies only on headers the browser
    itself attaches (Sec-Fetch-Site, Origin) — no front-end cooperation
    needed. Non-browser callers (curl, local tooling) send neither header
    and are allowed through.
    """
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    sec_fetch_site = headers.get("sec-fetch-site")
    if sec_fetch_site is not None and sec_fetch_site not in _ALLOWED_SEC_FETCH_SITE:
        return True
    origin = headers.get("origin")
    if origin is not None and origin not in _ALLOWED_ORIGINS:
        return True
    return False


def selected_checkout(query):
    paths = map_stream.projects().get(query.get("project", [""])[0])
    if not paths:
        return None
    selected = query.get("checkout", [paths[0]])[0]
    # The browser may name only a configured root or a discovered linked checkout.
    try:
        wanted = Path(selected).resolve()
        if wanted in {Path(p).resolve() for p in map_stream.checkouts(paths)}:
            return wanted
    except (ValueError, OSError, RuntimeError):
        pass
    return None


def dispatch(method, path, body, headers=None):
    path, _, query = path.partition("?")
    if _is_cross_site(headers):
        return 403, {"error": "Same origin required."}
    if method == "GET" and path in ("/", "/map", "/map.html"):
        return 200, {"__html__": _page()}
    if method == "GET" and path == "/api/health":
        return 200, {"ok": True}
    if method == "POST" and path in ("/api/action/map/layout", "/api/action/map/plan-accept"):
        if path.endswith("plan-accept") and os.environ.get("CODEMAP_EDIT_PLANS") != "1":
            return 403, {"error": "Editing plans is disabled."}
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, RecursionError):
            return 400, {"error": "Invalid request."}
        action = map_stream.layout_action if path.endswith("layout") else map_stream.plan_accept_action
        return 200, action(payload)
    if method == "GET" and path == "/api/changes/proof":
        q = parse_qs(query)
        found = changes.proof_file(q.get("repo", [""])[0], q.get("path", [""])[0])
        if not found:
            return 404, {"ok": False, "error": "not found", "path": path}
        if isinstance(found[0], Path):      # a clip: the handler streams it in ranges
            return 200, {"__file__": found[0], "__type__": found[1]}
        return 200, {"__bytes__": found[0], "__type__": found[1]}
    if method == "GET" and path == "/api/changes/thumb":      # small pictures for the card face (2026-11-06)
        q = parse_qs(query)
        try:
            width = int(q.get("w", ["480"])[0])
        except ValueError:
            width = 0
        found = change_thumbs.thumb_file(q.get("repo", [""])[0], q.get("path", [""])[0], width)
        if not found:
            return 404, {"ok": False, "error": "not found", "path": path}
        return 200, {"__bytes__": found[0], "__type__": found[1]}
    if path == "/api/map/factory" and method in ("GET", "POST"):
        from sources import factory
        h = {k.lower(): v for k, v in (headers or {}).items()}
        origin = "http://" + h.get("host", "")
        if (origin not in _ALLOWED_ORIGINS or h.get("x-codemap") != "factory" or
                (method == "POST" and (h.get("origin") != origin or h.get("content-type") != "application/json"))):
            return 403, {"error": "Use the local Factory controls."}
        repo = selected_checkout(parse_qs(query))
        if not repo:
            return 403, {"error": "Choose a configured checkout."}
        try:
            if method == "GET":
                return 200, factory.status(repo)
            return 200, factory.action(repo, json.loads(body))
        except (ValueError, OSError, TypeError, KeyError, RecursionError) as exc:
            message = str(exc) if type(exc) is ValueError else "Cannot read the selected run or files."
            return 400, {"error": message}
    if path == "/api/map/checks" and method in ("GET", "POST"):
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        if _is_cross_site(headers) or "http://" + headers.get("host", "") not in _ALLOWED_ORIGINS:
            return 403, {"error": "Same origin required."}
        if method == "POST" and (
            headers.get("origin") != "http://" + headers["host"]
            or headers.get("content-type") != "application/json"
            or headers.get("x-codemap") != "checks"
        ):
            return 403, {"error": "Use the local Studio controls."}
        from sources import map_checks
        q = parse_qs(query)
        paths = map_stream.projects().get(q.get("project", [""])[0])
        if not paths:
            return 404, {"error": "Unknown project."}
        repo = selected_checkout(q)
        if repo is None:
            return 403, {"error": "Choose a checkout of this project."}
        ticket = q.get("ticket", [""])[0]
        try:
            if method == "GET":
                if map_checks.TICKET.fullmatch(ticket) and not (repo / ".codemap/checks" / (ticket + ".json")).exists():
                    return 200, {"available": False}
                return 200, map_checks.view(repo, ticket)
            payload = json.loads(body)
            if not isinstance(payload, dict) or payload.get("ticket") != ticket:
                return 400, {"error": "Choose a matching plan."}
            return 200, map_checks.action(repo, payload)
        except (OSError, RecursionError, TypeError, KeyError):
            return 400, {"error": "Cannot read the local checks."}
        except ValueError as exc:
            return 400, {"error": str(exc)}
    if method == "GET" and path == "/api/map/brief":
        from sources import project_brief
        if {k.lower(): v for k, v in (headers or {}).items()}.get("x-codemap") != "brief":
            return 403, {"error": "Use the local Studio controls."}
        paths = map_stream.projects().get(parse_qs(query).get("project", [""])[0])
        if not paths or len(paths) != 1:
            return 404, {"error": "Choose one unambiguous project folder."}
        repo = Path(paths[0]).resolve()
        try:
            projects = project_brief.settings()
        except (ValueError, TypeError, AttributeError, KeyError, OSError, RuntimeError) as exc:
            data = project_brief.build(repo, {})
            data["warnings"].append(f"Check your private project settings ({type(exc).__name__}).")
            return 200, data
        return 200, project_brief.build(repo, projects.get(repo, {}), projects=projects)
    if method == "GET" and path == "/api/map/live":
        if _is_cross_site(headers):
            return 403, {"error": "Same origin required."}
        from sources import map_observe, map_history
        params = {k: v[0] for k, v in parse_qs(query).items()}
        paths = map_stream.projects().get(params.get("project"))
        if not paths:
            return 404, {"error": "Select a configured project."}
        repo = Path(paths[0])
        kind = params.get("kind")
        if kind == "code":
            try:
                return 200, map_observe.source(repo, params["id"], int(params["step"]))
            except (ValueError, KeyError):
                return 404, {"error": "The selected call has no matching source."}
        if kind == "observe":
            return 200, map_observe.observe(repo)
        if kind == "order" and repo.resolve() == map_observe.LAB and params.get("id") in ("42", "43"):
            from sources.orders_lab import app
            order_id = params["id"]
            with map_observe.map_capture.capture(repo, "Retrieve order " + order_id, ("order_id", "status")) as run:
                order = app.handler(order_id)
            return 200, {"id": run["id"], "order": order}
        try:
            return 200, map_history.request(repo, params)
        except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError):
            return 422, {"error": "Could not compare these revisions. Refresh branches." if kind in ("refs", "compare")
                         else "Could not read GitHub. Check the origin and GitHub CLI access."}
    if method == "GET" and path == "/api/map":                # CodeMap live map (EST-296)
        q = parse_qs(query)
        try:
            return 200, map_stream.snapshot(q.get("project", [""])[0])
        except Exception as e:
            return 200, {"ok": False, "error": str(e), "modules": [], "edges": [], "lanes": [],
                         "projects": [], "tickets": [], "records": [], "invalid": [], "plans": []}
    if method == "GET" and path == "/api/map/summary":        # the map in numbers (EST-296 pass test)
        q = parse_qs(query)
        try:
            return 200, map_summary.summary(map_stream.snapshot(q.get("project", [""])[0]))
        except Exception as e:
            return 200, {"ok": False, "error": str(e)}
    if method == "GET" and path == "/api/map/stream":
        return 200, {"__map_stream__": parse_qs(query).get("project", [""])[0]}
    if method == "GET" and path == "/api/map/diff":
        q = parse_qs(query)
        return map_stream.diff(q.get("repo", [""])[0], q.get("file", [""])[0], q.get("path", [""])[0])
    if method == "GET" and path == "/api/map/source":       # a plan step's file as it is now (EST-296 plan-first)
        q = parse_qs(query)
        return map_stream.source(q.get("repo", [""])[0], q.get("ticket", [""])[0], q.get("step", [""])[0],
                                 q.get("path", [""])[0], captured=q.get("captured", [""])[0] == "1",
                                 checkout=q.get("checkout", [""])[0])
    if method == "GET" and path == "/api/map/edited":       # a plan folder's older edited files (EST-296 plan-first r5)
        q = parse_qs(query)
        return map_stream.edited(q.get("repo", [""])[0], q.get("ticket", [""])[0], q.get("step", [""])[0],
                                 q.get("folder", [""])[0])
    if method == "GET" and path == "/api/map/drawing":      # the plan's .excalidraw (CodeMap hybrid)
        q = parse_qs(query)
        return map_stream.drawing(q.get("repo", [""])[0], q.get("ticket", [""])[0])
    if method == "GET" and path.startswith("/static/"):       # shared page scripts, the Plan view's CSS and fonts
        name = path[len("/static/"):]
        if name in {"map-factory.js", "map-brief.js", "changes-panes.js", "map-plan.js", "map-flow.js", "map-views.js", "map-infra.js", "map-checks.js", "map-live.js", "map-studio.js"}:
            text = map_edges.read_source(Path(__file__).parent, "static/" + name)
            if text is not None:
                return 200, {"__bytes__": text.encode("utf-8"), "__type__": "text/javascript; charset=utf-8"}
        if name in {"map-factory.css", "map-brief.css", "map-plan.css", "map-flow.css", "map-views.css", "map-infra.css", "map-studio.css"}:
            text = map_edges.read_source(Path(__file__).parent, "static/" + name)
            if text is not None:
                return 200, {"__bytes__": text.encode("utf-8"), "__type__": "text/css; charset=utf-8"}
        if name in {"factory.webp", "factory.mp4"}:
            blob = _static_bytes("static/" + name)
            if blob is not None:
                if name.endswith(".webp"):
                    return 200, {"__bytes__": blob, "__type__": "image/webp"}
                return factory_video(blob, (headers or {}).get("range"))
        if re.fullmatch(r"fonts/[a-z0-9-]+\.woff2", name):
            blob = _static_bytes("static/" + name)
            if blob is not None:
                return 200, {"__bytes__": blob, "__type__": "font/woff2"}
        return 404, {"ok": False, "error": "not found", "path": path}

    return 404, {"error": "Not found."}


MAX_STATIC_BYTES = 1024 * 1024


def _static_bytes(rel):
    """The bytes of one file under static/: a regular file, no link at any
    hop (map_edges._source_fd), at most MAX_STATIC_BYTES; None otherwise."""
    try:
        fd = map_edges._source_fd(Path(__file__).parent, rel)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_size > MAX_STATIC_BYTES:
            return None
        chunks = []
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def byte_range(header, size):
    """The (first, last) byte a Range header asks for, both inclusive.

    None means send the whole file (200): no header, a unit other than bytes,
    several ranges (players ask for one), or a malformed range, which RFC 9110
    says to ignore. "unsatisfiable" means the range starts past the end of
    the file, or asks for the last 0 bytes (HTTP 416). An end past the file
    is cut to the last byte."""
    if not header:
        return None
    unit, eq, spec = header.partition("=")
    if not eq or unit.strip().lower() != "bytes" or "," in spec:
        return None
    first, dash, last = (part.strip() for part in spec.strip().partition("-"))
    if not dash or not (first or last) or not all(v == "" or v.isdigit() for v in (first, last)):
        return None
    if first == "":                          # bytes=-N: the last N bytes
        n = int(last)
        return (max(0, size - n), size - 1) if n > 0 and size else "unsatisfiable"
    start = int(first)
    if last and int(last) < start:
        return None
    if start >= size:
        return "unsatisfiable"
    return start, min(int(last), size - 1) if last else size - 1


def factory_video(blob, header):
    """Serve the bounded, link-checked clip, including browser seek requests."""
    size = len(blob)
    headers = {"Accept-Ranges": "bytes"}
    payload = {"__type__": "video/mp4", "__headers__": headers}
    requested = byte_range(header, size)
    if requested == "unsatisfiable":
        headers["Content-Range"] = f"bytes */{size}"
        return 416, dict(payload, __bytes__=b"")
    if requested:
        start, end = requested
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return 206, dict(payload, __bytes__=blob[start:end + 1])
    return 200, dict(payload, __bytes__=blob)


CHUNK = 256 * 1024

def _send_file(handler, path, kind):
    """Send a file, or the byte range the request asks for (206). Players
    often drop a range request half way; that is normal, not an error."""
    try:
        f = path.open("rb")
        size = os.fstat(f.fileno()).st_size
    except OSError:
        handler.send_response(404)
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return
    with f:
        want = byte_range(handler.headers.get("Range"), size)
        try:
            if want == "unsatisfiable":
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{size}")
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            start, end = want or (0, size - 1)
            handler.send_response(206 if want else 200)
            handler.send_header("Content-Type", kind)
            handler.send_header("Accept-Ranges", "bytes")
            handler.send_header("Content-Length", str(end - start + 1))
            if want:
                handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.end_headers()
            f.seek(start)
            left = end - start + 1
            while left > 0:
                block = f.read(min(CHUNK, left))
                if not block:
                    break
                handler.wfile.write(block)
                left -= len(block)
        except (BrokenPipeError, ConnectionResetError):
            pass    # the player closed the connection; it asks again with a new range


def build_handler():
    class Handler(BaseHTTPRequestHandler):
        def end_headers(self):
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
            super().end_headers()

        def _run(self, method):
            origin = "http://" + self.headers.get("Host", "")
            if origin not in _ALLOWED_ORIGINS or _is_cross_site(self.headers):
                self.send_error(403)
                return
            if method == "POST" and (
                self.headers.get("Origin") != origin
                or self.headers.get_content_type() != "application/json"
            ):
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", 0) or 0)
            except ValueError:
                self.send_error(400)
                return
            if not 0 <= length <= 1024 * 1024:
                self.send_error(413)
                return
            body = self.rfile.read(length) if length else b""
            headers = {k.lower(): v for k, v in self.headers.items()}
            status, payload = dispatch(method, self.path, body, headers=headers)
            if isinstance(payload, dict) and "__html__" in payload:
                data = payload["__html__"].encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if isinstance(payload, dict) and "__file__" in payload:
                _send_file(self, payload["__file__"], payload["__type__"])
                return
            if isinstance(payload, dict) and "__bytes__" in payload:
                self.send_response(status)
                self.send_header("Content-Type", payload["__type__"])
                self.send_header("Content-Length", str(len(payload["__bytes__"])))
                self.send_header("X-Content-Type-Options", "nosniff")
                for k, v in (payload.get("__headers__") or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(payload["__bytes__"])
                return
            if isinstance(payload, dict) and "__map_stream__" in payload:
                self.send_response(status)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    for frame in map_stream.frames(payload["__map_stream__"]):
                        self.wfile.write(frame.encode())
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return
                return
            data = json.dumps(payload).encode()
            self.send_response(status)
            if self.path.partition("?")[0] == "/api/map/brief":
                self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):  self._run("GET")
        def do_POST(self): self._run("POST")
        def log_message(self, *a): pass
    return Handler


class StudioServer(ThreadingHTTPServer):
    # A map load can request seven scripts and styles plus fonts in a burst.
    # Leave room for pending connections while the listener accepts them.
    request_queue_size = 32
