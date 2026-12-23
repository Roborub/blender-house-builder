"""Guides at halves, thirds and quarters."""

import pytest

from house_builder.guides import face_length, face_span, nearest
from house_builder.opening_params import WINDOW, design
from house_builder.openings import snap_centre
from house_builder.plan import Layout, Plan
from house_builder.snapping import snap
from house_builder.wall_edit import snap_split
from test_plan import SQUARE, draw

BIG = [(0, 0), (12, 0), (12, 6), (0, 6)]
SMALL = design(WINDOW, "PICTURE")


def split_house():
    """A partition divides the south and north walls at 4 m."""
    plan = draw(BIG, thickness=0.2)
    plan.add_wall((4, 0), (4, 6), 2.7, 0.2)
    return Layout(plan)


def south(layout, x):
    """The part of the south wall at x, whichever way it runs."""
    for i, w in enumerate(layout.plan.walls):
        a, b = layout.plan.ends(w)
        if a[1] == b[1] == 0 and min(a[0], b[0]) < x < max(a[0], b[0]):
            inside = 0 if b[0] > a[0] else 1
            return i, inside
    raise AssertionError


def ends(layout, wall, side):
    span = face_span(layout, wall, side)
    return sorted((span.a[0], span.b[0]))


def test_inside_it_is_the_room_and_outside_the_whole_front():
    layout = split_house()
    for x, room in ((2, (0.1, 3.9)), (8, (4.1, 11.9))):
        wall, inside = south(layout, x)
        assert ends(layout, wall, inside) == pytest.approx(room)
        assert ends(layout, wall, 1 - inside) == pytest.approx((-0.1, 12.1))


def test_openings_snap_to_every_guide():
    layout = split_house()
    wall, inside = south(layout, 8)
    low, high = face_length(layout, wall, inside)
    for share in (1 / 4, 1 / 3, 1 / 2, 2 / 3, 3 / 4):
        at = low + (high - low) * share
        for off in (-0.1, 0.1):
            assert snap_centre(layout, SMALL, wall, inside, at + off, 0.1, 0.12) == (
                pytest.approx(at))
    # Without guides, only the grid counts.
    third = low + (high - low) / 3
    free = snap_centre(layout, SMALL, wall, inside, third + 0.01, 0.25, 0.0)
    assert free != pytest.approx(third) and abs(free - third) < 0.14
    assert snap_centre(layout, SMALL, wall, inside, 3.333, 0.0, 0.0) == 3.333


def test_a_guide_without_room_for_the_window_is_left_out():
    plan = draw([(0, 0), (2.4, 0), (2.4, 3), (0, 3)])
    layout = Layout(plan)
    low, high = face_length(layout, 0, 0)
    at = low + (high - low) / 4
    assert snap_centre(layout, SMALL, 0, 0, at, 0.0, 0.12) > at + 0.1


def test_guides_leave_room_between_them():
    assert nearest(0, 12, 3.1, 0.12) == 3
    assert nearest(0, 12, 3.5, 0.12) is None
    assert nearest(0, 1.2, 0.35, 0.12) is None
    assert nearest(0, 1.2, 0.31, 0.12) == pytest.approx(0.3)


def test_walls_start_at_a_part_of_a_wall():
    plan = draw(BIG)
    found = snap(plan, (4.05, 0.1), None, 0.2, 0.5, True)
    assert found.point == pytest.approx((4, 0)) and found.kind == "WALL" and found.span
    found = snap(plan, (3.1, 0.1), None, 0.2, 0.25, True)
    assert found.point == pytest.approx((3, 0))
    found = snap(plan, (4.13, 0.1), None, 0.2, 0.25, True, guides=False)
    assert found.point == pytest.approx((4.25, 0)) and found.span is None
    # Also at a part of a wall on the storey below.
    found = snap(Plan(), (4.05, 0.1), None, 0.2, 0.5, True, plan)
    assert found.point == pytest.approx((4, 0)) and found.kind == "BELOW"


def test_walls_end_in_line_with_a_part_of_a_wall():
    plan = draw([(0, 0), (10, 0)], closed=False)
    found = snap(plan, (3.4, 2.05), (0, 2), 0.2, 0.5, True)
    assert found.point == pytest.approx((10 / 3, 2)) and found.guide == pytest.approx((10 / 3, 0))
    assert snap(plan, (3.4, 2.05), (0, 2), 0.2, 0.5, True, guides=False).point == (3.5, 2)
    # Corners come first, and Ctrl ignores them too.
    plan = draw([(0, 0), (4.37, 0), (4.37, 3.21)], closed=False)
    assert snap(plan, (0.1, 3.2), (4.37, 3.21), 0.2, 0.5, True).guide == (0, 0)
    free = snap(plan, (0.1, 3.2), (4.37, 3.21), 0.2, 0.5, True, guides=False)
    assert free.guide is None and free.point != (0, 3.21)


def test_new_corners_snap_to_every_guide():
    plan = draw(SQUARE)
    assert snap_split(plan, 0, 1.37, 0.12, 0.1) == pytest.approx((4 / 3, 0))
    assert snap_split(plan, 0, 1.37, 0.0, 0.1) == pytest.approx((1.4, 0))
