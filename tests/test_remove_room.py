"""Removing a room with the walls that only it uses."""

import pytest

bpy = pytest.importorskip("bpy")

from house_builder import exterior_objects, stair_objects  # noqa: E402
from house_builder.drawn import add_storey, plan_object, read_plan, rebuild  # noqa: E402
from house_builder.exterior_params import FireplaceParams  # noqa: E402
from house_builder.opening_objects import objects_of  # noqa: E402
from house_builder.opening_params import DOOR, WINDOW  # noqa: E402
from house_builder.plan import Layout  # noqa: E402
from house_builder.stair_params import StairParams  # noqa: E402
from house_builder.storeys import storeys  # noqa: E402
from house_builder.wall_edit import walls_of_room  # noqa: E402
from test_drawn import add, addon, building, parts  # noqa: E402, F401
from test_plan import SQUARE, draw  # noqa: E402

LONG = [(0, 0), (12, 0), (12, 4), (0, 4)]


def three_rooms(building):  # noqa: F811
    """In a row, 4 m each. The list has them in the order of their places."""
    plan = draw(LONG)
    plan.add_wall((4, 0), (4, 4), 2.7, 0.15)
    plan.add_wall((8, 0), (8, 4), 2.7, 0.15)
    rebuild(building, plan)
    return plan_object(building)


def pick(source, x, y=2.0):
    from house_builder.room_records import room_at

    settings = source.house_builder
    settings.active_room = room_at(settings, (x, y))
    settings.room_scope = "ONE"
    return settings.rooms[settings.active_room].name


def walls(source):
    plan = read_plan(source)
    return sorted(tuple(sorted(tuple(round(c, 3) for c in p) for p in plan.ends(w)))
                  for w in plan.walls)


def remove():
    return bpy.ops.house_builder.remove_room()


def test_a_room_at_the_end(building):  # noqa: F811
    source = three_rooms(building)
    add(building, WINDOW, "PICTURE", (10, 0), (0, -1))
    add(building, DOOR, "FLUSH", (8, 2), (1, 0))
    exterior_objects.create(building, source, "FIREPLACE", FireplaceParams(), (10, 3.9))
    exterior_objects.create(building, source, "FIREPLACE", FireplaceParams(), (2, 3.9))
    rebuild(building)
    kept = {r.name for r in source.house_builder.rooms} - {pick(source, 10)}
    assert remove() == {"FINISHED"}
    assert {r.name for r in source.house_builder.rooms} == kept
    assert source.house_builder.room_scope == "ALL"
    assert max(p[0] for ends in walls(source) for p in ends) == 8
    assert ((8, 0), (8, 4)) in walls(source)
    left, = objects_of(building)  # The door in the shared wall is an outside door now.
    assert left["house_builder_kind"] == DOOR
    fire, = exterior_objects.objects_of(building, "FIREPLACE")
    assert fire.location.x == pytest.approx(2)


def test_a_room_in_the_middle_leaves_two_closed_ones(building):  # noqa: F811
    source = three_rooms(building)
    pick(source, 6)
    assert remove() == {"FINISHED"}
    assert len(source.house_builder.rooms) == 2 and len(walls(source)) == 8
    for obj in parts(building).values():
        assert not obj.data.validate(verbose=True)


def test_a_room_must_be_selected(building):  # noqa: F811
    three_rooms(building).house_builder.room_scope = "ALL"
    with pytest.raises(RuntimeError):
        remove()


def test_the_last_room_takes_the_building_along(building):  # noqa: F811
    name = building.name
    pick(plan_object(building), 2)
    assert remove() == {"FINISHED"}
    assert name not in bpy.data.collections


def test_rooms_upstairs(building):  # noqa: F811
    source = plan_object(building)
    rebuild(building, draw([(0, 0), (8, 0), (8, 6), (0, 6)]))
    stair_objects.create(building, source, StairParams(), (2, 1), 0.0)
    rebuild(building)
    upper = add_storey(building)
    # The ground floor's room can go while another floor stands on it.
    bpy.context.view_layer.objects.active = source
    pick(source, 4)
    assert remove() == {"FINISHED"}
    assert not stair_objects.objects_of(building) and not walls(source)
    assert len(storeys(building)) == 2
    # The last room of the top floor takes the floor along.
    top = plan_object(upper)
    bpy.context.view_layer.objects.active = top
    pick(top, 4)
    assert remove() == {"FINISHED"}
    assert len(storeys(building)) == 1 and bpy.context.active_object == source


def test_which_walls_go():
    # A stub and a loose wall inside go too.
    plan = draw(SQUARE)
    plan.add_wall((0, 2), (1, 2), 2.7, 0.15)
    plan.add_wall((2, 2), (3, 2), 2.7, 0.15)
    layout = Layout(plan)
    assert walls_of_room(layout, layout.rooms[0]) == set(range(len(plan.walls)))
    # A room in the middle of others has no wall of its own.
    plan = draw([(0, 0), (9, 0), (9, 9), (0, 9)])
    for x in (3, 6):
        plan.add_wall((x, 0), (x, 9), 2.7, 0.15)
        plan.add_wall((0, x), (9, x), 2.7, 0.15)
    layout = Layout(plan)
    middle = next(r for r in layout.rooms if min(p[0] for p in r.centre) == 3
                  and min(p[1] for p in r.centre) == 3)
    assert walls_of_room(layout, middle) == set()
    # A room that stands inside a room leaves the outer one alone, and the other way round.
    plan = draw([(0, 0), (9, 0), (9, 9), (0, 9)])
    draw([(3, 3), (6, 3), (6, 6), (3, 6)], plan=plan)
    layout = Layout(plan)
    small, big = sorted(layout.rooms, key=lambda r: max(p[0] for p in r.centre))
    assert walls_of_room(layout, small) == {4, 5, 6, 7}
    assert walls_of_room(layout, big) == {0, 1, 2, 3}
