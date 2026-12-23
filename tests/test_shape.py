"""Roofs that were shaped by hand, with cuts and with walls that go up and down."""

import random
from dataclasses import replace

import pytest

from house_builder.building import (
    build_collision, build_parts, find_gables, footprint, roof_edges, vaulted_rooms, with_shape,
)
from house_builder.building_params import BuildingParams
from house_builder.dormers import Dormer
from house_builder.exterior_params import SIDINGS, DormerParams, ExteriorParams
from house_builder.materials import CEILING, PLASTER, TRIM, WALL, kind_of
from house_builder.opening_params import DOOR, WINDOW, design
from house_builder.openings import Opening, place
from house_builder.parts import divide
from house_builder.plan import Layout, Plan, area
from house_builder.shape import (
    LOWEST, all_sheets, flattened, front_at, sheets_of, slid, stop_at, with_cut, with_heights,
    with_own_roof, with_point_at, without_cut, without_shape,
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


def assert_closed(layout, parts, gap=0.02, area_gap=0.02):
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
    assert outside[2] == pytest.approx(sum(abs(area(p)) for p in footprint(layout)), abs=area_gap)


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
    assert with_cut(ring, (1, 0), (1, 9))


# Cuts that stop, slant and slide


def started(plan, roof="HIP", own=None):
    if own:
        plan = with_own_roof(plan, own, True)
    return with_shape(plan, [BuildingParams(roof=roof)] * len(Layout(plan).rooms), [])


def check(plan, area_gap=0.02, **settings):
    layout, _, parts = parts_of(plan, **settings)
    for name, mesh in parts.items():
        assert_clean(mesh, name)
    assert_closed(layout, parts, area_gap=area_gap)
    return layout


def test_a_cut_can_stop_at_another_one():
    plan = with_cut(draw(HOUSE), (3, 0), (3, 6))
    (sheet,) = sheets_of(plan)
    stop = stop_at(sheet, (0, 3), (1, 3))
    assert stop == pytest.approx((3, 3)) and stop_at(sheet, (9, 7), (9, 8)) is None
    plan = with_cut(plan, (0, 3), stop, (False, True))
    assert plan.folds[1].points == ((0, 3, 2.7), (3, 3, 2.7)) and plan.folds[1].loose == (False, True)
    plan = lifted(plan, lambda x, y: (x, y) == (0, 3), 4.0)
    (sheet,) = sheets_of(plan)
    assert sheet.height((1.5, 3)) == pytest.approx(3.35) and sheet.height((6, 3)) == pytest.approx(2.7)
    check(plan)
    assert not without_cut(plan, 0).folds  # The other one has nothing to stop at.
    # One that ends in the open changes nothing until others meet it.
    alone = with_cut(draw(HOUSE), (2, 2), (5, 4), (True, True))
    assert len(sheets_of(alone)[0].patches) == 1
    for a, b in (((5, 4), (7, 2)), ((7, 2), (2, 2))):
        alone = with_cut(alone, a, b, (True, True))
    alone = lifted(alone, lambda x, y: 1 < x < 8 and 1 < y < 5, 3.5)
    assert sheets_of(alone)[0].height((5, 3)) == pytest.approx(3.5)
    check(alone)


def test_slanted_cuts_and_points_that_move():
    plan = lifted(with_cut(draw(HOUSE), (2, 0), (5, 6)), lambda x, y: x in (2, 5), 4.0)
    assert sheets_of(plan)[0].height((3.5, 3)) == pytest.approx(4.0)
    check(plan)
    (sheet,) = sheets_of(plan)
    end = next(i for i, p in enumerate(sheet.points) if p[:2] == (5, 6))
    moved = with_point_at(plan, sheet, end, (6.5, 5.0))  # It stays on its wall.
    assert moved.folds[0].points[-1] == pytest.approx((6.5, 6, 4.0))
    check(moved)
    assert with_point_at(plan, sheet, 0, (1, 1)) is None  # A corner of the walls.
    hip = started(draw(HOUSE))
    (sheet,) = sheets_of(hip)
    top = next(i for i, p in enumerate(sheet.points) if p[:2] == pytest.approx((3, 3)))
    check(with_point_at(hip, sheet, top, (2, 2.5)))


def test_cuts_slide_sideways():
    plan = trapezoid()
    plan = with_cut(plan, (3, 2), (6, 2), (True, True))
    (sheet,) = sheets_of(plan)
    moved = slid(plan, sheet, 0, (-1.0, 0.0))
    assert [p[0] for p in moved.folds[0].points] == pytest.approx([2] * len(moved.folds[0].points))
    assert moved.folds[2].points[0] == pytest.approx((2, 2, 2.7))  # It still ends there.
    assert sheets_of(moved)[0].height((2, 4)) == pytest.approx(2.7)
    check(moved)
    assert slid(plan, sheet, 0, (-4.0, 0.0)) is None


# Starting from the roof that is there


@pytest.mark.parametrize("roof", ["HIP", "GABLE"])
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_the_shape_starts_as_the_roof_that_is_there(shape, roof):
    plan = draw(SHAPES[shape], thickness=0.2)
    layout = Layout(plan)
    before = roof_edges(layout, [BuildingParams(roof=roof, roof_overhang=0.0)], [])[0]
    after = started(plan, roof)
    (sheet,) = sheets_of(after)
    ridge = before.low + before.slope * max(p[2] for _, face in before.slopes for p in face)
    # The slopes start at the middle of the walls now, and not at their outside.
    assert max(p[2] for p in sheet.points) == pytest.approx(ridge, abs=0.1)
    check(after, roof=roof)
    cut = with_cut(after, *(sheet.outline[0], sheet.outline[2]))
    if cut:
        for p in [(sum(q[0] for q in patch) / len(patch), sum(q[1] for q in patch) / len(patch))
                  for patch, _ in sheet.patches]:
            if sheet.height(p) is not None:
                assert sheets_of(cut)[0].height(p) == pytest.approx(sheet.height(p), abs=2e-3)


def test_roofs_that_stay_as_they_are():
    plan = trapezoid()
    assert started(plan).folds == plan.folds and not started(draw(HOUSE), "FLAT").folds
    assert not with_shape(draw(HOUSE), [BuildingParams()], [HOUSE]).folds  # Under another floor.
    hip = started(draw(HOUSE))
    flat = flattened(hip, sheets_of(hip)[0])
    assert not flat.folds and {p[2] for p in sheets_of(flat)[0].points} == {2.7}


WIDE = [(0, 0), (12, 0), (12, 9), (0, 9)]


def fronted(plan, *specs):
    """Gables on the south wall: their middle, width and pitch."""
    plan = plan.copy()
    (sheet,) = all_sheets(plan)
    plan.fronts = [front_at(sheet, (x, 0), width, pitch) for x, width, pitch in specs]
    return plan


@pytest.mark.parametrize("roof", ["HIP", "GABLE"])
def test_two_front_gables_as_in_the_photo(roof):
    plan = started(draw(WIDE, thickness=0.2), roof)
    plan.add_wall((7, 0), (7, 9), 2.7, 0.12)
    house = fronted(plan, (7.4, 5.0, 43), (2.8, 4.0, 35))
    big, small = sheets_of(house)[0].fronts.values()
    assert (big.width, small.width) == pytest.approx((5.0, 4.0))
    assert big.top == pytest.approx(2.7 + 2.5 * 0.9325, abs=1e-3) and small.pitch == pytest.approx(35)
    layout = check(house, roof=roof)
    window = replace(design(WINDOW, "COLONIAL"), width=0.8, height=0.9, bottom=2.8)
    assert not place(layout, [Opening(window, (7.6, 0), (0, -1))])[0].problem


def test_inside_walls_do_not_hold_the_roof_down():
    plan = draw(WIDE, thickness=0.2)
    for x in (5, 7):
        plan.add_wall((x, 0), (x, 9), 2.7, 0.12)
    plan = started(plan)
    plan = with_cut(flattened(plan, all_sheets(plan)[0]), (6, 0), (6, 9))
    plan = lifted(plan, lambda x, y: x == 6, 6.0)
    (sheet,) = sheets_of(plan)
    # From corner to corner, not only between the inside walls.
    assert sheet.height((3, 4)) == pytest.approx(4.35) == sheet.height((9, 4))
    check(plan)
    (sheet,) = sheets_of(without_cut(plan, 0))
    assert sheet.height((6, 4)) == pytest.approx(2.7)


def test_metal_strips_below_front_gables():
    house = fronted(started(draw(WIDE, thickness=0.2), "GABLE"), (6, 5, 40))
    layout = Layout(house)
    between = Opening(replace(design(WINDOW, "COLONIAL"), width=0.8, height=1.3, bottom=1.2),
                      (6, 0), (0, -1))

    def strips(openings=(), **settings):
        params = BuildingParams(roof="GABLE")
        placed = place(layout, list(openings))
        assert not any(p.problem for p in placed)
        parts = divide(build_parts(layout, params, placed, exterior=ExteriorParams(**settings)))
        return parts.get("GableStrips")

    mesh = strips()
    assert_clean(mesh, "GableStrips")
    xs, ys, zs = zip(*mesh.vertices)
    assert 3.5 < min(xs) and max(xs) < 8.5 and min(ys) == pytest.approx(-0.45)
    assert max(ys) == pytest.approx(-0.1) and 2.4 < min(zs) < max(zs) < 2.8
    assert min(p[1] for p in strips(strip_depth=0.6).vertices) == pytest.approx(-0.7)
    parted = strips([between])  # It makes way for a high window.
    assert_clean(parted, "GableStrips")
    assert not any(5.5 < p[0] < 6.5 for p in parted.vertices)
    assert strips(gable_strips=False) is None


def test_front_gables_fit_the_roof():
    plan = started(draw(WIDE), "GABLE")
    ridge = 2.7 + 4.5 * 0.57735
    steep = fronted(plan, (6, 5, 70))  # No higher than the ridge, which it meets.
    (front,) = sheets_of(steep)[0].fronts.values()
    assert front.top == pytest.approx(ridge, abs=1e-3) and front.end == pytest.approx((6, 4.5))
    check(steep, roof="GABLE")
    beside = sheets_of(fronted(plan, (3, 8, 40), (9, 8, 40)))[0].fronts
    assert all(f.width < 8 for f in beside.values())
    check(fronted(plan, (3, 6, 40), (9, 6, 40)), roof="GABLE")
    # The main roof can change afterwards, and the gables still meet it.
    house = fronted(plan, (6, 4, 40))
    (sheet,) = all_sheets(house)
    higher = with_heights(house, sheet, {i: 7.0 for i in sheet.cuts[0]})
    assert sheets_of(higher)[0].fronts[0].end[1] < sheets_of(house)[0].fronts[0].end[1]
    check(higher, roof="GABLE")
    lower = with_heights(house, sheet, {i: 1.5 for i, p in enumerate(sheet.points) if p[1] == 0})
    assert sheets_of(lower)[0].fronts[0].base == pytest.approx(1.5)
    check(lower, roof="GABLE")
    flat = draw(HOUSE)
    assert not sheets_of(fronted(with_cut(flat, (3, 0), (3, 6)), (6, 2, 40)))[0].fronts
    assert not without_shape(house).fronts and not flattened(house, sheet).fronts


def test_front_gables_go_along_with_their_wall():
    plan = fronted(started(draw(WIDE), "GABLE"), (6, 4, 40))
    south = next(i for i, w in enumerate(plan.walls) if {p[1] for p in plan.ends(w)} == {0})
    moved = move_wall(plan, south, -1.0).result()
    assert abs(moved.fronts[0].spot[1]) == pytest.approx(1) and moved.fronts[0].width == 4
    again = Plan.from_walls(moved.points, moved.walls, moved.curves, moved.tops, moved.folds,
                            moved.apart, moved.fronts)
    assert again.fronts == moved.fronts


# Roofs of their own


GARAGES = {"flush": [(9, 0), (13, 0), (13, 6), (9, 6)], "small": [(9, 1), (13, 1), (13, 5), (9, 5)],
           "long": [(9, 2), (13, 2), (13, 9), (9, 9)], "corner": [(9, 0), (13, 0), (13, 4), (9, 4)]}


@pytest.mark.parametrize("roof", ["HIP", "GABLE", "FLAT"])
@pytest.mark.parametrize("garage", sorted(GARAGES))
def test_a_garage_can_have_a_lower_roof(garage, roof):
    plan = draw(GARAGES[garage], plan=draw(HOUSE, thickness=0.2), thickness=0.2)
    apart = started(plan, roof, own=(11, 3))
    assert len(apart.apart) == 1 and len(sheets_of(apart)) == 2
    check(apart, 0.06, roof=roof)
    sheet = next(s for s in all_sheets(apart) if s.group)
    for change in (lambda p: -1.0, lambda p: 1.0, lambda p: (p[1] - 3) * 0.4):  # Or it crosses.
        moved = with_heights(apart, sheet, {i: p[2] + change(p) for i, p in enumerate(sheet.points)})
        layout = check(moved, 0.06, roof=roof)
        assert len({w.height for w in layout.plan.walls}) == 1
        house = next(s for s in sheets_of(moved) if not s.group)
        assert house.height((3, 3)) == pytest.approx(
            next(s for s in sheets_of(apart) if not s.group).height((3, 3)))
    again = Plan.from_walls(moved.points, moved.walls, moved.curves, moved.tops, moved.folds,
                            moved.apart)
    assert [s.planes for s in sheets_of(again)] == [s.planes for s in sheets_of(moved)]
    shared = with_own_roof(moved, (11, 3), False)
    assert not shared.apart and len(sheets_of(shared)) == 1
    check(shared, 0.06, roof=roof)


def test_windows_and_collision_above_a_lower_roof():
    plan = started(draw(GARAGES["small"], plan=draw(HOUSE, thickness=0.2), thickness=0.2), "FLAT",
                   own=(11, 3))
    house = next(s for s in all_sheets(plan) if not s.group)
    plan = with_heights(plan, house, {i: 5.5 for i in range(len(house.points))})
    window = replace(design(WINDOW, "COLONIAL"), width=0.8, height=0.8)
    openings = [Opening(replace(window, bottom=z), (9, 3), (1, 0)) for z in (1.0, 2.4, 3.6)]
    problems = [place(parts_of(plan)[0], [o])[0].problem for o in openings]
    assert problems == ["", "It goes through the lower roof", ""]
    sizes = []
    for chosen in ([], [openings[2]]):  # Both sides of the wall get the hole.
        layout, placed, parts = parts_of(plan, chosen)
        sizes.append([sum(abs(vector(parts[name], i)[0]) for i, m in enumerate(parts[name].materials)
                          if kind_of(m) == kind and abs(parts[name].normal(i)[0]) > 0.9)
                      for name, kind in (("Roof", WALL), ("Ceiling", PLASTER))])
    assert [a - b for a, b in zip(*sizes)] == pytest.approx([0.64, 0.64], abs=1e-3)
    walls = build_collision(layout, BuildingParams(), placed)["Walls"]
    assert max(v[2] for m in walls for v in m.vertices) == pytest.approx(5.5)


def test_a_tower_in_the_middle_and_a_courtyard():
    plan = draw([(0, 0), (12, 0), (12, 12), (0, 12)], thickness=0.2)
    plan = draw([(4, 4), (8, 4), (8, 8), (4, 8)], plan=plan, thickness=0.2)
    plan.add_wall((0, 4), (4, 4), 2.7, 0.2)
    plan.add_wall((8, 8), (12, 8), 2.7, 0.2)
    tower = started(plan, own=(6, 6))
    sheet = next(s for s in all_sheets(tower) if s.group)
    check(with_heights(tower, sheet, {i: p[2] + 2 for i, p in enumerate(sheet.points)}), 0.06)
    styles = [BuildingParams(roof="NONE", ceiling=False) if (4, 8) in r.centre and len(r.centre) == 4
              else BuildingParams() for r in Layout(plan).rooms]
    yard = with_shape(plan, styles, [])
    (sheet,) = sheets_of(yard)
    assert sheet.height((2, 6)) > 3.5 and sheet.height((6, 6)) == pytest.approx(2.7)
    layout = Layout(yard)
    roof = build_parts(layout, styles[0], (), styles)["Roof"]
    up = sum(vector(roof, i)[2] for i, m in enumerate(roof.materials) if m != WALL)
    assert up == pytest.approx(12.2 ** 2 - 3.8 ** 2, abs=0.02)  # Open, except over its walls.


# Flat ceilings


@pytest.mark.parametrize("height", [2.0, 2.7, 3.2, 9.0])
def test_a_flat_ceiling_under_a_shaped_roof(height):
    plan = started(draw(HOUSE), "GABLE")
    layout, _, parts = parts_of(plan, flat_ceiling=True, ceiling_height=height)
    assert_closed(layout, parts)
    top = max(p[2] for i, m in enumerate(parts["Ceiling"].materials) if kind_of(m) == CEILING
              for p in parts["Ceiling"].points(i))
    low = layout.plan.walls[0].height
    assert top == pytest.approx(min(max(height, low), 2.7 + 3 * 0.57735), abs=0.01)
    window = replace(design(WINDOW, "COLONIAL"), width=0.6, height=0.6)
    if height == 3.2:
        openings = [Opening(replace(window, bottom=z), (0, 3), (-1, 0)) for z in (1.0, 2.9, 3.4)]
        assert [p.problem for p in place(layout, openings)] == ["", "It goes through the ceiling", ""]
        check(plan, flat_ceiling=True, ceiling_height=height)
