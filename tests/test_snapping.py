import pytest

from house_builder.plan import Plan, nearest_wall
from house_builder.snapping import snap
from test_plan import SQUARE, draw

REACH = 0.2


def place(plan, cursor, start=None, grid=0.5, angles=True):
    return snap(plan, cursor, start, REACH, grid, angles)


def test_grid_and_angles():
    assert place(Plan(), (1.3, 2.2)).point == (1.5, 2.0)
    assert place(Plan(), (3.1, 0.3), (0, 0)).point == (3, 0)
    x, y = place(Plan(), (2.0, 2.2), (0, 0)).point
    assert x == pytest.approx(y)
    assert place(Plan(), (3.1, 0.7), (0, 0), angles=False).point == (3, 0.5)
    assert place(Plan(), (3.13, 0.72), (0, 0), grid=0, angles=False).point == (3.13, 0.72)


def test_connects_to_points_and_walls():
    plan = draw(SQUARE)
    assert place(plan, (3.9, 0.1)) == place(plan, (4.1, 0.05), (4, 4))
    assert place(plan, (3.9, 0.1)).kind == "POINT"
    found = place(plan, (2.1, 0.1))
    assert found.point == (2, 0) and found.kind == "WALL"
    found = place(plan, (1.3, 3.9), (1.3, 1))
    assert found.point == (1.3, 4) and found.kind == "WALL"


def test_lines_up_with_the_start_of_the_room():
    plan = draw([(0, 0), (4.37, 0), (4.37, 3.21)], closed=False)
    found = place(plan, (0.1, 3.2), (4.37, 3.21))
    assert found.point == (0, 3.21) and found.guide == (0, 0)


def test_nearest_wall():
    plan = draw(SQUARE)
    assert plan.ends(plan.walls[nearest_wall(plan, (3.95, 2), REACH)]) == ((4, 0), (4, 4))
    assert nearest_wall(plan, (2, 2), REACH) is None


def test_stairs_stand_against_walls():
    from house_builder.snapping import snap_outline

    plan = draw(SQUARE, thickness=0.2)
    box = [(0.25, 0.15), (1.25, 0.15), (1.25, 2), (0.25, 2)]
    start = (0.75, 0.2)
    assert snap_outline(plan, start, box, 0.2) == pytest.approx((-0.15, -0.05))
    assert snap_outline(plan, start, box, 0.1) == pytest.approx((0, -0.05))
    middle = [(x + 1, y + 0.5) for x, y in box]
    assert snap_outline(plan, (1.75, 0.7), middle, 0.2) == (0, 0)
    # What stands in the wall is pushed out, on the side of the mouse.
    inside = [(x - 0.6, y) for x, y in box]
    assert snap_outline(plan, (0.15, 0.2), inside, 0.2) == pytest.approx((0.45, -0.05))
