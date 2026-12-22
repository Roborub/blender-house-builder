import math
from collections import Counter
from dataclasses import replace

import pytest

from house_builder.building import build_collision, build_parts
from house_builder.building_params import BASE_TRIMS, CROWN_TRIMS, MIDDLE_TRIMS, BuildingParams
from house_builder.dimensions import format_length, measure_lines, plan_lines
from house_builder.materials import PLASTER
from house_builder.meshdata import dot, sub
from house_builder.plan import Layout, area
from test_plan import OUTLINES, SHAPES, SQUARE, draw


def with_partitions():
    """Different widths and heights, a loose half wall, a pillar room and a garden wall."""
    plan = draw([(0, 0), (9, 0), (9, 7), (0, 7)], thickness=0.25)
    plan.add_wall((4, 0), (4, 7), 2.7, 0.1)
    plan.add_wall((4, 3), (9, 3), 2.7, 0.15)
    plan.add_wall((0, 4), (2, 4), 1.1, 0.12)
    plan.add_wall((9, 0), (12, 0), 1.5, 0.2)
    plan.add_wall((9, 7), (12, 9), 1.5, 0.25)
    return draw([(6, 4.5), (7, 4.5), (7, 5.5), (6, 5.5)], plan=plan)


def mixed_straight():
    plan = draw([(0, 0), (3, 0)], closed=False, thickness=0.3)
    plan.add_wall((3, 0), (6, 0), 2.0, 0.1)
    plan.add_wall((6, 0), (9, 0.2), 2.7, 0.2)
    plan.add_wall((9, 0.2), (6.5, 1), 2.7, 0.2)
    return plan


PLANS = {
    **{name: draw(points) for name, points in OUTLINES.items() if name[:4] != "star"},
    "partitions": with_partitions(),
    "mixed_straight": mixed_straight(),
    "one_wall": draw([(0, 0), (3, 1)], closed=False),
    "cross": draw([(0, 0), (4, 4)], [(4, 0), (0, 4)], closed=False),
    "two_houses": draw(SQUARE, [(10, 0), (14, 0), (14, 4), (10, 4)]),
}
STYLES = {
    "default": BuildingParams(),
    "gable": BuildingParams(roof="GABLE", base_trim="BOTH", middle_trim="CHAIR_RAIL",
                            crown_trim="COVE"),
    "flat": BuildingParams(roof="FLAT", roof_overhang=0, base_trim="BASEBOARD"),
}


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("name", PLANS)
def test_faces_and_uvs_are_clean(name, style):
    parts = build_parts(Layout(PLANS[name]), STYLES[style])
    for mesh in parts.values():
        tiling, lightmap = mesh.tiling_uvs(2.0), mesh.lightmap_uvs()
        for i, face in enumerate(mesh.faces):
            assert len(set(face)) == len(face) > 2
            points, normal = mesh.points(i), mesh.normal(i)
            assert all(abs(dot(sub(p, points[0]), normal)) < 2e-3 for p in points)
            assert area(tiling[i]) > 0 and area(lightmap[i]) > 0
            assert all(-1e-9 <= c <= 1 + 1e-9 for uv in lightmap[i] for c in uv)


@pytest.mark.parametrize("name", PLANS)
def test_walls_have_no_cracks(name):
    """Walls are only open underneath."""
    mesh = build_parts(Layout(PLANS[name]), BuildingParams())["Walls"]
    edges = Counter(e for f in mesh.faces for e in zip(f, f[1:] + f[:1]))
    assert max(edges.values()) == 1
    for a, b in edges:
        if (b, a) not in edges:
            assert max(mesh.vertices[a][2], mesh.vertices[b][2]) < 1e-6


@pytest.mark.parametrize("name", PLANS)
def test_wall_tops_cover_each_wall_once(name):
    """Compare with the area between the outlines, so corners neither overlap nor gape."""
    plan = PLANS[name]
    mesh = build_parts(Layout(plan), BuildingParams())["Walls"]
    tops = sum(
        area([mesh.vertices[v][:2] for v in f]) for i, f in enumerate(mesh.faces)
        if mesh.normal(i)[2] > 0.9
    )
    layout = Layout(plan)
    assert tops == pytest.approx(-sum(area(loop.points) for loop in layout.loops), abs=1e-6)


@pytest.mark.parametrize("name", PLANS)
def test_collision_is_convex_and_closed(name):
    pieces = build_collision(Layout(PLANS[name]), BuildingParams())
    assert len(pieces["Walls"]) == len(PLANS[name].walls)
    for mesh in [m for group in pieces.values() for m in group]:
        edges = [e for f in mesh.faces for e in zip(f, f[1:] + f[:1])]
        assert len(edges) == len(set(edges)) and all((b, a) in edges for a, b in edges)
        for i in range(len(mesh.faces)):
            origin, normal = mesh.points(i)[0], mesh.normal(i)
            assert all(dot(sub(v, origin), normal) < 1e-3 for v in mesh.vertices)


def materials(mesh):
    return set(mesh.materials)


def test_parts_of_a_simple_room():
    parts = build_parts(Layout(draw(SQUARE)), BuildingParams())
    assert list(parts) == ["Walls", "Floor", "Ceiling", "Roof", "Trim"]
    assert materials(parts["Walls"]) == {"ExteriorWall", "Wall"}
    assert {v[2] for v in parts["Floor"].vertices} == {0.0}
    assert {v[2] for v in parts["Ceiling"].vertices} == {2.7}
    assert parts["Ceiling"].normal(0)[2] == -1
    assert min(v[2] for v in parts["Walls"].vertices) == -0.15
    assert max(v[2] for v in parts["Roof"].vertices) > 3.5
    # The trim hugs the room and stays between floor and ceiling.
    assert max(abs(v[0] - 2) for v in parts["Trim"].vertices) == pytest.approx(1.925)
    assert {min(v[2] for v in parts["Trim"].vertices), max(v[2] for v in parts["Trim"].vertices)
            } == {0.0, 2.7}


def test_open_walls_get_no_room():
    assert list(build_parts(Layout(PLANS["one_wall"]), BuildingParams())) == ["Walls"]


def test_everything_can_be_turned_off():
    bare = BuildingParams(floor=False, ceiling=False, roof="NONE", base_trim="NONE",
                          middle_trim="NONE", crown_trim="NONE")
    parts = build_parts(Layout(draw(SQUARE)), bare)
    assert list(parts) == ["Walls"]
    assert min(v[2] for v in parts["Walls"].vertices) == 0
    assert "Floor" not in build_collision(Layout(draw(SQUARE)), bare)


def test_a_room_in_a_room_shares_floor_and_roof():
    parts = build_parts(Layout(PLANS["partitions"]), BuildingParams())
    assert len(parts["Floor"].faces) == len(parts["Ceiling"].faces) == 3
    roof = [f for i, f in enumerate(parts["Roof"].faces) if parts["Roof"].normal(i)[2] < -0.9]
    assert len(roof) == 4  # One soffit around one outline.
    assert "ExteriorWall" not in {
        m for i, m in enumerate(parts["Walls"].materials)
        if all(5.8 < x < 7.2 and 4.3 < y < 5.7 for x, y, _ in parts["Walls"].points(i))
    }


def test_low_walls_get_no_crown():
    plan = PLANS["partitions"]
    trim = build_parts(Layout(plan), BuildingParams())["Trim"]
    near = [z for x, y, z in trim.vertices if 0.5 < x < 2.2 and 3.8 < y < 4.2]
    assert near and max(near) < 1.0


@pytest.mark.parametrize("field, choices", [
    ("base_trim", BASE_TRIMS), ("middle_trim", MIDDLE_TRIMS), ("crown_trim", CROWN_TRIMS),
])
def test_every_trim_builds(field, choices):
    counts = []
    for key, _, _ in choices:
        params = replace(BuildingParams(), **{field: key})
        counts.append(build_parts(Layout(draw(SHAPES["ell"])), params)["Trim"].triangle_count)
    assert counts[0] == min(counts) and len(set(counts)) == len(counts)


def test_measurements():
    assert format_length(5) == "5.0m" and format_length(5.25) == "5.25m"
    assert format_length(12.3) == "12.3m" and format_length(4.999) == "5.0m"
    assert format_length(5, imperial=True) == "16' 5\""
    assert format_length(0.3048 * 12 - 0.001, imperial=True) == "12' 0\""
    lines = measure_lines((0, 0), (5, 0), "5.0m", 0.4, 0.2)
    assert lines[:2] == [((0, pytest.approx(0.3)), (0, 0.5)), ((5, pytest.approx(0.3)), (5, 0.5))]
    xs = [x for line in lines for x, _ in line]
    assert min(xs) == 0 and max(xs) == 5
    # The line stops short of the text on both sides.
    assert lines[2][1][0] < min(x for l in lines[4:] for x, _ in l)
    assert lines[3][0][0] > max(x for l in lines[4:] for x, _ in l)


def test_measurements_go_outside():
    lines = plan_lines(Layout(draw(SQUARE)), 0.2)
    points = [p for line in lines for p in line]
    assert not any(0.1 < x < 3.9 and 0.1 < y < 3.9 for x, y in points)
    assert max(math.dist(p, (2, 2)) for p in points) < 4


def test_ceiling_and_crown_carry_on_above_a_low_wall():
    plan = draw(SQUARE)
    whole = build_parts(Layout(plan), BuildingParams())
    plan.add_wall((2, 0), (2, 1.5), 1.1, 0.12)
    parts = build_parts(Layout(plan), BuildingParams())
    assert parts["Ceiling"].faces == whole["Ceiling"].faces
    assert parts["Ceiling"].vertices == whole["Ceiling"].vertices
    # Seen from inside, the wall is flat from the low wall's top up.
    walls = parts["Walls"]
    high = [
        walls.points(i) for i in range(len(walls.faces))
        if walls.materials[i] == PLASTER and abs(walls.normal(i)[2]) < 0.1
        and max(p[2] for p in walls.points(i)) > 1.2
    ]
    near = [p for points in high for p in points if abs(p[0] - 2) < 0.1]
    assert near and all(p[1] > 0.07 for p in near)
