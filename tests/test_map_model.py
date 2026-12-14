"""CodeMap live map (EST-296): box state ladder, staleness, module mapping."""
import time

import pytest

from sources import map_model as m

# noon on the day after the records' date: claims and touches a few seconds
# before NOW are newer than any record dated 2026-11-18
NOW = time.mktime(time.strptime("2026-11-19 12:00", "%Y-%m-%d %H:%M"))


def claim(module="sources/map", ticket="EST-296", at=NOW - 100, **k):
    return {"schema": 1, "project": "cc", "repo": "/r", "ticket": ticket, "module": module,
            "claimed_at": at, **k}


TESTED = m.content_id(b"the bytes the proof run tested")
EDITED = m.content_id(b"other bytes")


def record(ticket="EST-296", files=("sources/map_model.py",), mtime=NOW - 50, proof=(), verdict=None,
           findings=(), draft=False, commits=(), title="Map data", date="2026-11-18", proof_time=None,
           changed=()):
    """A record copy as map_stream hands it over. With proof, the run tested
    every listed file (proof.tested), and each file still has those bytes
    unless it is in changed (_content_now: map_model rule 4)."""
    r = {"ticket": ticket, "title": title, "date": date, "files": [{"path": f} for f in files],
         "commits": list(commits), "_mtime": mtime, "_draft": draft,
         "_source": {"repo": "/r", "file": f"{date}-{ticket}.json"}}
    r["_proof_time"] = mtime if proof_time is None else proof_time
    if proof:
        r["proof"] = {"evidence_rule": "x", "items": [{"kind": "screenshot", "ref": p, "note": "n"} for p in proof],
                      "tested": [{"path": f, "sha256": TESTED} for f in files]}
        r["_content_now"] = {f: EDITED if f in changed else TESTED for f in files}
    if verdict:
        r["review"] = {"reviewer": "codex", "verdict": verdict, "findings": list(findings)}
    return r


def touch(file="sources/map_model.py", ts=NOW - 10, head="aaaaaaa", agent="Claude Code (Opus 5.5)"):
    return {"ts": ts, "file": file, "head": head, "repo": "/r", "agent": agent}


def box(boxes, label):
    return next(b for b in boxes if b["label"] == label)


# ── module mapping ────────────────────────────────────────
@pytest.mark.parametrize("path, want", [
    ("sources/changes.py", "sources"), ("server.py", "server"), ("static/map.html", "static"),
    ("server.py.bak-20260914", "server"), ("a/b/c.js", "a"),
])
def test_default_module(path, want):
    assert m.default_module(path) == want


def test_longest_claimed_prefix_wins():
    resolve = m.resolver(["sources", "sources/map", "server"])
    assert resolve("sources/map_store.py") == "sources/map"
    assert resolve("sources/map/x.py") == "sources/map"
    assert resolve("sources/changes.py") == "sources"
    assert resolve("server.py") == "server"
    assert resolve("sources/mapping.py") == "sources", "a name that only starts the same is not owned"


# ── the ladder ────────────────────────────────────────────
def test_state_ladder_planned_to_done():
    c = [claim()]
    steps = [
        ([], "planned"),
        ([record(draft=True)], "built"),
        ([record(draft=True, proof=["docs/p.png"])], "tested"),
        ([record(proof=["docs/p.png"], verdict="not_run")], "tested"),
        ([record(proof=["docs/p.png"], verdict="pass")], "done"),
        ([record(proof=["docs/p.png"], verdict="pass_with_findings",
                 findings=[{"severity": "low", "state": "open"}, {"severity": "high", "state": "fixed"}])], "done"),
    ]
    for recs, want in steps:
        b = box(m.modules("cc", c, [], recs, [], NOW), "sources/map")
        assert b["state"] == want, (recs, b)
        assert b["feature"] == m.REPO_LANE or b["feature"]


def test_open_high_finding_is_not_done():
    r = record(proof=["p.png"], verdict="pass_with_findings", findings=[{"severity": "high", "state": "open"}])
    assert box(m.modules("cc", [claim()], [], [r], [], NOW), "sources/map")["state"] == "tested"


def test_a_draft_record_is_never_done():
    r = record(proof=["p.png"], verdict="pass", draft=True)
    assert box(m.modules("cc", [claim()], [], [r], [], NOW), "sources/map")["state"] == "tested"


def test_record_that_does_not_touch_the_module_leaves_it_planned():
    r = record(files=("static/map.html",), proof=["p.png"], verdict="pass")
    b = box(m.modules("cc", [claim()], [], [r], [], NOW), "sources/map")
    assert b["state"] == "planned"


def test_old_proof_of_another_ticket_does_not_colour_a_new_claim():
    old = record(ticket="EST-100", files=("sources/map_model.py",), mtime=NOW - 5000, proof=["p.png"], verdict="pass")
    b = box(m.modules("cc", [claim(ticket="EST-296", at=NOW - 100)], [], [old], [], NOW), "sources/map")
    assert b["ticket"] == "EST-296" and b["state"] == "planned"
    assert b["ticket_states"] == {"EST-100": "done", "EST-296": "planned"}
    assert b["tickets"] == ["EST-100", "EST-296"]


def test_edit_after_proof_keeps_colour_and_flags_it():
    r = record(proof=["p.png"], verdict="pass", mtime=NOW - 50, commits=("bbbbbbb",))
    before = box(m.modules("cc", [claim()], [touch(ts=NOW - 60)], [r], [], NOW), "sources/map")
    assert before["state"] == "done" and before["edited_after_proof"] is False
    foreign = box(m.modules("cc", [claim()], [touch(ts=NOW - 5, head="ccccccc")], [r], [], NOW), "sources/map")
    assert foreign["state"] == "tested" and foreign["edited_after_proof"] is True, "a warned box is never done (r4)"
    own = box(m.modules("cc", [claim()], [touch(ts=NOW - 5, head="bbbbbbb")], [r], [], NOW), "sources/map")
    assert own["edited_after_proof"] is True, "an edit on top of the recorded commit is still unproven"


def test_old_proof_of_another_ticket_never_greens_a_later_edit():
    old = record(ticket="EST-100", files=("sources/changes.py",), mtime=NOW - 5000, proof=["p.png"], verdict="pass")
    b = box(m.modules("cc", [], [touch(file="sources/changes.py", ts=NOW - 3)], [old], [], NOW), "sources")
    assert b["state"] == "tested" and b["edited_after_proof"] is True


def test_pulse_lasts_eight_seconds_and_names_the_agent():
    b = box(m.modules("cc", [claim()], [touch(ts=NOW - 7.5)], [], [], NOW), "sources/map")
    assert b["pulse"] is True and b["pulse_agent"] == "Claude Code (Opus 5.5)"
    b = box(m.modules("cc", [claim()], [touch(ts=NOW - 8.5)], [], [], NOW), "sources/map")
    assert b["pulse"] is False and b["last_touch"] == NOW - 8.5


def test_week_old_claim_without_record_is_stale():
    b = box(m.modules("cc", [claim(at=NOW - 8 * 86400)], [], [], [], NOW), "sources/map")
    assert b["state"] == "planned" and b["stale"] is True
    b = box(m.modules("cc", [claim(at=NOW - 6 * 86400)], [], [], [], NOW), "sources/map")
    assert b["stale"] is False


def test_lane_is_claim_feature_then_first_record_title_then_repo():
    recs = [record(ticket="EST-2", files=("static/a.html",), mtime=NOW - 10, title="Second"),
            record(ticket="EST-1", files=("static/b.html",), mtime=NOW - 20, title="First")]
    recs[1]["date"] = "2026-11-01"
    boxes = m.modules("cc", [claim(feature="CodeMap live map")], [], recs, ["server.py"], NOW)
    assert box(boxes, "sources/map")["feature"] == "CodeMap live map"
    assert box(boxes, "static")["feature"] == "First"
    assert box(boxes, "server")["feature"] == m.REPO_LANE and box(boxes, "server")["state"] is None


def test_non_code_files_do_not_make_boxes():
    r = record(files=("CHANGELOG.md", "changes/2026-11-18-EST-296.json", "sources/map_model.py",
                      ".claude/skills/verify/verify.sh"))
    labels = {b["label"] for b in m.modules("cc", [claim()], [touch(file="RUN_STATE.md")], [r], [], NOW)}
    assert labels == {"sources/map"}


def test_boxes_sort_by_first_seen_scan_only_last():
    boxes = m.modules("cc", [claim(at=NOW - 10)], [], [record(files=("static/a.html",), mtime=NOW - 99)],
                      ["zeta.py", "alpha/x.py"], NOW)
    assert [b["label"] for b in boxes] == ["static", "sources/map", "alpha", "zeta"]


def test_ticket_list_newest_first():
    boxes = m.modules("cc", [claim(ticket="EST-296", at=NOW - 1, title="Map")], [],
                      [record(ticket="EST-1", files=("static/a.html",), mtime=NOW - 99, title="Old")], [], NOW)
    got = m.tickets(boxes, [record(ticket="EST-1", files=("static/a.html",), mtime=NOW - 99, title="Old")],
                    [claim(ticket="EST-296", at=NOW - 1, title="Map")])
    assert [(t["ticket"], t["title"], t["modules"]) for t in got] == [
        ("EST-296", "Map", ["sources/map"]), ("EST-1", "Old", ["static"])]


# ── arrows ────────────────────────────────────────────────
def test_import_edges_collapse_to_module_edges_with_count():
    fe = [{"from": "server.py", "to": "sources/changes.py", "kind": "import"},
          {"from": "server.py", "to": "sources/change_diff.py", "kind": "import"},
          {"from": "server.py", "to": "sources/map_model.py", "kind": "import"},
          {"from": "sources/changes.py", "to": "sources/change_diff.py", "kind": "import"},
          {"from": "static/map.html", "to": "server.py", "kind": "fetch"}]
    got = m.edges(fe, [claim()], ["server", "sources", "sources/map", "static"])
    assert got == [
        {"from": "server", "to": "sources", "label": "calls", "source": "import", "count": 2, "via": ["change_diff.py", "changes.py"]},
        {"from": "server", "to": "sources/map", "label": "calls", "source": "import", "count": 1, "via": ["map_model.py"]},
        {"from": "static", "to": "server", "label": "fetches", "source": "import", "count": 1, "via": ["server.py"]},
    ]


def test_claim_relation_replaces_the_import_arrow_between_the_same_boxes():
    fe = [{"from": "server.py", "to": "sources/map_model.py", "kind": "import"}]
    c = claim(relations=[{"to": "server", "label": "called by"}, {"to": "nowhere", "label": "x"}])
    got = m.edges(fe, [c], ["server", "sources/map"])
    assert got == [{"from": "sources/map", "to": "server", "label": "called by", "source": "claim", "count": 1, "via": []}]


@pytest.mark.parametrize("relation, want", [
    ({"to": "server", "label": "called by"}, ("sources/map_summary.py", "server", "called by")),
    ({"to": "server", "label": "feeds"}, ("sources/map_summary.py", "server", "feeds")),
])
def test_a_claimed_one_file_module_gets_its_own_box_and_one_arrow(relation, want):
    # the EST-296 pass test: the claim names the file itself, suffix and all
    c = claim(module="sources/map_summary.py", relations=[relation])
    scan = ["server.py", "sources/changes.py", "sources/map_summary.py"]
    boxes = m.modules("cc", [c], [touch(file="sources/map_summary.py")], [], scan, NOW)
    assert {b["label"] for b in boxes} == {"server", "sources", "sources/map_summary.py"}
    assert box(boxes, "sources/map_summary.py")["state"] == "planned"
    fe = [{"from": "server.py", "to": "sources/map_summary.py", "kind": "import"},
          {"from": "server.py", "to": "sources/changes.py", "kind": "import"}]
    got = m.edges(fe, [c], [b["label"] for b in boxes])
    touching = [(e["from"], e["to"], e["label"]) for e in got if "sources/map_summary.py" in (e["from"], e["to"])]
    assert touching == [want], "the import arrow and the claim merge into one; the claim's label wins"
    assert ("server", "sources", "calls") in [(e["from"], e["to"], e["label"]) for e in got]


def test_each_record_ref_lists_only_the_files_inside_the_box():
    r = record(files=("sources/map_model.py", "sources/changes.py", "server.py"))
    boxes = m.modules("cc", [claim()], [], [r], [], NOW)
    assert box(boxes, "sources/map")["records"][0]["files"] == ["sources/map_model.py"]
    assert box(boxes, "sources")["records"][0]["files"] == ["sources/changes.py"]


# ── EST-296 review r1, H2: the record file's mtime decides nothing ─────────
def test_reviewing_an_old_ticket_does_not_take_the_box_from_newer_work():
    """Codex r1 H2: the Reviewed button rewrites an old record (its mtime is
    now), without new proof. The newer claim must keep the box."""
    old = record(ticket="EST-100", files=("sources/map_model.py",), date="2026-11-10",
                 mtime=NOW - 1, proof=["p.png"], verdict="pass", proof_time=NOW - 9 * 86400)
    new = claim(ticket="EST-296", at=NOW - 600)
    b = box(m.modules("cc", [new], [touch(ts=NOW - 30)], [old], [], NOW), "sources/map")
    assert b["ticket"] == "EST-296" and b["state"] == "planned"
    assert b["tickets"] == ["EST-100", "EST-296"]


def test_rewriting_a_record_without_new_proof_keeps_the_edited_warning():
    """An edit after the proof stays flagged when the record file is rewritten
    later (review_state flipped), because the proof did not change."""
    r = record(mtime=NOW - 1, proof=["p.png"], verdict="pass", proof_time=NOW - 500)
    b = box(m.modules("cc", [claim(at=NOW - 900)], [touch(ts=NOW - 100)], [r], [], NOW), "sources/map")
    assert b["state"] == "tested" and b["edited_after_proof"] is True
    fresh = record(mtime=NOW - 1, proof=["p.png"], verdict="pass", proof_time=NOW - 50)
    b = box(m.modules("cc", [claim(at=NOW - 900)], [touch(ts=NOW - 100)], [fresh], [], NOW), "sources/map")
    assert b["edited_after_proof"] is False, "new proof covers the edit"


def test_two_records_on_one_day_order_by_ticket_number_not_mtime():
    a = record(ticket="EST-99", files=("sources/x.py",), mtime=NOW - 1)
    b = record(ticket="EST-100", files=("sources/x.py",), mtime=NOW - 9000)
    got = box(m.modules("cc", [], [], [a, b], [], NOW), "sources")
    assert got["ticket"] == "EST-100"


# ── plans and boxes (EST-312) ─────────────────────────────
def test_a_plan_step_names_its_boxes_and_a_box_names_its_plans():
    boxes = [{"label": "server"}, {"label": "sources"}, {"label": "sources/map"}, {"label": "static"}]
    plans = [{"ticket": "EST-9", "title": "Nine", "steps": [
        {"id": "read", "n": 1, "title": "Read", "files": ["server.py", "sources/map_model.py"]},
        {"id": "draw", "n": 2, "title": "Draw", "files": ["static"]},
        {"id": "talk", "n": None, "title": "Talk", "files": []}]},
        {"ticket": "EST-3", "title": "Three", "steps": [{"id": "s", "n": 1, "title": "S", "files": ["sources/"]}]}]
    m.link_plans(boxes, plans, [claim(module="sources/map")])
    steps = {s["id"]: s["modules"] for s in plans[0]["steps"]}
    assert steps == {"read": ["server", "sources/map"], "draw": ["static"], "talk": []}
    assert plans[1]["steps"][0]["modules"] == ["sources", "sources/map"], "a listed folder touches every box inside it"
    by = {b["label"]: b["plans"] for b in boxes}
    assert by["server"] == [{"ticket": "EST-9", "title": "Nine", "steps": [{"id": "read", "n": 1, "title": "Read"}]}]
    assert [p["ticket"] for p in by["sources/map"]] == ["EST-9", "EST-3"]
    assert by["static"][0]["steps"] == [{"id": "draw", "n": 2, "title": "Draw"}]


def test_a_listed_folder_does_not_link_a_module_that_shares_its_first_name():
    """Codex review round 2, MEDIUM 3: a step listing lib.v2/ also lit the box lib (from lib.py)."""
    boxes = [{"label": "lib"}, {"label": "lib.v2/api"}]
    plans = [{"ticket": "EST-9", "steps": [{"id": "s", "n": 1, "title": "S", "files": ["lib.v2/"]}]}]
    m.link_plans(boxes, plans, [claim(module="lib.v2/api")])
    assert plans[0]["steps"][0]["modules"] == ["lib.v2/api"]
