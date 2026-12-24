"""Roof sections: roofs over outlines that are drawn apart from the rooms."""

import math
from dataclasses import replace

import pytest
from test_exterior import assert_clean
from test_shape import draw, vector

from house_builder.building import (
    Around, build_collision, build_parts, building_heights, find_gables, footprint,
)
from house_builder.building_params import BuildingParams
from house_builder.exterior_params import ExteriorParams, PorchParams
from house_builder.opening_params import OpeningParams
from house_builder.openings import Opening, place
from house_builder.plan import Layout, area, contains, lerp
from house_builder.porch import Site, porch_collision, porch_parts
from house_builder.section_shape import (
    frame, frames, is_shaped, reshaped, whole, with_section,
)
from house_builder.sections import (
    SectionParams, angles_of, level_of, remains, section, section_at, turned,
)
from house_builder.shape import (
    all_sheets, front_at, sheets_of, with_heights, without_shape,
)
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


def framed(plan, number, above=()):
    layout = Layout(plan)
    level = level_of(plan.sections[number], layout, building_heights(layout))
    return frame(plan, number, layout, level, list(above))


def shaped(*sections, number=0, above=()):
    """The sections with one side of one of them higher, and a gable in front of it."""
    plan = draw(HOUSE, thickness=0.2)
    plan.sections = list(sections)
    made = framed(plan, number, above)
    sheet = all_sheets(made)[0]
    made = with_heights(made, sheet, {i: sheet.points[i][2] + 0.5 for i in sheet.ring[2:4]})
    a, b = sheet.outline[:2]
    made.fronts.append(front_at(all_sheets(made)[0], lerp(a, b, 0.5), 1.5, 40.0))
    return whole(made)


@pytest.mark.parametrize("kind", ["HIP", "GABLE", "SHED", "FLAT"])
def test_a_section_starts_with_its_own_roof_as_cuts(kind):
    plan = draw(HOUSE, thickness=0.2)
    plan.sections = [box(0, 0, 14, 9, roof=kind)]
    made = framed(plan, 0)
    assert whole(made) == plan
    made.part = replace(made.part, base=())  # As if something was changed.
    by_hand = whole(made).sections[0]
    assert is_shaped(by_hand) == (kind != "FLAT")
    before, after = built(plan.sections[0])["Roof"], built(by_hand)["Roof"]
    # The high side of a shed roof slopes on over its wall.
    assert top(after) == pytest.approx(top(before), abs=0.25 if kind == "SHED" else 1e-3)


def test_shaped_sections_grow_together_with_others():
    plain = box(0, 0, 14, 9, roof="HIP"), box(4, -3, 9, 3, roof="HIP")
    for number in (0, 1):
        plan = shaped(*plain, number=number)
        assert is_shaped(plan.sections[number]) and not is_shaped(plan.sections[1 - number])
        assert plan.sections[number].fronts
        parts = built(*plan.sections)
        assert upwards(parts["Roof"]) == pytest.approx(SIZE, abs=0.02)


def test_a_front_gable_alone_keeps_the_settings():
    plan = draw(HOUSE, thickness=0.2)
    plan.sections = [box(0, 0, 14, 9, roof="HIP", roof_pitch=20)]
    made = framed(plan, 0)
    made.fronts.append(front_at(all_sheets(made)[0], (7, 0), 3.0))
    one = whole(made).sections[0]
    assert one.fronts and not is_shaped(one)
    low = top(built(one)["Roof"])
    steep = replace(one, params=replace(one.params, roof_pitch=45.0))
    assert top(built(steep)["Roof"]) > low + 1
    assert "Eaves" in built(one, exterior=ExteriorParams(gable_strips=True))


def test_automatic_roof_of_a_section():
    plan = shaped(box(0, 0, 14, 9, roof="HIP"))
    assert whole(without_shape(framed(plan, 0))).sections == [box(0, 0, 14, 9, roof="HIP")]


def test_shapes_follow_the_outline():
    one = shaped(box(0, 0, 14, 9, roof="HIP")).sections[0]
    moved = reshaped(one, [(x + 2, y - 1) for x, y in one.points])
    assert moved.tops == one.tops and moved.fronts[0].spot == pytest.approx((9, -1))
    assert moved.folds[0].points[0][:2] == pytest.approx(
        (one.folds[0].points[0][0] + 2, one.folds[0].points[0][1] - 1))
    for points in ([(0, 0), (20, 0), (20, 9), (0, 9)], [(0, 0), (14, -3), (14, 9), (0, 9)]):
        plan = draw(HOUSE, thickness=0.2)
        plan.sections = [reshaped(one, points)]
        sheet = sheets_of(framed(plan, 0))[0]
        assert len(sheet.cuts) == len(one.folds) + 3 and sheet.fronts
    higher = replace(one, params=replace(one.params, height=2.0))
    assert top(built(higher)["Roof"]) == pytest.approx(top(built(one)["Roof"]) + 2.0)


def test_shaping_beside_the_storey_above():
    above = [[(-0.1, 3), (8, 3), (8, 9.1), (-0.1, 9.1)]]
    for kind in ("HIP", "GABLE", "SHED", "FLAT"):
        plan = shaped(box(0, 0, 14, 3, roof=kind), box(8, 0, 14, 9, roof=kind), above=above)
        roof = built(*plan.sections, above=above)["Roof"]
        assert not any(contains([(0, 3.05), (7.95, 3.05), (7.95, 9), (0, 9)], p)
                       for p in roof.vertices)


def test_roofs_of_other_rooms_become_sections():
    plan = draw(HOUSE, thickness=0.2)
    plan.add_wall((9, 0), (9, 9), 2.7, 0.2)
    plan.sections = [box(0, 0, 9, 9, roof="HIP")]
    layout = Layout(plan)
    styles = [BuildingParams(roof="HIP", roof_pitch=25.0)] * 2
    found = frames(plan, layout, styles, building_heights(layout), [])
    assert [f.part.number for f in found] == [0, None]
    assert whole(found[1]) == plan
    found[1].fronts.append(front_at(all_sheets(found[1])[0], (11.5, 0), 2.0))
    made = whole(found[1]).sections
    assert len(made) == 2 and is_shaped(made[1]) and made[1].params.roof_pitch == 25.0


def lowered_side(by=-1.5, windows=(), **settings):
    """A house with one section whose front comes down below the top of the walls."""
    plan = draw(HOUSE, thickness=0.2)
    plan.sections = [box(0, 0, 14, 9, roof="GABLE")]
    made = framed(plan, 0)
    sheet = all_sheets(made)[0]
    made = with_heights(made, sheet, {i: sheet.points[i][2] + by for i in (0, 1)})
    layout = Layout(whole(made))
    params = BuildingParams(roof="NONE", **settings)
    layout.gables = find_gables(layout, [params], [])
    placed = place(layout, list(windows))
    return layout, params, placed


def test_walls_and_ceilings_end_at_a_roof_that_comes_down():
    layout, params, _ = lowered_side()
    parts = build_parts(layout, params, [], exterior=ExteriorParams(siding="LAP"))
    front = 2.7 + 0.4 * math.tan(math.radians(35)) - 1.5
    for name in ("Walls", "Siding"):
        assert_clean(parts[name], name)
        found = [p[2] for p in parts[name].vertices if p[1] < 0.2]
        assert max(found) < front + 0.2
        assert max(p[2] for p in parts[name].vertices) == pytest.approx(2.7, abs=0.03)
    low = min(p[2] for p in parts["Ceiling"].vertices)
    assert front < low < front + 0.2
    ceiling = parts["Ceiling"]
    assert sum(vector(ceiling, i)[2] for i in range(len(ceiling.faces))) == pytest.approx(
        -13.8 * 8.8, abs=0.01)
    walls = build_collision(layout, params, [])["Walls"]
    assert min(max(v[2] for v in piece.vertices) for piece in walls) < front + 0.01


def test_building_again_adds_nothing_where_a_roof_comes_down():
    layout, params, _ = lowered_side()
    first, second, painted = (
        build_parts(layout, replace(params, outside_material=name), [],
                    exterior=ExteriorParams(siding="LAP")) for name in ("Red", "Red", "Blue"))
    for name, mesh in first.items():
        assert mesh.faces == second[name].faces and mesh.faces == painted[name].faces, name
    assert first["Siding"].materials == second["Siding"].materials
    assert "ExteriorWall/Blue" in painted["Siding"].materials
    assert "ExteriorWall/Red" not in painted["Siding"].materials


def test_windows_do_not_fit_through_a_roof_that_comes_down():
    window = OpeningParams(kind="WINDOW", width=1.0, height=1.2, bottom=0.9)
    low, high = Opening(window, (7, 0), (0, -1)), Opening(window, (7, 9), (0, 1))
    _, _, placed = lowered_side(windows=[low, high])
    assert placed[0].problem == "It doesn't fit under the roof" and not placed[1].problem


def test_a_higher_section_beside_it_keeps_its_walls():
    layout, params, _ = lowered_side()
    layout.source.sections.append(box(4, 0, 9, 5, roof="HIP"))
    parts = build_parts(Layout(layout.source), params, [])
    assert max(p[2] for p in parts["Walls"].vertices
               if p[1] < -0.09 and 3.99 < p[0] < 9.01) == pytest.approx(2.7)
    sides = [i for i in range(len(parts["Walls"].faces)) if all(
        abs(p[0] - 4) < 1e-3 for p in parts["Walls"].points(i))]
    assert len({round(parts["Walls"].normal(i)[0]) for i in sides}) == 2


def test_a_shaped_roof_stays_when_sections_come():
    plan = draw(HOUSE, thickness=0.2)
    plan.tops = {0: 3.5, 1: 3.5, 2: 2.0, 3: 2.0}
    assert sheets_of(plan)
    added = with_section(plan, box(4, -3, 9, 2))
    assert len(added.sections) == 2 and not added.tops and sheets_of(added) == []
    assert dict(added.sections[0].tops) == pytest.approx(
        {0: 0.8, 1: 0.8, 2: -0.7, 3: -0.7})
    assert with_section(plan, box(0, 0, 14, 9)).sections == [box(0, 0, 14, 9)]
    assert without_shape(added).sections == []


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
