#!/usr/bin/env python3
"""Write and edit a ticket's plan, the drawing the Map page lights up as the agent builds.

One plan per ticket: changes/plans/<TICKET>.json (schema/map-plan.schema.json).

    scripts/map-plan.py new --ticket EST-310 --from-md plan.md [--repo .]
        the first ```codemap-plan block in the planner's markdown
    scripts/map-plan.py new --ticket EST-310 --from-excalidraw drawing.excalidraw [--repo .]
        the developer's drawing, read by its conventions (sources/map_plan_draw.py); the
        drawing is copied next to the plan; anything it could not place is printed
    scripts/map-plan.py new --ticket EST-310 --title "..."      an empty skeleton
    scripts/map-plan.py check changes/plans/EST-310.json
    scripts/map-plan.py files changes/plans/EST-310.json <step-id> <path>...
        the agent's claim: the files this step owns, set before it codes
    scripts/map-plan.py captured changes/plans/EST-310.json <step-id> <proof-ref>
    scripts/map-plan.py draw changes/plans/EST-310.json [--png] [--force]
    scripts/map-plan.py drift changes/plans/EST-310.json <step-id> "<what the build did>" [--file <path>]
        the agent says a step went off the plan (the Map shows it off its outline)
    scripts/map-plan.py accept-drift changes/plans/EST-310.json <step-id>
        fold the drift into the step's note; the plan's version goes up by one

Every plan carries source.version (1, then +1 for each --force re-import or
accepted drift), source.committed_at and source.committed_by: the Map's
"Plan committed from Excalidraw · v3 · committed 22:04" chip.

A plan that fails the schema is reported and nothing is written (exit 2).
Warnings (a changed step with no files) go to stderr with exit 0.
"""
import argparse
import errno
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sources import map_model, map_plan  # noqa: E402

FENCE = re.compile(r"^```codemap-plan[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
EXPORT = Path(os.environ.get("CODEMAP_EXCALIDRAW_EXPORT", "excalidraw-export.cjs")).expanduser().resolve()


def fail(msg, errors=()):
    print(f"map-plan: {msg}", file=sys.stderr)
    for e in errors:
        print("  - " + e, file=sys.stderr)
    return 2


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def home_short(path):
    """A path with the home folder written as ~, so the plan file names no account."""
    p, home = str(Path(path).expanduser().resolve()), str(Path.home())
    return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p


def save(folder, name, plan, shown):
    """Validate, then write name in folder (a map_plan.PlanFolder). shown is
    the path as the developer typed it, for the messages. Returns the exit code."""
    errs = map_plan.check(plan)
    if not errs and name != f"{plan['ticket']}.json":
        errs = [f"the file name must be {plan['ticket']}.json"]
    if errs:
        return fail(f"invalid plan, nothing written to {shown}:", errs)
    blob = map_plan.encode(plan)      # the exact bytes, measured before the old plan is replaced
    if len(blob) > map_plan.MAX_PLAN_BYTES:
        return fail(f"the plan is {len(blob)} bytes; the map reads at most {map_plan.MAX_PLAN_BYTES}; "
                    f"nothing written to {shown}")
    folder.write(name, blob)
    for w in map_plan.warnings(plan):
        print("warning: " + w, file=sys.stderr)
    return 0


def open_folder(path, create=False):
    """(folder, name, exit code) for a plan path; the code is 2 with a
    message when a folder on the way is a link or cannot be opened."""
    try:
        folder, name = map_plan.folder_of(path, create=create)
    except OSError as e:
        why = "is a link" if e.errno == errno.ELOOP else (e.strerror or str(e))
        return None, None, fail(f"cannot write {path}: a folder on the way {why}; "
                                f"plans are written only inside the checkout, never through a link")
    return folder, Path(path).name, 0


def skeleton(ticket, title):
    return {"schema": 1, "ticket": ticket, "title": title or ticket, "subtitle": "",
            "written_at": now_iso(), "written_by": "", "source": {"excalidraw": None, "plan_md": None},
            "legend": {"title": "Colour = where it runs",
                       "runs": [{"id": "code", "label": "the code", "colour": "blue"}],
                       "note": "White boxes inside each step = the actual payload."},
            "steps": [], "hops": [], "changes": []}


def cmd_new(args):
    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        return fail(f"{repo} is not a folder")
    path = map_plan.plans_dir(repo) / f"{args.ticket}.json"
    unplaced, drawing = [], None
    if args.from_md:
        md = Path(args.from_md).expanduser()
        try:
            text = md.read_text()
        except OSError as e:
            return fail(f"could not read {md}: {e}")
        m = FENCE.search(text)
        if not m:
            return fail(f"no ```codemap-plan block in {md}")
        try:
            plan = json.loads(m.group(1))
        except ValueError as e:
            return fail(f"the codemap-plan block in {md} is not JSON: {e}")
        if not isinstance(plan, dict):
            return fail("the codemap-plan block is not a JSON object")
        plan.setdefault("source", {})
        if isinstance(plan["source"], dict):
            plan["source"]["plan_md"] = home_short(md)
    elif args.from_excalidraw:
        from sources import map_plan_draw
        drawing = Path(args.from_excalidraw).expanduser()
        try:
            scene = json.loads(drawing.read_text())
        except (OSError, ValueError) as e:
            return fail(f"could not read {drawing}: {e}")
        fields, unplaced = map_plan_draw.from_excalidraw(scene)
        plan = {"schema": 1, "ticket": args.ticket, "written_by": "the developer (Excalidraw)", **fields,
                "source": {"excalidraw": f"changes/plans/{args.ticket}.excalidraw", "plan_md": None}}
    else:
        plan = skeleton(args.ticket, args.title)
    if plan.get("ticket") not in (None, args.ticket):
        print(f"note: ticket {plan.get('ticket')} in the source is written as {args.ticket}", file=sys.stderr)
    plan["ticket"] = args.ticket
    if args.title and (args.from_md or args.from_excalidraw):
        plan["title"] = args.title
    # the planned cut: a source with no time, or one in the future, is
    # written now; a time that is there but is not a real date is an error
    supplied = plan.get("written_at")
    if supplied is None:
        plan["written_at"] = now_iso()
    elif map_plan.parse_written_at(supplied) is None:
        return fail(f"written_at {supplied!r} in the source is not a real date and time with a time zone; "
                    f"fix it or remove it (a plan with none is written now)")
    elif map_plan.written_at(plan) > time.time():
        plan["written_at"] = now_iso()
    if not isinstance(plan.get("source"), dict):
        plan["source"] = {"excalidraw": None, "plan_md": None}
    src = plan["source"]
    keep_version = "version" in src            # a codemap-plan block that says its own version keeps it
    src.setdefault("committed_at", now_iso())
    src.setdefault("committed_by", plan.get("written_by") or "")
    folder, name, code = open_folder(path, create=True)
    if code:
        return code
    # both destinations are checked under the plan's lock, then written
    with folder, folder.lock():
        if folder.exists(name) and not args.force:
            return fail(f"{path} exists; pass --force to replace it")
        if not keep_version:
            src["version"] = 1
            if folder.exists(name):            # --force on the same ticket: the next version
                try:
                    old, errs = map_plan.parse(folder.read(name, map_plan.MAX_PLAN_BYTES), name)
                except OSError:
                    old, errs = None, ["unreadable"]
                if not errs:
                    src["version"] = ((old.get("source") or {}).get("version") or 1) + 1
        copy_to = None
        if drawing is not None:
            dest = Path(name).with_suffix(".excalidraw").name
            have = folder.stat(dest)
            try:
                mine = os.stat(drawing)
                same = have is not None and (have.st_dev, have.st_ino) == (mine.st_dev, mine.st_ino)
            except OSError:
                same = False
            if have is not None and not same and not args.force:
                return fail(f"{path.with_name(dest)} exists; pass --force to replace it")
            copy_to = None if same else dest       # importing the drawing in place copies nothing
        code = _write_both(folder, name, plan, drawing, copy_to, path)
    if code:
        return code
    print(path)
    for u in unplaced:
        print(f"unplaced: {u['type']} {u['text']!r} at ({round(u['x'])}, {round(u['y'])})")
    return 0


OLD_PLAN_LIMIT = 64 * 1024 * 1024          # the bytes put back after a failed import


def _write_both(folder, name, plan, drawing, copy_to, shown):
    """The plan and, from Excalidraw, the copy of the developer's drawing next to it,
    all inside folder (checked, and locked by the caller). The drawing is
    copied to a temp file first, then the plan is saved, then the copy is
    moved into place. If any part fails, the files that were there before
    are put back, so a failed import leaves no half."""
    tmp = None
    old = folder.read(name, OLD_PLAN_LIMIT) if folder.exists(name) else None
    try:
        if copy_to is not None:
            tmp = folder.temp(drawing.read_bytes(), ".excalidraw")
        code = save(folder, name, plan, shown)
        if code:
            return code
        if tmp is not None:
            folder.rename(tmp, copy_to)
            tmp = None
        return 0
    except BaseException:
        if old is None:
            folder.unlink(name)
        else:
            folder.write(name, old)
        raise
    finally:
        if tmp is not None:
            folder.unlink(tmp)


def _load(folder, name, shown):
    try:
        raw = folder.read(name, map_plan.MAX_PLAN_BYTES)
    except OSError as e:
        return None, fail(f"{shown} is not a valid plan:", [f"could not read the file: {e}"])
    plan, errs = map_plan.parse(raw, name)
    if errs:
        return None, fail(f"{shown} is not a valid plan:", errs)
    return plan, 0


def _step(plan, step_id):
    return next((s for s in plan["steps"] if s["id"] == step_id), None)


def cmd_check(args):
    plan, errs = map_plan.read(args.plan)
    if errs:
        return fail(f"{args.plan} is not a valid plan:", errs)
    for w in map_plan.warnings(plan):
        print("warning: " + w, file=sys.stderr)
    print(f"{args.plan}: ok ({len(plan['steps'])} steps, {len(plan['hops'])} hops, {len(plan['changes'])} changes)")
    return 0


def _update(args, change):
    """Read, change one step, write: all under the plan's lock, so two
    agents updating two steps at once both keep their edit (review r2)."""
    folder, name, code = open_folder(args.plan)
    if code:
        return code
    with folder, folder.lock():
        plan, code = _load(folder, name, args.plan)
        if code:
            return code
        step = _step(plan, args.step)
        if step is None:
            return fail(f"no step {args.step!r} in {args.plan}")
        change(step)
        return save(folder, name, plan, args.plan)


def cmd_files(args):
    code = _update(args, lambda step: step.update(files=list(args.paths)))
    if not code:
        print(f"{args.step}: {', '.join(args.paths) or '(no files)'}")
    return code


def cmd_captured(args):
    code = _update(args, lambda step: step.update(captured=args.ref))
    if not code:
        print(f"{args.step}: captured {args.ref}")
    return code


def cmd_drift(args):
    if not args.text.strip():
        return fail("the drift text is empty")
    if len(args.text) > 240:
        return fail(f"the drift text is {len(args.text)} characters; at most 240")
    if args.file is not None and not map_model.in_checkout(args.file):
        return fail(f"--file {args.file!r} is not a path inside the checkout")
    code = _update(args, lambda step: step.update(drift={"text": args.text, "file": args.file, "at": now_iso()}))
    if not code:
        print(f"{args.step}: drift noted")
    return code


def cmd_accept_drift(args):
    folder, name, code = open_folder(args.plan)
    if code:
        return code
    with folder:
        try:
            version = map_plan.accept_drift(folder, name, args.step)
        except map_plan.DriftError as e:
            return fail(str(e))
        except (OSError, ValueError) as e:
            return fail(f"{args.plan}: {e}")
    print(f"{args.step}: drift accepted, the plan is now v{version}")
    return 0


def cmd_draw(args):
    from sources import map_plan_draw
    folder, name, code = open_folder(args.plan)
    if code:
        return code
    out = Path(args.plan).with_suffix(".excalidraw")
    with folder, folder.lock():
        plan, code = _load(folder, name, args.plan)
        if code:
            return code
        from_user = (plan.get("source") or {}).get("excalidraw")
        if folder.exists(out.name) and from_user and not args.force:
            return fail(f"{out} is the developer's drawing (the plan came from it); pass --force to replace it")
        scene = map_plan.encode(map_plan_draw.to_excalidraw(plan))
        folder.write(out.name, scene)
        print(out)
        if args.png:
            png = out.with_name(out.name + ".png")
            if not EXPORT.is_file():
                return fail("Set CODEMAP_EXCALIDRAW_EXPORT to a trusted PNG export script before using --png.")
            # rendered in a private temp folder, then written through the checked folder
            with tempfile.TemporaryDirectory() as work:
                src, dst = Path(work) / out.name, Path(work) / png.name
                src.write_bytes(scene)
                run = subprocess.run(["node", str(EXPORT), str(src), str(dst)], capture_output=True, text=True)
                if run.returncode != 0 or not dst.is_file():
                    return fail(f"excalidraw-export failed: {run.stderr.strip()[:400]}")
                folder.write(png.name, dst.read_bytes())
            print(png)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write and edit a ticket's CodeMap plan (changes/plans/<TICKET>.json).")
    sub = ap.add_subparsers(dest="verb", required=True)
    n = sub.add_parser("new", help="write a new plan")
    n.add_argument("--ticket", required=True, help="Linear id, for example EST-310")
    n.add_argument("--repo", default=".", help="the checkout (default: here)")
    src = n.add_mutually_exclusive_group()
    src.add_argument("--from-md", help="a plan markdown with a ```codemap-plan block")
    src.add_argument("--from-excalidraw", help="the developer's .excalidraw drawing")
    n.add_argument("--title", default="", help="the plan's title (a skeleton needs one)")
    n.add_argument("--force", action="store_true", help="replace an existing plan")
    n.set_defaults(fn=cmd_new)
    c = sub.add_parser("check", help="validate a plan file")
    c.add_argument("plan")
    c.set_defaults(fn=cmd_check)
    f = sub.add_parser("files", help="set the files a step owns (the agent's claim)")
    f.add_argument("plan")
    f.add_argument("step")
    f.add_argument("paths", nargs="*")
    f.set_defaults(fn=cmd_files)
    cap = sub.add_parser("captured", help="set the real payload a step's run produced (a proof ref)")
    cap.add_argument("plan")
    cap.add_argument("step")
    cap.add_argument("ref")
    cap.set_defaults(fn=cmd_captured)
    d = sub.add_parser("draw", help="write <TICKET>.excalidraw from the plan, --png renders it")
    d.add_argument("plan")
    d.add_argument("--png", action="store_true")
    d.add_argument("--force", action="store_true", help="replace the developer's drawing")
    d.set_defaults(fn=cmd_draw)
    dr = sub.add_parser("drift", help="note that a step went off the plan")
    dr.add_argument("plan")
    dr.add_argument("step")
    dr.add_argument("text")
    dr.add_argument("--file", default=None, help="the file the drift is in")
    dr.set_defaults(fn=cmd_drift)
    ac = sub.add_parser("accept-drift", help="fold a step's drift into the plan as the next version")
    ac.add_argument("plan")
    ac.add_argument("step")
    ac.set_defaults(fn=cmd_accept_drift)
    args = ap.parse_args(argv)
    if args.verb == "new" and not re.fullmatch(r"[A-Z][A-Z0-9]*-[0-9]+", args.ticket):
        return fail(f"--ticket {args.ticket!r} is not a ticket id like EST-310")
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
