import math
from random import Random

import pytest

from house_builder.building import build_collision, build_parts
from house_builder.building_params import BuildingParams
from house_builder.dimensions import plan_lines
from house_builder.meshdata import dot, sub
from house_builder.opening_params import WINDOW, design
from house_builder.openings import Opening, place
from house_builder.plan import Layout, Plan, area
from house_builder.wall_edit import largest_radius, move_wall, radius_at, round_corner
from test_building import STYLES
from test_plan import SHAPES, SQUARE, draw
from test_wall_edit import find, left_of


def rounded(points, radius, corners=None):
    plan = draw(points)
    for i in range(len(plan.points)) if corners is None else corners:
        plan.curves[i] = radius
    return plan


PLANS = {
    f"{name}{radius}": rounded(points, radius)
    for name, points in SHAPES.items() for radius in (0.4, 1.0, 50)
}
PLANS["one"] = rounded(SQUARE, 1.5, [2])
PLANS["divided"] = rounded(SQUARE, 1.0)
PLANS["divided"].add_wall((2, 0), (2, 4), 2.7, 0.1)


def test_a_curve_has_the_right_size():
    plan = rounded(SQUARE, 1.5, [2])
    layout = Layout(plan)
    pieces, = layout.curves.values()
    assert len(pieces) == 12 and layout.straight == 4
    centre = [c + math.copysign(1.5, 2 - c) for c in plan.points[2]]
    for i in pieces:
        for p in layout.plan.ends(layout.plan.walls[i]):
            assert math.dist(p, centre) == pytest.approx(1.5)
    room, = layout.rooms
    assert area(room.centre) == pytest.approx(16 - 1.5**2 * (1 - math.pi / 4), abs=0.01)


def test_curves_share_a_short_wall():
    curves = rounded(SQUARE, 50).fitting_curves()
    assert list(curves.values()) == [pytest.approx(1.992, abs=1e-3)] * 4
    assert rounded(SQUARE, 0.1).fitting_curves() == {}


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("name", PLANS)
def test_curved_buildings_are_clean(name, style):
    parts = build_parts(Layout(PLANS[name]), STYLES[style])
    assert {"Walls", "Floor", "Ceiling", "Roof", "Trim"} == set(parts)
    for part, mesh in parts.items():
        tiling, lightmap = mesh.tiling_uvs(2.0), mesh.lightmap_uvs()
        for i, face in enumerate(mesh.faces):
            assert len(set(face)) == len(face) > 2
            points, normal = mesh.points(i), mesh.normal(i)
            assert all(abs(dot(sub(p, points[0]), normal)) < 2e-3 for p in points), part
            assert area(tiling[i]) > 0 and area(lightmap[i]) > 0
            assert all(-1e-9 <= c <= 1 + 1e-9 for uv in lightmap[i] for c in uv)


@pytest.mark.parametrize("name", PLANS)
def test_curved_walls_have_no_cracks(name):
    mesh = build_parts(Layout(PLANS[name]), BuildingParams())["Walls"]
    edges = [e for f in mesh.faces for e in zip(f, f[1:] + f[:1])]
    assert len(edges) == len(set(edges))
    for a, b in set(edges):
        if (b, a) not in set(edges) and max(mesh.vertices[a][2], mesh.vertices[b][2]) > 1e-6:
            raise AssertionError((mesh.vertices[a], mesh.vertices[b]))


def test_textures_run_around_a_curve():
    mesh = build_parts(Layout(PLANS["one"]), BuildingParams())["Walls"]
    uvs = mesh.tiling_uvs(1.0)
    joins = {}
    for i, face in enumerate(mesh.faces):
        if abs(mesh.normal(i)[2]) < 0.1:
            for v, uv in zip(face, uvs[i]):
                joins.setdefault((mesh.materials[i], v), []).append((mesh.normal(i), uv))
    smooth = split = 0
    for corners in joins.values():
        for n, uv in corners:
            for m, other in corners:
                if 0.98 < dot(n, m) < 0.9999:
                    if math.dist(uv, other) < 1e-6:
                        smooth += 1
                    else:
                        split += 1
    assert smooth > 5 * split > 0  # Only where the curve ends.


def test_collision_stays_convex():
    pieces = build_collision(Layout(PLANS["one"]), BuildingParams())
    assert len(pieces["Walls"]) == 16 and len(pieces["Floor"]) == 1


def test_windows_need_a_straight_wall():
    plan = rounded(SQUARE, 1.5, [2])
    x, y = plan.points[2]
    near, far = Opening(design(WINDOW, "HUNG"), (x, y - 0.5), (1, 0)), Opening(
        design(WINDOW, "HUNG"), (x, 1.2), (1, 0))
    first, second = place(Layout(plan), [near, far])
    assert "straight" in first.problem and not second.problem


def test_dragging_a_radius():
    plan = draw(SQUARE)
    corner = plan.points.index((4, 4))
    middle = 4 - 1.5 * (1 - math.sqrt(0.5))
    assert radius_at(plan, corner, (middle, middle)) == pytest.approx(1.5)
    assert radius_at(plan, corner, (5, 5)) == 0
    result = round_corner(plan, corner, 1.5).result()
    assert list(result.fitting_curves().values()) == [1.5]
    assert round_corner(result, result.points.index((4, 4)), 0.05).result().curves == {}
    assert largest_radius(result, result.points.index((4, 0))) == pytest.approx(2.484, abs=0.01)
    assert largest_radius(plan, corner) == pytest.approx(3.9, abs=0.02)


def test_curves_survive_edits():
    plan = round_corner(draw(SQUARE), 2, 1.0).result()
    i = find(plan, (4, 0), (4, 4))
    moved = move_wall(plan, i, left_of(plan, i, (9, 1))).result()
    assert [moved.points[p] for p in moved.curves] == [(5, 4)]
    again = Plan.from_walls(moved.points, moved.walls[::-1], moved.curves)
    assert [again.points[p] for p in again.curves] == [(5, 4)]
    again.remove_wall(find(again, (0, 0), (0, 4)))
    assert [again.points[p] for p in again.curves] == [(5, 4)]
    again.remove_wall(find(again, (0, 4), (5, 4)))
    assert again.curves == {}


def test_curves_are_measured_by_radius():
    square = plan_lines(Layout(draw(SQUARE)), 0.2)
    assert len(plan_lines(Layout(PLANS["one"]), 0.2)) > len(square)


@pytest.mark.parametrize("name", SHAPES)
def test_any_mix_of_curves_can_be_built(name):
    random = Random(name)
    for steps in (2, 6, 12, 48):
        for thickness in (0.05, 0.15, 0.4):
            plan = draw(SHAPES[name], thickness=thickness)
            plan.curve_steps = steps
            for i in range(len(plan.points)):
                if random.random() < 0.6:
                    plan.curves[i] = random.uniform(0.2, 6)
            try:
                Layout(draw(SHAPES[name], thickness=thickness))
            except ValueError:
                continue
            Layout(plan)
