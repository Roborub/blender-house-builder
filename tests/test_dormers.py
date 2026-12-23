"""Dormers on the slopes of a roof."""

import math
from dataclasses import replace

import pytest

from house_builder.building import build_parts, find_gables, roof_edges
from house_builder.building_params import BuildingParams
from house_builder.dormers import Dormer, hit_slope, settle, snap_dormer
from house_builder.exterior_params import SIDINGS, WINDOW_DESIGNS, DormerParams, ExteriorParams
from house_builder.materials import ROOF
from house_builder.parts import divide
from house_builder.plan import Layout, area
from test_attic import vector
from test_exterior import assert_clean
from test_plan import draw

HOUSE = [(0, 0), (10, 0), (10, 7), (0, 7)]
KINDS = [DormerParams(), DormerParams(roof="SHED", width=3.5, windows=3)]


def built(*dormers, siding="NONE", **settings):
    layout = Layout(draw(HOUSE, thickness=0.2))
    params = BuildingParams(**{"roof": "GABLE", "roof_pitch": 40, **settings})
    dormers = [Dormer(p, point) for p, point in dormers]
    layout.gables = find_gables(layout, [params], [])
    parts = build_parts(layout, params, exterior=ExteriorParams(siding=siding), dormers=dormers)
    return parts, dormers


@pytest.mark.parametrize("params", KINDS)
def test_a_dormer_stands_on_the_slope(params):
    for point, uphill in (((5, 1), (0, 1)), ((5, 6), (0, -1))):
        parts, (dormer,) = built((params, point))
        assert not dormer.problem and dormer.uphill == pytest.approx(uphill)
        assert dormer.slope == pytest.approx(math.tan(math.radians(40)))
        front = [v for v in parts["Dormers"].vertices if abs(v[1] - point[1]) < 1e-6]
        assert min(v[2] for v in front) == pytest.approx(dormer.z)
        assert max(v[2] for v in front) >= dormer.z + dormer.height


def sums(mesh):
    return [sum(c) for c in zip(*(vector(mesh, i) for i in range(len(mesh.faces))))]


@pytest.mark.parametrize("vaulted", [False, True])
@pytest.mark.parametrize("params", KINDS)
def test_nothing_is_left_open(params, vaulted):
    """Upright faces that point one way are as large as those that point the other way."""
    bare, _ = built(vaulted=vaulted)
    parts, (dormer,) = built((params, (5, 1.5)), vaulted=vaulted)
    for name, mesh in parts.items():
        assert_clean(mesh, name)
    assert (dormer.room == 0) == vaulted
    if not vaulted:
        return
    # Seen from below, the ceiling and the dormer together are as large as the room.
    before, after = sums(bare["Ceiling"]), sums(parts["Ceiling"])
    glass = sum(w.width * w.height for _, w in dormer.windows)
    sill = 0.0  # The linings of a hole cancel out, and the hole itself is missing.
    assert after[2] == pytest.approx(before[2], abs=1e-3)
    assert after[1] - before[1] == pytest.approx(-glass + sill, abs=1e-3)
    assert after[0] == pytest.approx(before[0], abs=1e-3)


@pytest.mark.parametrize("params", KINDS)
def test_the_roof_has_a_hole_where_the_dormer_is(params):
    bare, _ = built()
    parts, (dormer,) = built((params, (5, 1.5)))

    def flat(mesh):
        return sum(vector(mesh, i)[2] for i in range(len(mesh.faces))
                   if mesh.materials[i] == ROOF and mesh.normal(i)[2] > 0)

    assert flat(bare["Roof"]) - flat(parts["Roof"]) == pytest.approx(
        abs(area(dormer.roof_hole)), abs=1e-3)


def test_a_dormer_is_as_low_as_the_ridge_makes_it():
    heights = [built((KINDS[0], (5, y)))[1][0].height for y in (0.6, 1.2, 1.5, 1.8)]
    assert heights[0] == KINDS[0].height
    assert heights == sorted(heights, reverse=True) and heights[-1] < heights[1]
    (dormer,) = built((KINDS[0], (5, 1.5)))[1]
    assert dormer.meet(0, 0.2) == pytest.approx(1.97, abs=0.01)  # The ridge is at 3.5.


def test_dormers_that_do_not_fit_say_why():
    def problem(point, params=KINDS[0], **settings):
        parts, (dormer,) = built((params, point), **settings)
        assert ("Dormers" in parts) == (not dormer.problem)
        return dormer.problem

    assert problem((5, 1.5)) == ""
    assert problem((50, 1.5)) == "There is no roof here"
    assert problem((5, 3.2)).startswith("There is too little roof")
    assert problem((0.2, 1.5)) == "It reaches past the side of the roof"
    assert problem((5, 1.5), roof="FLAT") == "There is no roof here"
    assert problem((5, 1.5), roof_pitch=5) == "The roof is too flat here"
    _, both = built((KINDS[0], (5, 1.5)), (KINDS[0], (5.8, 1.5)))
    assert [d.problem for d in both] == ["", "It overlaps another dormer"]
    assert not any(d.problem for d in built((KINDS[0], (3, 1.5)), (KINDS[0], (6, 1.5)))[1])


@pytest.mark.parametrize("name", [d[0] for d in WINDOW_DESIGNS])
@pytest.mark.parametrize("params", KINDS)
def test_windows_shrink_to_fit(params, name):
    for width, height in ((0.8, 1.0), (4.0, 4.0)):
        chosen = replace(params, design=name, window_width=width, window_height=height)
        parts, (dormer,) = built((chosen, (5, 1.2)))
        assert len(dormer.windows) == params.windows
        ends = [(x - w.width / 2, x + w.width / 2) for x, w in dormer.windows]
        assert ends[0][0] > -params.width / 2 and ends[-1][1] < params.width / 2
        assert all(a[1] < b[0] for a, b in zip(ends, ends[1:]))
        assert all(w.bottom >= 0 and w.bottom + w.height < dormer.height
                   for _, w in dormer.windows)
        assert_clean(parts["Dormers"], name)


@pytest.mark.parametrize("siding", [name for name, *_ in SIDINGS])
@pytest.mark.parametrize("params", KINDS)
def test_dormers_get_the_siding_of_the_house(params, siding):
    parts, (dormer,) = built((params, (5, 1.5)), siding=siding)
    plain, _ = built((params, (5, 1.5)))
    assert_clean(parts["Dormers"], siding)
    assert (len(parts["Dormers"].faces) > len(plain["Dormers"].faces)) == (siding != "NONE")
    for mesh in divide(parts).values():
        assert len({m.split("/")[0] for m in mesh.materials}) == 1


def test_any_size_is_clean_and_closed_or_refused():
    for roof in ("GABLE", "SHED"):
        for width in (0.5, 1.5, 6):
            for height in (0.4, 1.3, 2.5):
                for overhang in (0.0, 0.2, 1.0):
                    for windows in (0, 2):
                        params = DormerParams(roof=roof, width=width, height=height,
                                              overhang=overhang, windows=windows)
                        parts, (dormer,) = built((params, (5, 0.8)), vaulted=True, siding="LAP")
                        for name, mesh in parts.items():
                            assert_clean(mesh, (name, params))


def test_a_dormer_lines_up_with_the_window_below():
    layout = Layout(draw(HOUSE, thickness=0.2))
    edges = roof_edges(layout, [BuildingParams(roof="GABLE", roof_pitch=40)], [])
    far, slope, point = hit_slope(edges, (3.1, 1.02, 20), (0, 0, -1))
    assert point[:2] == pytest.approx((3.1, 1.02))
    windows = [((3.03, 0), (0, -1), 1.2, 0.9, 2.1), ((6, 7), (0, 1), 1.2, 0.9, 2.1)]

    def snapped(at, others=(), grid=0.1, reach=0.2):
        return snap_dormer(1.6, at, slope, others, windows, grid, reach)

    spot = snapped((3.1, 1.02))
    assert spot.point == pytest.approx((3.03, 1.0)) and len(spot.lines) == 2
    assert snapped((6.03, 1.02)).point == pytest.approx((6.0, 1.0))  # Not with the back.
    assert not snapped((6.03, 1.02)).lines
    assert snapped((5.05, 1.0)).point == pytest.approx((5.0, 1.0))  # Halfway.
    assert snapped((3.12, 1.02), reach=0).point == pytest.approx((3.1, 1.0))
    other = Dormer(DormerParams(), (7, 1.13))
    settle([other], edges, {})
    assert snapped((3.1, 1.2), [other]).point == pytest.approx((3.03, 1.13))
