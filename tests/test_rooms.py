import math
from dataclasses import replace

import pytest

from house_builder.building import Around, build_collision, build_parts
from house_builder.building_params import BuildingParams
from house_builder.plan import Layout, Plan, area
from house_builder.regions import combine, spread
from house_builder.rooms import match_rooms, middle


def box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def draw(*boxes, thickness=0.2):
    plan = Plan()
    for b in boxes:
        for p, q in zip(b, b[1:] + b[:1]):
            plan.add_wall(p, q, 2.7, thickness)
    return Layout(plan)


def covered(mesh, material=None, up=True):
    """The area seen from above or below."""
    total = 0.0
    for face, m in zip(mesh.faces, mesh.materials):
        size = area([mesh.vertices[v][:2] for v in face])
        if (size > 0) == up and (material is None or m == material):
            total += abs(size)
    return total


HOUSE = [box(0, 0, 4, 5), box(4, 0, 7, 5)]


def styles(layout, *changes):
    """Settings for the rooms from left to right."""
    order = sorted(range(len(layout.rooms)), key=lambda i: middle(layout.rooms[i].points))
    result = [None] * len(order)
    for i, change in zip(order, changes):
        result[i] = replace(BuildingParams(), **change)
    return result


def test_combine_overlaps_layers():
    shapes = combine([[box(0, 0, 4, 4)], [box(1, 1, 2, 2), box(3, 3, 5, 5)]],
                     lambda under: "only" if under[0] is not None and under[1] is None else None)
    (shape,) = shapes["only"]
    assert area(shape.points) == pytest.approx(15) and len(shape.holes) == 1
    assert area(shape.holes[0].points) == pytest.approx(-1)
    assert {b for b in shape.beside} == {(None, None), (0, 1)}


def test_combine_joins_rooms_and_keeps_rooms_that_touch_in_a_corner_apart():
    joined = combine([[box(0, 0, 2, 2), box(2, 0, 4, 2)]], lambda u: u[0] is not None or None)
    assert [len(s.points) for s in joined[True]] == [4]
    apart = combine([[box(0, 0, 2, 2), box(2, 2, 4, 4)]], lambda u: u[0] is not None or None)
    assert sorted(len(s.points) for s in apart[True]) == [4, 4]


def test_spread_steps_where_the_distance_changes_on_a_line():
    points = [(0, 0), (2, 0), (4, 0), (4, 3), (0, 3)]
    moved, numbers = spread(points, [0.5, 0, 0, 0, 0])
    assert numbers == [0, None, 1, 2, 3, 4]
    assert moved[1] == pytest.approx((2, -0.5)) and moved[2] == pytest.approx((2, 0))
    assert moved[0] == pytest.approx((0, -0.5))


def test_every_room_has_its_own_floor_ceiling_and_trim():
    layout = draw(*HOUSE)
    both = build_parts(layout, BuildingParams())
    parts = build_parts(layout, BuildingParams(), rooms=styles(
        layout, {}, {"floor": False, "ceiling": False, "base_trim": "NONE",
                     "middle_trim": "NONE", "crown_trim": "NONE"}))
    assert covered(both["Floor"]) == pytest.approx(3.8 * 4.8 + 2.8 * 4.8)
    assert covered(parts["Floor"]) == pytest.approx(3.8 * 4.8)
    assert covered(parts["Ceiling"], up=False) == pytest.approx(3.8 * 4.8)
    assert max(p[0] for p in parts["Trim"].vertices) == pytest.approx(3.9)


def test_a_room_can_have_no_roof():
    layout = draw(*HOUSE)
    roof = build_parts(layout, BuildingParams(), rooms=styles(
        layout, {"roof": "FLAT"}, {"roof": "NONE"}))["Roof"]
    # It covers the shared wall, and hangs over on the three outer sides.
    assert covered(roof) == pytest.approx((0.3 + 0.1 + 4 + 0.1) * (5 + 0.2 + 0.6))


@pytest.mark.parametrize("left", ["FLAT", "HIP", "GABLE"])
@pytest.mark.parametrize("right", ["FLAT", "HIP", "GABLE"])
def test_different_roofs_meet_above_the_wall(left, right):
    layout = draw(*HOUSE)
    roof = build_parts(layout, BuildingParams(), rooms=styles(
        layout, {"roof": left, "roof_pitch": 20.0}, {"roof": right, "roof_pitch": 40.0}))["Roof"]
    assert covered(roof) == pytest.approx((7 + 0.2 + 0.6) * (5 + 0.2 + 0.6), rel=1e-3)


@pytest.mark.parametrize("kind", ["FLAT", "HIP", "GABLE"])
@pytest.mark.parametrize("above, left", [
    (box(0, 0, 4, 5), (3 + 0.4) * 5.8),
    (box(0, 0, 7, 5), 0),
    (box(0, 0, 7, 2), 7.8 * (3 + 0.4)),
    (box(2, 0, 5, 5), 7.8 * 5.8 - 3 * 5.8),
    (box(2, 1, 5, 3), 7.8 * 5.8 - 3 * 2),
])
def test_no_roof_below_another_storey(kind, above, left):
    layout = draw(*HOUSE)
    parts = build_parts(layout, BuildingParams(roof=kind), around=Around(above=[above]))
    assert (covered(parts["Roof"]) if left else 0) == pytest.approx(left, rel=0.01)
    assert ("Roof" in parts) == bool(left)
    assert covered(parts["Ceiling"], up=False) == pytest.approx(6.6 * 4.8)


def test_rooms_are_recognised():
    old = [box(0, 0, 4, 5), box(4, 0, 7, 5)]
    assert match_rooms(old, old[::-1]) == [(1, True), (0, True)]
    # A wall moved, one room was cut, and one was added.
    assert match_rooms(old, [box(5, 0, 7, 5), box(0, 0, 5, 5)]) == [(1, True), (0, True)]
    assert match_rooms(old, [box(0, 0, 1, 5), box(1, 0, 4, 5), old[1]]) == [
        (0, False), (0, True), (1, True)]
    assert match_rooms(old, [*old, box(20, 0, 24, 4)]) == [(0, True), (1, True), (None, False)]
    assert match_rooms([], old) == [(None, False), (None, False)]
    # The whole building moved.
    assert match_rooms(old, [[(x + 30, y) for x, y in b] for b in old]) == [(0, True), (1, True)]


def test_the_middle_is_inside():
    for points in (box(0, 0, 4, 2), [(0, 0), (6, 0), (6, 1), (1, 1), (1, 6), (0, 6)]):
        x, y = middle(points)
        assert math.isfinite(x) and min(x, y) > 0.3


def test_the_floor_above_shows_from_below_where_it_hangs_over():
    layout = draw(*HOUSE)
    plain = covered(build_parts(layout, BuildingParams())["Floor"], up=False)
    floor = build_parts(layout, BuildingParams(), around=Around(below=[box(0, 0, 4, 5)]))["Floor"]
    assert plain == 0
    # From the middle of the wall below to the outside.
    assert covered(floor, up=False) == pytest.approx((3 + 0.1) * 5.2)
    assert min(v[2] for v in floor.vertices) == pytest.approx(-0.15)
    whole = build_parts(layout, BuildingParams(), around=Around(below=[box(0, 0, 7, 5)]))["Floor"]
    assert covered(whole, up=False) == 0
    ring = build_parts(layout, BuildingParams(), around=Around(below=[box(1, 1, 6, 4)]))["Floor"]
    assert covered(ring, up=False) == pytest.approx(7.2 * 5.2 - 5 * 3)


def test_stairs_leave_an_opening():
    layout = draw(*HOUSE)
    hole = box(1, 1, 2, 3)
    parts = build_parts(layout, BuildingParams(), around=Around(
        below=[r.centre for r in layout.rooms], floor_holes=[hole], ceiling_holes=[hole]))
    assert covered(parts["Floor"]) == pytest.approx(6.6 * 4.8 - 2)
    assert covered(parts["Ceiling"], up=False) == pytest.approx(6.6 * 4.8 - 2)
    upright = [i for i in range(len(parts["Floor"].faces)) if abs(parts["Floor"].normal(i)[2]) < 0.1]
    assert len(upright) == 4
    hulls = build_collision(layout, BuildingParams(), around=Around(floor_holes=[hole]))["Floor"]
    assert sum(covered(h) for h in hulls) == pytest.approx(6.6 * 4.8 - 2)
