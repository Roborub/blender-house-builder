import math
from collections import Counter
from dataclasses import replace

import pytest

from house_builder.meshdata import dot, sub
from house_builder.plan import area, contains
from house_builder.stair_params import BUILDS, RAILINGS, SHAPES, StairParams
from house_builder.stairs import layout, opening, stair_collision, stair_mesh, step_count

RISE, SLAB = 3.0, 0.3
KINDS = [(s[0], left) for s in SHAPES for left in ((False, True) if s[0] != "STRAIGHT" else (False,))]


@pytest.mark.parametrize("shape, left", KINDS)
def test_steps_go_up_evenly_and_do_not_overlap(shape, left):
    params = StairParams(shape=shape, turn_left=left)
    stairs = layout(params, RISE)
    tops = [s.top for s in stairs.steps]
    assert len(tops) == step_count(params, RISE) - 1
    assert all(b - a == pytest.approx(RISE / 16) for a, b in zip([0, *tops], [*tops, RISE]))
    assert all(area(s.outline) > 0 for s in stairs.steps)
    if shape != "SPIRAL":
        whole = sum(area(o) for o in stairs.outline)
        assert whole == pytest.approx(sum(area(s.outline) for s in stairs.steps))
    # Left and right are as seen going up.
    a, b = stairs.exit
    last = stairs.steps[-1].outline
    middle = [sum(p[k] for p in last) / len(last) for k in (0, 1)]
    turn = (b[0] - a[0]) * (middle[1] - a[1]) - (b[1] - a[1]) * (middle[0] - a[0])
    assert turn < 0


@pytest.mark.parametrize("shape, left", KINDS)
def test_the_opening_is_above_the_steps_that_need_it(shape, left):
    params = StairParams(shape=shape, turn_left=left)
    stairs = layout(params, RISE)
    (hole,) = opening(stairs, params, SLAB)
    assert area(hole) > 0
    for step in stairs.steps:
        middle = tuple(sum(p[k] for p in step.outline) / len(step.outline) for k in (0, 1))
        if step.top > RISE - SLAB - params.headroom:
            assert contains(hole, middle)
    a, b = stairs.exit
    out = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
    d = ((b[0] - a[0]) / math.dist(a, b), (b[1] - a[1]) / math.dist(a, b))
    assert not contains(hole, (out[0] - d[1] * 0.1, out[1] + d[0] * 0.1))
    assert contains(hole, (out[0] + d[1] * 0.1, out[1] - d[0] * 0.1))


@pytest.mark.parametrize("shape, left", KINDS)
def test_closed_stairs_have_no_cracks(shape, left):
    mesh = stair_mesh(StairParams(shape=shape, turn_left=left, railing="NONE"), RISE, SLAB)
    if shape == "SPIRAL":
        return  # The pole goes through them.
    edges = Counter(e for f in mesh.faces for e in zip(f, f[1:] + f[:1]))
    assert max(edges.values()) == 1
    for a, b in edges:
        if (b, a) not in edges:
            assert max(mesh.vertices[a][2], mesh.vertices[b][2]) < 1e-6
    assert max(v[2] for v in mesh.vertices) == pytest.approx(RISE * 15 / 16)


@pytest.mark.parametrize("railing", [r[0] for r in RAILINGS])
@pytest.mark.parametrize("build", [b[0] for b in BUILDS])
@pytest.mark.parametrize("shape, left", KINDS)
def test_every_kind_is_clean(shape, left, build, railing):
    params = StairParams(shape=shape, turn_left=left, build=build, railing=railing)
    mesh = stair_mesh(params, RISE, SLAB)
    tiling, lightmap = mesh.tiling_uvs(2.0), mesh.lightmap_uvs()
    for i, face in enumerate(mesh.faces):
        assert len(set(face)) == len(face) > 2
        points, normal = mesh.points(i), mesh.normal(i)
        assert all(abs(dot(sub(p, points[0]), normal)) < 1e-3 for p in points)
        assert area(tiling[i]) > 0 and area(lightmap[i]) > 0
    assert min(v[2] for v in mesh.vertices) > -1e-6
    height = RISE + params.railing_height if railing != "NONE" else RISE * 15 / 16
    assert max(v[2] for v in mesh.vertices) == pytest.approx(height if shape != "SPIRAL" or railing
                                                             != "NONE" else RISE)
    assert mesh.triangle_count < 6000


@pytest.mark.parametrize("build", [b[0] for b in BUILDS])
@pytest.mark.parametrize("shape, left", KINDS)
def test_collision_is_convex_and_closed(shape, left, build):
    params = StairParams(shape=shape, turn_left=left, build=build)
    bare = stair_collision(replace(params, railing="NONE"), RISE, SLAB)
    assert max(v[2] for p in bare for v in p.vertices) <= RISE + 1e-6
    pieces = stair_collision(params, RISE, SLAB)
    assert len(pieces) > len(bare)
    assert max(v[2] for p in pieces for v in p.vertices) == pytest.approx(
        RISE + params.railing_height)
    for piece in pieces:
        edges = Counter(e for f in piece.faces for e in zip(f, f[1:] + f[:1]))
        assert all(edges[b, a] == 1 for a, b in edges)
        for i in range(len(piece.faces)):
            p, n = piece.points(i)[0], piece.normal(i)
            assert all(dot(sub(v, p), n) < 1e-6 for v in piece.vertices)


@pytest.mark.parametrize("railing", ["BALUSTERS", "GLASS", "SOLID"])
@pytest.mark.parametrize("shape, left", KINDS)
def test_railings_are_solid(shape, left, railing):
    """Every point of a handrail is inside of a piece."""
    params = StairParams(shape=shape, turn_left=left, railing=railing)
    pieces = stair_collision(params, RISE, SLAB)[
        len(stair_collision(replace(params, railing="NONE"), RISE)):]
    shown = Counter()
    mesh = stair_mesh(params, RISE, SLAB)
    bare = {tuple(round(c, 4) for c in v)
            for v in stair_mesh(replace(params, railing="NONE"), RISE, SLAB).vertices}
    for v in mesh.vertices:
        if tuple(round(c, 4) for c in v) in bare or v[2] < 0.3:
            continue
        shown[any(all(dot(sub(v, p.points(i)[0]), p.normal(i)) < 0.045 for i in range(len(p.faces)))
                  for p in pieces)] += 1
    assert shown[True] > 20 and shown[False] <= (0 if shape != "SPIRAL" else 16)  # Its pole.


def test_solid_railings_leave_the_way_free():
    params = StairParams(width=1.25)
    pieces = stair_collision(params, RISE, SLAB)
    ramp, *fences = pieces
    assert all(min(abs(v[0]) for v in f.vertices) > 0.5 for f in fences
               if min(v[1] for v in f.vertices) > 0.5 and max(v[2] for v in f.vertices) < RISE)
    walled = stair_collision(params, RISE, SLAB, lambda p: p[0] < -0.4, lambda p: p[0] < -0.4)
    assert 1 < len(walled) < len(pieces)
    assert len(stair_collision(replace(params, railing_top=False), RISE, SLAB)) < len(pieces)


def test_railings_skip_walls():
    params = StairParams()
    free = stair_mesh(params, RISE, SLAB)
    walled = stair_mesh(params, RISE, SLAB, lambda p: p[0] < -0.4, lambda p: p[0] < -0.4)
    assert walled.triangle_count < free.triangle_count
    assert not any(v[2] > RISE and v[0] < -0.5 and 1 < v[1] < 3 for v in walled.vertices)
    none = stair_mesh(params, RISE, SLAB, lambda p: True, lambda p: True)
    assert none.triangle_count == stair_mesh(StairParams(railing="NONE"), RISE, SLAB).triangle_count
