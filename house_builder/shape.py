"""Roofs shaped by hand: walls that go up and down, and cuts where the roof bends. No ``bpy``.

The top of a floor starts out as a flat sheet over its walls. Every corner of the walls can go
up or down. A cut runs straight across the house, from wall to wall, like a loop cut in a mesh.
Its ends, and the places where it crosses other cuts, can go up and down too. Between those
points the sheet is made of as few flat pieces as possible. The roof lies on it, and the walls
and ceilings of the rooms reach up to it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from functools import lru_cache

from .plan import MERGE_DISTANCE, Fold, Layout, Plan, Point, area, contains, crossing, lerp
from .plan import segment_position
from .polygons import clip
from .regions import combine

LOWEST = 0.05  # What is left of a wall that goes all the way down.
SAME = 1e-3  # Heights that differ less than this are level.
KNOT = 0.05  # A height on a cut counts for the crossing this close to it.

Plane = tuple[float, float, float]  # Height at the origin, and its change along x and y.


@dataclass
class Sheet:
    """The top of the walls and rooms that stand together."""

    outline: list[Point]  # Middle lines of the outside walls.
    points: list[tuple[float, float, float]]
    ring: list[int]  # The points around the outside.
    cuts: dict[int, list[int]]  # The points on each cut, by its number in the plan.
    planes: list[Plane] = field(default_factory=list)
    patches: list[tuple[list[Point], int]] = field(default_factory=list)  # Outlines, planes.

    def level(self, plane: int, p) -> float:
        z, x, y = self.planes[plane]
        return z + x * p[0] + y * p[1]

    def plane_at(self, p) -> int | None:
        for dx, dy in ((0, 0), (2e-4, 1e-4), (-2e-4, -1e-4), (1e-4, -2e-4), (-1e-4, 2e-4)):
            q = (p[0] + dx, p[1] + dy)
            found = next((n for outline, n in self.patches if contains(outline, q)), None)
            if found is not None:
                return found
        return None

    def height(self, p) -> float | None:
        plane = self.plane_at(p)
        return None if plane is None else self.level(plane, p)

    def slopes(self):
        """The outline of every flat piece with its height above any point."""
        return [(outline, lambda p, n=n: self.level(n, p)) for outline, n in self.patches]

    def profile(self, a: Point, b: Point) -> list[tuple[float, float]]:
        """The heights along a line: metres from ``a`` and height wherever it bends."""
        length = math.dist(a, b)
        stops = {0.0, 1.0}
        for outline, _ in self.patches:
            for p, q in zip(outline, outline[1:] + outline[:1]):
                hit = crossing(a, b, p, q)
                if hit and 0 < hit[0] < 1 and -1e-6 <= hit[1] <= 1 + 1e-6:
                    stops.add(hit[0])
        stops = sorted(stops)
        result: list[tuple[float, float]] = []
        for s, t in zip(stops, stops[1:]):
            if (t - s) * length < 1e-4:
                continue
            plane = self.plane_at(lerp(a, b, (s + t) / 2))
            if plane is not None:
                for share in (s, t):
                    spot = (share * length, self.level(plane, lerp(a, b, share)))
                    if not result or math.dist(result[-1], spot) > 2e-3:
                        result.append(spot)
        i = 1
        while i < len(result) - 1:
            (u0, z0), (u1, z1), (u2, z2) = result[i - 1:i + 2]
            straight = abs(z0 + (z2 - z0) * (u1 - u0) / (u2 - u0) - z1) < SAME / 2
            if u2 - u0 > 1e-6 and straight:
                result.pop(i)
            else:
                i += 1
        return result


def lower(layout: Layout) -> list[Sheet]:
    """The sheets of a layout. Its walls end below the lowest spot of theirs.

    What is above that belongs to the roof, like the gables of other roofs.
    """
    plan = layout.source
    reach = reach_of(plan)
    sheets = [extended(sheet, reach) for sheet in sheets_of(plan)]
    walls = layout.plan.walls
    for sheet in sheets:
        inside = _grown(sheet.outline, 0.02)
        own = [i for i, w in enumerate(walls)
               if all(contains(inside, p) for p in layout.plan.ends(w))]
        heights = [z for *_, z in sheet.points]
        for i in own:
            a, b = layout.plan.ends(walls[i])
            half, d = walls[i].thickness / 2, layout.direction((i, 0))
            for side in (-half, half):
                line = [(p[0] - d[1] * side + d[0] * more, p[1] + d[0] * side + d[1] * more)
                        for p, more in ((a, -half), (b, half))]
                heights += [z for _, z in sheet.profile(*line)]
        low = max(LOWEST, min(heights))
        for i in own:
            walls[i] = replace(walls[i], height=round(min(walls[i].height, low), 5))
    return sheets


def reach_of(plan: Plan, overhang: float = 0.0) -> float:
    """How far past the middle of the outside walls a sheet has to go on."""
    curve = 0.45 * max(plan.curves.values(), default=0.0)  # Around an inward corner.
    return max((w.thickness for w in plan.walls), default=0.0) / 2 + 0.02 + curve + overhang


def sheets_of(plan: Plan) -> list[Sheet]:
    """The sheets of all outlines in a plan that have a cut or a wall that moved."""
    return [sheet for sheet in all_sheets(plan) if sheet.cuts or any(
        _on(sheet.outline, plan.points[i]) for i in plan.tops)]


def all_sheets(plan: Plan) -> list[Sheet]:
    """The same for every outline, also those that are still flat."""
    key = (tuple(plan.points), tuple(plan.walls), tuple(sorted(plan.tops.items())),
           tuple(plan.folds))
    return list(_all_sheets(*key))


@lru_cache(64)
def _all_sheets(points, walls, tops, folds) -> tuple[Sheet, ...]:
    plan = Plan(list(points), list(walls))
    result = []
    for outline, hollow in outlines_of(plan):
        if not hollow:  # A roof around a courtyard can't have a shape.
            result.append(_sheet(plan, outline, dict(tops), folds))
            _divide(result[-1])
    return tuple(result)


def holed(plan: Plan, p: Point) -> bool:
    """Whether a point is on the outside of rooms around a courtyard."""
    return any(hollow and _on(outline, p) for outline, hollow in outlines_of(plan))


def outlines_of(plan: Plan):
    """The middle lines around connected rooms, and whether there is a courtyard in them."""
    layout = Layout(Plan(list(plan.points), list(plan.walls)))
    rooms = [r.centre for r in layout.rooms if not layout.enclosing_room(r)]
    shapes = combine([rooms], lambda u: u[0] is not None or None).get(True, [])
    return [(shape.points, bool(shape.holes)) for shape in shapes]


def _on(outline, p) -> bool:
    return any(_between(p, a, b) for a, b in zip(outline, outline[1:] + outline[:1]))


def _between(p, a, b, reach: float = MERGE_DISTANCE) -> bool:
    along, away = segment_position(p, a, b)
    return away < reach and -reach < along < math.dist(a, b) + reach


def chord(outline: list[Point], a: Point, b: Point) -> tuple[Point, Point] | None:
    """The line through a and b from wall to wall, where it is closest to those."""
    length = math.dist(a, b)
    if length < 1e-6:
        return None
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    stops = []
    for p, q in zip(outline, outline[1:] + outline[:1]):
        hit = crossing(a, b, p, q)
        if hit and -1e-6 <= hit[1] <= 1 + 1e-6:
            stops.append(hit[0] * length)
    stops.sort()

    def at(t):
        return (a[0] + d[0] * t, a[1] + d[1] * t)

    spans: list[list[float]] = []
    for s, t in zip(stops, stops[1:]):
        middle = at((s + t) / 2)
        if t - s < 0.05 or not contains(outline, middle):
            continue
        beside = [(middle[0] - d[1] * k, middle[1] + d[0] * k) for k in (0.02, -0.02)]
        if not all(contains(outline, p) for p in beside):
            continue  # Along a wall.
        if spans and abs(spans[-1][1] - s) < 1e-6:
            spans[-1][1] = t  # Past an inward corner.
        else:
            spans.append([s, t])
    if not spans:
        return None
    best = max(spans, key=lambda s: min(s[1], length) - max(s[0], 0.0))
    if min(best[1], length) - max(best[0], 0.0) <= 0:
        return None
    return at(best[0]), at(best[1])


def _sheet(plan: Plan, outline, tops, folds) -> Sheet:
    """All points of a sheet with their heights, and the lines between them."""
    points: list[tuple[float, float, float]] = []

    def number(p):
        return next((i for i, q in enumerate(points) if math.dist(p, q[:2]) < MERGE_DISTANCE), None)

    def corner(p):
        for i, q in enumerate(plan.points):
            if math.dist(p, q) < MERGE_DISTANCE:
                if i in tops:
                    return tops[i]
                return max(w.height for w in plan.walls if i in (w.a, w.b))
        return max(w.height for w in plan.walls)

    ring = []
    for p in outline:
        points.append((*p, corner(p)))
        ring.append(len(points) - 1)

    def insert(p, z=None):
        """Add a point to the outside, where it is in the middle of a wall."""
        found = number(p)
        if found is not None:
            return found
        for k, i in enumerate(ring):
            a, b = points[i], points[ring[(k + 1) % len(ring)]]
            if _between(p, a[:2], b[:2]):
                share = segment_position(p, a[:2], b[:2])[0] / math.dist(a[:2], b[:2])
                points.append((*p, a[2] + (b[2] - a[2]) * share if z is None else z))
                ring.insert(k + 1, len(points) - 1)
                return len(points) - 1
        return None

    for i, z in tops.items():
        insert(plan.points[i], z)
    lines = {}
    for k, fold in enumerate(folds):
        ends = chord(outline, fold.points[0][:2], fold.points[-1][:2])
        if ends and not any(all(_between(p, *other[0]) for p in ends) for other in lines.values()):
            lines[k] = ends, fold
    cuts = {}
    for k, (ends, fold) in lines.items():
        cuts[k] = [insert(ends[0], fold.points[0][2]), insert(ends[1], fold.points[-1][2])]
    if any(None in on for on in cuts.values()):
        cuts = {k: on for k, on in cuts.items() if None not in on}
    for k in cuts:
        a, b = lines[k][0]
        for m in cuts:
            hit = crossing(a, b, *lines[m][0]) if m > k else None
            if hit and 1e-6 < hit[0] < 1 - 1e-6 and 1e-6 < hit[1] < 1 - 1e-6:
                p = lerp(a, b, hit[0])
                if number(p) is None:
                    heights = [_knot(lines[n][1], lines[n][0], p) for n in (k, m)]
                    sure = [z for z, exact in heights if exact] or [z for z, _ in heights]
                    points.append((*p, sum(sure) / len(sure)))
    for k, on in cuts.items():
        a, b = (points[i][:2] for i in on)
        inner = [i for i in range(len(points))
                 if i not in on and _between(points[i][:2], a, b, 2e-3)]
        cuts[k] = sorted([*on, *inner], key=lambda i: math.dist(points[i][:2], a))
    return Sheet(outline, points, ring, cuts)


def _knot(fold: Fold, ends, p: Point) -> tuple[float, bool]:
    """The height of a cut at a point, and whether that was set there."""
    for x, y, z in fold.points[1:-1]:
        if math.dist((x, y), p) < KNOT:
            return z, True
    a = ends[0]
    spots = [(0.0, fold.points[0][2])]
    spots += [(math.dist(a, k[:2]), k[2]) for k in fold.points[1:-1]
              if math.dist(a, k[:2]) < math.dist(*ends)]
    spots.append((math.dist(*ends), fold.points[-1][2]))
    spots.sort()
    along = math.dist(a, p)
    for (u0, z0), (u1, z1) in zip(spots, spots[1:]):
        if u0 <= along <= u1 and u1 - u0 > 1e-6:
            return z0 + (z1 - z0) * (along - u0) / (u1 - u0), False
    return spots[-1][1], False


def _divide(sheet: Sheet) -> None:
    """Find the flat pieces between the cuts."""
    cells = [list(sheet.ring)]
    for on in sheet.cuts.values():
        start = 0
        while start < len(on) - 1:
            # Where it crosses cuts that aren't there yet, there is nothing to connect to.
            end = next(e for e in range(start + 1, len(on)) if any(on[e] in c for c in cells))
            path = on[start:end + 1]
            cell = next((c for c in cells if _splits(sheet, c, path)), None)
            if cell is not None:
                first = cell.index(path[0])
                around = cell[first:] + cell[:first]
                last = around.index(path[-1])
                cells.remove(cell)
                cells += [around[:last + 1] + path[-2:0:-1], path[:-1] + around[last:]]
            start = end
    for cell in cells:
        for piece in _flat_pieces(tuple(cell), tuple(sheet.points)):
            sheet.planes.append(_plane([sheet.points[i] for i in piece]))
            sheet.patches.append(([sheet.points[i][:2] for i in piece], len(sheet.planes) - 1))


def _splits(sheet: Sheet, cell, path) -> bool:
    """Whether a part of a cut runs through a cell, between two points of its border."""
    if path[0] not in cell or path[-1] not in cell or any(i in cell for i in path[1:-1]):
        return False
    n = len(cell)
    if (cell.index(path[0]) - cell.index(path[-1])) % n in (1, n - 1):
        return False
    a, b = sheet.points[path[0]][:2], sheet.points[path[-1]][:2]
    return contains([sheet.points[i][:2] for i in cell], lerp(a, b, 0.4999))


def _plane(points) -> Plane:
    x0, y0, z0 = points[0]
    n = [0.0, 0.0, 0.0]
    for p, q in zip(points, points[1:] + points[:1]):
        n[0] += (p[1] - q[1]) * (p[2] + q[2])
        n[1] += (p[2] - q[2]) * (p[0] + q[0])
        n[2] += (p[0] - q[0]) * (p[1] + q[1])
    x, y = -n[0] / n[2], -n[1] / n[2]
    middle = [sum(c) / len(points) for c in zip(*points)]
    return middle[2] - x * middle[0] - y * middle[1], x, y


def _flat_pieces(cell: tuple[int, ...], points) -> list[tuple[int, ...]]:
    """The fewest flat pieces that a cell can be cut into, and the highest of those."""
    @lru_cache(None)
    def best(cell):
        corners = [points[i] for i in cell]
        plane = _plane(corners)
        if all(abs(plane[0] + plane[1] * x + plane[2] * y - z) < SAME for x, y, z in corners):
            size = area([c[:2] for c in corners])
            middle = [sum(c) / len(corners) for c in zip(*corners)]
            if len(corners) > 3:
                middle = _centre([c[:2] for c in corners])
            return 1, -size * (plane[0] + plane[1] * middle[0] + plane[2] * middle[1]), (cell,)
        found = None
        n = len(cell)
        for i in range(n):
            for j in range(i + 2, n):
                if (i, j) == (0, n - 1) or not _sees(corners, i, j):
                    continue
                if n > 8 and found:
                    break  # Any way will do for a cell with many corners.
                one, other = best(cell[i:j + 1]), best(cell[j:] + cell[:i + 1])
                if one and other:
                    both = (one[0] + other[0], one[1] + other[1], one[2] + other[2])
                    if found is None or (both[0], both[1] + 1e-6) < found[:2]:
                        found = both
        return found

    found = best(cell)
    return list(found[2]) if found else [cell]


def _centre(points) -> Point:
    size = x = y = 0.0
    for p, q in zip(points, points[1:] + points[:1]):
        part = p[0] * q[1] - q[0] * p[1]
        size, x, y = size + part, x + (p[0] + q[0]) * part, y + (p[1] + q[1]) * part
    return (x / size / 3, y / size / 3)


def _sees(corners, i: int, j: int) -> bool:
    """Whether the line between two corners stays inside of the outline."""
    outline = [c[:2] for c in corners]
    a, b = outline[i], outline[j]
    if not contains(outline, lerp(a, b, 0.4999)):
        return False
    n = len(outline)
    for k in range(n):
        if k not in (i, j) and _between(outline[k], a, b, 1e-3):
            return False
        if {k, (k + 1) % n} & {i, j}:
            continue
        hit = crossing(a, b, outline[k], outline[(k + 1) % n])
        if hit and 0 < hit[0] < 1 and 0 < hit[1] < 1:
            return False
    return True


def _grown(outline: list[Point], reach: float) -> list[Point]:
    """Every corner of an outline moved so that its edges are ``reach`` further out."""
    result = []
    n = len(outline)
    for i, p in enumerate(outline):
        a, b = outline[i - 1], outline[(i + 1) % n]
        u, v = ((q[0] - r[0], q[1] - r[1]) for q, r in ((p, a), (b, p)))
        lu, lv = math.hypot(*u), math.hypot(*v)
        out0, out1 = (u[1] / lu, -u[0] / lu), (v[1] / lv, -v[0] / lv)
        scale = reach / max(0.1, 1 + out0[0] * out1[0] + out0[1] * out1[1])
        result.append((p[0] + (out0[0] + out1[0]) * scale, p[1] + (out0[1] + out1[1]) * scale))
    return result


def extended(sheet: Sheet, reach: float) -> Sheet:
    """The same sheet going on past the outside walls, for the roof that hangs over them.

    Around a corner two pieces meet where they are equally high.
    """
    ring = [sheet.points[i][:2] for i in sheet.ring]
    far = _grown(ring, reach)
    n = len(ring)
    beside = []  # The plane at each edge of the outside.
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        length = math.dist(a, b)
        middle = lerp(a, b, 0.4999)
        inner = (middle[0] - (b[1] - a[1]) / length * 2e-3, middle[1] + (b[0] - a[0]) / length * 2e-3)
        beside.append(sheet.plane_at(inner) or 0)
    more = []
    for i in range(n):
        j = (i + 1) % n
        rest = [ring[i], far[i], far[j], ring[j]]
        for k, other in ((i, beside[i - 1]), (j, beside[j])):
            p, q = sheet.planes[beside[i]], sheet.planes[other]
            normal = (p[1] - q[1], p[2] - q[2])  # Uphill from the line where both are level.
            if math.hypot(*normal) < 1e-3 or not rest:
                continue
            middle = lerp(ring[i], ring[j], 0.5)
            side = sum((m - c) * x for m, c, x in zip(middle, ring[k], normal))
            if abs(side) < 1e-6:
                continue
            normal = normal if side > 0 else (-normal[0], -normal[1])
            beyond = clip(rest, ring[k], (-normal[0], -normal[1]))
            rest = clip(rest, ring[k], normal)
            if beyond:
                more.append((beyond, other))
        if rest:
            more.append((rest, beside[i]))
    return replace(sheet, patches=sheet.patches + more)


# Changes


def with_heights(plan: Plan, sheet: Sheet, heights: dict[int, float]) -> Plan:
    """The plan with points of a sheet, by number, at other heights."""
    result = plan.copy()
    heights = {i: round(z, 5) for i, z in heights.items()}
    for number in heights.keys() & set(sheet.ring):
        for i, p in enumerate(plan.points):
            if math.dist(p, sheet.points[number][:2]) < MERGE_DISTANCE:
                result.tops[i] = heights[number]
    for k, on in sheet.cuts.items():
        if heights.keys() & set(on):  # All of its points, so that the others stay as they are.
            result.folds[k] = Fold(tuple(
                (*sheet.points[i][:2], heights.get(i, sheet.points[i][2])) for i in on))
    return result


def with_cut(plan: Plan, a: Point, b: Point) -> Plan | None:
    """The plan with a cut through two points, which doesn't change its shape yet."""
    for outline, hollow in outlines_of(plan):
        ends = None if hollow else chord(outline, a, b)
        if not ends:
            continue
        before = next(s for s in all_sheets(plan) if s.outline == outline)
        result = plan.copy()
        number = len(plan.folds)
        result.folds.append(Fold(tuple((*p, 0.0) for p in ends)))
        sheet = _sheet(result, outline, result.tops, result.folds)
        if number not in sheet.cuts:
            return None  # There is one already.

        def height(i):
            p = sheet.points[i][:2]
            z = _along_ring(before, p) if i in sheet.ring else before.height(p)
            return (*p, round(z, 5))

        new = [height(i) for i in sheet.cuts[number]]
        result.folds[number] = Fold(tuple(new))
        for k in before.cuts:  # The cuts that it crosses can bend there from now on.
            first, *middle, last = result.folds[k].points
            middle += [p for i, p in zip(sheet.cuts[number], new)
                       if i in sheet.cuts[k][1:-1]
                       and all(math.dist(p[:2], q[:2]) > KNOT for q in middle)]
            middle.sort(key=lambda q: math.dist(q[:2], first[:2]))
            result.folds[k] = Fold((first, *middle, last))
        return result
    return None


def _along_ring(sheet: Sheet, p: Point) -> float:
    ring = sheet.ring
    for i, j in zip(ring, ring[1:] + ring[:1]):
        a, b = sheet.points[i], sheet.points[j]
        if _between(p, a[:2], b[:2]):
            share = segment_position(p, a[:2], b[:2])[0] / math.dist(a[:2], b[:2])
            return a[2] + (b[2] - a[2]) * min(max(share, 0.0), 1.0)
    return sheet.height(p) or 0.0


def without_cut(plan: Plan, number: int) -> Plan:
    result = plan.copy()
    result.folds.pop(number)
    return result


def without_shape(plan: Plan) -> Plan:
    """The plan with the roof that its rooms' settings give it."""
    result = plan.copy()
    result.tops, result.folds = {}, []
    return result
