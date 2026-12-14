"""CodeMap live map (EST-296): the map in numbers.

summary(snap) takes what /api/map returns (map_stream.snapshot) and counts
the boxes: how many sit at each step of the ladder, how many were edited
after their proof, and how many pulse now. GET /api/map/summary serves it,
so a script or another agent can ask "how far along is this project"
without drawing the map.

It imports nothing on purpose: the server hands it the snapshot, so on the
map this box has one arrow, from the server.
"""

# the state ladder, the same as map_model.STATES (a test keeps the two equal)
STATES = ("planned", "built", "tested", "done")


def summary(snap):
    """Counts for one /api/map snapshot. A box with no state (drawn from the
    import scan only, no ticket) counts as scan_only."""
    boxes = snap.get("modules") or []
    states = {s: 0 for s in STATES}
    scan_only = 0
    for b in boxes:
        if b.get("state") in states:
            states[b["state"]] += 1
        else:
            scan_only += 1
    out = {
        "ok": bool(snap.get("ok", True)),
        "project": snap.get("project", ""),
        "seq": snap.get("seq", 0),
        "boxes": len(boxes),
        "states": states,
        "scan_only": scan_only,
        "edited_after_proof": sum(1 for b in boxes if b.get("edited_after_proof")),
        "pulsing": sum(1 for b in boxes if b.get("pulse")),
    }
    if snap.get("error"):
        out["error"] = snap["error"]
    return out
