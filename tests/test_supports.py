from collections import Counter
from dataclasses import replace

import pytest

from house_builder.building import Around, build_collision, build_parts
from house_builder.building_params import SUPPORTS, BuildingParams
from house_builder.meshdata import dot, sub
from house_builder.plan import Layout, Plan, area
from test_rooms import box, covered

UPPER = box(0, 0, 6, 6)
KINDS = [s[0] for s in SUPPORTS]


def around(*below):
    walls = Plan()
    for b in below:
        for p, q in zip(b, b[1:] + b[:1]):
            walls.add_wall(p, q, 2.7, 0.2)
    return Around(below=list(below), ground=-3.0, walls_below=walls)


def upper(curve=0.0):
    plan = Plan()
    for p, q in zip(UPPER, UPPER[1:] + UPPER[:1]):
        plan.add_wall(p, q, 2.7, 0.2)
    if curve:
        plan.curves[plan.points.index((6, 0))] = curve
    return Layout(plan)


def supports(below, curve=0.0, **changes):
    return build_parts(upper(curve), BuildingParams(**changes), around=below).get("Supports")


@pytest.mark.parametrize("curve", [0.0, 2.0])
@pytest.mark.parametrize("below", [[box(0, 0, 3, 6)], [box(0, 0, 3, 3)], [box(1, 1, 5, 5)], []])
@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_is_clean(kind, below, curve):
    mesh = supports(around(*below), curve, support=kind)
    if kind == "NONE" or (not below and kind in {"BRACKETS", "CORBELS", "BEAMS"}):
        assert mesh is None
        return
    tiling, lightmap = mesh.tiling_uvs(2.0), mesh.lightmap_uvs()
    for i, face in enumerate(mesh.faces):
        assert len(set(face)) == len(face) > 2
        points, normal = mesh.points(i), mesh.normal(i)
        assert all(abs(dot(sub(p, points[0]), normal)) < 1e-3 for p in points)
        assert area(tiling[i]) > 0 and area(lightmap[i]) > 0
    assert max(v[2] for v in mesh.vertices) == pytest.approx(-0.15)
    low = min(v[2] for v in mesh.vertices)
    assert low == pytest.approx(-3) if kind in {"PILLARS", "POSTS", "ARCHES", "SOLID"} else low > -2
    # Nothing sticks out from under the room.
    assert all(-0.1001 <= c <= 6.1001 for v in mesh.vertices for c in v[:2])


@pytest.mark.parametrize("below, count", [
    ([box(0, 0, 3, 6)], 6),  # Two corners, and more in between.
    ([box(0, 0, 6, 6)], 0),
    ([], 12),
])
def test_pillars_stand_along_the_outer_edges(below, count):
    params = BuildingParams(support="PILLARS", support_spacing=2.0)
    hulls = build_collision(upper(), params, around=around(*below)).get("Supports", [])
    assert len(hulls) == count
    for hull in hulls:
        assert covered(hull) == pytest.approx(0.09)
        edges = Counter(e for f in hull.faces for e in zip(f, f[1:] + f[:1]))
        assert all(edges[b, a] == 1 for a, b in edges)


def test_supports_stand_on_what_is_further_down():
    below = around(box(0, 0, 3, 6))
    below.lower = [(box(0, 0, 8, 8), -1.0)]
    mesh = supports(below, support="POSTS")
    assert min(v[2] for v in mesh.vertices) == pytest.approx(-1)


def test_a_solid_base_fills_the_space_once():
    params = BuildingParams(support="SOLID")
    hulls = build_collision(upper(), params, around=around(box(0, 0, 3, 6)))["Supports"]
    assert sum(covered(h) for h in hulls) == pytest.approx(3.1 * 6.2)


def test_each_room_has_its_own_supports():
    plan = Plan()
    for b in (box(0, 0, 3, 4), box(3, 0, 6, 4)):
        for p, q in zip(b, b[1:] + b[:1]):
            plan.add_wall(p, q, 2.7, 0.2)
    layout = Layout(plan)
    plain = BuildingParams()
    rooms = [replace(plain, support="POSTS") if min(p[0] for p in r.centre) > 2 else plain
             for r in layout.rooms]
    mesh = build_parts(layout, plain, rooms=rooms, around=around())["Supports"]
    assert min(v[0] for v in mesh.vertices) > 3.05
