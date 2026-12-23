"""Doors and windows that line up with others."""

from dataclasses import replace

import pytest

from house_builder.alignment import across, line_up, space_out
from house_builder.guides import nearest
from house_builder.opening_params import WINDOW, design
from house_builder.openings import Opening, place, snap_centre
from house_builder.plan import Layout
from test_guides import split_house, south
from test_plan import draw

WINDOW_1M = replace(design(WINDOW, "PICTURE"), width=1.0)
HOUSE = Layout(draw([(0, 0), (12, 0), (12, 6), (0, 6)], thickness=0.2))


def windows(*xs, y=0.0, front=(0, -1), width=1.0):
    return [Opening(replace(WINDOW_1M, width=width), (x, y), front) for x in xs]


def spots(marks, layout, wall):
    a, d = layout.start((wall, 0)), layout.direction((wall, 0))
    return sorted(round(a[0] + d[0] * m.at, 4) for m in marks)


def test_windows_snap_over_those_on_the_floor_below():
    wall, inside = south(HOUSE, 5)
    below = across(HOUSE, wall, HOUSE, windows(1.63, 7.91), -3.0)
    marks = line_up(1.0, below)
    assert spots(marks, HOUSE, wall) == [1.63, 7.91]
    assert marks[0].rise == pytest.approx((WINDOW_1M.bottom - 3, WINDOW_1M.bottom - 3 + WINDOW_1M.height))
    along = HOUSE.start((wall, 0))[0] * -1 + 1.9 if HOUSE.direction((wall, 0))[0] > 0 else (
        HOUSE.start((wall, 0))[0] - 1.9)
    found = snap_centre(HOUSE, WINDOW_1M, wall, 1 - inside, along, 0.1, 0.3, marks)
    assert spots([replace(marks[0], at=found)], HOUSE, wall) == [1.63]


def test_edges_line_up_when_the_widths_differ():
    wall, _ = south(HOUSE, 5)
    marks = line_up(1.0, across(HOUSE, wall, HOUSE, windows(5.0, width=2.0), -3.0))
    assert spots(marks, HOUSE, wall) == [4.5, 5.0, 5.5]


def test_only_the_same_front_counts():
    wall, _ = south(HOUSE, 5)
    assert not across(HOUSE, wall, HOUSE, windows(5, y=6, front=(0, 1)), -3.0)
    side = [Opening(WINDOW_1M, (12, 3), (1, 0))]
    assert not across(HOUSE, wall, HOUSE, side, -3.0)
    for back, count in ((1.0, 1), (4.0, 0)):  # An overhang, and a wing further back.
        other = Layout(draw([(0, back), (12, back), (12, 9), (0, 9)], thickness=0.2))
        assert len(across(HOUSE, wall, other, windows(5, y=back), -3.0)) == count


def test_inner_walls_line_up_with_inner_walls():
    layout = split_house()
    inner = next(i for i, w in enumerate(layout.plan.walls)
                 if {p[0] for p in layout.plan.ends(w)} == {4})
    doors = [Opening(WINDOW_1M, (4, 2), (1, 0)), Opening(WINDOW_1M, (0, 2), (-1, 0))]
    assert len(across(layout, inner, layout, doors, 3.0)) == 1


def test_gaps_between_neighbours_are_shared_out():
    wall, inside = south(HOUSE, 5)
    placed = place(HOUSE, windows(3.0, 5.0))
    marks = space_out(HOUSE, wall, 1 - inside, 0.6, placed)
    # Halfway to both corners and between the two, and the same gap again on either side.
    assert spots(marks, HOUSE, wall) == pytest.approx([1.2, 1.2, 4.0, 6.8, 8.8])
    for mark in marks:
        (a, b), (c, e) = mark.gaps
        assert b - a == pytest.approx(e - c)
    assert space_out(HOUSE, wall, inside, 0.6, []) == []


def test_an_equal_gap_has_to_be_free():
    wall, inside = south(HOUSE, 5)
    placed = place(HOUSE, windows(3.0, 5.0, 7.1))
    marks = space_out(HOUSE, wall, 1 - inside, 1.0, placed)
    assert 7.0 not in spots(marks, HOUSE, wall)


def test_the_middle_of_a_wall_pulls_from_further_away():
    assert nearest(0, 12, 5.6, 0.45) == 6
    assert nearest(0, 12, 3.5, 0.45) != 3
    assert nearest(0, 12, 5.6, 0.12) is None
