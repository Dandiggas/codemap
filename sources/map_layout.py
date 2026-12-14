"""CodeMap live map (EST-296): where each box sits, and why it never moves.

No force layout and no dagre: those re-place every box on each change. Here a
box gets a slot (lane, row) the first time it is seen, and keeps it for ever.

1. Lanes are columns of the data flow, read left to right (EST-312). A box
   that nothing calls starts in column 0. A box sits one column to the right
   of the furthest box that calls it (flow_depths). The column is worked out
   once, from the arrows on the map when the box is first seen.
2. Inside a column, a new box takes the next free row. New boxes that arrive
   together are ordered by the rows of the boxes they are linked to, so their
   arrows cross less.
3. Pixel position = (lane * LANE_W + X0, row * ROW_H + Y0), unless the developer
   dragged the box: then the slot's x, y win.

A layout written before the flow columns (schema 1: one lane per feature) is
re-placed once. Boxes the developer dragged keep their x, y (a drag of a box that is
not on the map that day waits in layout["kept"]).

Slots live in $CODEMAP_HOME/map/<project>/layout.json, shared by every
browser. Only assign(), assign_plan() and drag() write it, under one lock.

Plan steps (EST-296 plan-first) have their own grid, under layout["plans"]
[ticket][step id]: main steps take columns 0, 1, 2 ... in n order on row 0;
a side step takes its parent's column and the next free row below. The plan
file is the developer's, so a drag is stored here, never in the plan. place() and the
module lanes never see a plan slot.
"""
import math
import fcntl
import os
import threading
from contextlib import contextmanager

from sources import map_store

LANE_W, ROW_H, X0, Y0 = 340, 120, 40, 90      # static/map.html draws a 232 x 76 box in each slot
FLOW_SCHEMA = 2
PLAN_COL_W, PLAN_ROW_H, TITLE_H = 410, 420, 90     # 300 box + 110 gap for the hop label
MAX_COORD = 100_000
_LOCK = threading.Lock()


class LayoutError(ValueError):
    pass


@contextmanager
def _layout_lock(project, env):
    """One transaction across threads and dashboard processes sharing the estate."""
    with _LOCK:
        path = map_store.layout_path(project, env).with_suffix(".lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = map_store.open_regular(path, os.O_WRONLY | os.O_CREAT)   # never a pipe or link
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
        finally:
            os.close(lock)


def lane_title(index):
    """The heading of column `index`: its number, and how to read it."""
    return f"{index + 1:02d} · " + ("starts here" if index == 0 else "called from the left")


def flow_depths(names, edges):
    """{name: column}. A box nothing calls is column 0; any other box is one
    column right of the furthest box that calls it (longest path). An arrow
    that closes a loop is ignored, so a cycle cannot push boxes right for
    ever. Names and arrows are walked in sorted order: same input, same answer."""
    names = sorted(set(names))
    known = set(names)
    out = {n: [] for n in names}
    for e in sorted(edges, key=lambda e: (e["from"], e["to"])):
        a, b = e["from"], e["to"]
        if a != b and a in known and b in known and b not in out[a]:
            out[a].append(b)
    forward, state = {n: [] for n in names}, {}      # state: 1 on the walk's path, 2 finished
    for root in names:
        if root in state:
            continue
        state[root] = 1
        stack = [(root, iter(out[root]))]
        while stack:
            node, rest = stack[-1]
            nxt = next(rest, None)
            if nxt is None:
                state[node] = 2
                stack.pop()
            elif state.get(nxt) == 1:
                continue                                  # closes a loop: not a flow arrow
            else:
                forward[node].append(nxt)
                if nxt not in state:
                    state[nxt] = 1
                    stack.append((nxt, iter(out[nxt])))
    callers = {n: 0 for n in names}
    for n in names:
        for m in forward[n]:
            callers[m] += 1
    depth = {n: 0 for n in names}
    ready = [n for n in names if not callers[n]]
    while ready:
        n = ready.pop(0)
        for m in forward[n]:
            depth[m] = max(depth[m], depth[n] + 1)
            callers[m] -= 1
            if not callers[m]:
                ready.append(m)
    return depth


def _free_row(slots, lane):
    used = {s.get("row") for s in slots.values() if s.get("lane") == lane}
    row = 0
    while row in used:
        row += 1
    return row


def place(layout, module, lane):
    """(slot, changed). The existing slot if the module has one; otherwise the
    next free row in column `lane`."""
    slots = layout["slots"]
    if module in slots:
        return slots[module], False
    slot = {"lane": lane, "row": _free_row(slots, lane), "x": None, "y": None}
    slots[module] = slot
    return slot, True


def _migrate(layout):
    """A schema 1 layout had one lane per feature. Drop those slots so every
    box is placed again by the flow. A box the developer dragged keeps its x, y: they
    wait in layout["kept"] until that box is on the map again (it may be
    absent from this snapshot, for example a box of an idle worktree)."""
    if layout.get("schema") == FLOW_SCHEMA:
        return False
    kept = {m: [s["x"], s["y"]] for m, s in layout["slots"].items()
            if isinstance(m, str) and _is_number(s.get("x")) and _is_number(s.get("y"))}
    layout["slots"], layout["lanes"], layout["schema"] = {}, [], FLOW_SCHEMA
    if kept:
        layout["kept"] = kept
    return True


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _kept_drags(layout):
    """layout["kept"] as {module: [x, y]}; anything malformed is dropped."""
    raw = layout.get("kept")
    if not isinstance(raw, dict):
        return {}
    return {m: xy for m, xy in raw.items()
            if isinstance(m, str) and isinstance(xy, list) and len(xy) == 2 and all(_is_number(v) for v in xy)}


def _place_new(layout, new, names, edges):
    """Give each new box its column and row. Columns left to right. A new box
    never lands left of a caller that is already placed: a placed box keeps
    its saved column even when today's arrows would put it elsewhere, so the
    new box goes one column right of it. Inside a column, new boxes are
    ordered by the mean row of the placed boxes each is linked to (unlinked
    ones last), then by name. One pass over the arrows, one sort."""
    slots = layout["slots"]
    depth = flow_depths(names, edges)
    callers, linked = {n: [] for n in new}, {n: [] for n in new}
    for e in edges:
        a, b = e["from"], e["to"]
        if a == b or a not in depth or b not in depth:
            continue
        if b in callers and depth[a] < depth[b]:          # a flow arrow, not one that closes a loop
            callers[b].append(a)
        if a in linked:
            linked[a].append(b)
        if b in linked:
            linked[b].append(a)
    column = {}
    for label in sorted(new, key=lambda n: (depth[n], n)):
        placed = [slots[c]["lane"] if c in slots else column[c] for c in callers[label] if c in slots or c in column]
        column[label] = max([depth[label]] + [lane + 1 for lane in placed])

    def mean_row(label):
        rows = [slots[o]["row"] for o in linked[label] if o in slots]
        return (0, sum(rows) / len(rows)) if rows else (1, 0)

    for lane in sorted(set(column.values())):
        for label in sorted((n for n in new if column[n] == lane), key=lambda n: (mean_row(n), n)):
            place(layout, label, lane)


def position(slot):
    """Pixel (x, y) of a slot's top-left corner."""
    if isinstance(slot.get("x"), (int, float)) and isinstance(slot.get("y"), (int, float)):
        return slot["x"], slot["y"]
    return slot["lane"] * LANE_W + X0, slot["row"] * ROW_H + Y0


def assign(project, boxes, env=os.environ, edges=()):
    """Give every box its slot and pixel position (in place). A box seen for
    the first time takes its column from the arrows (_place_new). Writes
    layout.json only when the layout changed. Returns the column titles,
    left to right."""
    edges = list(edges)
    with _layout_lock(project, env):
        layout = map_store.read_layout(project, env)
        changed = _migrate(layout) and bool(layout.get("kept") or boxes)
        slots = layout["slots"]
        new = [b["label"] for b in boxes if b["label"] not in slots]
        if new:
            _place_new(layout, new, [b["label"] for b in boxes], edges)
            kept = _kept_drags(layout)
            for label in new:
                if label in kept:                 # dragged before the flow columns: back where the developer put it
                    slots[label]["x"], slots[label]["y"] = kept.pop(label)
            if "kept" in layout:
                if kept:
                    layout["kept"] = kept
                else:
                    del layout["kept"]
            changed = True
        columns = max((s["lane"] for s in slots.values()), default=-1) + 1
        if len(layout["lanes"]) != columns:
            layout["lanes"] = [lane_title(i) for i in range(columns)]
            changed = True
        for b in boxes:
            slot = slots[b["label"]]
            x, y = position(slot)
            b["slot"] = {"lane": slot["lane"], "row": slot["row"]}
            b["x"], b["y"] = x, y
            b["dragged"] = slot.get("x") is not None
        if changed:
            map_store.write_layout(project, layout, env)
        return list(layout["lanes"])


def _check_xy(x, y):
    for v in (x, y):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > MAX_COORD:
            raise LayoutError("x and y must be numbers on the canvas")


def drag(project, module, x, y, env=os.environ):
    """Store a dragged module position. The module must already have a slot.
    Any module name works, including one that begins with plan/: a step
    drag goes through drag_step, never through a name (review r3 on
    plan-first, MEDIUM 4)."""
    _check_xy(x, y)
    with _layout_lock(project, env):
        layout = map_store.read_layout(project, env)
        slot = layout["slots"].get(module)
        if slot is None:
            raise LayoutError(f"{module} is not on the map")
        slot["x"], slot["y"] = round(x), round(y)
        map_store.write_layout(project, layout, env)
        return dict(slot)


# ── plan steps ────────────────────────────────────────────
def drag_step(project, ticket, step, x, y, env=os.environ):
    """Store a dragged plan step position. The step must already have a slot."""
    _check_xy(x, y)
    if not (isinstance(ticket, str) and ticket and isinstance(step, str) and step):
        raise LayoutError("a step drag needs a plan ticket and a step id")
    with _layout_lock(project, env):
        layout = map_store.read_layout(project, env)
        slot = layout.get("plans", {}).get(ticket, {}).get(step)
        if slot is None:
            raise LayoutError(f"step {step} of {ticket} is not on the map")
        slot["x"], slot["y"] = round(x), round(y)
        map_store.write_layout(project, layout, env)
        return dict(slot)


def plan_grid(plan):
    """{step id: (col, row)}: main steps in n order on row 0, each side step in
    its parent's column on the next free row, in file order."""
    grid = {}
    main = sorted((s for s in plan["steps"] if s["n"] is not None), key=lambda s: (s["n"], s["id"]))
    for col, s in enumerate(main):
        grid[s["id"]] = (col, 0)
    used = {}
    for s in plan["steps"]:
        if s["n"] is None and s.get("under") in grid:
            col = grid[s["under"]][0]
            used[col] = used.get(col, 0) + 1
            grid[s["id"]] = (col, used[col])
    return grid


def plan_position(col, row):
    return col * PLAN_COL_W + X0, row * PLAN_ROW_H + Y0 + TITLE_H


def plan_extras(plan, grid):
    """Where the legend and THE CHANGES go (product call 12): the legend takes
    row 1, column 0, unless a side step sits under main step 1 or 2 (columns 0
    and 1); then it goes under the grid, left of THE CHANGES."""
    last = max((row for _, row in grid.values()), default=0)
    crowded = any(row > 0 and col in (0, 1) for col, row in grid.values())
    if crowded:
        y = Y0 + TITLE_H + (last + 1) * PLAN_ROW_H
        return {"legend": {"where": "below", "x": X0, "y": y}, "changes": {"x": X0 + PLAN_COL_W, "y": y}}
    lx, ly = plan_position(0, 1)
    y = Y0 + TITLE_H + (max(last, 1) + 1) * PLAN_ROW_H
    return {"legend": {"where": "grid", "x": lx, "y": ly}, "changes": {"x": X0, "y": y}}


def assign_plan(project, plan, env=os.environ):
    """Give every step of one plan its col, row and pixel position (in place),
    keeping the developer's drags. A step's col and row follow the plan; only x and y
    are his. Writes layout.json only when a slot was made or moved.
    Returns plan_extras (legend and changes list positions)."""
    grid = plan_grid(plan)
    with _layout_lock(project, env):
        layout = map_store.read_layout(project, env)
        slots = layout.setdefault("plans", {}).setdefault(plan["ticket"], {})
        changed = False
        for s in plan["steps"]:
            col, row = grid.get(s["id"], (0, 0))
            slot = slots.get(s["id"])
            if slot is None or slot.get("col") != col or slot.get("row") != row:
                slot = {"col": col, "row": row, "x": (slot or {}).get("x"), "y": (slot or {}).get("y")}
                slots[s["id"]] = slot
                changed = True
            dragged = all(isinstance(slot.get(k), (int, float)) and not isinstance(slot.get(k), bool) for k in ("x", "y"))
            s["col"], s["row"], s["dragged"] = col, row, dragged
            s["x"], s["y"] = (slot["x"], slot["y"]) if dragged else plan_position(col, row)
        if changed:
            map_store.write_layout(project, layout, env)
    return plan_extras(plan, grid)
