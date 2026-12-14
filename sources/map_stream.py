"""CodeMap live map (EST-296): what /api/map serves, and the live feed.

Flow: config.changes_repos() -> projects() groups the repos by project name
-> checkouts() adds each repo's linked git worktrees (agents edit there, the
server is configured for the main checkout) -> snapshot() reads claims,
touches, layout (map_store), change records (changes.load_all plus drafts),
the import scan (map_edges), builds boxes and arrows (map_model) and places
them (map_layout).

frames() sends the full snapshot when the input fingerprint changes.
The fingerprint includes sources, Git refs, claims, touches, layout, records
and whether each listed proof file is there.
Its sequence increases for edits, deletions and checkouts of older revisions.
The sequence is captured before reading the files. A change during the read
therefore causes another frame. The page drops older or repeated frames.

Plans (EST-296 plan-first): every changes/plans/<TICKET>.json in every
checkout of the project (active or idle) rides in the snapshot as "plans", each step with its live state
(map_plan) and its place (map_layout.assign_plan). The plans folder is in
the fingerprint for every checkout, so a plan edit, a files claim or a new
plan in an idle worktree sends a frame. The plan tickets' record files are
read and watched in every checkout too (idle ones only for those tickets),
so a step's state never waits for an unrelated touch (review r2).

The two page actions live here too: map/claim and map/layout. Both refuse a
repo that is not a configured CodeMap repo. /api/map/source (source())
serves the current text of one file a plan step lists.
"""
import codecs
import json
import os
import re
import stat
import threading
import time
from pathlib import Path, PurePosixPath

import config
from sources import changes, change_diff, map_delivery, map_edges, map_infra, map_layout, map_model, map_plan, map_store, proof_summary

INTERVAL = 0.4
KEEPALIVE = 15.0
MAX_DIFF_BYTES = 200 * 1024
RECENT_TOUCH_SECONDS = map_model.STALE_CLAIM_SECONDS   # a worktree edited this recently is read


# ── repos and projects ────────────────────────────────────
def projects(repos=None):
    """{project name: [repo paths]} for the configured repos that exist, in
    config order. A worktree and its main checkout share one project."""
    repos = config.changes_repos() if repos is None else repos
    out = {}
    for r in repos:
        p = Path(r).expanduser()
        if p.is_dir():
            out.setdefault(map_store.project_name(p), []).append(str(p))
    return out


def checkouts(repo_paths):
    """The configured repos of one project (as configured), then every other
    checkout of their git stores (main checkout and linked worktrees,
    resolved). An unrelated repo that only shares the folder name is never
    in this list: worktrees come from the configured repo's own git files."""
    out, seen = [], set()
    for r in repo_paths:
        if _real(r) not in seen:
            seen.add(_real(r))
            out.append(str(r))
    for r in repo_paths:
        for c in map_store.checkouts(r):
            if _real(c) not in seen and c.is_dir():
                seen.add(_real(c))
                out.append(str(c))
    return out


def _real(path):
    try:
        return str(Path(path).expanduser().resolve())
    except (OSError, ValueError):
        return ""


# ── change records, drafts included ───────────────────────
def _record_path(rec):
    return Path(rec["_source"]["repo"]) / "changes" / rec["_source"]["file"]


def _strs(value):
    """A list of strings from a field that should be one; anything else is []."""
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _text(value):
    return value if isinstance(value, str) else ""


def _draft(entry):
    """A record file that fails the full schema but already says which ticket
    and which files: an agent writing its record as it goes. The map shows it
    as built (or tested once it lists proof); it can never be done. Every
    field is type-checked before use: one malformed draft must not stop the
    snapshot for every other module (EST-296 review r1)."""
    if entry.get("outside"):
        return None
    folder = Path(entry["repo"]) / "changes"
    path = folder / entry["file"]
    try:
        data = json.loads(changes.read_record_text(path))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("ticket"), str) or not changes.NAME_RE.match(entry["file"]):
        return None
    files = data.get("files")
    if not isinstance(files, list) or not all(isinstance(f, dict) and isinstance(f.get("path"), str) for f in files):
        return None
    proof = data.get("proof") if isinstance(data.get("proof"), dict) else {}
    if not isinstance(proof.get("verified_at", ""), str):
        return None
    if "items" in proof and not isinstance(proof["items"], list):
        return None
    if "commits" in data and not isinstance(data["commits"], list):
        return None
    if "tested" in proof and not isinstance(proof["tested"], list):
        return None
    tested = [{"path": t["path"], "sha256": t["sha256"]} for t in proof.get("tested") or []
              if isinstance(t, dict) and isinstance(t.get("path"), str) and isinstance(t.get("sha256"), str)]
    raw_items = proof.get("items") if isinstance(proof.get("items"), list) else []
    items = [i for i in raw_items if isinstance(i, dict) and isinstance(i.get("ref"), str)]
    review = data.get("review") if isinstance(data.get("review"), dict) else {}
    story = data.get("story") if isinstance(data.get("story"), dict) else {}
    rec = {"ticket": data["ticket"], "title": _text(data.get("title")), "date": _text(data.get("date")),
           "project": _text(data.get("project")),
           "files": [{"path": f["path"], "change": _text(f.get("change")), "reason": _text(f.get("reason"))} for f in files],
           "commits": _strs(data.get("commits")),
           "story": {k: _text(story.get(k)) for k in ("as", "i_can_now", "so_that")},
           "proof": {"evidence_rule": _text(proof.get("evidence_rule")),
                     **({"verified_at": proof["verified_at"]} if proof.get("verified_at") else {}),
                     **({"at_commit": proof["at_commit"]} if isinstance(proof.get("at_commit"), str)
                        and re.fullmatch(r"[0-9a-f]{7,40}", proof["at_commit"]) else {}),
                     **({"tested": tested} if tested else {}),
                     "items":[{"kind": _text(i.get("kind")) or "log", "ref": i["ref"], "note": _text(i.get("note"))}
                               for i in items]},
           "review": {"reviewer": _text(review.get("reviewer")) or "not reviewed yet",
                      "verdict": _text(review.get("verdict")) or "not_run", "findings": []},
           "review_state": "waiting", "_draft": True, "_errors": entry["errors"][:6],
           "_source": {"repo": entry["repo"], "repo_name": entry["repo_name"], "file": entry["file"]}}
    if isinstance(data.get("branch"), str):
        rec["branch"] = data["branch"]
    if isinstance(data.get("author"), str):
        rec["author"] = data["author"]           # who is building, for the Plan view's top bar
    return rec


def proof_check(rec, repos=None):
    """(seen, watched, bad) for one record copy's listed local proof files.
    seen: at least one is a file this server can find (map_model rule 1).
    watched: the path each local ref names, found or not, so the feed sees a
    proof file go away or come back (_fingerprint).
    bad: refs that name no path at all, such as '~someone/x' for an account
    this machine does not have. They are listed as invalid; they never stop
    the snapshot (EST-296 review r4)."""
    repo = rec["_source"]["repo"]
    seen, watched, bad = False, [], []
    for item in (rec.get("proof") or {}).get("items") or []:
        ref = item.get("ref") if isinstance(item, dict) else None
        if not isinstance(ref, str) or not ref or "://" in ref:
            continue
        try:
            raw = Path(ref).expanduser()
            watched.append(str(raw if raw.is_absolute() else Path(repo) / raw))
        except (RuntimeError, ValueError, OSError):
            bad.append(ref)
            continue
        if not seen and changes.proof_path(repo, ref, repos) is not None:
            seen = True
    return seen, watched, bad


def _file_ticket(name):
    m = changes.NAME_RE.match(str(name))
    return m.group(2) if m else None


def load_records(repo_paths, repos=None, tickets=None):
    """Valid records and drafts from every checkout in repo_paths. One record
    file read from two checkouts gives two copies; every copy is kept and
    labelled with its checkout (map_model rule 3: no copy hides another).
    Each copy gets _checkout, _checkout_name, _proof_time (map_model rule 1),
    _content_now (rule 4: the content id of each file its proof.tested
    lists, read from the copy's own checkout now) and _proof_watch.
    tickets: when given, only records (and invalid record files) of those
    tickets are kept, before any proof or content work: the plan records an
    idle worktree holds (review r2 on plan-first, HIGH 2). A record file is
    named <date>-<ticket>.json, so the files of other tickets are skipped
    by name and never opened (review r3, LOW 1).
    Returns (records, invalid)."""
    keep = None if tickets is None else (lambda name: _file_ticket(name) in tickets)
    data = changes.load_all(repos=repo_paths, keep=keep)
    recs, invalid = list(data["records"]), []
    if tickets is not None:
        recs = [r for r in recs if r.get("ticket") in tickets]
    for entry in data["invalid"]:
        if tickets is not None and _file_ticket(entry.get("file")) not in tickets:
            continue
        try:
            d = _draft(entry)
        except (TypeError, AttributeError, KeyError, ValueError):
            d = None
        if d and (tickets is None or d["ticket"] in tickets):
            recs.append(d)
        elif d:
            continue
        else:
            invalid.append({"kind": "record", "file": entry["file"], "repo": entry["repo"], "errors": entry["errors"][:6]})
    order = {r: i for i, r in enumerate(repo_paths)}
    recs.sort(key=lambda r: (order.get(r["_source"]["repo"], len(order)), r["_source"]["file"]))
    for r in recs:
        try:
            r["_mtime"] = _record_path(r).stat().st_mtime
        except OSError:
            r["_mtime"] = 0
        r["_checkout"] = _real(r["_source"]["repo"])
        r["_checkout_name"] = Path(r["_checkout"] or r["_source"]["repo"]).name
        seen, r["_proof_watch"], bad = proof_check(r, repos)
        r["_proof_time"] = map_model.proof_cutoff(r, seen)
        tested = sorted(map_model.tested_content(r))
        r["_content_now"] = map_store.content_now(r["_source"]["repo"], tested)
        r["_content_watch"] = [str(Path(r["_source"]["repo"]) / p) for p in tested]
        if bad:
            invalid.append({"kind": "proof", "file": r["_source"]["file"], "repo": r["_source"]["repo"],
                            "errors": [f"proof ref {ref!r} names no path this server can read" for ref in bad[:6]]})
        if r.get("branch") and not r.get("commits"):
            try:
                r["_diff_range"] = change_diff.diff_range(r["_source"]["repo"], r)
            except change_diff.DiffError:
                r["_diff_range"] = None
    return recs, invalid


def _scan_all(paths):
    """The import scan of every checkout in paths, merged: a file that only
    exists in a worktree still gets its box and arrows."""
    files, edges, seen = set(), [], set()
    for p in paths:
        s = map_edges.scan(p)
        files.update(s["files"])
        for e in s["edges"]:
            k = (e["from"], e["to"], e["kind"])
            if k not in seen:
                seen.add(k)
                edges.append(e)
    return {"files": sorted(files), "edges": edges}


# ── the snapshot ──────────────────────────────────────────
_REVISIONS = {}       # scope -> (fingerprint, seq)
_ACTIVE = {}          # scope -> the checkouts the last snapshot read
_DEADLINES = {}       # scope -> claim stale deadlines the last snapshot saw
_SHARED = {}          # scope -> (monotonic time, seq, reader): one scan serves every open tab
_PROOFS = {}          # scope -> the local proof paths the last snapshot's records list
_TESTED = {}          # scope -> the files the last snapshot's records list in proof.tested
_PLAN_TICKETS = {}    # scope -> the tickets of the plans the last snapshot drew
_REVISION_LOCK = threading.Lock()


def _scope_key(project, env):
    return (project, str(map_store.map_root(env)))


def _fingerprint(scope, every, env, now, available=()):
    """What the snapshot depends on, as file stats and refs.
    Projects: the ordered list of available projects, so the picker shows a
    project that appears or goes while another is selected (review r5).
    Sources and changes folders: only the checkouts the last snapshot read
    (an idle tab must not walk every worktree, EST-296 review r3).
    Git refs: once per shared git store, not once per checkout.
    The clock: how many claim deadlines have passed, so a claim turning
    stale (7 days) changes the revision with no file change.
    Proof files: whether each listed local proof file is there (review r4).
    Tested files: each file a record's proof.tested lists (review r5), so a
    merge or checkout that changes one, with no edit hook, sends a frame.
    The touches.newest ledger is not watched: every touch that writes it
    also appends to touches.jsonl, which is."""
    project = scope[0]
    known = {_real(c) for c in every}
    active = [c for c in _ACTIVE.get(scope, every) if _real(c) in known] or list(every)
    fingerprint = [("projects", tuple(available)), ("checkouts", tuple(every)), ("active", tuple(active))]
    if every:
        fingerprint.append(("infra", map_infra.manifest(every[0])))
        fingerprint.append(("delivery", map_delivery.manifest(every[0])))
    paths = [map_store.claims_dir(project, env), map_store.touches_path(project, env),
             map_store.touches_path(project, env).with_name("touches.1.jsonl"),
             map_store.layout_path(project, env)]
    commons = {}
    # plans: every checkout, not only the active ones. A plan written in an
    # idle worktree must show while the map is open (review r1 on plan-first);
    # a plans folder costs one lstat and a glob, unlike a module scan.
    plan_dirs = [map_plan.plans_dir(r) for r in every]
    # a plan shows its checkout's branch and head (_live_plan), idle
    # checkouts too: a switch between branches at the same commit changes
    # neither the refs nor the head sha, only HEAD itself (review 2)
    for r in every:
        fingerprint.append(("checkout", str(r), map_store.branch(r), map_store.head(r)))
    # the plan tickets' record files in idle checkouts: a record or draft an
    # idle worktree holds decides its plan's step states (review r2 HIGH 2)
    on = {_real(r) for r in active}
    idle_changes = [Path(r) / "changes" for r in every if _real(r) not in on]
    plan_tickets = set(_PLAN_TICKETS.get(scope, ()))
    for r in active:
        paths.append(Path(r) / "changes")
        fingerprint.append((str(r), map_store.head(r), tuple(map_edges.walk(r))))
        g = map_store._git_dir(r)
        common = map_store._common_dir(g) if g else None
        if common:
            commons.setdefault(_real(common), common)
    for _, common in sorted(commons.items()):
        paths.append(common / "packed-refs")
        for folder, dirs, files in os.walk(common / "refs", followlinks=False):
            dirs[:] = sorted(d for d in dirs if not (Path(folder) / d).is_symlink())
            paths.extend(Path(folder) / f for f in sorted(files))
    for p in paths:
        try:
            st = p.lstat()
            fingerprint.append((str(p), st.st_mtime_ns, st.st_size, st.st_ino))
            if p.is_dir():
                for f in sorted(p.glob("*.json")):
                    st = f.lstat()
                    fingerprint.append((str(f), st.st_mtime_ns, st.st_size, st.st_ino))
        except OSError:
            continue
    for d in plan_dirs:                 # plans and the developer's drawings (EST-296 plan-first)
        try:
            st = d.lstat()
            fingerprint.append((str(d), st.st_mtime_ns, st.st_size, st.st_ino))
            for f in sorted([*d.glob("*.json"), *d.glob("*.excalidraw")]):
                st = f.lstat()
                fingerprint.append((str(f), st.st_mtime_ns, st.st_size, st.st_ino))
        except OSError:
            continue
    for d in idle_changes:              # one folder listing each; only the plan tickets' files are stat'd
        try:
            names = sorted(os.listdir(d)) if stat.S_ISDIR(d.lstat().st_mode) else []
        except OSError:
            continue
        for name in names:
            if _file_ticket(name) in plan_tickets:
                try:
                    st = (d / name).lstat()
                    fingerprint.append(("idle record", str(d / name), st.st_mtime_ns, st.st_size, st.st_ino))
                except OSError:
                    fingerprint.append(("idle record", str(d / name), None))
    fingerprint.append(("claims past 7 days", sum(1 for d in _DEADLINES.get(scope, ()) if now >= d)))
    # proof availability (map_model rule 1 needs a proof file the server can
    # find): a listed proof file deleted or restored changes the revision
    # a proof log rewritten in place (pass to fail) changes its counts, so
    # mtime and size count too, not only whether the file is there
    for p in _PROOFS.get(scope, ()):
        try:
            st = os.stat(p)
            fingerprint.append(("proof", p, stat.S_ISREG(st.st_mode), st.st_mtime_ns, st.st_size))
        except (OSError, ValueError):   # ValueError: a NUL in the path is proof that cannot be read (review 2)
            fingerprint.append(("proof", p, False))
    for p in _TESTED.get(scope, ()):
        try:
            st = os.lstat(p)
            fingerprint.append(("tested", p, st.st_mtime_ns, st.st_size, st.st_ino))
        except (OSError, ValueError):
            fingerprint.append(("tested", p, None))
    return fingerprint


def watch_key(project, repo_paths, env=os.environ, now=None, reader=None, available=()):
    """A monotonic revision of the input fingerprint, including source and Git refs.
    A deletion or an old checkout advances it even if every mtime is older.
    available: the ordered project names projects() lists now. The stream
    and the snapshot pass the same list, or their revisions would differ.
    reader names one open stream. A stream reuses a revision another stream
    worked out less than INTERVAL / 2 ago, so ten open tabs scan once, not ten
    times. A snapshot passes no reader and always scans."""
    now = time.time() if now is None else now
    scope = _scope_key(project, env)
    if reader is not None:
        with _REVISION_LOCK:
            hit = _SHARED.get(scope)
        if hit and hit[2] != reader and time.monotonic() - hit[0] < INTERVAL / 2:
            return hit[1]
    fingerprint = _fingerprint(scope, list(repo_paths), env, now, tuple(available))
    with _REVISION_LOCK:
        old, seq = _REVISIONS.get(scope, (None, 0))
        if old != fingerprint:
            seq = max(seq + 1, time.time_ns() // 1_000_000)
            _REVISIONS[scope] = (fingerprint, seq)
        if reader is not None:            # a snapshot's revision is taken before its reads: never shared
            _SHARED[scope] = (time.monotonic(), seq, reader)
        return seq


def _scope(project, repo_paths, claims, touches, now):
    """(claims kept, invalid claims, touches kept, checkouts to read).
    A claim or touch from a repo that exists but is no checkout of this
    project is refused; a claim from a removed worktree stays (history).
    A worktree is read when it holds a claim or a recent touch."""
    every = checkouts(repo_paths)
    known = {_real(c) for c in every}
    kept, refused = [], []
    for c in claims:
        real = _real(c.get("repo", ""))
        if real in known or not Path(real).is_dir():
            kept.append(c)
        else:
            refused.append({"kind": "claim", "file": f"{c['ticket']} {c['module']}",
                            "errors": [f"claimed from {Path(real).name}, which is not a checkout this server reads"]})
    touches = [dict(t, _checkout=_real(t.get("repo", ""))) for t in touches]
    touches = [t for t in touches if t["_checkout"] in known]
    used = {_real(r) for r in repo_paths}
    used.update(_real(c.get("repo", "")) for c in kept)
    used.update(_real(t["repo"]) for t in touches if now - t["ts"] < RECENT_TOUCH_SECONDS)
    active = [c for c in every if _real(c) in used]
    return kept, refused, touches, active, every


def snapshot(project="", env=os.environ, repos=None, now=None):
    """Everything /api/map returns, for one project (the first one if none or
    an unknown one is asked for)."""
    now = time.time() if now is None else now
    groups = projects(repos)
    if not groups:
        # the same revision the stream's watcher sees, so an idle stream with
        # no repos sends keepalives, not the same empty map every 400 ms
        return {"ok": True, "project": "", "projects": [], "repo": "", "repos": [], "modules": [], "edges": [],
                "lanes": [], "tickets": [], "records": [], "invalid": [], "plans": [],
                "seq": watch_key("", [], env, now),
                "now": now}
    project = project if project in groups else next(iter(groups))
    repo_paths = groups[project]
    scope = _scope_key(project, env)
    # before any read: see the module docstring
    seq = watch_key(project, checkouts(repo_paths), env, now, available=tuple(groups))

    claims, bad_claims = map_store.read_claims(project, env)
    claims, refused, touches, active, every = _scope(project, repo_paths, claims, map_store.read_touches(project, env), now)
    with _REVISION_LOCK:
        _ACTIVE[scope] = list(active)
        _DEADLINES[scope] = tuple(sorted(c["claimed_at"] + map_model.STALE_CLAIM_SECONDS for c in claims))
    records, bad_records = load_records(active, repos)
    plans, bad_plans = map_plan.load(every)       # plans from every checkout; scans stay on active ones
    # a plan's record copies come from every checkout, idle ones included:
    # the step state and the drawer must not wait for an unrelated touch,
    # and a draft copy in an idle worktree must not be hidden behind a
    # passing copy elsewhere (review r2 on plan-first, HIGH 2). Module boxes,
    # tickets and the import scan stay on the active checkouts.
    tickets = {p["ticket"] for p in plans}
    on = {_real(r) for r in active}
    idle = [c for c in every if _real(c) not in on]
    plan_records, bad_idle = load_records(idle, repos, tickets=tickets) if idle and tickets else ([], [])
    with _REVISION_LOCK:
        _PLAN_TICKETS[scope] = frozenset(tickets)
        _PROOFS[scope] = tuple(sorted({p for r in records + plan_records for p in r["_proof_watch"]}))
        _TESTED[scope] = tuple(sorted({p for r in records + plan_records for p in r["_content_watch"]}))
    scan = _scan_all(active)

    boxes = map_model.modules(project, claims, touches, records, scan["files"], now)
    arrows = map_model.edges(scan["edges"], claims, [b["label"] for b in boxes])
    lanes = map_layout.assign(project, boxes, env, arrows)
    plans = [_live_plan(project, p, records + plan_records, touches, now, env) for p in plans]
    map_model.link_plans(boxes, plans, claims)        # a step names its boxes, a box names its plans
    attach_summaries(records + plan_records, tickets, repos)
    return {
        "ok": True, "project": project, "projects": list(groups), "repo": repo_paths[0], "repos": active,
        "infra": map_infra.scan(repo_paths[0]),
        "delivery": map_delivery.scan(repo_paths[0]),
        "modules": boxes, "edges": arrows, "lanes": lanes,
        "tickets": map_model.tickets(boxes, records, claims),
        "records": records + plan_records,
        "plans": plans,
        "invalid": [dict(kind="claim", **i) for i in bad_claims] + refused + bad_records + bad_idle + bad_plans,
        "pulse_seconds": map_model.PULSE_SECONDS,
        "seq": seq, "now": now,
    }


def _live_plan(project, plan, records, touches, now, env):
    """One plan as the page draws it: live state per step (map_plan.live),
    then each step's place and the legend and changes list (map_layout)."""
    out = map_plan.live(plan, records, touches, now)
    out["layout"] = map_layout.assign_plan(project, out, env)
    checkout = plan.get("_checkout") or plan["_source"]["repo"]
    out["branch"] = map_store.branch(checkout)
    out["head"] = map_store.head(checkout)[:7]
    out["agent"] = plan_agent(out, records)
    return out


def plan_agent(plan, records):
    """Who is building the plan, for the top bar (CodeMap hybrid): the agent
    of the newest edit on any step, else the author of the ticket's newest
    record copy (the copy written last), else None."""
    touches = [t for s in plan["steps"] for t in s.get("touches") or [] if t.get("agent")]
    if touches:
        return max(touches, key=lambda t: t["ts"])["agent"]
    by_ref = {(r["_source"]["repo"], r["_source"]["file"]): r for r in records}
    copies = [by_ref[k] for k in ((ref["repo"], ref["file"]) for ref in plan.get("records") or []) if k in by_ref]
    # the copies of one record file tie on date, ticket and name: the one
    # written last is the newest, never checkout order (review 3)
    for rec in sorted(copies, key=lambda r: r.get("_mtime") or 0, reverse=True):
        if isinstance(rec.get("author"), str) and rec["author"]:
            return rec["author"]
    return None


def attach_summaries(records, tickets, repos=None):
    """proof.items[].summary for the plan tickets' records (D8): the counts
    and rows proof_summary finds in each test log. Other tickets' records
    are never read, so the Modules view costs nothing more.
    A draft's logs are never read: the proof route serves a log only when a
    complete record lists it, and the summary must not show more than that
    route would (review 2)."""
    for rec in records:
        if rec.get("ticket") not in tickets:
            continue
        for item in (rec.get("proof") or {}).get("items") or []:
            if not proof_summary.wants(item):
                continue
            if rec.get("_draft"):
                item.pop("summary", None)
                continue
            path = changes.proof_path(rec["_source"]["repo"], item["ref"], repos)
            found = proof_summary.summary(path) if path else None
            if found:
                item["summary"] = found
            else:
                item.pop("summary", None)


def frames(project="", env=os.environ, repos=None, interval=INTERVAL, keepalive=KEEPALIVE,
           sleep=time.sleep, max_frames=None, clock=time.time):
    """The SSE feed: one 'map' event per change, a comment line to keep the
    connection open while nothing moves. The checkouts are listed again on
    every check, so a worktree added after the page opened is watched too."""
    reader = object()                     # this stream, for watch_key's shared scan
    asked, project, last, quiet, sent = project, None, None, 0.0, 0
    while True:
        # the project is picked again on every check: a stream opened with no
        # checkout picks one up when it appears, and one whose project went
        # away moves to the first project left (EST-296 review r4)
        groups = projects(repos)
        pick = asked if asked in groups else next(iter(groups), "")
        if pick != project:
            project, last = pick, None    # another scope: its revisions are not comparable
        repo_paths = groups.get(project, [])
        now = clock()
        key = watch_key(project, checkouts(repo_paths), env, now, reader=reader, available=tuple(groups))
        if last is None or key > last:   # revisions only grow; a shared older one is no change
            snap = snapshot(project, env, repos, now)
            last = snap["seq"]
            yield f"event: map\nid: {snap['seq']}\ndata: {json.dumps(snap)}\n\n"
            sent, quiet = sent + 1, 0.0
            if max_frames and sent >= max_frames:
                return
        else:
            quiet += interval
            if quiet >= keepalive:
                yield ": keepalive\n\n"
                quiet = 0.0
        sleep(interval)


# ── the Files tab's diff ──────────────────────────────────
def diff(repo, file, path, repos=None):
    """(status, payload) for /api/map/diff: the unified diff of one file of one
    change record. Refuses a repo that is not configured and a path the record
    does not list. Reads that one record only: no other record, no proof
    lookups (EST-296 review r3)."""
    if not changes.repo_allowed(repo, repos):
        return 403, {"ok": False, "error": "not a CodeMap repo"}
    if not change_diff.safe_rel_path(path):
        return 403, {"ok": False, "error": "not a path inside the repo"}
    rec, bad = changes.load_one(repo, file) if isinstance(file, str) and changes.NAME_RE.match(file) else (None, None)
    if rec is None and bad is not None:
        try:
            rec = _draft(bad)
        except (TypeError, AttributeError, KeyError, ValueError):
            rec = None
    if rec is None:
        return 404, {"ok": False, "error": f"no change record {file}"}
    if path not in map_model.record_files(rec):
        return 403, {"ok": False, "error": f"{path} is not one of this record's files"}
    try:
        text = change_diff.unified_diff(repo, rec, path)
    except change_diff.DiffError as e:
        return 200, {"ok": False, "error": str(e)}
    cut = len(text.encode()) > MAX_DIFF_BYTES
    if cut:
        text = text.encode()[:MAX_DIFF_BYTES].decode(errors="ignore") + "\n… (cut: the diff is longer than 200 KB)"
    return 200, {"ok": True, "path": path, "diff": text, "cut": cut}


# ── the Code tab's file as it is now (plan steps) ─────────
def source(repo, ticket, step, path, repos=None, captured=False, checkout=""):
    """(status, payload) for /api/map/source: the current text of one file a
    plan step lists, for the Code tab before a record lists it. Refuses a repo
    that is not configured, a plan or step that does not exist, a path the
    step does not own, and anything not a regular file inside the checkout
    (map_store.open_in_checkout: no link at any hop). Only the first
    MAX_DIFF_BYTES are read and sent; a longer file says cut.
    The plan is read the same way (map_plan.read with repo), so a linked
    changes or plans folder cannot hand in a plan from outside the checkout.
    Ownership is map_plan.owns: the exact file, or a file under a listed
    folder; never a sibling that only starts with the same name.
    captured=True serves the step's captured payload instead: path must be
    exactly the step's captured ref (a plan-only capture opens before any
    change record lists it).
    checkout: the checkout an agent edited the file in, when that is not
    the plan's own (a linked worktree). The plan and its step still come
    from repo; the file is read from checkout, which must be a checkout of
    the same git store as repo (review r3 on plan-first, MEDIUM 2). A
    captured payload is always read from the plan's checkout."""
    if not changes.repo_allowed(repo, repos):
        return 403, {"ok": False, "error": "not a CodeMap repo"}
    read_from = repo
    if checkout and _real(checkout) != _real(repo):
        if captured:
            return 403, {"ok": False, "error": "a captured payload is read from the plan's checkout"}
        if not changes.repo_allowed(checkout, repos) or \
                _real(checkout) not in {_real(c) for c in checkouts([repo])}:
            return 403, {"ok": False, "error": "not a checkout of this plan's project"}
        read_from = checkout
    if not change_diff.safe_rel_path(path) or not map_model.in_checkout(path):
        return 403, {"ok": False, "error": "not a path inside the repo"}
    plan, found, refused = _plan_step(repo, ticket, step)
    if refused:
        return refused
    if captured:
        if path != found.get("captured"):
            return 403, {"ok": False, "error": f"{path} is not this step's captured payload"}
    elif not any(map_plan.owns(f, path) for f in found["files"]):
        return 403, {"ok": False, "error": f"{path} is not one of this step's files"}
    try:
        blob, cut = _head(read_from, path, MAX_DIFF_BYTES)
    except OSError:
        if os.path.isdir(os.path.join(read_from, path)) and not os.path.islink(os.path.join(read_from, path)):
            return 200, {"ok": False, "error": f"{path} is a folder: each file in it shows once an edit names it"}
        return 200, {"ok": False, "error": f"{path} is not a readable file in the checkout"}
    # a cut can split a character: the incremental decoder holds a partial one back
    text = codecs.getincrementaldecoder("utf-8")(errors="replace").decode(blob, final=not cut)
    if cut:
        text += "\n… (cut: the file is longer than 200 KB)"
    return 200, {"ok": True, "path": path, "text": text, "cut": cut}


def _plan_step(repo, ticket, step):
    """(plan, step, None) for one step of the plan a repo holds, or
    (None, None, (status, payload)) when the plan or the step does not exist.
    The plan is read through map_plan.read with repo (no linked folder)."""
    if not isinstance(ticket, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*-[0-9]+", ticket):
        return None, None, (404, {"ok": False, "error": "no such plan"})
    plan, _ = map_plan.read(Path(*map_plan.PLANS_REL, f"{ticket}.json"), repo)
    if plan is None:
        return None, None, (404, {"ok": False, "error": f"no plan {ticket}"})
    found = next((s for s in plan["steps"] if s["id"] == step), None)
    if found is None:
        return None, None, (404, {"ok": False, "error": f"no step {step} in {ticket}"})
    return plan, found, None


# ── the Code tab's older edited files of a folder (plan steps) ──
def edited(repo, ticket, step, folder, repos=None, env=os.environ, now=None):
    """(status, payload) for /api/map/edited: every file under one folder a
    plan step lists that an edit named since the plan was written, newest
    first, each with the checkout of its newest edit (map_plan.edited_rows).
    The snapshot keeps each folder's newest MAX_FOLDER_EDITED files; the
    Code tab asks here for the rest (review r5 on plan-first, MEDIUM 1).
    The touches are the snapshot's own: this project's checkouts only.
    At most MAX_FOLDER_FETCH rows; more says cut."""
    if not changes.repo_allowed(repo, repos):
        return 403, {"ok": False, "error": "not a CodeMap repo"}
    plan, found, refused = _plan_step(repo, ticket, step)
    if refused:
        return refused
    folder = str(folder or "").strip("/")
    if not folder or folder not in {f.strip("/") for f in found["files"]}:
        return 403, {"ok": False, "error": f"{folder} is not one of this step's files"}
    now = time.time() if now is None else now
    groups = projects(repos)
    project = next((name for name, paths in groups.items()
                    if _real(repo) in {_real(c) for c in checkouts(paths)}), None)
    if project is None:
        return 404, {"ok": False, "error": "no project holds this repo"}
    _, _, touches, _, _ = _scope(project, groups[project], [], map_store.read_touches(project, env), now)
    cut = map_plan.written_at(plan)
    rows = map_plan.edited_rows([t for t in touches if t["ts"] >= cut and map_plan.owns(folder, t["file"])])
    return 200, {"ok": True, "folder": folder, "edited": rows[:map_plan.MAX_FOLDER_FETCH],
                 "cut": len(rows) > map_plan.MAX_FOLDER_FETCH}


def _head(repo, path, limit):
    """(the first limit bytes, cut) of a repo-relative regular file, opened
    through map_store.open_in_checkout (no link at any hop). It reads
    limit + 1 bytes at most: the extra byte only says the file is longer,
    so a file of any size keeps its preview (review r2 on plan-first)."""
    fd = map_store.open_in_checkout(repo, path)
    try:
        chunks, size = [], 0
        while size <= limit:
            data = os.read(fd, min(65536, limit + 1 - size))
            if not data:
                break
            chunks.append(data)
            size += len(data)
    finally:
        os.close(fd)
    blob = b"".join(chunks)
    return blob[:limit], len(blob) > limit


# ── the plan's drawing (CodeMap hybrid, D7) ───────────────
MAX_DRAWING_BYTES = 64 * 1024 * 1024


def drawing(repo, ticket, repos=None):
    """(status, payload) for GET /api/map/drawing: the bytes of the .excalidraw
    file a plan was committed from, for "Open v3 in Excalidraw". Refuses a
    repo that is not configured (403), a missing plan or a plan with no
    drawing (404), and a drawing that is not a regular file inside the
    checkout (no link at any hop, map_store.read_in_checkout): 404."""
    if not changes.repo_allowed(repo, repos):
        return 403, {"ok": False, "error": "not a CodeMap repo"}
    if not isinstance(ticket, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*-[0-9]+", ticket):
        return 404, {"ok": False, "error": "no such plan"}
    plan, _ = map_plan.read(Path(*map_plan.PLANS_REL, f"{ticket}.json"), repo)
    if plan is None:
        return 404, {"ok": False, "error": f"no plan {ticket}"}
    # only the ticket's own drawing, the one place map-plan.py new copies it:
    # a plan naming any other checkout file never makes this route serve it
    ref = (plan.get("source") or {}).get("excalidraw")
    if ref != str(PurePosixPath(*map_plan.PLANS_REL, f"{ticket}.excalidraw")):
        return 404, {"ok": False, "error": f"plan {ticket} was not committed from its drawing"}
    try:
        blob = map_store.read_in_checkout(repo, ref, MAX_DRAWING_BYTES)
    except OSError:
        return 404, {"ok": False, "error": f"the drawing {ref} is not a readable file in the checkout"}
    return 200, {"__bytes__": blob, "__type__": "application/json; charset=utf-8",
                 "__headers__": {"Content-Disposition": f'inline; filename="{ticket}.excalidraw"'}}


# ── actions ───────────────────────────────────────────────
def claim_action(body, env=os.environ, repos=None):
    """POST /api/action/map/claim {repo, ticket, module, feature?, title?, agent?, relations?}."""
    repo = body.get("repo") or ""
    if not changes.repo_allowed(repo, repos):
        return {"ok": False, "error": "not a CodeMap repo"}
    rels = body.get("relations") or []
    if not isinstance(rels, list):
        return {"ok": False, "error": "relations must be a list"}
    claim = map_store.new_claim(repo, str(body.get("ticket") or ""), str(body.get("module") or ""),
                                feature=str(body.get("feature") or ""), title=str(body.get("title") or ""),
                                agent=str(body.get("agent") or ""), relations=rels)
    try:
        path = map_store.write_claim(claim, env)
    except map_store.ClaimError as e:
        return {"ok": False, "error": "invalid claim", "errors": e.errors}
    return {"ok": True, "path": str(path), "claim": claim}


def layout_action(body, env=os.environ, repos=None):
    """POST /api/action/map/layout: a dragged box. A module box sends
    {repo, module, x, y}; a plan step box sends {repo, plan, step, x, y}.
    The step fields, not the module name, say which it is, so a module
    named plan/... stays a module (review r3 on plan-first, MEDIUM 4)."""
    repo = body.get("repo") or ""
    if not changes.repo_allowed(repo, repos):
        return {"ok": False, "error": "not a CodeMap repo"}
    project = map_store.project_name(repo)
    try:
        if "step" in body or "plan" in body:
            slot = map_layout.drag_step(project, body.get("plan"), body.get("step"), body.get("x"), body.get("y"), env)
        else:
            slot = map_layout.drag(project, str(body.get("module") or ""), body.get("x"), body.get("y"), env)
    except map_layout.LayoutError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "slot": slot}


def plan_accept_action(body, repos=None):
    """POST /api/action/map/plan-accept {repo, ticket, step, drift, drift_file, version}
    (D7): "Add to plan as v4". The step's drift moves into its note and the
    plan's version goes up by one (map_plan.accept_drift, under the plan
    lock). drift, drift_file and version are what the page showed; a plan that moved on
    since is refused, so a click never accepts a drift the developer did not see. The
    feed sees the plan file change and sends a frame."""
    repo = body.get("repo") or ""
    if not changes.repo_allowed(repo, repos):
        return {"ok": False, "error": "not a CodeMap repo"}
    ticket, step = body.get("ticket"), body.get("step")
    if not isinstance(ticket, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*-[0-9]+", ticket):
        return {"ok": False, "error": "no such plan"}
    if not isinstance(step, str) or not step:
        return {"ok": False, "error": "no step named"}
    seen = {"text": body.get("drift"), "file": body.get("drift_file"), "version": body.get("version")}
    if (not isinstance(seen["text"], str) or "drift_file" not in body
            or not (seen["file"] is None or isinstance(seen["file"], str))
            or not isinstance(seen["version"], int) or isinstance(seen["version"], bool)):
        return {"ok": False, "error": "say which drift, file and version the page showed"}
    try:
        with map_plan.PlanFolder(repo, map_plan.PLANS_REL) as folder:
            if not folder.exists(f"{ticket}.json"):
                return {"ok": False, "error": f"no plan {ticket}"}
            version = map_plan.accept_drift(folder, f"{ticket}.json", step, expect=seen)
    except map_plan.DriftError as e:
        return {"ok": False, "error": str(e)}
    except (OSError, ValueError) as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "version": version}
