"""Foundation, siding, eaves, porches and fixtures, without Blender."""

import math

import pytest

from house_builder.building import Around, build_collision, build_parts, footprint
from house_builder.building_params import BuildingParams
from house_builder.exterior_params import (
    BALCONY_SUPPORTS, BASES, CAPS, EAVES, FENCES, MANTELS, PORCH_ROOFS, POSTS, SIDINGS, VENTS,
    ExteriorParams, FireplaceParams, PorchParams, StepParams, VentParams,
)
from house_builder.fixtures import chimney_inside, chimney_outside, fireplace_mesh, vent_mesh
from house_builder.foundation import steps_collision, steps_mesh
from house_builder.materials import kind_of
from house_builder.meshdata import dot, sub
from house_builder.opening_params import DOOR, WINDOW, design
from house_builder.openings import Opening, place
from house_builder.parts import divide
from house_builder.plan import Layout
from house_builder.porch import (
    HOUSE, OPEN, Site, decks, entry_of, join, moved_edge, nearest_edge, porch_collision,
    porch_parts,
)
from house_builder.stair_params import RAILINGS
from test_plan import ELL, SHAPES, SQUARE, draw

HOME = [(-0.075, -0.075), (6.075, -0.075), (6.075, 4.075), (-0.075, 4.075)]
WALLS = [((0, 0), (6, 0), 0.075), ((6, 0), (6, 4), 0.075), ((6, 4), (0, 4), 0.075),
         ((0, 4), (0, 0), 0.075)]
OUTLINES = {
    "front": [(0, -2), (6, -2), (6, 0), (0, 0)],
    "into the house": [(1, -2), (4, -2), (4, 0.5), (1, 0.5)],
    "around a corner": [(0, -2), (8, -2), (8, 3), (6, 3), (6, 0), (0, 0)],
    "all around": [(-2, -2), (8, -2), (8, 6), (-2, 6)],
    "on its own": [(10, 0), (13, 0), (13, 3), (10, 3)],
}


def assert_clean(mesh, name=""):
    for i, face in enumerate(mesh.faces):
        points = mesh.points(i)
        assert len(set(face)) == len(face) > 2, name
        normal = mesh.normal(i)
        assert all(abs(dot(sub(p, points[0]), normal)) < 2e-3 for p in points), name


def heights(mesh):
    zs = [v[2] for v in mesh.vertices]
    return min(zs), max(zs)


@pytest.mark.parametrize("foundation,low", [("NONE", -0.15), ("SOLID", -0.6), ("PIERS", -0.6)])
def test_foundation_reaches_the_ground(foundation, low):
    exterior = ExteriorParams(foundation=foundation, foundation_height=0.6)
    layout = Layout(draw(ELL))
    parts = build_parts(layout, BuildingParams(), exterior=exterior)
    assert ("Foundation" in parts) == (foundation != "NONE")
    assert min(heights(m)[0] for m in parts.values()) == pytest.approx(low)
    hulls = build_collision(layout, BuildingParams(), exterior=exterior)
    assert ("Foundation" in hulls) == (foundation != "NONE")


def test_only_outside_doors_get_steps():
    plan = draw(SQUARE)
    plan.add_wall((0, 2), (4, 2), 2.7, 0.15)
    layout = Layout(plan)
    outside = Opening(design(DOOR, "FLUSH"), (2, 0), (0, -1))
    inside = Opening(design(DOOR, "FLUSH"), (2, 2), (0, -1))

    def steps(items, around=Around(), **settings):
        parts = build_parts(layout, BuildingParams(), place(layout, items), around=around,
                            exterior=ExteriorParams(**settings))
        return parts.get("Steps")

    assert steps([inside]) is None and steps([outside], door_steps=False) is None
    made = steps([outside, inside])
    assert_clean(made)
    assert heights(made) == pytest.approx((-0.45, 0.0))
    assert max(v[1] for v in made.vertices) == pytest.approx(-0.075)
    porch = [(0, -2), (4, -2), (4, 0), (0, 0)]
    assert steps([outside], Around(porches=[porch])) is None
    assert steps([outside], Around(steps=[(2.0, -0.075)])) is None


@pytest.mark.parametrize("siding", [s[0] for s in SIDINGS])
@pytest.mark.parametrize("shape", ["square", "ell", "notch", "octagon"])
def test_siding_goes_around_openings(siding, shape):
    layout = Layout(draw(SHAPES[shape]))
    a, b = layout.plan.ends(layout.plan.walls[0])
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    placed = [p for p in place(layout, [Opening(design(WINDOW, "ARCHED"), middle, (0, -1))])
              if not p.problem]
    parts = build_parts(layout, BuildingParams(roof="GABLE"), placed,
                        exterior=ExteriorParams(siding=siding, gable_vent=True))
    for name, mesh in parts.items():
        assert_clean(mesh, name)
    if siding == "NONE":
        assert "Siding" not in parts
    elif shape == "square" and placed:
        x, y = middle
        hole = placed[0]
        for i in range(len(parts["Siding"].faces)):
            points = parts["Siding"].points(i)
            centre = [sum(c) / len(points) for c in zip(*points)]
            if abs(centre[1] - y) < 0.2 and abs(centre[0] - x) < 0.3:
                assert not hole.z0 + 0.1 < centre[2] < hole.z1 - 0.3


@pytest.mark.parametrize("roof", ["HIP", "GABLE", "FLAT"])
@pytest.mark.parametrize("eaves", [e[0] for e in EAVES])
def test_eaves_and_gutters(eaves, roof):
    layout = Layout(draw(ELL))
    exterior = ExteriorParams(eaves=eaves, gutters=True, ridge_vent=True, gable_vent=True)
    parts = build_parts(layout, BuildingParams(roof=roof), exterior=exterior)
    assert_clean(parts["Eaves"])
    assert heights(parts["Eaves"])[0] < -0.2  # The downspouts end above the ground.


def test_one_material_for_each_object():
    layout = Layout(draw(ELL, [(0, 3), (3, 3)], closed=True))
    exterior = ExteriorParams(siding="LAP", eaves="BRACKETS", gutters=True, gable_vent=True)
    params = BuildingParams(roof="GABLE")
    parts = divide(build_parts(layout, params, exterior=exterior))
    assert {name: len(set(m.materials)) for name, m in parts.items()} == dict.fromkeys(parts, 1)
    # Every triangle ends up somewhere.
    whole = build_parts(layout, params, exterior=exterior)
    assert sum(m.triangle_count for m in parts.values()) == sum(
        m.triangle_count for m in whole.values())


def test_rooms_choose_their_materials():
    plan = draw(SQUARE)
    plan.add_wall((0, 2), (4, 2), 2.7, 0.15)
    layout = Layout(plan)
    rooms = [BuildingParams(), BuildingParams(wall_material="Tiles", floor_material="Marble")]
    parts = divide(build_parts(layout, rooms[0], rooms=rooms))
    walls, floor = parts["Walls"], parts["Floor"]
    assert set(walls.materials) == {"Wall", "Wall/Tiles"}
    assert set(floor.materials) == {"Floor", "Floor/Marble"}
    for mesh in (walls, floor):
        for material, room in zip(mesh.materials, mesh.rooms):
            assert ("/" in material) == (room == 1)
    assert {kind_of(m) for m in walls.materials} == {"Wall"}
    assert set(parts["Trim"].rooms) == set(parts["Ceiling"].rooms) == {0, 1}
    assert set(parts["ExteriorWalls"].rooms) == {-1}


def sites():
    steps = [((3, -2), 1.4)]
    yield "ground", Site([HOME], WALLS, steps=steps)
    yield "below a storey", Site([HOME], WALLS, above=[HOME], steps=steps, ledge=0.04)
    yield "siding", Site([HOME], WALLS, exterior=ExteriorParams(siding="LAP"))
    yield "balcony", Site([HOME], WALLS, base=-0.3, below=[HOME], height_below=lambda p: -3.0)


@pytest.mark.parametrize("site", [s for _, s in sites()], ids=[n for n, _ in sites()])
@pytest.mark.parametrize("outline", OUTLINES.values(), ids=OUTLINES)
def test_porches_are_clean(outline, site):
    every = [PorchParams(roof=r[0], posts=p[0]) for r in PORCH_ROOFS for p in POSTS]
    every += [PorchParams(roof=r, railing=f[0], base=b[0]) for f in FENCES for b in BASES
              for r in ("NONE", "SHED")]
    every += [PorchParams(support=s[0]) for s in BALCONY_SUPPORTS]
    for params in every:
        parts = porch_parts(outline, params, site)
        assert parts["Deck"].faces
        for name, mesh in parts.items():
            assert_clean(mesh, (name, params))
        for hull in porch_collision(outline, params, site):
            assert_clean(hull)


def test_a_porch_ends_at_the_walls():
    site = Site([HOME], WALLS)
    deck, = decks(OUTLINES["into the house"], site)
    assert sorted(deck.sides) == [HOUSE, OPEN, OPEN, OPEN]
    assert max(p[1] for p in deck.points) == pytest.approx(-0.075)
    assert not decks([(1, 1), (3, 1), (3, 3), (1, 3)], site)
    # In line with the walls beside it, not with their middle.
    deck, = decks(OUTLINES["front"], site)
    assert min(p[0] for p in deck.points) == pytest.approx(-0.075)
    # Next to the foundation of the house, not inside it.
    base = porch_parts(OUTLINES["front"], PorchParams(), Site([HOME], WALLS, ledge=0.04))
    low = [v for v in base["Foundation"].vertices if v[2] < -0.4]
    assert max(v[1] for v in low) == pytest.approx(-0.115)


def test_steps_leave_a_gap_in_the_railing():
    def rails(steps):
        made = porch_parts(OUTLINES["front"], PorchParams(roof="NONE"),
                           Site([HOME], WALLS, steps=steps))["Railings"]
        return [v for v in made.vertices if abs(v[0] - 3) < 0.6 and v[1] < -1.8 and v[2] > 0.1]

    assert rails([]) and not rails([((3, -2), 1.4)])


def test_porches_grow_together():
    first, second = [(0, -2), (4, -2), (4, 0), (0, 0)], [(3, -4), (6, -4), (6, -1), (3, -1)]
    assert len(join([first, second])) == 1
    assert len(join([first, [(10, 0), (12, 0), (12, 2), (10, 2)]])) == 2


def test_moving_the_edge_of_a_porch():
    outline = OUTLINES["front"]
    assert moved_edge(outline, 0, 1.0)[:2] == [(0, -3), (6, -3)]
    assert moved_edge(outline, 0, -2.0) is None


def test_steps_go_across_from_the_door():
    found = decks(OUTLINES["front"], Site([HOME], WALLS))
    (x, y), angle = entry_of(found, [(4.5, 0)], 1.4)
    assert (x, y) == pytest.approx((4.5, -2)) and angle == pytest.approx(0)
    assert entry_of(found, [], 1.4)[0] == pytest.approx((3, -2))
    p, q, along = nearest_edge(found, (5, -2.2), 1.0)
    assert p[1] == q[1] == -2 and math.dist(p, q) > along > 0


@pytest.mark.parametrize("railing", [r[0] for r in RAILINGS])
@pytest.mark.parametrize("landing", [0.0, 1.2])
def test_steps(railing, landing):
    params = StepParams(railing=railing, landing=landing, riser=0.18)
    mesh = steps_mesh(params, 0.6)
    assert_clean(mesh)
    assert heights(mesh)[0] == pytest.approx(-0.6)
    # Three steps, and the porch itself is the fourth.
    assert min(v[1] for v in mesh.vertices) == pytest.approx(-landing - 0.9, abs=0.31)
    top = max(v[2] for piece in steps_collision(params, 0.6) for v in piece.vertices)
    assert top == pytest.approx(0.0 if railing == "NONE" else params.railing_height, abs=1e-6)


@pytest.mark.parametrize("shape", [v[0] for v in VENTS])
@pytest.mark.parametrize("slope", [0.0, 0.6])
def test_vents(shape, slope):
    mesh = vent_mesh(VentParams(shape=shape), slope)
    assert_clean(mesh)
    assert set(mesh.materials) == {"Metal"} and heights(mesh)[0] < 0


@pytest.mark.parametrize("mantel", [m[0] for m in MANTELS])
@pytest.mark.parametrize("cap", [c[0] for c in CAPS])
@pytest.mark.parametrize("pots", [0, 3])
def test_fireplaces(mantel, cap, pots):
    for full in (True, False):
        params = FireplaceParams(mantel=mantel, cap=cap, pots=pots, full_height=full)
        assert_clean(fireplace_mesh(params, 2.7))
        for chimney in (chimney_outside(params, 0.15, -0.4, 6.0),
                        chimney_inside(params, 2.7, 6.0)):
            assert_clean(chimney)
            assert set(chimney.materials) == {"Chimney"} and heights(chimney)[1] > 6


def test_footprint_joins_rooms():
    plan = draw(SQUARE)
    plan.add_wall((0, 2), (4, 2), 2.7, 0.15)
    outline, = footprint(Layout(plan))
    assert {(round(x, 3), round(y, 3)) for x, y in outline} == {
        (-0.075, -0.075), (-0.075, 4.075), (4.075, -0.075), (4.075, 4.075)}
