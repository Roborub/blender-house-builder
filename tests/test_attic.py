"""Windows in gables, and rooms with a ceiling that follows the roof."""

import math
from dataclasses import replace

import pytest

from house_builder.attic import spaces
from house_builder.building import build_collision, build_parts, find_gables, footprint, roof_edges
from house_builder.building_params import BuildingParams
from house_builder.exterior_params import SIDINGS, ExteriorParams, PorchParams
from house_builder.materials import CEILING, PLASTER
from house_builder.opening_params import WINDOW, design
from house_builder.openings import Opening, aim, holes_on, place, raised
from house_builder.porch import Site, porch_parts
from house_builder.plan import Layout, area
from test_exterior import assert_clean
from test_plan import ELL, SHAPES, draw

HOUSE = [(0, 0), (10, 0), (10, 6), (0, 6)]  # The east and west walls get the gables.


def gabled(points=HOUSE, **settings):
    layout = Layout(draw(points, thickness=0.2))
    params = BuildingParams(**{"roof": "GABLE", "roof_pitch": 45, **settings})
    layout.gables = find_gables(layout, [params] * len(layout.rooms), [])
    return layout, params


def window(bottom, y=3.0, name="PICTURE", **changes):
    size = {"width": 1.0, "height": 1.0, "bottom": bottom, **changes}
    return Opening(replace(design(WINDOW, name), **size), (10, y), (1, 0))


def length(v):
    return math.hypot(*v)


def vector(mesh, i):
    """Along the normal of a face, and as long as its area."""
    points = mesh.points(i)
    total = [0.0, 0.0, 0.0]
    for p, q in zip(points[1:], points[2:]):
        a, b = ([x - y for x, y in zip(c, points[0])] for c in (p, q))
        for k in range(3):
            total[k] += (a[k - 2] * b[k - 1] - a[k - 1] * b[k - 2]) / 2
    return total


def test_gables_are_found_with_their_height():
    layout, _ = gabled()
    assert set(layout.gables) == {1, 3} and not layout.gables[1].open
    gable = layout.gables[1]
    # The roof starts at the edge of the overhang, 0.4 m from the middle of the wall.
    assert gable.height(3.0) == pytest.approx(2.7 + 3.4, abs=0.02)
    assert gable.lowest(2.0, 4.0) == pytest.approx(2.7 + 2.4, abs=0.02)
    assert gabled(vaulted=True)[0].gables[1].open
    assert not gabled(roof="HIP")[0].gables and not gabled(roof="FLAT")[0].gables


@pytest.mark.parametrize("bottom, vaulted, problem", [
    (1.0, False, ""), (3.0, False, ""), (2.2, False, "It goes through the ceiling"),
    (2.2, True, ""), (3.0, True, ""), (5.0, False, "It doesn't fit under the roof"),
])
def test_where_windows_fit(bottom, vaulted, problem):
    layout, _ = gabled(vaulted=vaulted)
    assert place(layout, [window(bottom)])[0].problem == problem


def test_no_window_above_a_wall_without_a_gable():
    layout, _ = gabled(roof="HIP")
    assert place(layout, [window(3.0)])[0].problem == "It is taller than the wall"


@pytest.mark.parametrize("name", ["PICTURE", "ARCHED", "ROUND"])
@pytest.mark.parametrize("bottom, vaulted", [(3.0, False), (3.0, True), (2.2, True)])
def test_holes_go_through_everything(name, bottom, vaulted):
    layout, params = gabled(vaulted=vaulted)
    placed = place(layout, [window(bottom, name=name)])
    assert not placed[0].problem
    hole = area(holes_on(layout.plan, placed, (1, 0))[0].outline)
    bare, cut = build_parts(layout, params), build_parts(layout, params, placed)
    for mesh in cut.values():
        assert_clean(mesh)

    def total(parts, facing):  # Of upright faces to the east or west.
        return sum(length(vector(parts[n], i)) for n in ("Walls", "Roof", "Ceiling")
                   for i in range(len(parts[n].faces)) if parts[n].normal(i)[0] * facing > 0.99
                   and abs(parts[n].points(i)[0][0] - 10 - facing * 0.1) < 0.01)

    assert total(bare, 1) - total(cut, 1) == pytest.approx(abs(hole), abs=1e-3)
    gone = total(bare, -1) - total(cut, -1)
    assert gone == pytest.approx(abs(hole) if vaulted else 0, abs=1e-3)
    # Above a flat ceiling, a panel closes the view into the roof.
    panel = [i for i in range(len(cut["Walls"].faces)) if cut["Walls"].normal(i)[0] > 0.99
             and abs(cut["Walls"].points(i)[0][0] - 9.9) < 0.01]
    assert bool(panel) != vaulted


def test_a_vaulted_room_is_closed():
    """The ceiling is as wide as the room, and its walls reach up to it all around."""
    for points in (HOUSE, ELL, *SHAPES.values()):
        for roof in ("GABLE", "HIP", "FLAT"):
            layout, params = gabled(points, roof=roof, vaulted=True, crown_trim="NONE")
            mesh = build_parts(layout, params)["Ceiling"]
            assert_clean(mesh)
            sums = [sum(c) for c in zip(*(vector(mesh, i) for i in range(len(mesh.faces))))]
            room = sum(area(r.points) for r in layout.rooms)
            assert sums == pytest.approx([0, 0, -room], abs=0.02)
            assert min(v[2] for v in mesh.vertices) == pytest.approx(2.7)
            if roof != "FLAT":
                assert max(v[2] for v in mesh.vertices) > 3


def test_a_vaulted_room_beside_a_flat_one():
    plan = draw(HOUSE, thickness=0.2)
    plan.add_wall((5, 0), (5, 6), 2.7, 0.2)
    layout = Layout(plan)
    params = BuildingParams(roof="GABLE", roof_pitch=45)
    styles = [replace(params, vaulted=True), params]
    layout.gables = find_gables(layout, styles, [])
    assert sorted(g.open for g in layout.gables.values()) == [False, True]
    mesh = build_parts(layout, params, rooms=styles)["Ceiling"]
    flat = [i for i, m in enumerate(mesh.materials) if m == CEILING and mesh.normal(i)[2] < -0.999]
    assert sum(length(vector(mesh, i)) for i in flat) == pytest.approx(4.8 * 5.8, abs=0.01)
    assert PLASTER in mesh.materials


@pytest.mark.parametrize("siding", [name for name, *_ in SIDINGS])
def test_gable_siding_leaves_the_window_free(siding):
    layout, params = gabled(vaulted=True)
    placed = place(layout, [window(2.2)])
    parts = build_parts(layout, params, placed, exterior=ExteriorParams(siding=siding))
    for name, mesh in parts.items():
        assert_clean(mesh, name)
        for i in range(len(mesh.faces)):
            points = mesh.points(i)
            centre = [sum(c) / len(points) for c in zip(*points)]
            if name != "Collision" and centre[0] > 10.09:
                inside = abs(centre[1] - 3) < 0.49 and 2.21 < centre[2] < 3.19
                assert not inside, (name, centre)


def test_aiming_at_a_gable_and_raising_a_window():
    layout, _ = gabled()
    found = aim(layout, (15, 3, 4.5), (-1, 0, 0))
    assert found[1] == 1 and found[3] == pytest.approx(4.5)
    assert aim(layout, (15, 3, 6.5), (-1, 0, 0)) is None
    params = window(1.0).params
    for z in (2.8, 3.4, 4.5, 6.0):
        up = raised(layout, params, 1, 3.0, z, 0.1)
        assert not place(layout, [replace(window(1.0), params=up)])[0].problem
    assert raised(layout, params, 1, 3.0, 4.03, 0.1).bottom == pytest.approx(3.5)


def test_a_porch_roof_stays_out_of_the_room():
    layout, params = gabled(vaulted=True)
    site = Site(house=footprint(layout), walls=[(*layout.plan.ends(w), 0.1)
                                               for w in layout.plan.walls], roof=params)
    porch, outline = PorchParams(roof="GABLE"), [(2, -2.1), (8, -2.1), (8, -0.1), (2, -0.1)]

    def roof():
        mesh = porch_parts(outline, porch, site)["Roof"]
        assert_clean(mesh)
        return mesh

    def inside(mesh):
        return [v for v in mesh.vertices if v[1] > 0.11 and v[2] < 2.7 + v[1] + 0.39]

    before = roof()
    assert inside(before)
    site.spaces = spaces(layout, [params], roof_edges(layout, [params], []))
    after = roof()
    assert not inside(after)

    def outer(mesh):  # Nothing changed in front of the wall.
        return sum(length(vector(mesh, i)) for i in range(len(mesh.faces))
                   if max(p[1] for p in mesh.points(i)) < 0.11)

    assert outer(after) >= outer(before) - 1e-6


def test_collision_still_builds():
    layout, params = gabled(vaulted=True)
    assert build_collision(layout, params, place(layout, [window(2.2)]))


def test_battens_go_on_from_the_wall_into_the_gable():
    layout, params = gabled()
    placed = place(layout, [window(3.0)])
    parts = build_parts(layout, params, placed, exterior=ExteriorParams(siding="BATTENS"))

    def places(mesh):
        found = [mesh.points(i) for i in range(len(mesh.faces)) if mesh.normal(i)[0] > 0.99]
        return {round(sum(p[1] for p in f) / len(f), 3) for f in found
                if abs(f[0][0] - 10.12) < 1e-3 and len(f) == 4}

    walls, gable = places(parts["Siding"]), places(parts["Eaves"])
    assert len(walls) > 20
    assert len(walls & gable) >= len(walls) - 2
