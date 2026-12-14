"""CodeMap live map (EST-296): boxes, their state, and the arrows between them.

Pure functions. map_stream.snapshot() reads the files and hands them here.

A box is a module: a repo-relative folder ("sources"), a one-file module named
without its suffix ("server" for server.py), or whatever path a claim names
("sources/map", which owns sources/map_store.py, sources/map_model.py ...).
A file belongs to the longest claimed module that owns it, else to its
default module (top folder, or the root file's name).

The state ladder, for the box's newest ticket:
    planned  a claim, no change record that touches the module yet
    built    a change record whose files touch the module
    tested   that record lists at least one proof item
    done     that record is complete, its review passed with no open high
             finding, and no edit on the module is outside its proof

What proof covers: five rules, all in ticket_view() (EST-296 review r4, r5, r7).
Each one can only add a warning, never take one away.
  1. Coverage comes ONLY from proof.verified_at in the record, with a time
     zone, and only when the server can find a listed proof file. Nothing
     else counts: no listed commit, no commit time, no file time. With no
     verified_at, coverage is unknown, so any edit on the module sets the
     warning (edited_after_proof).
  2. Coverage is per checkout. An edit counts as covered only by the copy
     of the record read from the same checkout as the edit. Proof in main
     never covers an edit made in a worktree, and the other way round.
  3. One record file can have a copy in each checkout (main and each linked
     worktree). No copy hides another. The box takes the lowest state of
     all copies, and the drawer lists every copy with its checkout.
  4. Proof covers the exact bytes it tested, nothing else (review r5).
     proof.tested lists each tested file with its content id (sha256 of
     the bytes, or 'absent'), hashed by scripts/proof-stamp.py before
     it runs the proof, and stamped only when the run passes with those
     bytes unchanged (review r6: never the bytes at stamp time). An edited file is covered only when the copy lists it and
     the file in that checkout still has those bytes. A listed file whose
     bytes differ now sets the warning even with no recorded edit (a git
     merge or checkout fires no hook). Rule 2 alone was not enough: a
     fast-forward copies main's record, with main's verified_at, into a
     worktree whose own edit main never tested. That copy lists main's
     bytes, and the worktree's file does not have them.
  5. A stamped copy covers only what it tested (review r7). When a copy
     carries proof.tested, it must list every file row on this box
     except the record's own file, or the box warns; the stamp never
     hashes the file it rewrites. A row added after the run (or while it
     ran) was never tested, whatever its bytes are now. A copy with no
     proof.tested keeps rules 1 to 4 unchanged.
A box with the warning is never done: it shows tested with a dashed border.

Why so strict: earlier rounds guessed coverage from commit lists, commit
times and file times, and each guess was fooled. The Reviewed button
rewrites the record (review r1). A fresh checkout writes every proof file
now (EST-264, review r2). A privacy redaction commits old proof again
(EST-269, review r3). An audit commit listed later moved the cutoff with no
new proof run (review r4). A fast-forward brought main's proof time into a
worktree that main never tested (review r5). None of them ran the proof
again, and none of them can make a file hold the bytes the proof tested.

Which ticket is newest still comes from the claim time, else the record's
date (local midnight).
"""
import hashlib
import re
import time
from datetime import datetime
from pathlib import PurePosixPath

PULSE_SECONDS = 8
STALE_CLAIM_SECONDS = 7 * 24 * 3600
REPO_LANE = "Repo"
STATES = ("planned", "built", "tested", "done")
PASS_VERDICTS = ("pass", "pass_with_findings")
# files that make a box of their own when no claim covers them; a stray
# README or a changes/*.json record does not
CODE_SUFFIXES = {".py", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".css",
                 ".sh", ".swift", ".go", ".rs", ".rb", ".java", ".kt"}


# ── files to modules ──────────────────────────────────────
def default_module(path):
    """'sources/changes.py' -> 'sources'; 'server.py' -> 'server'."""
    parts = str(path).strip("/").split("/")
    if len(parts) > 1:
        return parts[0]
    name = parts[0]
    return name.split(".", 1)[0] or name


def owns(module, path):
    """True if a claimed module owns a file: the path itself, a file inside the
    folder, or a file whose name continues the module's last part
    ('sources/map' owns 'sources/map_store.py'; 'server' owns 'server.py')."""
    module, path = str(module).strip("/"), str(path).strip("/")
    return path == module or (path.startswith(module) and path[len(module)] in "/._-")


def resolver(claimed):
    """A function file -> module, longest claimed module first."""
    ordered = sorted(set(claimed), key=len, reverse=True)

    def resolve(path):
        for m in ordered:
            if owns(m, path):
                return m
        return default_module(path)
    return resolve


def _is_code(path):
    """A file that makes a box of its own. Hidden folders (.claude, .github)
    hold tooling, not the app, so they do not."""
    p = PurePosixPath(path)
    return p.suffix.lower() in CODE_SUFFIXES and not p.parts[0].startswith(".")


# ── records ───────────────────────────────────────────────
def in_checkout(path):
    """A plain repo-relative path: not empty, not absolute, not ~, no '.' or
    '..' part, no NUL, no git pathspec magic. Only these rows make boxes and
    diffs. A record row may name a file outside the checkout (a shared skill,
    EST-283); the card still shows, but that row opens nothing."""
    if not isinstance(path, str) or not path or "\0" in path or path.startswith(("/", ":", "~")):
        return False
    return not any(p in ("..", ".", "") for p in path.split("/"))


def record_files(rec):
    """The record's file rows inside the checkout."""
    return [f["path"] for f in rec.get("files") or []
            if isinstance(f, dict) and in_checkout(f.get("path"))]


def own_record(rec):
    """The record's own file, repo-relative ("changes/<name>.json"), or None
    when the record does not say where it came from."""
    source = rec.get("_source")
    if isinstance(source, dict) and isinstance(source.get("file"), str):
        return f"changes/{source['file']}"
    return None


def eligible_files(rec, own):
    """The file rows a proof run tests: every file the record lists, minus
    the record itself (the stamp rewrites it, so its hash would be stale at
    once, review r6). The one list builder: the stamp (map_store.freeze and
    certify) and map rule 5 both use it, so both see the same rule."""
    return tuple(sorted(set(record_files(rec)) - {own}))


def record_done(rec):
    review = rec.get("review") or {}
    if rec.get("_draft") or review.get("verdict") not in PASS_VERDICTS:
        return False
    return not any(f.get("severity") == "high" and f.get("state") == "open"
                   for f in review.get("findings") or [])


def record_state(rec):
    """built, tested or done, from the fields present."""
    if record_done(rec):
        return "done"
    items = (rec.get("proof") or {}).get("items") or []
    return "tested" if items else "built"


def record_day(rec):
    """Local midnight of the record's date, as epoch seconds; 0 if it has none."""
    try:
        return time.mktime(time.strptime(str(rec.get("date") or "")[:10], "%Y-%m-%d"))
    except (ValueError, OverflowError):
        return 0.0


def ticket_key(ticket):
    """EST-99 before EST-100: numbers compare as numbers."""
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", str(ticket)) if p)


def record_order(rec):
    return (str(rec.get("date") or ""), ticket_key(rec.get("ticket")), rec.get("_source", {}).get("file", ""))


def verified_at(rec):
    """proof.verified_at as epoch seconds, or 0 when it is missing, has no
    time zone, or cannot be read."""
    raw = (rec.get("proof") or {}).get("verified_at")
    if not isinstance(raw, str):
        return 0.0
    try:
        when = datetime.fromisoformat(raw)
    except ValueError:
        return 0.0
    return when.timestamp() if when.tzinfo else 0.0


def proof_cutoff(rec, proof_seen):
    """Rule 1: the newest edit time this copy's proof covers, as epoch
    seconds. It is proof.verified_at, or 0 (unknown) when the record has no
    verified_at or the server cannot find any listed proof file. map_stream
    stores it on each copy as _proof_time."""
    return verified_at(rec) if proof_seen else 0.0


def checkout(item):
    """The checkout a touch was made in, or a record copy was read from.
    map_stream sets _checkout (the resolved path); the raw path is the
    fallback for callers that pass plain dicts."""
    if "_checkout" in item:
        return item["_checkout"]
    return item["_source"].get("repo") if isinstance(item.get("_source"), dict) else item.get("repo")


def content_id(data):
    """Rule 4's id for a file's bytes: sha256 hex, or 'absent' for no file (None)."""
    return "absent" if data is None else hashlib.sha256(data).hexdigest()


def tested_content(rec):
    """proof.tested as {path: content id}: the bytes the proof run tested,
    for rows inside the checkout with a well-formed id."""
    rows = (rec.get("proof") or {}).get("tested")
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and in_checkout(row.get("path")) and isinstance(row.get("sha256"), str) \
                and re.fullmatch(r"[0-9a-f]{64}|absent", row["sha256"]):
            out[row["path"]] = row["sha256"]
    return out


def _still_tested(copy, path):
    """Rule 4: the copy lists path, and the file in the copy's checkout still
    has the tested bytes. map_stream reads the bytes now into _content_now."""
    want = tested_content(copy).get(path)
    return want is not None and (copy.get("_content_now") or {}).get(path) == want


def _covered(touch, copies):
    """Rules 1, 2 and 4: a copy from the touch's own checkout has a known
    proof time not older than the touch, and lists the file's bytes as they
    are now."""
    where = checkout(touch)
    return any(checkout(c) == where and c.get("_proof_time", 0) > 0 and touch["ts"] <= c["_proof_time"]
               and _still_tested(c, touch["file"]) for c in copies)


def ticket_view(copies, touches, mine=None):
    """(state, edited_after_proof) for one ticket's record on one box.
    copies: every copy of the ticket's newest record file, one per checkout.
    touches: the box's edits. mine: path -> True for files on this box
    (default: every file). The one place the five rules run."""
    order = {s: i for i, s in enumerate(STATES)}
    state = min((record_state(c) for c in copies), key=order.__getitem__)    # rule 3
    if state not in ("tested", "done"):
        return state, False                     # no proof claimed, nothing to warn about
    newest = {}
    for t in touches:                           # each file's newest touch per checkout
        k = (checkout(t), t["file"])
        if k not in newest or t["ts"] > newest[k]["ts"]:
            newest[k] = t
    warned = any(not _covered(t, copies) for t in newest.values())
    # rule 4 with no touch: a tested file on this box that no longer has its bytes
    warned = warned or any(not _still_tested(c, p) for c in copies for p in tested_content(c)
                           if mine is None or mine(p))
    # rule 5 (review r7): a copy that carries proof.tested must list every file row on this box.
    # A row the run did not test is uncovered, whatever its bytes are now.
    # The record's own file is never tested (the stamp rewrites it), so it is
    # left out through the same builder the stamp uses (eligible_files).
    warned = warned or any(p not in tested_content(c) for c in copies if stamped(c)
                           for p in eligible_files(c, own_record(c)) if mine is None or mine(p))
    return ("tested" if warned else state), warned


def stamped(rec):
    """True when the record carries proof.tested (rule 5)."""
    return isinstance((rec.get("proof") or {}).get("tested"), list)


# ── boxes ─────────────────────────────────────────────────
def modules(project, claims=(), touches=(), records=(), scan_files=(), now=0.0):
    """Every box for one project, sorted by first-seen (scan-only boxes last,
    by name). Layout slots are added later by map_layout."""
    claimed = [c["module"] for c in claims]
    resolve = resolver(claimed)

    names = set(claimed)
    names.update(resolve(f) for f in scan_files)
    for rec in records:
        names.update(resolve(p) for p in record_files(rec) if _is_code(p) or resolve(p) in claimed)
    names.update(resolve(t["file"]) for t in touches if _is_code(t["file"]) or resolve(t["file"]) in claimed)

    by_module = {n: {"claims": [], "records": [], "touches": []} for n in names}
    for c in claims:
        by_module[c["module"]]["claims"].append(c)
    for rec in records:
        for m in {resolve(p) for p in record_files(rec)}:
            if m in by_module:
                by_module[m]["records"].append(rec)
    for t in touches:
        m = resolve(t["file"])
        if m in by_module:
            by_module[m]["touches"].append(t)

    out = [_box(project, name, parts, now, resolve) for name, parts in by_module.items()]
    out.sort(key=lambda b: (b["first_seen"] is None, b["first_seen"] or 0, b["label"]))
    return out


def _box(project, name, parts, now, resolve):
    claims = sorted(parts["claims"], key=lambda c: c["claimed_at"])
    recs = sorted(parts["records"], key=record_order)
    touches = sorted(parts["touches"], key=lambda t: t["ts"])

    # each ticket's newest event decides which ticket the box shows
    events = {}
    for c in claims:
        events[c["ticket"]] = max(events.get(c["ticket"], 0), c["claimed_at"])
    for r in recs:
        events[r["ticket"]] = max(events.get(r["ticket"], 0), record_day(r))
    tickets = sorted(events, key=lambda t: (events[t], ticket_key(t)))

    def newest_copies(ticket):
        """Every copy (one per checkout) of the ticket's newest record file."""
        mine = [r for r in recs if r["ticket"] == ticket]
        if not mine:
            return []
        name = mine[-1]["_source"]["file"]
        return [r for r in mine if r["_source"]["file"] == name]

    ticket_states, warned = {}, {}
    for t in tickets:
        copies = newest_copies(t)
        ticket_states[t], warned[t] = (ticket_view(copies, touches, lambda p: resolve(p) == name)
                                       if copies else ("planned", False))

    active = tickets[-1] if tickets else None
    state = ticket_states.get(active)            # None: a box from the import scan only
    claim = next((c for c in reversed(claims) if c["ticket"] == active), None) or (claims[-1] if claims else None)
    last = touches[-1] if touches else None

    feature = next((c["feature"] for c in reversed(claims) if c.get("feature")), None)
    if not feature and recs:
        feature = min(recs, key=record_order).get("title")
    first = [c["claimed_at"] for c in claims] + [record_day(r) for r in recs if record_day(r)] + [t["ts"] for t in touches]

    return {
        "id": f"{project}/{name}",
        "label": name,
        "feature": feature or REPO_LANE,
        "state": state,
        "ticket": active,
        "tickets": tickets,
        "ticket_states": ticket_states,
        "stale": bool(state == "planned" and claim and now - claim["claimed_at"] > STALE_CLAIM_SECONDS),
        "edited_after_proof": bool(warned.get(active)),
        "claim": ({k: claim.get(k) for k in ("ticket", "agent", "title", "feature", "claimed_at", "head")}
                  if claim else None),
        "last_touch": last["ts"] if last else None,
        "pulse": bool(last and 0 <= now - last["ts"] < PULSE_SECONDS),
        "pulse_agent": (last.get("agent") or "an agent") if last else None,
        "records": [{"ticket": r["ticket"], "title": r.get("title", ""), "date": r.get("date", ""),
                     "repo": r["_source"]["repo"], "file": r["_source"]["file"], "draft": bool(r.get("_draft")),
                     "checkout": r.get("_checkout_name") or PurePosixPath(str(r["_source"]["repo"])).name,
                     "state": record_state(r),
                     "files": [p for p in record_files(r) if resolve(p) == name]}
                    for r in reversed(recs)],
        "first_seen": min(first) if first else None,
    }


def tickets(boxes, records=(), claims=()):
    """The ticket dropdown: every ticket on the map, newest first, with the
    boxes it touched."""
    out = {}
    for b in boxes:
        for t in b["tickets"]:
            out.setdefault(t, {"ticket": t, "title": "", "modules": [], "when": 0})["modules"].append(b["label"])
    for c in claims:
        if c["ticket"] in out:
            e = out[c["ticket"]]
            e["title"] = e["title"] or c.get("title") or c.get("feature") or ""
            e["when"] = max(e["when"], c["claimed_at"])
    for r in records:
        if r["ticket"] in out:
            e = out[r["ticket"]]
            e["title"] = r.get("title") or e["title"]
            e["when"] = max(e["when"], record_day(r))
    return sorted(out.values(), key=lambda e: e["when"], reverse=True)


# ── plans and boxes ───────────────────────────────────────
def link_plans(boxes, plans, claims):
    """Join the two views (EST-312). In place: each plan step names the boxes
    its files sit in (step["modules"]), and each box names the plans and steps
    that touch it (box["plans"], plans in the order given). A step file is in
    the box that owns it; a step that lists a folder touches every box inside."""
    resolve = resolver([c["module"] for c in claims])
    labels = {b["label"] for b in boxes}
    touched = {label: [] for label in labels}
    for plan in plans:
        mine = {}
        for step in plan["steps"]:
            mods = set()
            for f in step.get("files") or []:
                f = str(f).strip("/")
                inside = {label for label in labels if label == f or label.startswith(f + "/")}
                if inside:                        # a box, or a folder of boxes: never also the box
                    mods.update(inside)           # that shares its first name (lib.v2/ is not lib.py)
                elif resolve(f) in labels:        # a file: the box that owns it
                    mods.add(resolve(f))
            step["modules"] = sorted(mods)
            for m in mods:
                mine.setdefault(m, []).append({"id": step["id"], "n": step.get("n"), "title": step.get("title", "")})
        for m, steps in mine.items():
            touched[m].append({"ticket": plan["ticket"], "title": plan.get("title", ""), "steps": steps})
    for b in boxes:
        b["plans"] = touched[b["label"]]


# ── arrows ────────────────────────────────────────────────
LABELS = {"import": "calls", "fetch": "fetches", "script": "loads"}


def edges(file_edges, claims, names):
    """Module-to-module arrows: file-level import edges collapsed with a count,
    then each claim's declared relations. A claim's relation replaces an import
    arrow between the same two boxes (either direction): the agent said what
    the link means. Arrows to a box that is not on the map are dropped.
    "via" names the files an import arrow reaches (EST-312); a claim's is empty."""
    resolve = resolver([c["module"] for c in claims])
    names = set(names)
    found = {}
    for e in file_edges:
        a, b = resolve(e["from"]), resolve(e["to"])
        if a == b or a not in names or b not in names:
            continue
        label = LABELS.get(e.get("kind"), "calls")
        key = (a, b, label)
        arrow = found.setdefault(key, {"from": a, "to": b, "label": label, "source": "import", "count": 0, "via": set()})
        arrow["count"] += 1
        arrow["via"].add(PurePosixPath(e["to"]).name)
    out = list(found.values())
    for arrow in out:                    # the files the arrow reaches: what the page writes on it
        arrow["via"] = sorted(arrow["via"])
    for c in claims:
        for rel in c.get("relations") or []:
            a, b = c["module"], rel["to"].strip("/")
            if a == b or a not in names or b not in names:
                continue
            out = [e for e in out if {e["from"], e["to"]} != {a, b} or e["source"] == "claim"]
            if not any(e["from"] == a and e["to"] == b and e["label"] == rel["label"] for e in out):
                out.append({"from": a, "to": b, "label": rel["label"], "source": "claim", "count": 1, "via": []})
    out.sort(key=lambda e: (e["from"], e["to"], e["label"]))
    return out
