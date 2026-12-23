"""Lines up doors and windows with others, on the same wall and on other storeys. No ``bpy``."""

from __future__ import annotations

from .guides import Mark, face_length
from .openings import Opening, Placed, place
from .plan import Layout

IN_LINE = 1e-3
EDGE_PULL = 0.15  # In metres. Middles are wanted more often than edges.
SAME_FRONT = 3.0  # How far a storey may stand out over another and still be the same front.
SAME_WALL = 0.5  # The same for walls between rooms.


def _outdoors(layout: Layout, wall: int) -> int | None:
    """The side of an outside wall that faces outdoors."""
    sides = [s for s in (0, 1) if not layout.is_inside((wall, s))]
    return sides[0] if len(sides) == 1 else None


def _facing(layout: Layout, wall: int, side: int):
    d = layout.direction((wall, side))
    return -d[1], d[0]


def across(layout: Layout, wall: int, other: Layout, openings: list[Opening],
           lift: float) -> list[tuple[float, float, float, float]]:
    """The openings of another storey that are above or below a wall.

    Each is its ends in metres along the wall, its bottom and its top. ``openings`` are in
    this storey's space, and so is ``other``, except that it is ``lift`` metres higher.
    """
    a, d = layout.start((wall, 0)), layout.direction((wall, 0))
    out = _outdoors(layout, wall)
    found = []
    for p in place(other, openings):
        if p is None:
            continue
        e = other.direction((p.wall, 0))
        if abs(d[0] * e[1] - d[1] * e[0]) > IN_LINE:
            continue
        x, y = p.point(other.plan)
        away = abs((y - a[1]) * d[0] - (x - a[0]) * d[1])
        side = _outdoors(other, p.wall)
        if (side is None) != (out is None):
            continue
        if out is None:
            if away > SAME_WALL:
                continue
        else:
            m, n = _facing(layout, wall, out), _facing(other, p.wall, side)
            if away > SAME_FRONT or m[0] * n[0] + m[1] * n[1] < 0:
                continue
        u, half = (x - a[0]) * d[0] + (y - a[1]) * d[1], p.params.width / 2
        found.append((u - half, u + half, lift + p.z0, lift + p.z1))
    return found


def line_up(width: float, others) -> list[Mark]:
    """Middle over middle, and edge over edge."""
    marks = []
    for low, high, *rise in others:
        middle = (low + high) / 2
        marks.append(Mark(middle, line=middle, rise=tuple(rise)))
        if abs(high - low - width) > IN_LINE:
            marks.append(Mark(low + width / 2, EDGE_PULL, line=low, rise=tuple(rise)))
            marks.append(Mark(high - width / 2, EDGE_PULL, line=high, rise=tuple(rise)))
    return marks


def space_out(layout: Layout, wall: int, side: int, width: float,
              placed: list[Placed | None]) -> list[Mark]:
    """Halfway between two neighbours, and as far from one as that is from the next."""
    a, d = layout.start((wall, 0)), layout.direction((wall, 0))
    ends = face_length(layout, wall, side)
    taken = []
    for p in placed:
        if p is None:
            continue
        x, y = p.point(layout.plan)
        u = (x - a[0]) * d[0] + (y - a[1]) * d[1]
        away = abs((y - a[1]) * d[0] - (x - a[0]) * d[1])
        if away < IN_LINE and ends[0] < u < ends[1]:
            taken.append((u - p.params.width / 2, u + p.params.width / 2))
    if not taken:
        return []  # Halfway along the wall is a guide already.
    taken.sort()
    edges = [ends[0], *(u for pair in taken for u in pair), ends[1]]
    marks = []
    for low, high in zip(edges[::2], edges[1::2]):
        middle, half = (low + high) / 2, width / 2
        if high - low > width:
            marks.append(Mark(middle, gaps=((low, middle - half), (middle + half, high))))
    for (a0, a1), (b0, b1) in zip(taken, taken[1:]):
        gap = b0 - a1
        if gap <= IN_LINE:
            continue
        for start, own_gap in ((b1 + gap, (b1, b1 + gap)), (a0 - gap - width, (a0 - gap, a0))):
            if not any(low < start + width and start < high for low, high in taken):
                marks.append(Mark(start + width / 2, gaps=((a1, b0), own_gap)))
    return marks
