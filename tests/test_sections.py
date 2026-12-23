"""Roof sections: roofs over outlines that are drawn apart from the rooms."""

import math

import pytest
from test_exterior import assert_clean
from test_shape import draw, vector

from house_builder.building import Around, build_parts, find_gables, footprint
from house_builder.building_params import BuildingParams
from house_builder.exterior_params import ExteriorParams, PorchParams
from house_builder.plan import Layout, area
from house_builder.porch import Site, porch_collision, porch_parts
from house_builder.sections import (
    SectionParams, angles_of, remains, section, section_at, turned,
)
from house_builder.shape import sheets_of, without_shape
from house_builder.wall_edit import move_wall

HOUSE = [(0, 0), (14, 0), (14, 9), (0, 9)]
SIZE = 14.2 * 9.2


def box(x0, y0, x1, y1, **settings):
    return section([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], SectionParams(**settings))


def built(*sections, above=(), roof="NONE", exterior=ExteriorParams(), **settings):
    plan = draw(HOUSE, thickness=0.2)
    plan.sections = list(sections)
    layout = Layout(plan)
    params = BuildingParams(roof=roof, **settings)
    layout.gables = find_gables(layout, [params], list(above))
    around = Around()
    around.above = list(above)
    parts = build_parts(layout, params, [], exterior=exterior, around=around)
    for name, mesh in parts.items():
        assert_clean(mesh, name)
    return parts


def top(mesh):
    return max(p[2] for p in mesh.vertices)


def upwards(mesh):
    """Zero for a mesh without gaps, apart from the open underside above the rooms."""
    return sum(vector(mesh, i)[2] for i in range(len(mesh.faces)))


def test_outlines_are_tidied():
    one = section([(0, 0), (0, 2), (2, 2), (2, 1), (2, 0)])
    assert len(one.points) == 4 and area(list(one.points)) == pytest.approx(4)
    assert section([(0, 0), (1, 0)]) is None
    assert section([(0, 0), (1, 0), (2, 0)]) is None


def test_directions():
    assert angles_of(box(0, 0, 6, 4)) == [0, 90, 0, 90]
    assert angles_of(turned(box(0, 0, 6, 4))) == [90, 0, 90, 0]
    assert angles_of(box(0, 0, 6, 4, roof="HIP")) == [0] * 4
    low = [angles_of(box(0, 0, 6, 4, roof="SHED", turn=k)).index(0) for k in range(4)]
    assert sorted(low) == [0, 1, 2, 3]


@pytest.mark.parametrize("kind,turn,high", [
    ("HIP", 0, 4.9), ("GABLE", 0, 4.9), ("GABLE", 1, 7.4), ("SHED", 0, 9.7), ("FLAT", 0, 0.0)])
def test_one_section_over_the_whole_house(kind, turn, high):
    roof = built(box(0, 0, 14, 9, roof=kind, turn=turn, roof_pitch=45))["Roof"]
    assert upwards(roof) == pytest.approx(SIZE, abs=0.01)
    reach = 9.2 + 0.3 if kind == "SHED" else high
    assert top(roof) == pytest.approx(2.7 + 0.2 + (reach if high else 0.0), abs=0.02)


def test_the_roof_of_a_room_makes_way():
    assert "Roof" not in built()
    half = built(box(0, 0, 14, 5))["Roof"]  # The rest of the room has no roof.
    assert upwards(half) < SIZE
    roof = built(box(0, 0, 14, 5), roof="HIP")["Roof"]
    assert upwards(roof) == pytest.approx(SIZE, abs=0.3)
    # A section that covers only a part of the room is added to its roof.
    porch = built(box(4, -3, 9, 1, roof="HIP", roof_pitch=20), roof="HIP", roof_pitch=20)["Roof"]
    assert upwards(porch) == pytest.approx(SIZE, abs=0.1)
    assert top(porch) == pytest.approx(top(built(roof="HIP", roof_pitch=20)["Roof"]))


@pytest.mark.parametrize("overhang", [0.3, 0.4, 0.5])
def test_sections_that_overlap_grow_together(overhang):
    """At 0.4 corners used to fall on each other, and a part of the slope went missing."""
    looks = {"roof": "HIP", "roof_pitch": 30, "roof_overhang": overhang}
    roof = built(box(0, 0, 14, 9, **looks), box(8, -1.5, 12, 4, height=0.1, **looks),
                 box(2, -3, 7, 1.25, **looks))["Roof"]
    assert upwards(roof) == pytest.approx(SIZE, abs=0.02)


def test_a_section_inside_of_a_higher_one_is_gone():
    whole = box(0, 0, 14, 9, roof="HIP", roof_pitch=45)
    alone = built(whole)["Roof"]
    both = built(whole, box(5, 3, 9, 6, roof="HIP", roof_pitch=10))["Roof"]
    assert len(both.faces) == len(alone.faces)


def test_tiers_stand_on_walls():
    roof = built(box(0, 0, 14, 9, roof="HIP", roof_pitch=20),
                 box(5, 3, 9, 6, roof="FLAT", height=2.5))["Roof"]
    assert upwards(roof) == pytest.approx(SIZE, abs=0.02)
    assert top(roof) == pytest.approx(2.7 + 2.5 + 0.2)
    walls = [i for i, m in enumerate(roof.materials) if m == "ExteriorWall"]
    assert max(p[2] for i in walls for p in roof.points(i)) == pytest.approx(5.2)


def test_a_lower_section_leans_on_a_tier_beside_it():
    looks = {"roof": "HIP", "roof_pitch": 45}
    level = built(box(0, 0, 8, 9, roof="FLAT"), box(8, 0, 14, 9, **looks))["Roof"]
    lean = built(box(0, 0, 8, 9, roof="FLAT", height=6), box(8, 0, 14, 9, **looks))["Roof"]

    def highest(mesh):
        return max(p[2] for i, m in enumerate(mesh.materials) if m == "Roof" for p in mesh.points(i)
                   if min(q[0] for q in mesh.points(i)) > 7.9)

    # From the walls it slopes up to the tier, instead of to a ridge in its middle.
    assert highest(lean) == pytest.approx(2.9 + 4.9, abs=0.05)
    assert highest(level) == pytest.approx(2.9 + 3.35, abs=0.2)


def test_sections_leave_out_the_storey_above():
    above = [[(4, 3), (14, 3), (14, 9), (4, 9)]]
    roof = built(box(0, 0, 14, 9, roof="HIP"), above=above)["Roof"]
    assert upwards(roof) == pytest.approx(SIZE - 60 - 1.6, abs=0.1)


def test_eaves_stop_inside_other_sections():
    exterior = ExteriorParams(gutters=True, eaves="RAFTERS", siding="LAP", ridge_vent=True)
    small = box(5, 2, 9, 6, roof="HIP", roof_pitch=10)
    buried = built(box(0, 0, 14, 9, roof="HIP", roof_pitch=45), small, exterior=exterior)
    alone = built(box(0, 0, 14, 9, roof="HIP", roof_pitch=45), exterior=exterior)
    assert len(buried["Eaves"].faces) == len(alone["Eaves"].faces)


def test_rooms_open_up_to_the_highest_section():
    parts = built(box(0, 0, 14, 9, roof="HIP", roof_pitch=20), box(5, 0, 9, 9, turn=0,
                  roof_pitch=45), vaulted=True)
    assert top(parts["Ceiling"]) > 5


def test_shaped_roofs_wait_while_there_are_sections():
    plan = draw(HOUSE)
    plan.tops = {0: 4.0}
    assert sheets_of(plan)
    plan.sections = [box(0, 0, 14, 9)]
    assert sheets_of(plan) == []
    assert without_shape(plan).sections == []


def test_sections_follow_the_walls():
    plan = draw(HOUSE)
    plan.sections = [box(0, 0, 14, 9), box(4, -3, 9, 2)]
    front = next(i for i, w in enumerate(plan.walls)
                 if all(p[1] == 0 for p in plan.ends(w)))
    ends = plan.ends(plan.walls[front])
    away = 1.0 if ends[0][0] > ends[1][0] else -1.0
    moved = {min(p[1] for p in move_wall(plan, front, by).result().sections[0].points)
             for by in (away, -away)}
    assert moved == {-1.0, 1.0}
    assert move_wall(plan, front, 1.0).result().sections[1] == plan.sections[1]


def test_picking_takes_the_smallest():
    sections = [box(0, 0, 14, 9), box(4, 2, 9, 5)]
    assert section_at(sections, (5, 3)) == 1
    assert section_at(sections, (1, 1)) == 0
    assert section_at(sections, (-1, 1)) is None


def test_cutting_piece_by_piece():
    square = [(0, 0), (4, 0), (4, 4), (0, 4)]
    holes = [[(1, 1), (2, 1), (2, 2), (1, 2)], [(1.5, 1.5), (3, 1.5), (3, 3), (1.5, 3)]]
    assert sum(area(p) for p in remains(square, holes)) == pytest.approx(16 - 1 - 2.25 + 0.25)
    assert remains(square, [[(-1, -1), (5, -1), (5, 5), (-1, 5)]]) == []


@pytest.mark.parametrize("own", ["SHED", "HIP", "GABLE", "FLAT"])
def test_a_section_takes_the_place_of_a_porch_roof(own):
    outline = [(4, -3), (9, -3), (9, 0), (4, 0)]
    house = footprint(Layout(draw(HOUSE)))
    alone = porch_parts(outline, PorchParams(roof=own), Site(house=house))
    assert alone["Roof"].faces
    beside = [([(8, -3), (14, -3), (14, 0), (8, 0)], 3.1)]
    kept = porch_parts(outline, PorchParams(roof=own), Site(house=house, sections=beside))
    assert len(kept["Roof"].faces) == len(alone["Roof"].faces)
    over = [([(3.8, -2.8), (9, -2.8), (9, 2), (3.8, 2)], 3.1)]
    site = Site(house=house, sections=over)
    parts = porch_parts(outline, PorchParams(roof=own), site)
    assert not parts["Roof"].faces and top(parts["Railings"]) == pytest.approx(3.1)
    posts = [h for h in porch_collision(outline, PorchParams(roof=own), site) if top(h) > 2]
    assert posts and {round(top(h), 3) for h in posts} == {3.1}


def test_porch_posts_reach_a_section():
    outline = [(4, -3), (9, -3), (9, 0), (4, 0)]
    site = Site(house=footprint(Layout(draw(HOUSE))), sections=[(outline, 3.1)])
    parts = porch_parts(outline, PorchParams(roof="SECTION"), site)
    assert not parts["Roof"].faces
    assert math.isclose(top(parts["Railings"]), 3.1)
    bare = porch_parts(outline, PorchParams(roof="SECTION", roof_height=2.4), Site(house=site.house))
    assert math.isclose(top(bare["Railings"]), 2.4)
