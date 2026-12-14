"""CodeMap plan-first (EST-296): a plan to an Excalidraw drawing, and back.

to_excalidraw(plan) draws the plan the way the developer draws a change: numbered step
boxes left to right, side steps below, a white payload box inside each step,
an orange badge on what changes, one labelled arrow per hop, the legend and
THE CHANGES list. The layout is the Map page's (map_layout.assign_plan's
grid), and every element has a stable id (step:<id>, hop:<from>:<to>, ...).

from_excalidraw(scene) reads a drawing back into plan fields. It takes the
stable ids first (a round trip), then the developer's conventions, so his own hand
drawings read too:
  - a step is a rectangle with bound text; "3. Title" is main step 3, a
    first line with no number is a side step under the main step above it
  - the payload is a rectangle inside a step, with mono text or a white fill
  - a badge is an ellipse with a number near a step's top-right corner
  - the note is free text inside a step, below its payload
  - the step's fill colour is where it runs, matched to the legend (a
    generated box also names its run, so two runs may share a colour)
  - a hop is an arrow bound to two steps; its label is its bound text
  - THE CHANGES: under that heading, a numbered ellipse and the text to its
    right ("... Who benefits: ...")
Anything it cannot place is returned in unplaced, never guessed.

"""
import random
import re

from sources import map_layout, map_plan

ORANGE, INK, GREY, GREEN, PAYLOAD_STROKE = "#e8590c", "#1e1e1e", "#757575", "#2b8a3e", "#999999"
HAND, SANS, MONO = 5, 2, 3                      # Excalidraw font families
BOX_W = 300
ID_STEP = re.compile(r"^step:([a-z0-9][a-z0-9-]{0,40})$")
# a legend swatch: legend:run:<id> since review r4 (LOW 1), so a run named
# title or note never takes the heading's id; legend:<id> from older drawings
ID_RUN = re.compile(r"^legend:(?:run:)?([a-z0-9][a-z0-9-]{0,40})$")
ID_BADGE = re.compile(r"^step:[a-z0-9][a-z0-9-]{0,40}:badge$")
DEFAULT_RUN = {"id": "code", "label": "the code", "colour": "grey"}   # a drawing with no legend
RUN_KEY = "codemap_run"                         # customData on a generated step box: its run id


# ── shared measures (the page's wrap rules) ───────────────
def wrap(text, chars):
    out = []
    for raw in str(text or "").split("\n"):
        if len(raw) <= chars:                    # a line that fits keeps its indentation
            out.append(raw)
            continue
        line = ""
        for word in raw.split(" "):
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= chars:
                line += " " + word
            else:
                out.append(line)
                line = word
            while len(line) > chars:
                out.append(line[:chars])
                line = line[chars:]
        out.append(line)
    return out


def _note(step):
    return step.get("note") or ("" if step["changes"] else "Unchanged.")


def _parts(step):
    """Heights of a step's rows: (head text, payload box, note)."""
    head = len(wrap(_head_text(step), 34)) * 20 + 8
    payload = (len(step.get("payload", "").split("\n")) * 14 + 16) if step.get("payload") else 0
    note = len(wrap(_note(step), 40)) * 15 if _note(step) else 0
    return head, payload, note


def _height(step):
    head, payload, note = _parts(step)
    return 12 + head + (payload + 10 if payload else 0) + note + 18


def _head_text(step):
    title = (f"{step['n']}. " if step["n"] is not None else "") + step["title"]
    return title + ("\n" + step["does"] if step.get("does") else "")


# ── plan -> scene ─────────────────────────────────────────
class _Scene:
    def __init__(self):
        self.elements = []
        self._rand = random.Random(7)

    def base(self, **over):
        el = {"angle": 0, "strokeColor": INK, "backgroundColor": "transparent", "fillStyle": "solid",
              "strokeWidth": 1, "strokeStyle": "solid", "roughness": 1, "opacity": 100, "groupIds": [],
              "frameId": None, "index": None, "roundness": None, "seed": self._rand.randrange(1, 2**31),
              "version": 1, "versionNonce": 1, "isDeleted": False, "boundElements": None, "updated": 1,
              "link": None, "locked": False}
        el.update(over)
        self.elements.append(el)
        return el

    def text(self, id, text, x, y, size, family=SANS, colour=INK, container=None, align="left", valign="top",
             width=None, groups=(), wrap_at=None):
        """wrap_at: a free text kept inside a fixed width (Excalidraw wraps it
        on screen; autoResize off), sized by the page's wrap rule."""
        per_char = size * (0.6 if family == MONO else 0.55)
        if not wrap_at and container is not None and width:
            wrap_at = max(8, int(width / per_char))       # bound text: Excalidraw stores it wrapped
        lines = wrap(text, wrap_at) if wrap_at else text.split("\n")
        w = width or max(len(l) for l in lines) * per_char + 4
        # text holds the lines as drawn, originalText what was written (Excalidraw's own convention)
        el = self.base(id=id, type="text", x=x, y=y, width=w, height=len(lines) * size * 1.25, text="\n".join(lines),
                       originalText=text, fontSize=size, fontFamily=family, textAlign=align, verticalAlign=valign,
                       containerId=container["id"] if container else None, autoResize=container is None and not wrap_at,
                       lineHeight=1.25, strokeColor=colour, groupIds=list(groups))
        if container is not None:
            container.setdefault("boundElements", None)
            container["boundElements"] = (container["boundElements"] or []) + [{"type": "text", "id": id}]
        return el

    def shape(self, kind, id, x, y, w, h, fill="transparent", stroke=INK, width=1, groups=(), round_=True):
        return self.base(id=id, type=kind, x=x, y=y, width=w, height=h, backgroundColor=fill, strokeColor=stroke,
                         strokeWidth=width, groupIds=list(groups), roundness={"type": 3} if round_ else None,
                         boundElements=[])


def to_excalidraw(plan):
    """An Excalidraw scene of the plan (a dict ready for json.dump)."""
    sc = _Scene()
    grid = map_layout.plan_grid(plan)
    extras = map_layout.plan_extras(plan, grid)
    runs = {r["id"]: r for r in plan["legend"]["runs"]}
    steps = {s["id"]: s for s in plan["steps"]}
    pos = {sid: map_layout.plan_position(*grid.get(sid, (0, 0))) for sid in steps}
    heights = {sid: _height(s) for sid, s in steps.items()}
    top = max((heights[sid] for sid in steps if grid.get(sid, (0, 0))[1] == 0), default=0)
    for sid in steps:
        if grid.get(sid, (0, 0))[1] == 0:
            heights[sid] = top
    first_y = min((y for _, y in pos.values()), default=map_layout.Y0 + map_layout.TITLE_H)

    sc.text("title", plan["title"], map_layout.X0, first_y - 90, 28, HAND)
    if plan.get("subtitle"):
        sc.text("subtitle", plan["subtitle"], map_layout.X0, first_y - 46, 16, SANS, GREY)

    rects = {}
    for s in plan["steps"]:
        x, y = pos[s["id"]]
        h, g = heights[s["id"]], [f"g:{s['id']}"]
        changed = bool(s["changes"])
        rect = sc.shape("rectangle", f"step:{s['id']}", x, y, BOX_W, h, map_plan.fill(runs[s["runs"]]["colour"]),
                        ORANGE if changed else INK, 2 if changed else 1, g)
        rect["customData"] = {RUN_KEY: s["runs"]}     # two runs may share a colour (review r2 on plan-first)
        rects[s["id"]] = rect
        head, payload, note = _parts(s)
        sc.text(f"step:{s['id']}:text", _head_text(s), x + 12, y + 12, 15, HAND, container=rect, width=BOX_W - 24,
                groups=g, wrap_at=34)
        cy = y + 12 + head
        if payload:
            pr = sc.shape("rectangle", f"step:{s['id']}:payload", x + 12, cy, BOX_W - 24, payload, "#ffffff",
                          PAYLOAD_STROKE, 1, g)
            sc.text(f"step:{s['id']}:payload:text", s["payload"], x + 20, cy + 8, 11, MONO, container=pr,
                    width=BOX_W - 40, groups=g, wrap_at=200)     # a payload keeps its own lines
            cy += payload + 10
        if note:
            sc.text(f"step:{s['id']}:note", _note(s), x + 14, cy, 12, SANS, GREEN if s.get("note") else GREY,
                    width=BOX_W - 28, groups=g, wrap_at=40)
        if changed:
            b = sc.shape("ellipse", f"step:{s['id']}:badge", x + BOX_W - 20, y - 12, 32, 32, ORANGE, ORANGE, 1, g)
            sc.text(f"step:{s['id']}:badge:text", ", ".join(map(str, s["changes"])), x + BOX_W - 14, y - 4, 14, SANS,
                    "#ffffff", container=b, align="center", valign="middle", width=20, groups=g)

    for hop in plan["hops"]:
        a, b = rects[hop["from"]], rects[hop["to"]]
        sa, sb = steps[hop["from"]], steps[hop["to"]]
        if sa.get("under") == sb["id"] or sb.get("under") == sa["id"]:
            down = a["y"] < b["y"]
            x0, x1 = a["x"] + BOX_W / 2, b["x"] + BOX_W / 2
            y0 = a["y"] + a["height"] + 6 if down else a["y"] - 6
            y1 = b["y"] - 6 if down else b["y"] + b["height"] + 6
        elif a["y"] == b["y"] and a["x"] + BOX_W <= b["x"]:
            x0, y0, x1, y1 = a["x"] + BOX_W + 6, a["y"] + 52, b["x"] - 6, b["y"] + 52
        else:
            x0, y0 = a["x"] + BOX_W / 2, a["y"] + a["height"] / 2
            x1, y1 = b["x"] + BOX_W / 2, b["y"] + b["height"] / 2
        hid = f"hop:{hop['from']}:{hop['to']}"
        arrow = sc.base(id=hid, type="arrow", x=x0, y=y0, width=abs(x1 - x0), height=abs(y1 - y0),
                        points=[[0, 0], [x1 - x0, y1 - y0]], roundness={"type": 2}, strokeWidth=1,
                        startBinding={"elementId": a["id"], "focus": 0, "gap": 6},
                        endBinding={"elementId": b["id"], "focus": 0, "gap": 6},
                        startArrowhead=None, endArrowhead="arrow", elbowed=False, lastCommittedPoint=None,
                        boundElements=[])
        w = max(40, len(hop["label"]) * 7.5)
        sc.text(f"{hid}:label", hop["label"], (x0 + x1) / 2 - w / 2, (y0 + y1) / 2 - 9, 13, HAND, container=arrow,
                align="center", valign="middle", width=w)
        for r in (a, b):
            r["boundElements"].append({"type": "arrow", "id": hid})

    lx, ly = extras["legend"]["x"], extras["legend"]["y"]
    sc.text("legend:title", plan["legend"].get("title") or "Colour = where it runs", lx, ly, 16, HAND)
    for i, r in enumerate(plan["legend"]["runs"]):
        ry = ly + 34 + i * 32
        sc.shape("rectangle", f"legend:run:{r['id']}", lx, ry, 26, 20, map_plan.fill(r["colour"]), INK, 1)
        sc.text(f"legend:run:{r['id']}:label", r["label"], lx + 38, ry + 1, 14, SANS)
    if plan["legend"].get("note"):
        sc.text("legend:note", plan["legend"]["note"], lx, ly + 34 + len(plan["legend"]["runs"]) * 32 + 8, 12, SANS, GREY)

    cx, cy = extras["changes"]["x"], extras["changes"]["y"]
    sc.text("changes:title", "THE CHANGES", cx, cy, 20, HAND)
    for i, c in enumerate(plan["changes"]):
        y = cy + 40 + i * 32
        e = sc.shape("ellipse", f"change:{c['n']}", cx, y, 26, 26, ORANGE, ORANGE, 1)
        sc.text(f"change:{c['n']}:num", str(c["n"]), cx + 6, y + 4, 14, SANS, "#ffffff", container=e,
                align="center", valign="middle", width=14)
        body = c["text"] + (f" Who benefits: {c['benefit']}" if c.get("benefit") else "")
        sc.text(f"change:{c['n']}:text", body, cx + 38, y + 4, 15, SANS)
    if plan.get("sources"):
        sc.text("sources", "Sources: " + plan["sources"], cx, cy + 40 + len(plan["changes"]) * 32 + 14, 12, SANS, GREY)

    return {"type": "excalidraw", "version": 2, "source": "codemap sources/map_plan_draw.py",
            "elements": sc.elements, "appState": {"viewBackgroundColor": "#ffffff", "gridSize": 20}, "files": {}}


# ── scene -> plan ─────────────────────────────────────────
def _rgb(hexcolour):
    h = str(hexcolour or "").lower().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def colour_name(fill):
    """The legend colour nearest to a fill (RGB distance), or None for no fill."""
    rgb = _rgb(fill)
    if rgb is None:
        return None
    return min(map_plan.FILLS, key=lambda n: sum((a - b) ** 2 for a, b in zip(rgb, _rgb(map_plan.FILLS[n]))))


def _distance(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b))


def display_colours(fills):
    """[legend colour] for swatch fills in legend order. Each fill gets its
    nearest legend colour that no earlier, different fill took, so two
    swatches the developer told apart stay apart on the page (pale teal next to grey
    becomes green, not a second grey). The same fill gets the same colour."""
    out, taken = [], {}
    for fill in fills:
        rgb = _rgb(fill)
        if rgb is None:
            out.append("grey")
            continue
        key = rgb
        if key in taken:
            out.append(taken[key])
            continue
        used = set(taken.values())
        ranked = sorted(map_plan.FILLS, key=lambda n: _distance(rgb, _rgb(map_plan.FILLS[n])))
        pick = next((n for n in ranked if n not in used), ranked[0])
        taken[key] = pick
        out.append(pick)
    return out


def _nearest_run(fill, runs):
    """The run whose swatch fill is the step's own fill, else the nearest
    swatch by RGB distance, compared on the developer's original colours (review r1
    on plan-first: matching after the display mapping lost his teal)."""
    rgb = _rgb(fill)
    have = [(r, _rgb(r["_fill"])) for r in runs if _rgb(r["_fill"]) is not None]
    if rgb is None or not have:
        return runs[0]["id"] if runs else ""
    return min(have, key=lambda p: _distance(rgb, p[1]))[0]["id"]


def _step_run(rect, runs):
    """The run of one step box. A generated box names its run (customData),
    and that name wins while the box still has that run's swatch colour:
    two runs that share a colour stay apart. A box the developer drew by hand, or one
    he gave another run's colour, is matched by colour (_nearest_run)."""
    named = (rect.get("customData") or {}).get(RUN_KEY) if isinstance(rect.get("customData"), dict) else None
    run = next((r for r in runs if r["id"] == named), None)
    if run is not None and _rgb(run["_fill"]) is not None and _rgb(run["_fill"]) == _rgb(rect.get("backgroundColor")):
        return run["id"]
    return _nearest_run(rect.get("backgroundColor"), runs)


def _badge_of(rect, els, bound, used):
    """The change badge of one step box, or None. A generated box's badge
    has the stable id step:<id>:badge and is matched by that id wherever
    the developer moved it (review r3 on plan-first, MEDIUM 3). A hand-drawn badge (no
    such id, or one whose own box is gone) is a numbered ellipse within 24
    points of the box's top-right corner, as before."""
    def numbered(e):
        return e is not None and e.get("type") == "ellipse" and e["id"] in bound and e["id"] not in used \
            and _numbers(_text_of(bound[e["id"]])) is not None
    if ID_STEP.match(rect.get("id", "")):
        mine = next((e for e in els if e.get("id") == rect["id"] + ":badge"), None)
        if numbered(mine):
            return mine
    ids = {e.get("id") for e in els}

    def owned_elsewhere(e):                    # a generated badge whose own box is in the drawing
        i = e.get("id", "")
        return bool(ID_BADGE.match(i)) and i[:-len(":badge")] in ids
    cx, cy = rect["x"] + rect["width"], rect["y"]
    return next((e for e in els if numbered(e) and not owned_elsewhere(e)
                 and abs(e["x"] + e["width"] / 2 - cx) <= 24 and abs(e["y"] + e["height"] / 2 - cy) <= 24), None)


def _note_owned_elsewhere(t, by_id):
    """True for a generated note (step:<id>:note) whose own step box is in the drawing."""
    i = t.get("id", "")
    return i.endswith(":note") and bool(ID_STEP.match(i[:-len(":note")])) and i[:-len(":note")] in by_id


def _text_of(el):
    return (el.get("originalText") or el.get("text") or "").strip("\n")


def _inside(inner, outer):
    return (inner["x"] >= outer["x"] - 1 and inner["y"] >= outer["y"] - 1
            and inner["x"] + inner["width"] <= outer["x"] + outer["width"] + 1
            and inner["y"] + inner["height"] <= outer["y"] + outer["height"] + 1)


def _point_in(px, py, el):
    return el["x"] <= px <= el["x"] + el["width"] and el["y"] <= py <= el["y"] + el["height"]


def _numbers(text):
    parts = [p.strip() for p in str(text).split(",")]
    return [int(p) for p in parts] if parts and all(p.isdigit() for p in parts) else None


def from_excalidraw(scene):
    """(plan fields, unplaced). The fields are title, subtitle, legend, steps,
    hops, changes and sources; the caller adds ticket, written_at, source.
    unplaced lists {type, text, x, y} for each element nothing claimed."""
    els = [e for e in scene.get("elements") or [] if isinstance(e, dict) and not e.get("isDeleted")]
    by_id = {e.get("id"): e for e in els}
    bound = {}                                   # container id -> its text element
    for e in els:
        if e.get("type") == "text" and e.get("containerId") in by_id:
            bound[e["containerId"]] = e
    used = set()
    free_texts = [e for e in els if e.get("type") == "text" and not e.get("containerId")]

    def take(el):
        used.add(el["id"])
        if el["id"] in bound:
            used.add(bound[el["id"]]["id"])
        return el

    # legend: small swatches with a label to their right, under "Colour..."
    heading = next((t for t in free_texts if t.get("id") == "legend:title"), None) or \
        next((t for t in free_texts if _text_of(t).lower().startswith("colour")), None)
    runs, legend_note = [], ""
    swatches = []
    if heading:
        take(heading)

    def label_near(r):
        return min((t for t in free_texts if t["id"] not in used and t["x"] > r["x"] + r["width"] - 2
                    and abs((t["y"] + t["height"] / 2) - (r["y"] + r["height"] / 2)) < 16),
                   key=lambda t: t["x"], default=None)
    # a generated swatch (legend:run:<id>, or legend:<id> from older
    # drawings) and its label (<swatch id>:label) are matched by id wherever
    # the developer moved them (review r5 on plan-first, MEDIUM 3); a hand-drawn one
    # sits under the heading, with its label to its right
    for r in els:
        if r.get("type") == "rectangle" and ID_RUN.match(r.get("id", "")):
            label = next((t for t in free_texts if t.get("id") == r["id"] + ":label"), None) or label_near(r)
            if label is not None:
                swatches.append((r, label))
                used.update((r["id"], label["id"]))
    if heading:
        for r in els:
            if r.get("type") == "rectangle" and r["id"] not in used and r["width"] <= 40 and r["y"] > heading["y"] \
                    and abs(r["x"] - heading["x"]) < 60:
                label = label_near(r)
                if label is not None:
                    swatches.append((r, label))
                    used.update((r["id"], label["id"]))
    if swatches:
        swatches.sort(key=lambda p: p[0]["y"])
        taken_ids = {m.group(1) for m in (ID_RUN.match(r.get("id", "")) for r, _ in swatches) if m}
        for r, label in swatches:
            take(r)
            take(label)
            m = ID_RUN.match(r.get("id", ""))
            rid = m.group(1) if m else map_plan.slug(_text_of(label), taken_ids)
            taken_ids.add(rid)
            runs.append({"id": rid, "label": _text_of(label), "_fill": r.get("backgroundColor")})
        for run, colour in zip(runs, display_colours([r["_fill"] for r in runs])):
            run["colour"] = colour
        if swatches:
            last = swatches[-1][0]
            note = next((t for t in free_texts if t.get("id") == "legend:note"), None) or \
                next((t for t in sorted(free_texts, key=lambda t: t["y"]) if t["id"] not in used and heading
                      and abs(t["x"] - heading["x"]) < 20 and 0 < t["y"] - (last["y"] + last["height"]) < 60), None)
            if note is not None:
                legend_note = _text_of(take(note))

    # no legend in the drawing: one default run, made before the steps take
    # their runs, so every step names it (review r3 on plan-first, LOW 2)
    if not runs:
        runs = [dict(DEFAULT_RUN, _fill=None)]

    # steps: rectangles with bound text, not inside another one
    boxes = [e for e in els if e.get("type") == "rectangle" and e["id"] in bound and e["width"] > 40 and e["id"] not in used]
    # a generated payload box (step:<id>:payload) belongs to its step box by
    # id, wherever the developer moved it, so it never becomes a step of its own
    # (review r4 on plan-first, MEDIUM 2); a hand-drawn one is found by position
    by_box = {b["id"]: b for b in boxes}
    owned = {b["id"]: by_box[b["id"] + ":payload"] for b in boxes
             if ID_STEP.match(b["id"]) and b["id"] + ":payload" in by_box}
    claimed = {id(b) for b in owned.values()}
    boxes = [b for b in boxes if id(b) not in claimed]
    outer = [b for b in boxes if not any(o is not b and _inside(b, o) for o in boxes)]
    raw = []
    for r in outer:
        take(r)
        lines = _text_of(bound[r["id"]]).split("\n")
        m = re.match(r"^(\d+)\.\s+(.*)$", lines[0].strip())
        rest = []
        for l in lines[1:]:
            if not l.strip():
                break
            rest.append(l.strip())
        payload_el = owned.get(r["id"]) or next((b for b in boxes if b is not r and b["id"] not in used and _inside(b, r)
                           and (bound[b["id"]].get("fontFamily") == MONO or str(b.get("backgroundColor")).lower() in ("#ffffff", "#fff", "white"))), None)
        payload = ""
        floor = r["y"] + bound[r["id"]]["height"]
        if payload_el is not None:
            take(payload_el)
            payload = _text_of(bound[payload_el["id"]])
            floor = payload_el["y"] + payload_el["height"] - 1
        # a generated note (step:<id>:note) is its step's by id wherever the developer
        # moved the payload or the note (review r5 on plan-first, MEDIUM 2);
        # a hand-drawn one is free text inside the step, below its payload,
        # and never another step's generated note
        note_el = next((t for t in free_texts if t["id"] not in used and t.get("id") == r["id"] + ":note"), None) \
            if ID_STEP.match(r.get("id", "")) else None
        if note_el is None:
            note_el = next((t for t in sorted(free_texts, key=lambda t: t["y"]) if t["id"] not in used
                            and not _note_owned_elsewhere(t, by_id)
                            and _point_in(t["x"], t["y"], r) and t["y"] >= floor), None)   # its top-left: a note may run wide
        note = _text_of(take(note_el)) if note_el is not None else ""
        badge = _badge_of(r, els, bound, used)
        changes = _numbers(_text_of(bound[take(badge)["id"]])) if badge is not None else []
        mid = ID_STEP.match(r.get("id", ""))
        raw.append({"rect": r, "rid": mid.group(1) if mid else None,
                    "n": int(m.group(1)) if m else None, "title": (m.group(2) if m else lines[0]).strip(),
                    "does": " ".join(rest), "payload": payload, "note": "" if note == "Unchanged." else note,
                    "changes": changes, "fill": r.get("backgroundColor")})

    taken = set(x["rid"] for x in raw if x["rid"])
    for x in raw:
        if not x["rid"]:
            x["rid"] = map_plan.slug(x["title"], taken)
            taken.add(x["rid"])
    mains = [x for x in raw if x["n"] is not None]
    steps = []
    for x in raw:
        under = None
        if x["n"] is None:
            cx = x["rect"]["x"] + x["rect"]["width"] / 2
            parent = next((p for p in mains if p["rect"]["x"] <= cx <= p["rect"]["x"] + p["rect"]["width"]), None)
            under = parent["rid"] if parent else None
        run = _step_run(x["rect"], runs)
        steps.append({"id": x["rid"], "n": x["n"], "under": under, "title": x["title"], "does": x["does"],
                      "payload": x["payload"], "runs": run, "changes": x["changes"], "note": x["note"],
                      "files": [], "captured": None})
    steps.sort(key=lambda s: (s["n"] is None, s["n"] or 0))
    rect_step = {x["rect"]["id"]: x["rid"] for x in raw}

    # hops: arrows bound to two steps
    hops = []
    for a in els:
        if a.get("type") != "arrow":
            continue
        s = (a.get("startBinding") or {}).get("elementId")
        e = (a.get("endBinding") or {}).get("elementId")
        if s not in rect_step or e not in rect_step:
            continue
        take(a)
        if a["id"] in bound:
            label = _text_of(bound[a["id"]])
        else:
            pts = a.get("points") or [[0, 0], [a["width"], a["height"]]]
            mx, my = a["x"] + (pts[0][0] + pts[-1][0]) / 2, a["y"] + (pts[0][1] + pts[-1][1]) / 2
            near = min((t for t in free_texts if t["id"] not in used),
                       key=lambda t: abs(t["x"] + t["width"] / 2 - mx) + abs(t["y"] + t["height"] / 2 - my), default=None)
            label = ""
            if near is not None and abs(near["x"] + near["width"] / 2 - mx) <= 40 + near["width"] / 2 \
                    and abs(near["y"] + near["height"] / 2 - my) <= 40:
                label = _text_of(take(near))
        hops.append({"from": rect_step[s], "to": rect_step[e], "label": label or "→"})

    # THE CHANGES
    changes = []
    head = next((t for t in free_texts if _text_of(t).upper().startswith("THE CHANGES")), None)
    if head is not None:
        take(head)
        for e in sorted(els, key=lambda e: e.get("y", 0)):
            if e.get("type") != "ellipse" or e["id"] in used or e["id"] not in bound or e["y"] < head["y"]:
                continue
            nums = _numbers(_text_of(bound[e["id"]]))
            if not nums or len(nums) != 1:
                continue
            cy = e["y"] + e["height"] / 2
            row = min((t for t in free_texts if t["id"] not in used and t["x"] > e["x"]
                       and abs(t["y"] + t["height"] / 2 - cy) < 18), key=lambda t: t["x"], default=None)
            if row is None:
                continue
            take(e)
            body = _text_of(take(row)).replace("\n", " ")
            text, sep, benefit = body.partition("Who benefits:")
            changes.append({"n": nums[0], "text": text.strip(), "benefit": benefit.strip() if sep else ""})

    # title, subtitle, sources
    top = min((x["rect"]["y"] for x in raw), default=float("inf"))
    above = [t for t in free_texts if t["id"] not in used and t["y"] < top]
    title = next((t for t in above if t.get("id") == "title"), None) or \
        max(above, key=lambda t: (t.get("fontSize") or 0, -t["y"]), default=None)
    subtitle = None
    if title is not None:
        take(title)
        subtitle = next((t for t in above if t.get("id") == "subtitle" and t["id"] not in used), None) or \
            min((t for t in above if t["id"] not in used and t["y"] > title["y"]), key=lambda t: t["y"], default=None)
        if subtitle is not None:
            take(subtitle)
    src = next((t for t in free_texts if t["id"] not in used and _text_of(t).startswith("Sources:")), None)
    sources = _text_of(take(src))[len("Sources:"):].strip() if src is not None else ""

    unplaced = [{"type": e.get("type"), "text": _text_of(e) if e.get("type") == "text" else "",
                 "x": e.get("x", 0), "y": e.get("y", 0)}
                for e in els if e["id"] not in used and not (e.get("type") == "text" and e.get("containerId") in used)]
    runs = [{k: v for k, v in r.items() if k != "_fill"} for r in runs]
    fields = {"title": _text_of(title) if title is not None else "Untitled plan",
              "subtitle": _text_of(subtitle) if subtitle is not None else "",
              "legend": {"title": _text_of(heading) if heading is not None else "Colour = where it runs",
                         "runs": runs, "note": legend_note},
              "steps": steps, "hops": hops, "changes": changes, "sources": sources}
    return fields, unplaced
