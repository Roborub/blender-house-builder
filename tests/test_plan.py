import math
import random

import pytest

from house_builder.plan import Layout, Plan, area
from house_builder.polygons import (
    convex_pieces, gable_edges, grow, is_simple, roof_slopes, simplify,
)

SQUARE = [(0, 0), (4, 0), (4, 4), (0, 4)]
ELL = [(0, 0), (8, 0), (8, 3), (3, 3), (3, 6), (0, 6)]
SHAPES = {
    "square": SQUARE,
    "rectangle": [(0, 0), (6, 0), (6, 4), (0, 4)],
    "ell": ELL,
    "tee": [(0, 0), (10, 0), (10, 3), (6.5, 3), (6.5, 8), (3.5, 8), (3.5, 3), (0, 3)],
    "tee_uneven": [(0, 0), (10, 0), (10, 4), (6, 4), (6, 8), (4, 8), (4, 4), (0, 4)],
    "u": [(0, 0), (9, 0), (9, 7), (6, 7), (6, 3), (3, 3), (3, 7), (0, 7)],
    "plus": [(3, 0), (6, 0), (6, 3), (9, 3), (9, 6), (6, 6), (6, 9), (3, 9), (3, 6), (0, 6),
             (0, 3), (3, 3)],
    "notch": [(0, 0), (4, 0), (4, 1), (5, 1), (5, 0), (9, 0), (9, 6), (0, 6)],
    "step": [(0, 0), (4, 0), (4, 0.05), (9, 0.05), (9, 6), (0, 6)],
    "octagon": [(3 * math.cos(math.radians(22.5 + 45 * i)),
                 3 * math.sin(math.radians(22.5 + 45 * i))) for i in range(8)],
    "slanted": [(0, 0), (7, -1), (9, 4), (4, 3), (1, 6)],
}


def draw(*lines, closed=True, height=2.7, thickness=0.15, plan=None):
    plan = plan or Plan()
    for points in lines:
        ends = zip(points, points[1:] + points[:1]) if closed else zip(points, points[1:])
        for p, q in ends:
            plan.add_wall(p, q, height, thickness)
    return plan


def stair_outline(seed):
    """A random outline of right angles, on a grid like the wall tool's."""
    rng = random.Random(seed)
    cells = {(0, 0)}
    while len(cells) < 8:
        x, y = rng.choice(sorted(cells))
        dx, dy = rng.choice(((1, 0), (-1, 0), (0, 1), (0, -1)))
        cells.add((x + dx, y + dy))
    xs = [0]
    ys = [0]
    for _ in range(20):
        xs.append(xs[-1] + rng.choice((1.5, 2, 2.5, 3.1)))
        ys.append(ys[-1] + rng.choice((1.5, 2, 2.5, 3.1)))
    follow = {}
    for x, y in cells:
        for a, b, beside in (
            ((x, y), (x + 1, y), (x, y - 1)), ((x + 1, y), (x + 1, y + 1), (x + 1, y)),
            ((x + 1, y + 1), (x, y + 1), (x, y + 1)), ((x, y + 1), (x, y), (x - 1, y)),
        ):
            if beside not in cells:
                if a in follow:
                    return None  # Two cells touch in one corner only.
                follow[a] = b
    start = min(follow)
    loop, p = [start], follow.pop(start)
    while p != start:
        loop.append(p)
        p = follow.pop(p)
    if follow:
        return None  # A courtyard.
    return simplify([(xs[x + 8], ys[y + 8]) for x, y in loop])


def star(seed):
    rng = random.Random(seed)
    n = rng.randint(4, 9)
    return [
        (r * math.cos(math.tau * i / n), r * math.sin(math.tau * i / n))
        for i, r in enumerate(rng.uniform(2, 7) for _ in range(n))
    ]


OUTLINES = {
    **SHAPES,
    **{f"stairs{s}": o for s in range(60) if (o := stair_outline(s))},
    **{f"star{s}": star(s) for s in range(60)},
}


@pytest.mark.parametrize("gabled", [False, True])
@pytest.mark.parametrize("name", OUTLINES)
def test_roofs_cover_the_outline_without_gaps(name, gabled):
    points = OUTLINES[name]
    gables = gable_edges(points) if gabled else set()
    faces = roof_slopes(points, gables)
    assert {edge for edge, _ in faces} == set(range(len(points)))
    assert sum(area([c[:2] for c in f]) for _, f in faces) == pytest.approx(area(points), rel=1e-3)
    assert all(area([c[:2] for c in f]) > -1e-3 for _, f in faces)
    # Every edge has a neighbour, except around the eaves.
    edges = [e for _, f in faces for e in zip(f, f[1:] + f[:1])]
    assert len(edges) == len(set(edges))
    for a, b in edges:
        assert (b, a) in edges or a[2] == b[2] == 0
    # Each slope climbs at the same rate as it moves away from its own wall.
    for edge, face in faces:
        a, b = points[edge], points[(edge + 1) % len(points)]
        for x, y, z in face:
            inwards = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / math.dist(a, b)
            assert inwards == pytest.approx(0 if edge in gables else z, abs=2e-3)


def test_gables_go_on_the_short_ends():
    assert gable_edges(SHAPES["rectangle"]) == {1, 3}
    assert gable_edges(ELL) == {1, 4}
    assert len(gable_edges(SQUARE)) == 2
    assert gable_edges(SHAPES["octagon"]) == set()


@pytest.mark.parametrize("name", OUTLINES)
def test_convex_pieces_add_up(name):
    pieces = convex_pieces(OUTLINES[name])
    assert sum(area(p) for p in pieces) == pytest.approx(area(OUTLINES[name]))
    for p in pieces:
        assert all(area([p[i - 2], p[i - 1], p[i]]) > -1e-6 for i in range(len(p)))
    assert len(convex_pieces(SQUARE)) == 1 and len(convex_pieces(ELL)) == 2


def test_grow_stays_simple_in_a_narrow_courtyard():
    court = [(0, 0), (5, 0), (5, 5), (2.8, 5), (2.8, 2), (2.2, 2), (2.2, 5), (0, 5)]
    assert is_simple(grow(court, 0.4))
    assert area(grow(SQUARE, 0.5)) == pytest.approx(25)


def test_closed_walls_make_a_room():
    layout = Layout(draw(SQUARE))
    assert len(layout.rooms) == 1 and len(layout.outsides) == 1
    assert area(layout.rooms[0].points) == pytest.approx(3.85**2)
    assert -area(layout.outsides[0].points) == pytest.approx(4.15**2)
    assert not Layout(draw(SQUARE, closed=False)).rooms


def test_dividing_wall_splits_walls_and_rooms():
    plan = draw(SQUARE)
    plan.add_wall((2, 0), (2, 4), 2.7, 0.1)
    assert len(plan.walls) == 7 and len(Layout(plan).rooms) == 2
    # Crossing walls connect in the middle.
    plan.add_wall((-1, 1), (5, 1), 2.7, 0.1)
    layout = Layout(plan)
    assert len(layout.rooms) == 4
    assert len(layout.without_loose_walls().plan.walls) == len(plan.walls) - 2


def test_drawing_over_a_wall_adds_only_the_missing_part():
    plan = draw([(0, 0), (4, 0)], closed=False)
    plan.add_wall((2, 0), (6, 0), 2.7, 0.15)
    assert sorted(plan.length(w) for w in plan.walls) == pytest.approx([2, 2, 2])
    plan.add_wall((0, 0), (6, 0), 2.7, 0.15)
    assert len(plan.walls) == 3


def test_removing_a_wall_rejoins_the_one_it_split():
    plan = draw(SQUARE)
    plan.add_wall((2, 0), (2, 4), 2.7, 0.15)
    index = next(i for i, w in enumerate(plan.walls) if {p[0] for p in plan.ends(w)} == {2})
    plan.remove_wall(index)
    assert [plan.length(w) for w in plan.walls] == pytest.approx([4] * 4)
    assert len(plan.points) == 4 and len(Layout(plan).rooms) == 1


def test_room_inside_a_room():
    plan = draw([(0, 0), (9, 0), (9, 9), (0, 9)], [(3, 3), (5, 3), (5, 5), (3, 5)])
    layout = Layout(plan)
    assert len(layout.rooms) == 2
    around = [layout.enclosing_room(o) for o in layout.outsides]
    assert around.count(None) == 1


def test_short_wall_is_explained():
    with pytest.raises(ValueError, match="too short"):
        Layout(draw([(0, 0), (0.1, 0), (0.1, 4), (0, 4)], thickness=0.3))
