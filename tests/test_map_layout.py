"""CodeMap live map (EST-296): boxes keep their place."""
import pytest

from sources import map_layout as ml, map_store


@pytest.fixture
def env(tmp_path):
    return {"CODEMAP_HOME": str(tmp_path / "estate")}


def boxes(*pairs):
    return [{"label": label, "feature": feature} for label, feature in pairs]


def test_a_slot_never_changes_once_given(env):
    first = boxes(("server", "Repo"), ("sources", "Repo"))
    ml.assign("cc", first, env)
    before = {b["label"]: (b["x"], b["y"]) for b in first}
    # a new box arrives first in the list, and a feature title changes
    later = boxes(("sources/map", "Repo"), ("sources", "CodeMap"), ("server", "Repo"))
    ml.assign("cc", later, env)
    after = {b["label"]: (b["x"], b["y"]) for b in later}
    assert after["server"] == before["server"] and after["sources"] == before["sources"]
    assert after["sources/map"] == (ml.X0, 2 * ml.ROW_H + ml.Y0), "next free row in its lane"


def arrows(*pairs):
    return [{"from": a, "to": b} for a, b in pairs]


def test_columns_follow_the_calls_left_to_right(env):
    """EST-312: a box sits one column right of the furthest box that calls it."""
    b = boxes(("static", "Repo"), ("server", "Repo"), ("sources", "Repo"), ("config", "Repo"), ("tests", "Repo"))
    flow = arrows(("static", "server"), ("server", "sources"), ("sources", "config"), ("server", "config"))
    lanes = ml.assign("cc", b, env, flow)
    col = {x["label"]: x["slot"]["lane"] for x in b}
    assert col == {"static": 0, "tests": 0, "server": 1, "sources": 2, "config": 3}
    assert lanes == ["01 · starts here", "02 · called from the left", "03 · called from the left", "04 · called from the left"]
    by = {x["label"]: x for x in b}
    assert by["server"]["x"] == ml.LANE_W + ml.X0 and by["config"]["x"] == 3 * ml.LANE_W + ml.X0
    assert (by["static"]["slot"]["row"], by["tests"]["slot"]["row"]) == (0, 1), "two boxes in one column take rows 0 and 1"


def test_a_loop_of_calls_does_not_push_boxes_right_for_ever(env):
    depth = ml.flow_depths(["a", "b", "c"], arrows(("a", "b"), ("b", "c"), ("c", "a")))
    assert depth == {"a": 0, "b": 1, "c": 2}, "the arrow that closes the loop is ignored"
    assert ml.flow_depths(["a", "b"], arrows(("a", "a"), ("a", "ghost"))) == {"a": 0, "b": 0}


def test_a_later_box_takes_its_column_and_nothing_else_moves(env):
    first = boxes(("server", "Repo"), ("sources", "Repo"))
    flow = arrows(("server", "sources"))
    ml.assign("cc", first, env, flow)
    before = {x["label"]: (x["x"], x["y"]) for x in first}
    later = boxes(("static", "Repo"), ("server", "Repo"), ("sources", "Repo"), ("sources/map", "Repo"))
    ml.assign("cc", later, env, flow + arrows(("static", "server"), ("server", "sources/map")))
    after = {x["label"]: (x["x"], x["y"]) for x in later}
    assert after["server"] == before["server"] and after["sources"] == before["sources"], "a placed box never moves"
    by = {x["label"]: x["slot"] for x in later}
    assert by["static"] == {"lane": 0, "row": 1}, "nothing calls it: column 0, next free row"
    assert by["sources/map"] == {"lane": 2, "row": 0}, "server sits in column 1, so its callee goes in column 2"


def test_new_boxes_in_one_column_follow_the_rows_they_link_to(env):
    b = boxes(("a", "Repo"), ("b", "Repo"), ("y", "Repo"), ("z", "Repo"))
    ml.assign("cc", b, env, arrows(("a", "z"), ("b", "y")))
    rows = {x["label"]: (x["slot"]["lane"], x["slot"]["row"]) for x in b}
    assert rows == {"a": (0, 0), "b": (0, 1), "z": (1, 0), "y": (1, 1)}, "z beside a, y beside b: the arrows do not cross"


def test_an_old_feature_lane_layout_is_placed_again_once(env):
    """A layout from before the flow columns (schema 1) is re-placed; a box the developer dragged keeps its x, y."""
    map_store.write_layout("cc", {"schema": 1, "lanes": ["CodeMap", "Repo"], "plans": {"EST-1": {"s1": {"col": 0, "row": 0}}},
                                  "slots": {"server": {"lane": 0, "row": 4, "x": None, "y": None},
                                            "sources": {"lane": 0, "row": 5, "x": None, "y": None},
                                            "config": {"lane": 1, "row": 0, "x": 900, "y": 70}}}, env)
    b = boxes(("server", "CodeMap"), ("sources", "CodeMap"), ("config", "Repo"))
    ml.assign("cc", b, env, arrows(("server", "sources"), ("sources", "config")))
    by = {x["label"]: x for x in b}
    assert (by["server"]["slot"], by["sources"]["slot"]) == ({"lane": 0, "row": 0}, {"lane": 1, "row": 0})
    assert (by["config"]["x"], by["config"]["y"], by["config"]["dragged"]) == (900, 70, True)
    saved = map_store.read_layout("cc", env)
    assert saved["schema"] == ml.FLOW_SCHEMA and saved["plans"] == {"EST-1": {"s1": {"col": 0, "row": 0}}}, "plan slots are kept"
    again = boxes(("server", "CodeMap"), ("sources", "CodeMap"), ("config", "Repo"))
    ml.assign("cc", again, env, arrows(("config", "server")))
    assert {x["label"]: x["slot"] for x in again} == {x["label"]: x["slot"] for x in b}, "placed once: later arrows move nothing"


def test_drag_position_survives_a_reload(env):
    ml.assign("cc", boxes(("server", "Repo")), env)
    ml.drag("cc", "server", 640.4, 80.6, env)
    again = boxes(("server", "Repo"))
    ml.assign("cc", again, env)
    assert (again[0]["x"], again[0]["y"], again[0]["dragged"]) == (640, 81, True)
    assert map_store.read_layout("cc", env)["slots"]["server"] == {"lane": 0, "row": 0, "x": 640, "y": 81}


@pytest.mark.parametrize("x, y", [("1", 2), (float("nan"), 2), (1, float("inf")), (True, 2), (1, 10 ** 9)])
def test_drag_refuses_bad_numbers(env, x, y):
    ml.assign("cc", boxes(("server", "Repo")), env)
    with pytest.raises(ml.LayoutError):
        ml.drag("cc", "server", x, y, env)


def test_drag_refuses_a_box_not_on_the_map(env):
    with pytest.raises(ml.LayoutError):
        ml.drag("cc", "ghost", 1, 2, env)
    assert not map_store.layout_path("cc", env).exists()


def test_layout_is_written_only_when_a_slot_is_new(env):
    ml.assign("cc", boxes(("server", "Repo")), env)
    p = map_store.layout_path("cc", env)
    stamp = p.stat().st_mtime_ns
    p.touch()
    import os
    os.utime(p, ns=(stamp, stamp))
    ml.assign("cc", boxes(("server", "Repo")), env)
    assert p.stat().st_mtime_ns == stamp


def test_a_drag_of_a_box_missing_from_the_first_snapshot_is_kept_for_its_return(env):
    """Codex review, HIGH 1: the box of an idle worktree was not in the snapshot that re-placed the old layout."""
    map_store.write_layout("cc", {"schema": 1, "lanes": ["Repo"], "slots": {
        "server": {"lane": 0, "row": 0, "x": None, "y": None}, "away": {"lane": 0, "row": 1, "x": 321, "y": 654}}}, env)
    ml.assign("cc", boxes(("server", "Repo")), env)
    assert map_store.read_layout("cc", env)["kept"] == {"away": [321, 654]}
    back = boxes(("server", "Repo"), ("away", "Repo"))
    ml.assign("cc", back, env)
    assert (back[1]["x"], back[1]["y"], back[1]["dragged"]) == (321, 654, True)
    assert "kept" not in map_store.read_layout("cc", env), "handed back once, then forgotten"


def test_a_new_box_never_lands_left_of_a_placed_caller(env):
    """Codex review, MEDIUM 4: c keeps column 2 after its old callers go; its new callee must not take column 1."""
    ml.assign("cc", boxes(("a", "Repo"), ("b", "Repo"), ("c", "Repo")), env, arrows(("a", "b"), ("b", "c")))
    later = boxes(("a", "Repo"), ("b", "Repo"), ("c", "Repo"), ("d", "Repo"), ("e", "Repo"))
    ml.assign("cc", later, env, arrows(("c", "d"), ("d", "e")))
    col = {x["label"]: x["slot"]["lane"] for x in later}
    assert (col["c"], col["d"], col["e"]) == (2, 3, 4)


def test_placing_a_large_repo_is_quick(env):
    """Codex review, MEDIUM 3: 800 boxes in a chain took 10 s under the layout lock."""
    import time
    names = [f"m{i:04d}" for i in range(800)]
    flow = arrows(*zip(names, names[1:]))
    t0 = time.perf_counter()
    b = boxes(*((n, "Repo") for n in names))
    ml.assign("cc", b, env, flow)
    assert time.perf_counter() - t0 < 2.0
    assert b[-1]["slot"] == {"lane": 799, "row": 0}
