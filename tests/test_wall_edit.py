import math

import pytest

from house_builder.opening_params import DOOR, WINDOW, design
from house_builder.openings import Opening, place
from house_builder.plan import Layout
from house_builder.wall_edit import (
    move_point, move_wall, snap_corner, snap_offset, snap_split, straight_run,
)
from test_plan import SQUARE, draw


def find(plan, p, q):
    return next(i for i, w in enumerate(plan.walls) if set(plan.ends(w)) == {p, q})


def lines(plan):
    return sorted(tuple(sorted(plan.ends(w))) for w in plan.walls)


def left_of(plan, index, point):
    """1 if a point is on the wall's left, else -1."""
    a, b = plan.ends(plan.walls[index])
    return math.copysign(1, (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0]))


def split_square():
    plan = draw(SQUARE)
    plan.add_wall((2, 0), (2, 4), 2.7, 0.1)
    return plan


def test_moving_an_outer_wall_stretches_the_room():
    plan = draw(SQUARE)
    i = find(plan, (4, 0), (4, 4))
    out = 1.5 * left_of(plan, i, (9, 2))
    assert lines(move_wall(plan, i, out).result()) == lines(draw([(0, 0), (5.5, 0), (5.5, 4), (0, 4)]))
    assert lines(plan) == lines(draw(SQUARE))


def test_a_divided_wall_moves_as_one():
    plan = split_square()
    i = find(plan, (0, 0), (2, 0))
    assert len(straight_run(plan, i)) == 2
    result = move_wall(plan, i, left_of(plan, i, (0, -9))).result()
    assert set(result.points) == {(0, -1), (2, -1), (4, -1), (0, 4), (2, 4), (4, 4)}
    assert len(result.walls) == 7


def test_part_of_a_wall_moves_alone():
    plan = split_square()
    i = find(plan, (0, 0), (2, 0))
    result = move_wall(plan, i, left_of(plan, i, (0, -9)), alone=True).result()
    assert set(result.points) == {
        (0, -1), (2, -1), (2, 0), (4, 0), (0, 4), (2, 4), (4, 4)}
    assert len(Layout(result).rooms) == 2


def test_an_inner_wall_slides_between_the_outer_ones():
    plan = split_square()
    i = find(plan, (2, 0), (2, 4))
    result = move_wall(plan, i, left_of(plan, i, (9, 1))).result()
    assert (3, 0) in result.points and (3, 4) in result.points and (2, 0) not in result.points
    assert len(result.walls) == 7


def test_slanted_neighbours_keep_their_angle():
    plan = draw([(0, 0), (4, 0), (5, 4), (0, 4)])
    i = find(plan, (5, 4), (0, 4))
    result = move_wall(plan, i, 4 * left_of(plan, i, (0, 9))).result()
    assert (6, 8) in result.points and (0, 8) in result.points


def test_doors_and_windows_come_along():
    plan = split_square()
    openings = [
        Opening(design(WINDOW, "PICTURE"), (1, 4), (0, 1)),
        Opening(design(DOOR, "FLUSH"), (2, 1.5), (1, 0)),
        Opening(design(WINDOW, "HUNG"), (4, 1), (1, 0)),
    ]
    walls = [p.wall for p in place(Layout(plan), openings)]
    i = find(plan, (0, 4), (2, 4))
    edit = move_wall(plan, i, left_of(plan, i, (0, 9)))
    moved = edit.carry(openings, walls)
    assert [o.point for o in moved] == [
        pytest.approx((1, 5)), pytest.approx((2, 1.5)), pytest.approx((4, 1))]
    assert [o.front for o in moved] == [pytest.approx(o.front) for o in openings]
    placed = place(Layout(edit.result()), moved)
    assert all(p and not p.problem for p in placed)


def test_a_wall_can_pass_a_window():
    plan = split_square()
    window = Opening(design(WINDOW, "HUNG"), (3, 0), (0, -1))
    walls = [p.wall for p in place(Layout(plan), [window])]
    i = find(plan, (2, 0), (2, 4))
    edit = move_wall(plan, i, 1.7 * left_of(plan, i, (9, 1)))
    spot, = place(Layout(edit.result()), edit.carry([window], walls))
    assert spot and spot.point(edit.result()) == pytest.approx((3, 0)) and not spot.problem


def test_moving_a_corner_turns_its_windows():
    plan = draw(SQUARE)
    window = Opening(design(WINDOW, "PICTURE"), (2, 0), (0, -1))
    walls = [p.wall for p in place(Layout(plan), [window])]
    edit = move_point(plan, plan.points.index((4, 0)), (4, -3))
    moved, = edit.carry([window], walls)
    assert moved.point == pytest.approx((2 * 0.8, -2 * 0.6))
    assert moved.front == pytest.approx((-0.6, -0.8))


def test_dropping_a_corner_on_another_joins_them():
    plan = draw(SQUARE)
    result = move_point(plan, plan.points.index((4, 4)), (4, 0)).result()
    assert len(result.points) == 3 and len(result.walls) == 3


def test_snapping():
    plan = draw([(0, 0), (4, 0), (4, 2.03), (6, 2.03), (6, 4), (0, 4)])
    i = find(plan, (6, 4), (0, 4))
    down = left_of(plan, i, (0, -9))
    assert snap_offset(plan, i, 1.93 * down, 0.1, 0.5) == pytest.approx(1.97 * down)
    assert snap_offset(plan, i, 1.2 * down, 0.1, 0.5) == pytest.approx(1.0 * down)
    assert snap_offset(plan, i, 1.2 * down, 0, 0) == pytest.approx(1.2 * down)
    corner = plan.points.index((6, 4))
    assert snap_corner(plan, corner, (5.96, 5.2), 0.1, 0.5) == pytest.approx((6, 5))
    assert snap_corner(plan, corner, (4.05, 2.0), 0.1, 0.5) == (4, 2.03)
    assert snap_corner(plan, corner, (4.03, 1.04), 0.1, 0.5) == pytest.approx((4, 1))
    i = find(plan, (0, 0), (4, 0))
    assert snap_split(plan, i, 2.05, 0.1, 0.1) == (2, 0)
    assert snap_split(plan, find(plan, (4, 0), (4, 2.03)), 0.0, 0, 0)[1] in (
        pytest.approx(0.15), pytest.approx(1.88))
