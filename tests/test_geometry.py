import math
from collections import Counter
from dataclasses import replace

import pytest

from house_builder import geometry
from house_builder.meshdata import LIGHTMAP_PADDING, dot, sub
from house_builder.params import HouseParams

HOUSES = [HouseParams()] + [HouseParams.random(seed) for seed in range(40)]
EXTREMES = [
    HouseParams(width=3, depth=3, door_width=2.0),
    HouseParams(width=3, depth=3, window_width=3.0),
    HouseParams(width=30, depth=20, floors=5, window_spacing=1.0),
    HouseParams(roof_pitch=10, roof_thickness=0.05, foundation_height=0.1),
    HouseParams(roof_pitch=55, storey_height=5, roof_overhang=0.8, foundation_height=1.5),
]


def polygon_area(uv):
    return sum(
        a[0] * b[1] - b[0] * a[1] for a, b in zip(uv, uv[1:] + uv[:1])
    ) / 2


def edges(mesh, faces=None):
    count = Counter()
    for face in faces if faces is not None else mesh.faces:
        count.update(zip(face, face[1:] + face[:1]))
    return count


@pytest.mark.parametrize("lod", range(geometry.LOD_COUNT))
@pytest.mark.parametrize("params", HOUSES + EXTREMES)
def test_faces_and_uvs_are_clean(params, lod):
    mesh = geometry.build_lod(params, lod)
    tiling, lightmap = mesh.tiling_uvs(params.texture_size), mesh.lightmap_uvs()
    boxes = {}
    for i, face in enumerate(mesh.faces):
        assert len(face) in (3, 4) and len(set(face)) == len(face)
        points = mesh.points(i)
        normal = mesh.normal(i)
        assert all(abs(dot(sub(p, points[0]), normal)) < 1e-4 for p in points)
        # Positive area: neither flat nor mirrored.
        assert polygon_area(tiling[i]) > 1e-7
        assert polygon_area(lightmap[i]) > 0
        assert all(-1e-9 <= c <= 1 + 1e-9 for uv in lightmap[i] for c in uv)
        box = boxes.setdefault(mesh.islands[i], [1, 1, 0, 0])
        for u, v in lightmap[i]:
            box[:] = min(box[0], u), min(box[1], v), max(box[2], u), max(box[3], v)

    gap = LIGHTMAP_PADDING * 0.99
    ordered = sorted(boxes.values())
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if b[0] >= a[2] + gap:
                break
            assert b[1] >= a[3] + gap or a[1] >= b[3] + gap, "lightmap islands overlap"


@pytest.mark.parametrize("params", HOUSES + EXTREMES)
def test_walls_have_no_cracks(params):
    """Around the wall shell only the bottom edge and the roofline are open."""
    mesh = geometry.MeshData()
    geometry._walls(mesh, params, lod=1)
    count = edges(mesh)
    assert max(count.values()) == 1
    for a, b in count:
        if (b, a) in count:
            continue
        za, zb = mesh.vertices[a][2], mesh.vertices[b][2]
        at_bottom = max(za, zb) < params.foundation_height + 1e-4
        at_roof = min(za, zb) > params.wall_top - 1e-4
        assert at_bottom or at_roof


@pytest.mark.parametrize("params", HOUSES + EXTREMES)
def test_collision_and_roof_are_closed(params):
    roof = geometry.MeshData()
    geometry._roof(roof, params)
    hulls = geometry.build_collision(params)
    for mesh in [roof, *hulls]:
        count = edges(mesh)
        assert max(count.values()) == 1
        assert all((b, a) in count for a, b in count)
    for hull in hulls:  # Convex: every vertex is behind every face.
        for i in range(len(hull.faces)):
            origin, normal = hull.points(i)[0], hull.normal(i)
            assert all(dot(sub(v, origin), normal) < 1e-5 for v in hull.vertices)


@pytest.mark.parametrize("params", HOUSES + EXTREMES)
def test_openings_fit(params):
    doors = 0
    for facade in geometry.facades(params):
        holes = geometry.openings(params, facade)
        doors += sum(o.kind == "door" for o in holes)
        for i, a in enumerate(holes):
            assert a.u0 > 0.1 and a.u1 < facade.length - 0.1
            assert a.z1 < params.wall_top
            for b in holes[i + 1:]:
                assert a.u1 < b.u0 or b.u1 < a.u0 or a.z1 < b.z0 or b.z1 < a.z0
    assert doors == 1


def test_lods_get_cheaper():
    for params in HOUSES:
        counts = [geometry.build_lod(params, i).triangle_count for i in range(3)]
        assert counts[0] > 2 * counts[1] > 4 * counts[2]
    assert geometry.build_lod(HouseParams(), 0).triangle_count < 1500


def test_size_and_ground():
    params = HouseParams()
    mesh = geometry.build_lod(params, 0)
    xs, _, zs = zip(*mesh.vertices)
    assert min(zs) == 0
    assert max(xs) - min(xs) == pytest.approx(params.width + 2 * params.roof_overhang)


def test_texel_density_is_constant():
    params = HouseParams(texture_size=2.0)
    mesh = geometry.build_lod(params, 0)
    for face, uv in zip(range(len(mesh.faces)), mesh.tiling_uvs(2.0)):
        a, b = mesh.points(face)[:2]
        assert math.dist(uv[0], uv[1]) * 2.0 == pytest.approx(math.dist(a, b), abs=1e-6)


def test_params_round_trip_and_repeat():
    params = HouseParams.random(7)
    assert HouseParams.from_json(params.to_json()) == params == HouseParams.random(7)
    assert params != HouseParams.random(8)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"width": 1.0}, "Width"),
        ({"door_height": 2.75}, "Door Height"),
        ({"window_height": 2.0}, "Window Height"),
        ({"roof_pitch": 55.0, "roof_overhang": 0.8}, "roof would hang"),
    ],
)
def test_bad_params_are_explained(change, message):
    with pytest.raises(ValueError, match=message):
        geometry.build_lod(replace(HouseParams(), **change), 0)
