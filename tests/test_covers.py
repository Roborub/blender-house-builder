"""Players can't jump through ceilings and roofs, or fall through them."""

import pytest

from house_builder.building import Around, build_collision, build_parts, find_gables
from house_builder.building_params import BuildingParams
from house_builder.covers import cover_collision, plate
from house_builder.dormers import Dormer
from house_builder.exterior_params import DormerParams, ExteriorParams, PorchParams
from house_builder.materials import kind_of
from house_builder.meshdata import dot, sub
from house_builder.opening_params import WINDOW, design
from house_builder.openings import Opening, place
from house_builder.plan import Layout
from house_builder.porch import Site, porch_parts
from test_exterior import assert_clean
from test_plan import draw
from test_sections import box, lowered_side

HOUSE = [(0, 0), (10, 0), (10, 7), (0, 7)]


def inside(piece, p) -> bool:
    return all(dot(sub(p, piece.points(i)[0]), piece.normal(i)) < 1e-6
               for i in range(len(piece.faces)))


def assert_convex(piece):
    assert_clean(piece)
    for i in range(len(piece.faces)):
        origin, normal = piece.points(i)[0], piece.normal(i)
        assert all(dot(sub(v, origin), normal) < 1e-3 for v in piece.vertices)


def solid_at(pieces, x, y, low=0.5, high=12.0) -> list[float]:
    """The heights at a place where something is solid, in steps of 4 cm."""
    return [z for z in (low + k * 0.04 for k in range(int((high - low) / 0.04)))
            if any(inside(piece, (x, y, z)) for piece in pieces)]


def covered(vaulted=False, roof="GABLE", dormers=(), windows=(), sections=(), around=None):
    plan = draw(HOUSE, thickness=0.2)
    plan.sections = list(sections)
    layout = Layout(plan)
    params = BuildingParams(roof=roof, roof_pitch=40, vaulted=vaulted)
    layout.gables = find_gables(layout, [params], [])
    placed = place(layout, list(windows))
    parts = build_parts(layout, params, placed, around=around or Around(), dormers=dormers)
    return parts, cover_collision(parts, layout, placed, dormers)


@pytest.mark.parametrize("roof", ["HIP", "GABLE", "FLAT"])
@pytest.mark.parametrize("vaulted", [False, True])
def test_ceilings_and_roofs_are_solid(roof, vaulted):
    parts, found = covered(vaulted, roof)
    pieces = [p for group in found.values() for p in group]
    for piece in pieces:
        assert_convex(piece)
    for x, y in ((1, 1), (5, 3.4), (9, 6), (3.3, 5.1)):
        assert solid_at(pieces, x, y)
        assert vaulted or min(solid_at(pieces, x, y)) == pytest.approx(2.7, abs=0.05)
    assert max(v[2] for p in pieces for v in p.vertices) == pytest.approx(
        max(v[2] for v in parts["Roof"].vertices))


def test_a_hole_for_stairs_stays_open():
    hole = [(4, 3), (5, 3), (5, 6), (4, 6)]
    _, found = covered(around=Around(ceiling_holes=[hole]))
    assert not solid_at(found["Ceiling"], 4.5, 4.5) and solid_at(found["Ceiling"], 3.5, 4.5)


def test_windows_in_gables_are_closed():
    look = design(WINDOW, "PICTURE")
    window = Opening(look.__class__(kind=WINDOW, width=1.2, height=1.2, bottom=3.0), (0, 3.5),
                     (-1, 0))
    _, found = covered(vaulted=True, windows=[window])
    assert any(inside(p, (0.0, 3.5, 3.6)) for p in found["Roof"])
    for piece in found["Roof"]:
        assert_convex(piece)


@pytest.mark.parametrize("roof", ["GABLE", "SHED"])
def test_dormers_are_solid_and_open_to_the_room(roof):
    dormer = Dormer(DormerParams(roof=roof), (5, 1.5))
    _, found = covered(vaulted=True, dormers=[dormer])
    assert not dormer.problem
    for piece in found["Dormers"]:
        assert_convex(piece)
    everything = [p for group in found.values() for p in group]
    above = solid_at(everything, 5, 1.8)
    assert min(above) > dormer.z + dormer.height - 0.1  # Not at the slope that was cut open.
    middle = dormer.z + dormer.height / 2
    assert any(inside(p, (5.0, 1.55, middle)) for p in found["Dormers"])  # The window.


def test_sections_that_come_down_and_porches():
    layout, params, placed = lowered_side()
    parts = build_parts(layout, params, placed)
    found = cover_collision(parts, layout, placed)
    low = min(solid_at(found["Ceiling"], 7, 0.5))
    assert low < 2.5 and solid_at(found["Roof"], 7, 0.5)
    walls = build_collision(layout, params, placed)["Walls"]
    assert not any(inside(w, (7.0, 0.5, low)) for w in walls)

    flat = Layout(draw(HOUSE, thickness=0.2))
    outline = [(2, -2), (6, -2), (6, 0), (2, 0)]
    site = Site(house=[box(0, 0, 10, 7).points], ground=-0.4, exterior=ExteriorParams())
    parts = {"Roof": porch_parts(outline, PorchParams(roof="SHED"), site)["Roof"]}
    assert any(kind_of(m) == "Roof" for m in parts["Roof"].materials)
    found = cover_collision(parts, flat)
    heights = solid_at(found["Roof"], 4, -1, 1.0, 5.0)
    assert heights and min(heights) > 2.2


def test_tiny_and_bent_faces():
    assert plate([(0, 0, 0), (0.05, 0, 0), (0, 0.05, 0)], (0.0, 0.0, 1.0)) == []
    corner = [(0, 0, 1), (4, 0, 1), (4, 1, 1), (1, 1, 1), (1, 4, 1), (0, 4, 1)]
    for n, points in (((0.0, 0.0, 1.0), corner), ((0.0, 0.0, -1.0), corner[::-1])):
        pieces = plate(points, n)
        assert len(pieces) == 2
        for piece in pieces:
            assert_convex(piece)
        behind = 1 - n[2] * 0.05
        assert any(inside(p, (0.5, 3.0, behind)) for p in pieces)
        assert not any(inside(p, (3.0, 3.0, behind)) for p in pieces)
