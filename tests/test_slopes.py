"""Roofs with a slope of its own above every wall."""

import math

import pytest

from house_builder.building import build_parts, pitch_above, roof_edges
from house_builder.building_params import BuildingParams
from house_builder.exterior_params import SIDINGS, ExteriorParams
from house_builder.materials import ROOF, WALL
from house_builder.plan import Layout, Plan
from test_exterior import assert_clean
from test_plan import ELL, SHAPES, draw

HOUSE = [(0, 0), (10, 0), (10, 6), (0, 6)]  # South, east, north and west wall.


def sloped(points, slopes, roof="HIP", **settings):
    plan = draw(points, thickness=0.2)
    for wall, angle in slopes.items():
        plan = plan.sloped({wall}, angle)
    return Layout(plan), BuildingParams(roof=roof, **settings)


def top(layout, params):
    mesh = build_parts(layout, params)["Roof"]
    return max(v[2] for v in mesh.vertices)


def pitches(layout, params):
    edges = roof_edges(layout, [params] * len(layout.rooms), [])
    assert not any(e.failed for e in edges)
    return [pitch_above(edges, layout, i) for i in range(len(layout.plan.walls))]


def test_one_slope_on_a_flat_roof_is_half_a_triangle():
    layout, params = sloped(HOUSE, {0: 30}, "FLAT")
    assert pitches(layout, params) == [30, 90, 90, 90]
    # From the edge in front to the wall at the back.
    assert top(layout, params) == pytest.approx(
        2.7 + params.roof_thickness + (6.2 + 0.3) * math.tan(math.radians(30)), abs=0.01)


def test_two_sides_meet_wherever_their_slopes_take_them():
    layout, params = sloped(HOUSE, {0: 60, 2: 30}, "FLAT")
    assert pitches(layout, params) == [60, 90, 30, 90]
    a, b = (math.tan(math.radians(x)) for x in (60, 30))
    rise = 6.8 * a * b / (a + b)
    assert top(layout, params) == pytest.approx(2.7 + params.roof_thickness + rise, abs=0.01)


def test_a_wall_of_a_hip_roof_can_be_a_gable():
    layout, params = sloped(HOUSE, {1: 90})
    assert pitches(layout, params) == [30, 90, 30, 30]
    assert pitches(*sloped(HOUSE, {1: 40}, "GABLE")) == [30, 40, 30, 90]


def test_a_flat_roof_that_cannot_close_slopes_everywhere():
    layout, params = sloped(ELL, {0: 30}, "FLAT")
    assert set(pitches(layout, params)) <= {30, 90}


def test_the_roof_reaches_over_a_gable_that_stands_on_its_wall():
    layout, params = sloped(HOUSE, {1: 90, 3: 90}, roof_overhang=0.4)
    mesh = build_parts(layout, params)["Roof"]
    xs = {kind: max(mesh.vertices[v][0] for f, m in zip(mesh.faces, mesh.materials) if m == kind
                    for v in f) for kind in set(mesh.materials)}
    assert xs[WALL] == pytest.approx(10.1) and xs[ROOF] == pytest.approx(10.5)


@pytest.mark.parametrize("siding", [s[0] for s in SIDINGS])
@pytest.mark.parametrize("shape", ["square", "ell", "notch", "octagon"])
def test_any_mix_of_slopes_is_clean(shape, siding):
    count = len(SHAPES[shape])
    exterior = ExteriorParams(siding=siding, gutters=True, gable_vent=True, ridge_vent=True)
    for slopes in ({0: 90}, {0: 20, 1: 50}, {i: 25 + 5 * (i % 4) for i in range(count)}):
        layout, params = sloped(SHAPES[shape], slopes)
        # Some slopes can't meet around the notch, and then it has a plain roof.
        assert shape == "notch" or not any(e.failed for e in roof_edges(layout, [params], []))
        for name, mesh in build_parts(layout, params, exterior=exterior).items():
            assert_clean(mesh, name)


def test_slopes_stay_with_their_walls():
    plan = draw(HOUSE).sloped({0}, 50)
    plan.add_wall((4, 0), (4, 6), 2.7, 0.1)
    assert sorted(w.slope for w in plan.walls) == [0, 0, 0, 0, 0, 50, 50]
    plan.remove_wall(next(i for i, w in enumerate(plan.walls)
                          if {p[0] for p in plan.ends(w)} == {4}))
    assert sorted(w.slope for w in plan.walls) == [0, 0, 0, 50]
    copied = Plan.from_walls(plan.points, plan.walls)
    assert sorted(w.slope for w in copied.walls) == [0, 0, 0, 50]
