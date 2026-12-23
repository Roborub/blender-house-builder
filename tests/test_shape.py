"""Roofs that were shaped by hand, with cuts and with walls that go up and down."""

import random
from dataclasses import replace

import pytest

from house_builder.building import (
    build_collision, build_parts, find_gables, footprint, roof_edges, vaulted_rooms,
)
from house_builder.building_params import BuildingParams
from house_builder.dormers import Dormer
from house_builder.exterior_params import SIDINGS, DormerParams, ExteriorParams
from house_builder.materials import CEILING, PLASTER, TRIM, WALL, kind_of
from house_builder.opening_params import DOOR, WINDOW, design
from house_builder.openings import Opening, place
from house_builder.plan import Layout, Plan, area
from house_builder.shape import (
    LOWEST, all_sheets, holed, sheets_of, with_cut, with_heights, without_cut, without_shape,
)
from house_builder.wall_edit import move_wall
from test_attic import vector
from test_exterior import assert_clean
from test_plan import ELL, SHAPES, draw

HOUSE = [(0, 0), (9, 0), (9, 6), (0, 6)]


def lifted(plan, where, height):
    """The plan with all points of its sheets for which ``where`` is true at a height."""
    for number in range(len(all_sheets(plan))):
        sheet = all_sheets(plan)[number]
        points = {i: height for i, p in enumerate(sheet.points) if where(*p[:2])}
        plan = with_heights(plan, sheet, points)
    return plan


def trapezoid(low=1.0, high=2.7, plan=None):
    """Two cuts, and both walls beside them down."""
    plan = plan or draw(HOUSE, thickness=0.2)
    for x in (3, 6):
        plan = with_cut(plan, (x, 0), (x, 6))
    plan = lifted(plan, lambda x, y: x in (0, 9), low)
    return lifted(plan, lambda x, y: x in (3, 6), high)


def parts_of(plan, openings=(), exterior=ExteriorParams(), dormers=(), **settings):
    layout = Layout(plan)
    params = BuildingParams(**settings)
    styles = [params] * len(layout.rooms)
    layout.gables = find_gables(layout, styles, [])
    placed = place(layout, openings)
    return layout, placed, build_parts(layout, params, placed, exterior=exterior, dormers=dormers)


def assert_closed(layout, parts, gap=0.02):
    """No room and no roof has a gap: what faces one way is as large as what faces the other."""
    inside = [0.0, 0.0, 0.0]
    for name in ("Walls", "Floor", "Ceiling"):
        mesh = parts[name]
        for i, material in enumerate(mesh.materials):
            if mesh.rooms[i] >= 0 and not (kind_of(material) == PLASTER and mesh.normal(i)[2] > 0.9):
                inside = [s + v for s, v in zip(inside, vector(mesh, i))]
    assert inside == pytest.approx([0, 0, 0], abs=gap)
    roof = parts["Roof"]
    outside = [0.0, 0.0, 0.0]
    for i, material in enumerate(roof.materials):
        if material != WALL:
            outside = [s + v for s, v in zip(outside, vector(roof, i))]
    assert outside[2] == pytest.approx(sum(abs(area(p)) for p in footprint(layout)), abs=0.02)


def test_a_cut_changes_nothing_until_it_moves():
    plan = draw(HOUSE)
    cut = with_cut(plan, (3, 1), (3, 2))
    assert cut.folds[0].points == ((3, 0, 2.7), (3, 6, 2.7))
    (sheet,) = sheets_of(cut)
    assert {round(z, 6) for *_, z in sheet.points} == {2.7} and len(sheet.patches) == 2
    assert with_cut(cut, (3, 0), (3, 6)) is None  # There is one already.
    assert not sheets_of(plan) and not sheets_of(without_cut(cut, 0))
    # Neither does one across a roof that has a shape.
    plan = trapezoid()
    before, after = (sheets_of(p)[0] for p in (plan, with_cut(plan, (0, 2), (9, 2))))
    for x, y in ((1, 1), (2.9, 4), (4.5, 5), (8, 1.5)):
        assert after.height((x, y)) == pytest.approx(before.height((x, y)))


def test_two_cuts_and_low_walls_make_a_trapezoid():
    layout, _, parts = parts_of(trapezoid())
    (sheet,) = layout.sheets
    assert sheet.profile((0, 3), (9, 3)) == [
        pytest.approx(p) for p in ((0, 1.0), (3, 2.7), (6, 2.7), (9, 1.0))]
    # The walls end where the lowest of them does, and the rest belongs to the gables.
    assert all(w.height == pytest.approx(1 - 0.1 * 1.7 / 3, abs=1e-4) for w in layout.plan.walls)
    assert layout.gables[0].height(4.5) == pytest.approx(2.7)
    assert layout.gables[0].open and layout.gables[2].open
    ceiling = parts["Ceiling"]
    heights = {round(p[2], 2) for i, m in enumerate(ceiling.materials) if kind_of(m) == CEILING
               for p in ceiling.points(i)}
    assert max(heights) == 2.7 and min(heights) == pytest.approx(1.06, abs=0.01)
    assert_closed(layout, parts)


def test_walls_go_up_and_almost_all_the_way_down():
    layout, _, parts = parts_of(trapezoid(low=0.0, high=5.0))
    assert all(w.height == LOWEST for w in layout.plan.walls)
    assert_closed(layout, parts)
    one = lifted(draw(HOUSE), lambda x, y: x == 9, 4.0)  # A shed roof.
    layout, _, parts = parts_of(one)
    assert layout.sheets[0].height((4.5, 3)) == pytest.approx(3.35)
    assert_closed(layout, parts)


def test_crossing_cuts_make_ridges_that_meet():
    plan = with_cut(with_cut(draw(ELL), (0, 1.5), (1, 1.5)), (1.5, 0), (1.5, 1))
    ends = [p for fold in plan.folds for p in (fold.points[0], fold.points[-1])]
    plan = lifted(plan, lambda x, y: x == 1.5 or y == 1.5, 4.0)
    (sheet,) = sheets_of(plan)
    assert len(ends) == 4 and sheet.height((1.5, 1.5)) == pytest.approx(4.0)
    layout, _, parts = parts_of(plan)
    assert_closed(layout, parts)
    # In the middle only, it is a pyramid with four sides. It takes the hips, not flat corners.
    plan = with_cut(with_cut(draw([(0, 0), (6, 0), (6, 6), (0, 6)]), (0, 3), (6, 3)), (3, 0), (3, 6))
    plan = lifted(plan, lambda x, y: (x, y) == (3, 3), 5.0)
    (sheet,) = sheets_of(plan)
    assert sheet.height((1.5, 1.5)) == pytest.approx((2.7 + 5) / 2)


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_any_shape_is_closed(shape):
    chance = random.Random(shape)
    points = SHAPES[shape]
    for _ in range(4):
        plan = draw(points, thickness=0.2)
        for _ in range(chance.randint(1, 3)):
            k = chance.randrange(len(points))
            a, b = points[k], points[(k + 1) % len(points)]
            share = chance.choice((0.25, 0.5, 0.4))
            p = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
            plan = with_cut(plan, p, (p[0] + a[1] - b[1], p[1] + b[0] - a[0])) or plan
        sheet = all_sheets(plan)[0]
        plan = with_heights(plan, sheet, {
            i: chance.choice((1.5, 2.2, 2.7, 3.4)) for i in range(len(sheet.points))})
        layout, _, parts = parts_of(plan, exterior=ExteriorParams(
            siding=chance.choice(SIDINGS)[0], gutters=True, gable_vent=True, ridge_vent=True,
            eaves=chance.choice(("RAFTERS", "BRACKETS", "CORNICE", "DENTILS"))))
        for name, mesh in parts.items():
            assert_clean(mesh, name)
        # A slope across a jog of 5 cm is as good as upright, and may leave a slit.
        assert_closed(layout, parts, 0.15 if shape == "step" else 0.02)


@pytest.mark.parametrize("siding", [s[0] for s in SIDINGS])
def test_rooms_doors_and_windows_go_up_with_the_roof(siding):
    plan = trapezoid(low=1.2, high=4.0)
    plan.add_wall((4.5, 0), (4.5, 6), 2.7, 0.12)
    openings = [
        Opening(replace(design(WINDOW, "PICTURE"), width=1, height=1, bottom=2.0), (3.6, 0), (0, -1)),
        Opening(replace(design(WINDOW, "PICTURE"), width=1, height=1, bottom=1.0), (5.5, 0), (0, -1)),
        Opening(design(DOOR, "FLUSH"), (4.5, 3), (1, 0)),
        Opening(replace(design(WINDOW, "PICTURE"), width=1, height=1), (0, 3), (-1, 0)),
    ]
    layout, placed, parts = parts_of(plan, openings, ExteriorParams(siding=siding))
    assert [bool(p.problem) for p in placed] == [False, False, False, True]  # The wall is low.
    for name, mesh in parts.items():
        assert_clean(mesh, name)
    # Both windows are holes in the front, although two walls share it.
    front = sum(vector(parts[name], i)[1] for name in ("Walls", "Roof")
                for i, m in enumerate(parts[name].materials) if m == WALL)
    whole = parts_of(plan)[2]
    before = sum(vector(whole[name], i)[1] for name in ("Walls", "Roof")
                 for i, m in enumerate(whole[name].materials) if m == WALL)
    assert front - before == pytest.approx(2.0, abs=0.01)


def test_rooms_without_a_ceiling_or_roof_keep_their_walls():
    plan = trapezoid(high=4.0)
    for settings in ({"ceiling": False}, {"roof": "NONE"}):
        _, _, parts = parts_of(plan, **settings)
        assert max(v[2] for v in parts["Ceiling"].vertices) == pytest.approx(4.0)
        roof = set(parts["Roof"].materials)
        assert (TRIM in roof) == ("roof" not in settings) and WALL in roof


def test_collision_goes_up_with_the_walls():
    plan = trapezoid(high=4.0)
    layout, placed, _ = parts_of(plan, [Opening(design(DOOR, "FLUSH"), (4.5, 0), (0, -1))])
    assert not placed[0].problem
    walls = build_collision(layout, BuildingParams(), placed)["Walls"]
    for mesh in walls:
        assert_clean(mesh)
    assert max(v[2] for m in walls for v in m.vertices) == pytest.approx(4.0)
    for mesh in walls:  # Nothing is in the doorway.
        x = [v[0] for v in mesh.vertices]
        if max(v[1] for v in mesh.vertices) < 0.2 and min(x) < 4.5 < max(x):
            low = min(v[2] for v in mesh.vertices)
            assert low >= placed[0].z1 - 1e-6 or max(v[2] for v in mesh.vertices) <= 1e-6


def test_dormers_and_vents_find_the_slopes():
    plan = trapezoid(low=1.0, high=4.0)
    dormer = Dormer(DormerParams(width=1.4, height=1.0), (1.0, 3.0))
    layout, _, parts = parts_of(plan, dormers=[dormer])
    assert not dormer.problem and dormer.uphill == pytest.approx((1, 0))
    assert dormer.room == 0 and set(vaulted_rooms(layout, [BuildingParams()])) == {0}
    assert_clean(parts["Dormers"])
    assert not any(e.failed for e in roof_edges(layout, [BuildingParams()], []))


def test_the_shape_stays_when_walls_change():
    plan = trapezoid()
    east = next(i for i, w in enumerate(plan.walls) if {p[0] for p in plan.ends(w)} == {9})
    south = next(i for i, w in enumerate(plan.walls) if {p[1] for p in plan.ends(w)} == {0})
    wider = move_wall(move_wall(plan, east, -1.0).result(), south, -2.0).result()
    (sheet,) = sheets_of(wider)
    size = [max(p[k] for p in sheet.points) - min(p[k] for p in sheet.points) for k in (0, 1)]
    assert size == pytest.approx([10, 8])  # The cuts are as long as the house again.
    assert len(sheet.cuts) == 2 and sheet.height((10, 3)) == pytest.approx(1.0, abs=0.01)
    assert sheet.height((4.5, -1.9)) == pytest.approx(2.7)
    plan.add_wall((4.5, 0), (4.5, 6), 2.7, 0.1)
    assert sheets_of(plan)[0].height((8, 3)) == pytest.approx(1 + 1.7 / 3)
    again = Plan.from_walls(plan.points, plan.walls, plan.curves, plan.tops, plan.folds)
    assert sheets_of(again)[0].planes == sheets_of(plan)[0].planes
    assert not sheets_of(without_shape(plan))
    lower = plan.resized(east, 2.4, 0.2)
    assert not {lower.walls[east].a, lower.walls[east].b} & set(lower.tops)


def test_round_corners_and_courtyards():
    plan = trapezoid()
    plan.curve_at({(0, 0): 1.0})
    layout, _, parts = parts_of(plan)
    for name, mesh in parts.items():
        assert_clean(mesh, name)
    assert_closed(layout, parts)
    ring = draw([(0, 0), (9, 0), (9, 9), (0, 9)])
    ring = draw([(3, 3), (6, 3), (6, 6), (3, 6)], plan=ring)
    ring.add_wall((0, 3), (3, 3), 2.7, 0.15)
    ring.add_wall((6, 6), (9, 6), 2.7, 0.15)
    assert not holed(ring, (0, 1)) and with_cut(ring, (1, 0), (1, 9))
