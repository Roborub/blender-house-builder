"""What keeps the tools fast on large houses: nothing is built before the click, and only what
changed after it."""

import pytest

bpy = pytest.importorskip("bpy")

from test_drawn import addon, building, parts, shapes  # noqa: E402, F401

from house_builder import drawn, opening_objects as openings, sections  # noqa: E402
from house_builder.drawn import (  # noqa: E402
    add_storey, known, layout_of, plan_object, read_plan, rebuild, roof_of_section, roofs_of,
)
from house_builder.edit_tool import HOUSE_OT_edit_walls  # noqa: E402
from house_builder.meshdata import MeshData  # noqa: E402
from house_builder.opening_params import DESIGNS, DOOR, WINDOW, design  # noqa: E402
from house_builder.openings import Opening  # noqa: E402
from house_builder.place_tool import HOUSE_OT_place_opening  # noqa: E402
from house_builder.sections import SectionParams, Space, cut_away, section  # noqa: E402
from house_builder.wall_edit import move_wall  # noqa: E402


def stand_in(operator, **values):
    """Blender makes the real ones, so this only has their methods."""
    methods = {k: v for c in reversed(operator.__mro__) if c.__module__.startswith("house_builder")
               for k, v in vars(c).items() if not k.startswith("__")}
    tool = type("Tool", (), methods)()
    for name, value in values.items():
        setattr(tool, name, value)
    return tool


def window_at(x, y, front):
    return Opening(design(WINDOW, "COLONIAL"), (x, y), front)


@pytest.fixture
def built(monkeypatch):
    """The names of the storeys that are built, in order."""
    names, real = [], drawn._rebuild

    def build(collection, *args, **options):
        names.append(collection.name)
        real(collection, *args, **options)

    monkeypatch.setattr(drawn, "_rebuild", build)
    return names


def placing(**values):
    return stand_in(HOUSE_OT_place_opening, **{
        "kind": WINDOW, "use": "NEW", "ghost": None, "moving": None, "hovered": None,
        "history": [], "message": "", "flipped": False, "changed": False, **values})


def test_a_window_is_built_with_the_click(building, built):  # noqa: F811
    before, count = shapes(building), len(building.objects)
    tool = placing()
    for x in (1.5, 2.0, 2.5):
        tool.show(building, layout_of(building), window_at(x, 0, (0, -1)), "COLONIAL")
        assert not tool.message
    assert not built and shapes(building) == before and len(building.objects) == count
    tool.click(None)
    (window,) = openings.objects_of(building)
    assert built == [building.name] and window.location.x == pytest.approx(2.5)
    assert shapes(building) != before
    # Another one can't go there, and the click does nothing.
    tool.show(building, layout_of(building), window_at(2.4, 0, (0, -1)), "COLONIAL")
    assert "overlaps" in tool.message
    tool.click(None)
    assert len(openings.objects_of(building)) == 1
    tool.put_back()
    tool.undo()
    assert not openings.objects_of(building) and shapes(building) == before


def test_moving_a_window(building, built):  # noqa: F811
    window = openings.create(building, plan_object(building), window_at(1, 0, (0, -1)))
    rebuild(building)
    before = shapes(building)
    built.clear()
    tool = placing(use="MOVE")
    tool.pick_up(building, window)
    # It may overlap its old place.
    tool.show(building, layout_of(building), window_at(1.3, 0, (0, -1)), "COLONIAL")
    assert not tool.message and not built and window.location.x == pytest.approx(1)
    tool.put_back()
    assert not built and shapes(building) == before
    tool.pick_up(building, window)
    tool.show(building, layout_of(building), window_at(1.3, 0, (0, -1)), "COLONIAL")
    tool.click(None)
    assert window.location.x == pytest.approx(1.3) and shapes(building) != before
    tool.undo()
    assert shapes(building) == before


def test_moving_a_window_to_another_floor(building):  # noqa: F811
    upper = add_storey(building)
    window = openings.create(building, plan_object(building), window_at(1, 0, (0, -1)))
    rebuild(building)
    tool = placing(use="MOVE")
    tool.pick_up(building, window)
    tool.show(upper, layout_of(upper), window_at(2, 0, (0, -1)), "COLONIAL")
    tool.click(None)
    assert not openings.objects_of(building) and len(openings.objects_of(upper)) == 1
    tool.undo()
    assert len(openings.objects_of(building)) == 1 and not openings.objects_of(upper)


def test_a_wall_is_built_when_it_is_dropped(building, built):  # noqa: F811
    window = openings.create(building, plan_object(building), window_at(2, 0, (0, -1)))
    rebuild(building)
    before = shapes(building)
    built.clear()
    plan = read_plan(plan_object(building))
    front = next(i for i, w in enumerate(plan.walls) if {p[1] for p in plan.ends(w)} == {0.0})
    tool = stand_in(HOUSE_OT_edit_walls, mode="MOVE", building=building.name, plan=plan, old=None,
                    history=[], message="", held=None)

    class Event:
        mouse_x = mouse_y = 0

    def drag(by):
        tool.pick_up(building, Event)
        tool.held["edit"] = move_wall(tool.plan, front, by)
        tool.show(building, tool.held["edit"])

    drag(0.5)
    assert not built and shapes(building) == before and not tool.message
    assert [p.wall for p in tool.held["placed"]] == [front]
    tool.put_back()
    assert not built and shapes(building) == before
    drag(-0.5)
    tool.put_down()
    assert tool.held is None and not tool.note and shapes(building) != before
    assert abs(window.location.y) == pytest.approx(0.5)
    tool.undo()
    (window,) = openings.objects_of(building)
    assert shapes(building) == before and window.location.y == pytest.approx(0)


def test_only_storeys_that_change_are_built(building, built):  # noqa: F811
    upper = add_storey(building)
    top = add_storey(building)
    rebuild(building)
    built.clear()
    openings.create(top, plan_object(top), window_at(2, 0, (0, -1)))
    rebuild(top)
    assert set(built) == {top.name}
    built.clear()
    # The floor above follows the walls below.
    plan_object(building).house_builder_exterior.siding = "LAP"
    assert set(built) == {building.name, upper.name, top.name}
    assert all("Siding" in parts(s) for s in (building, upper, top))
    # What is lost comes back.
    bpy.data.objects.remove(parts(upper)["Floor"])
    rebuild(top)
    assert "Floor" in parts(upper)


def test_what_is_kept_follows_changes(building):  # noqa: F811
    first = known(building)
    assert known(building) is first and layout_of(building) is first.layout
    assert roofs_of(building) is roofs_of(building)
    plan = read_plan(plan_object(building))
    plan.points[0] = (9, 9)  # A copy, so this changes nothing.
    assert read_plan(plan_object(building)).points[0] != (9, 9)
    plan_object(building).house_builder.roof_pitch = 50
    assert known(building) is not first
    second = known(building)
    plan_object(building).data.vertices[0].co.x -= 0.5
    assert known(building).layout.plan.points != second.layout.plan.points
    add_storey(building)
    assert not layout_of(building).gables


def test_the_roof_of_a_section_while_it_is_drawn(building):  # noqa: F811
    plan = read_plan(plan_object(building))
    plan.sections = [section([(0, 0), (4, 0), (4, 4), (0, 4)], SectionParams(roof="HIP"))]
    (sheet,) = roof_of_section(building, plan, 0)
    assert max(p[2] for p in sheet.points) > 3.5 and not read_plan(plan_object(building)).sections


def test_the_edges_of_a_window_and_a_door():
    for kind in (WINDOW, DOOR):
        params = design(kind, DESIGNS[kind][0][0])
        lines = openings.preview_lines(params, 0.15, False)
        assert len(lines) > 24 and not len(lines) % 2
        assert max(p[2] for p in lines) >= params.height


def test_cutting_again_gives_the_same():
    mesh = MeshData()
    mesh.box((0, 0, 0), (2, 2, 2), "Roof")
    inside = Space([((1.0, 0.0, 0.0), 1.0, True), ((-1.0, 0.0, 0.0), 1.0, True),
                    ((0.0, 1.0, 0.0), 1.0, True), ((0.0, -1.0, 0.0), 1.0, True)])
    far = Space([((1.0, 0.0, 0.0), -5.0, True)])
    cut = cut_away(mesh, [(inside, True), (far, True)])
    kept, count = len(sections._cut), len(cut.faces)
    cut.box((5, 5, 0), (6, 6, 1), "Roof")  # What the caller does to it doesn't matter.
    cut.paint({"Roof": "Floor"})
    again = cut_away(mesh, [(inside, True)])
    assert len(sections._cut) == kept and len(again.faces) == count > 0
    assert set(again.materials) == {"Roof"}
    assert max(len(f) for f in cut_away(mesh, [(far, True)]).faces) == 4
    mesh.box((3, 3, 0), (4, 4, 1), "Roof")
    assert len(cut_away(mesh, [(inside, True)]).faces) > count
