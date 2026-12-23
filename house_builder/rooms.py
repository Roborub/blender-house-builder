"""Recognises rooms again after the walls change. No ``bpy``."""

from __future__ import annotations

import math
from functools import cache, lru_cache

from .plan import Point, area, contains, segment_position


def middle(points: list[Point]) -> Point:
    """A point well inside an outline, for its name and to recognise it by."""
    return _middle(tuple(map(tuple, points)))


@lru_cache(512)  # Every rebuild asks for the same few.
def _middle(points: tuple[Point, ...]) -> Point:
    left, right = min(p[0] for p in points), max(p[0] for p in points)
    low, high = min(p[1] for p in points), max(p[1] for p in points)
    lines = list(zip(points, points[1:] + points[:1]))

    def space(p):
        if not contains(points, p):
            return -1.0
        return min(abs(segment_position(p, a, b)[1]) for a, b in lines)

    best, centre = -1.0, points[0]
    size = max(right - left, high - low) / 2
    candidates = [((left + right) / 2, (low + high) / 2)]
    candidates += [(left + (right - left) * (i + 0.5) / 8, low + (high - low) * (j + 0.5) / 8)
                   for i in range(8) for j in range(8)]
    for _ in range(6):
        for p in candidates:
            found = space(p)
            if found > best + 1e-6:
                best, centre = found, p
        size /= 3
        candidates = [(centre[0] + size * i / 4, centre[1] + size * j / 4)
                      for i in range(-2, 3) for j in range(-2, 3)]
    return centre


def match_rooms(old: list[list[Point]], new: list[list[Point]]) -> list[tuple[int | None, bool]]:
    """The old room that each new one was, or was cut from.

    Returns the old room's number and whether this is still the same room. A room that is
    cut in two stays the larger part. Rooms that moved far are matched with the closest.
    """
    old_middles, new_middles = [middle(p) for p in old], [middle(p) for p in new]

    @cache
    def shared(i, j):
        both = contains(old[i], new_middles[j]) + contains(new[j], old_middles[i])
        if not both:
            return 0.0
        a, b = abs(area(old[i])), abs(area(new[j]))
        return both + min(a, b) / max(a, b)

    pairs = sorted(((-shared(i, j), i, j) for i in range(len(old)) for j in range(len(new))
                    if shared(i, j)))
    same: dict[int, int] = {}
    parent: dict[int, int] = {}
    for _, i, j in pairs:
        if contains(old[i], new_middles[j]):
            parent.setdefault(j, i)
        if j not in same and i not in same.values():
            same[j] = i
    lost = [i for i in range(len(old)) if i not in same.values()]
    found = [j for j in range(len(new)) if j not in same and j not in parent]
    if lost and found:  # Compare their places within the group, in case all of it moved.
        shift = [sum(new_middles[j][k] for j in found) / len(found)
                 - sum(old_middles[i][k] for i in lost) / len(lost) for k in (0, 1)]
        if len(lost) != len(found):
            shift = [0.0, 0.0]
        places = {i: (old_middles[i][0] + shift[0], old_middles[i][1] + shift[1]) for i in lost}
    distances = sorted((math.dist(places[i], new_middles[j]), i, j) for i in lost for j in found)
    for _, i, j in distances:
        if j not in same and i not in same.values():
            same[j] = i
    return [(same[j], True) if j in same else (parent.get(j), False) for j in range(len(new))]
