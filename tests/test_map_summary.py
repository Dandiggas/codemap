"""CodeMap live map (EST-296): the map in numbers (sources/map_summary.py)."""
from sources import map_model, map_summary


def mod(label, state=None, edited=False, pulse=False):
    return {"label": label, "state": state, "edited_after_proof": edited, "pulse": pulse}


def test_counts_boxes_per_state_and_flags():
    snap = {"ok": True, "project": "cc", "seq": 42, "modules": [
        mod("a", "planned", pulse=True), mod("b", "planned"), mod("c", "built", edited=True, pulse=True),
        mod("d", "tested"), mod("e", "done", edited=True), mod("server"), mod("static")]}
    assert map_summary.summary(snap) == {
        "ok": True, "project": "cc", "seq": 42, "boxes": 7,
        "states": {"planned": 2, "built": 1, "tested": 1, "done": 1},
        "scan_only": 2, "edited_after_proof": 2, "pulsing": 2,
    }


def test_empty_map_counts_zero():
    got = map_summary.summary({"ok": True, "project": "", "modules": [], "seq": 0})
    assert got["boxes"] == 0 and got["states"] == {"planned": 0, "built": 0, "tested": 0, "done": 0}
    assert got["scan_only"] == got["edited_after_proof"] == got["pulsing"] == 0


def test_a_failed_snapshot_stays_failed():
    got = map_summary.summary({"ok": False, "error": "boom", "modules": []})
    assert got["ok"] is False and got["error"] == "boom" and got["boxes"] == 0


def test_an_unknown_state_counts_as_scan_only_not_a_crash():
    got = map_summary.summary({"ok": True, "modules": [mod("x", "weird")]})
    assert got["scan_only"] == 1 and sum(got["states"].values()) == 0


def test_the_ladder_matches_the_model():
    # map_summary keeps its own copy so it imports nothing (one arrow on the map);
    # this catches the copy drifting from the model's ladder
    assert map_summary.STATES == map_model.STATES
