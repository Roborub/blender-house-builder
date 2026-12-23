import math
from collections import Counter
from dataclasses import replace

import pytest

from house_builder.building import build_collision, build_parts
from house_builder.building_params import BuildingParams
from house_builder.meshdata import dot, sub
from house_builder.opening_mesh import door_frame_mesh, door_leaves, window_mesh
from house_builder.opening_params import DESIGNS, DOOR, WINDOW, design
from house_builder.openings import Opening, aim, pick, place, snap_centre
from house_builder.plan import Layout, area
from test_building import PLANS
from test_plan import SQUARE, draw

ALL = [(kind, name) for kind, designs in DESIGNS.items() for name, *_ in designs]
BIG = [(0, 0), (12, 0), (12, 8), (0, 8)]


def meshes(p, thickness=0.15):
    if p.kind == WINDOW:
        return [window_mesh(p, thickness)]
    return [door_frame_mesh(p, thickness), *(leaf.mesh for leaf in door_leaves(p, thickness))]


def check_faces(mesh):
    tiling, lightmap = mesh.tiling_uvs(2.0), mesh.lightmap_uvs()
    assert len(set(map(frozenset, mesh.faces))) == len(mesh.faces)
    for i, face in enumerate(mesh.faces):
        assert len(set(face)) == len(face) > 2
        points, normal = mesh.points(i), mesh.normal(i)
        # Curved trim may be off by a fraction of a millimetre.
        assert all(abs(dot(sub(p, points[0]), normal)) < 2e-4 for p in points)
        assert area(tiling[i]) > 0 and area(lightmap[i]) > 0


@pytest.mark.parametrize("kind, name", ALL)
def test_designs_are_clean_and_fit(kind, name):
    p = design(kind, name)
    for mesh in meshes(p):
        check_faces(mesh)
    whole = meshes(p)[0]
    xs, ys, zs = zip(*whole.vertices)
    assert max(xs) == pytest.approx(-min(xs))
    assert max(zs) == pytest.approx(p.height + p.casing_width, abs=0.01)
    assert sum(m.triangle_count for m in meshes(p)) < 2500


EXTREMES = [
    {"width": 0.2, "height": 0.2}, {"width": 8.0, "height": 6.0}, {"width": 3.0, "height": 0.3},
    {"width": 0.3, "height": 3.0}, {"columns": 12, "rows": 12}, {"border": 0.4, "bar_width": 0.4},
    {"shape": "ARCH", "arch_height": 0.05}, {"shape": "ARCH", "arch_height": 4.0},
    {"casing_width": 0.0, "sill": False, "border": 0.0}, {"frame_width": 0.3},
    {"shape": "ROUND", "width": 1.0, "height": 2.0}, {"shape": "ROUND", "width": 2.0, "height": 1.0},
    {"panel_height": 4.0, "rows": 3}, {"handle": "LEVER", "hinge_right": True, "open_angle": 90},
    {"braces": True, "rows": 4},
]


@pytest.mark.parametrize("changes", EXTREMES)
@pytest.mark.parametrize("kind, name", ALL)
def test_any_setting_gives_clean_faces(kind, name, changes):
    if kind == DOOR and changes.get("shape") == "ROUND":
        return
    for thickness in (0.05, 0.4):
        for mesh in meshes(replace(design(kind, name), **changes), thickness):
            check_faces(mesh)


def test_panel_counts_and_heights_show():
    def glass(p):
        return sum(m == "Glass" for m in window_mesh(p, 0.15).materials) / 2

    def bars(p):
        return window_mesh(p, 0.15).triangle_count

    p = design(WINDOW, "PICTURE")
    assert glass(p) == 1 and glass(design(WINDOW, "CASEMENT")) == 2
    assert bars(replace(p, columns=3)) < bars(replace(p, columns=3, rows=3))
    door = replace(design(DOOR, "HALF_GLASS"), panel_height=0.5)
    leaf = door_leaves(door, 0.15)[0].mesh
    low = min(v[2] for i, m in enumerate(leaf.materials) if m == "Glass" for v in leaf.points(i))
    assert low == pytest.approx(0.005 + door.border + 0.5 + door.bar_width)


def test_door_leaves_turn_on_their_hinges():
    left, right = door_leaves(replace(design(DOOR, "DOUBLE"), open_angle=90), 0.15)
    assert left.hinge < 0 < right.hinge and left.turn == -right.turn
    assert min(v[0] for v in left.mesh.vertices) == pytest.approx(0)
    assert max(v[0] for v in right.mesh.vertices) == pytest.approx(0)
    assert not door_leaves(design(DOOR, "DOORWAY"), 0.15)


def at(kind, name, x, y, front=(0, -1), **changes):
    return Opening(replace(design(kind, name), **changes), (x, y), front)


def furnished(name):
    """A plan with something on nearly every wall."""
    plan = PLANS[name]
    openings = []
    for i, wall in enumerate(plan.walls):
        (x0, y0), (x1, y1) = plan.ends(wall)
        kind, label = ALL[i * 5 % len(ALL)]
        middle = ((x0 + x1) / 2, (y0 + y1) / 2)
        openings.append(at(kind, label, *middle, width=0.6, front=(y1 - y0, x0 - x1)))
    return Layout(plan), openings


def side_edges(mesh):
    return Counter(e for f in mesh.faces for e in zip(f, f[1:] + f[:1]))


@pytest.mark.parametrize("name", PLANS)
def test_holes_leave_no_cracks(name):
    layout, openings = furnished(name)
    placed = place(layout, openings)
    mesh = build_parts(layout, BuildingParams(), placed)["Walls"]
    edges = side_edges(mesh)
    assert max(edges.values()) == 1
    for a, b in edges:
        if (b, a) not in edges:
            assert max(mesh.vertices[a][2], mesh.vertices[b][2]) < 1e-6
    for i in range(len(mesh.faces)):
        points, normal = mesh.points(i), mesh.normal(i)
        assert all(abs(dot(sub(p, points[0]), normal)) < 2e-3 for p in points)
    for pieces in build_collision(layout, BuildingParams(), placed).values():
        for piece in pieces:
            edges = side_edges(piece)
            assert max(edges.values()) == 1 and all((b, a) in edges for a, b in edges)


@pytest.mark.parametrize("kind, name", ALL)
def test_hole_area(kind, name):
    """The wall loses exactly the outline of the opening on both sides."""
    layout = Layout(draw(BIG))
    item = at(kind, name, 5.3, 0)
    placed = place(layout, [item])
    assert not placed[0].problem

    def front_area(placed):
        mesh = build_parts(layout, BuildingParams(), placed)["Walls"]
        return sum(
            area([(v[0], v[2]) for v in mesh.points(i)]) for i in range(len(mesh.faces))
            if mesh.normal(i)[1] < -0.99 and max(v[1] for v in mesh.points(i)) < 0
        )

    from house_builder.opening_mesh import Region
    assert front_area([]) - front_area(placed) == pytest.approx(
        area(Region.of(item.params).outline()), abs=1e-6)


def test_wall_faces_are_four_cornered():
    layout = Layout(draw(BIG))
    items = [at(WINDOW, "PICTURE", 3, 0), at(DOOR, "FLUSH", 6, 0), at(WINDOW, "HUNG", 9, 0)]
    mesh = build_parts(layout, BuildingParams(), place(layout, items))["Walls"]
    front = [f for i, f in enumerate(mesh.faces) if mesh.normal(i)[1] < -0.99
             and max(v[1] for v in mesh.points(i)) < 0]
    assert sum(len(f) != 4 for f in front) == 2  # Only the two ends of the wall.


def test_problems_are_explained():
    layout = Layout(draw(SQUARE))
    items = [
        at(WINDOW, "PICTURE", 2, 0), at(WINDOW, "PICTURE", 2.5, 0), at(WINDOW, "PICTURE", 0.5, 4),
        at(WINDOW, "PICTURE", 4, 2, bottom=2.0), at(WINDOW, "PICTURE", 2, 2),
    ]
    found = place(layout, items)
    assert found[0].problem == "" and found[4] is None
    for item, word in zip(found[1:], ("overlaps", "between the ends", "taller")):
        assert word in item.problem
    # Two windows above each other are fine.
    low = at(WINDOW, "RIBBON", 2, 0, bottom=0.3)
    assert not any(p.problem for p in place(layout, [low, at(WINDOW, "RIBBON", 2, 0)]))


def test_trim_stops_at_openings():
    layout = Layout(draw(BIG))
    params = BuildingParams()
    door = at(DOOR, "FLUSH", 6, 0)
    trim = build_parts(layout, params, place(layout, [door]))["Trim"]
    for x, y, z in trim.vertices:
        if y < 1 and z < 1.5:
            assert abs(x - 6) > door.params.width / 2 + door.params.casing_width - 1e-6
    assert any(abs(x - 6) < 6 and z > 2.5 for x, y, z in trim.vertices)
    # A high window leaves the lower trim whole.
    high = build_parts(layout, params, place(layout, [at(WINDOW, "RIBBON", 6, 0)]))["Trim"]
    assert high.triangle_count == build_parts(layout, params)["Trim"].triangle_count


def test_doors_open_the_collision():
    layout = Layout(draw(BIG))
    count = len(build_collision(layout, BuildingParams())["Walls"])
    window = place(layout, [at(WINDOW, "PICTURE", 6, 0)])
    assert len(build_collision(layout, BuildingParams(), window)["Walls"]) == count
    door = place(layout, [at(DOOR, "FLUSH", 6, 0)])
    pieces = build_collision(layout, BuildingParams(), door)["Walls"]
    assert len(pieces) == count + 3

    def blocked(p):
        return any(all(dot(sub(p, m.points(i)[0]), m.normal(i)) < 1e-6 for i in range(len(m.faces)))
                   for m in pieces)

    assert not blocked((6, 0, 1)) and blocked((6, 0, 2.5)) and blocked((4, 0, 1))


def test_aiming_and_snapping():
    layout = Layout(draw(BIG))
    _, wall, along, z, side = aim(layout, (3, -5, 1.5), (0, 1, 0))
    assert (wall, along, z, side) == (0, pytest.approx(3), pytest.approx(1.5), 1)
    _, wall, along, z, side = aim(layout, (3, 0.01, 50), (0, 0, -1))
    assert (wall, along, z) == (0, pytest.approx(3), None)
    assert aim(layout, (3, -5, 9), (0, 1, 0)) is None
    p = design(WINDOW, "PICTURE")
    assert snap_centre(layout, p, 0, 0, 5.95, 0.1, 0.2) == pytest.approx(6)
    assert snap_centre(layout, p, 0, 0, 0.1, 0.1, 0.2) > 0.9
    placed = place(layout, [at(WINDOW, "PICTURE", 6, 0)])
    assert pick(layout, placed, 0, 6.3, 1.5) == 0 and pick(layout, placed, 0, 6.3, 0.2) is None


def test_front_follows_the_side():
    layout = Layout(draw(BIG))
    for front in ((0, -1), (0, 1)):
        placed = place(layout, [at(WINDOW, "PICTURE", 6, 0, front=front)])[0]
        assert placed.front(layout) == pytest.approx(front)
        assert placed.point(layout.plan) == pytest.approx((6, 0))
    assert math.isclose(placed.z0, 0.9)
