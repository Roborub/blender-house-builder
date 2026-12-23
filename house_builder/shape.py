"""Roofs shaped by hand: walls that go up and down, and cuts where the roof bends. No ``bpy``.

The top of a floor starts out as a sheet over its walls. Every corner of the walls can go up or
down. A cut is a straight line across the sheet, like a loop cut in a mesh. It runs from wall to
wall, or stops on the way, usually at another cut. Its ends, and the places where it meets other
cuts, can go up and down too. Between those points the sheet is made of as few flat pieces as
possible. The roof lies on it, and the walls and ceilings of the rooms reach up to it.

Connected rooms share a sheet, except for those in ``Plan.apart``: they each have their own.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from functools import lru_cache

from .plan import MERGE_DISTANCE, Apart, Fold, Front, Layout, Plan, Point, area, contains, crossing, lerp
from .plan import segment_position
from .polygons import clip, convex_pieces
from .regions import combine

LOWEST = 0.05  # What is left of a wall that goes all the way down.
SAME = 1e-3  # Heights that differ less than this are level.
KNOT = 0.05  # A height on a cut counts for the crossing this close to it.
ON = 5e-3  # A cut that stops this close to another one meets it.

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
    holes: list[list[int]] = field(default_factory=list)  # Around other roofs in the middle.
    group: int = 0  # Which heights of the plan it uses, see Plan.tops_of.
    fronts: dict[int, "Fitted"] = field(default_factory=dict)  # By their number in the plan.

    @property
    def rings(self) -> list[list[int]]:
        return [self.ring, *self.holes]

    @property
    def rim(self) -> set[int]:
        return {i for ring in self.rings for i in ring}

    def covers(self, p) -> bool:
        """Whether a place is on this side of the outside, as opposed to over another roof."""
        return _within([[self.points[i][:2] for i in ring] for ring in self.rings], p)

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


@dataclass(frozen=True)
class Fitted:
    """How a gable in front of the roof turned out."""

    feet: tuple[Point, Point]
    peak: Point
    end: Point  # Where its ridge runs into the slope behind it.
    base: float
    top: float

    @property
    def width(self) -> float:
        return math.dist(*self.feet)

    @property
    def pitch(self) -> float:
        return math.degrees(math.atan2(self.top - self.base, self.width / 2))

    def cuts(self) -> list[Fold]:
        """The ridge, and a valley on each side of it."""
        end = (*self.end, self.top)
        return [Fold(((*p, z), end), (False, True))
                for p, z in ((self.peak, self.top), *((foot, self.base) for foot in self.feet))]

    def height(self, p) -> float | None:
        """How high its front is at a place on the wall."""
        if not _between(p, *self.feet, 1e-3):
            return None
        return self.top - (self.top - self.base) * math.dist(p, self.peak) / (self.width / 2)


def lower(layout: Layout) -> list[Sheet]:
    """The sheets of a layout. Connected walls end below the lowest spot of theirs.

    What is above that belongs to the roof, like the gables of other roofs.
    """
    plan = layout.source
    reach = reach_of(plan)
    sheets = [extended(sheet, reach) for sheet in sheets_of(plan)]
    walls = layout.plan.walls
    together: list[tuple[set[int], list[float]]] = []  # Walls and the heights above them.
    for sheet in sheets:
        inside = _grown(sheet.outline, 0.02)
        own = {i for i, w in enumerate(walls)
               if all(contains(inside, p) for p in layout.plan.ends(w))}
        heights = [z for *_, z in sheet.points]
        for i in own:
            a, b = layout.plan.ends(walls[i])
            half, d = walls[i].thickness / 2, layout.direction((i, 0))
            for side in (-half, half):
                line = [(p[0] - d[1] * side + d[0] * more, p[1] + d[0] * side + d[1] * more)
                        for p, more in ((a, -half), (b, half))]
                heights += [z for _, z in sheet.profile(*line)]
        apart = []
        for others, more in together:  # Different roofs over connected rooms.
            if others & own:
                own, heights = own | others, heights + more
            else:
                apart.append((others, more))
        together = [*apart, (own, heights)]
    for own, heights in together:
        low = max(LOWEST, min(heights))
        for i in own:
            walls[i] = replace(walls[i], height=round(min(walls[i].height, low), 5))
    return sheets


def reach_of(plan: Plan, overhang: float = 0.0) -> float:
    """How far past the middle of the outside walls a sheet has to go on."""
    curve = 0.45 * max(plan.curves.values(), default=0.0)  # Around an inward corner.
    return max((w.thickness for w in plan.walls), default=0.0) / 2 + 0.02 + curve + overhang


def sheets_of(plan: Plan) -> list[Sheet]:
    """The sheets with a cut or a wall that moved, and those next to them, with their gables.

    There are none while the storey has roof sections.
    """
    if plan.sections:
        return []
    sheets = all_sheets(plan)
    found = [bool(s.group) or has_shape(plan, s) for s in sheets]
    for _ in sheets if plan.apart else ():
        for k, sheet in enumerate(sheets):
            found[k] = found[k] or any(f and touching(sheet, s) for f, s in zip(found, sheets))
    key = _key(plan)
    return [_with_fronts(*key, tuple(plan.fronts), k) if plan.fronts else sheet
            for k, (sheet, shaped) in enumerate(zip(sheets, found)) if shaped]


@lru_cache(64)
def _with_fronts(points, walls, tops, folds, apart, fronts, number: int) -> Sheet:
    """A sheet with the gables in front of it. Those that don't fit are left out."""
    plan = _plan(points, walls, tops, folds, apart)
    sheet = _all_sheets(points, walls, tops, folds, apart)[number]
    rings = [[sheet.points[i][:2] for i in ring] for ring in sheet.rings]
    cuts = {k: plan.folds[k] for k in sheet.cuts}
    fitted: dict[int, Fitted] = {}
    for n, front in enumerate(fronts):
        found = fit(sheet, front)
        if found is None:
            continue
        fitted[n] = found
        cuts.update({-1 - 3 * n - k: cut for k, cut in enumerate(found.cuts())})
        sheet = _sheet(plan, [sheet.outline, *rings[1:]], sheet.group, cuts, fitted.values())
        _divide(sheet)
    sheet.fronts = fitted
    return sheet


def has_shape(plan: Plan, sheet: Sheet) -> bool:
    """Whether a sheet has a cut or a wall that moved."""
    return bool(sheet.cuts) or any(_on(sheet, plan.points[i]) for i in plan.tops_of(sheet.group))


def touching(one: Sheet, other: Sheet) -> bool:
    """Whether two roofs share a part of a wall."""
    for ring in one.rings:
        for i, j in zip(ring, ring[1:] + ring[:1]):
            a, b = one.points[i][:2], one.points[j][:2]
            for around in other.rings:
                for k, m in zip(around, around[1:] + around[:1]):
                    if shared(a, b, other.points[k][:2], other.points[m][:2]):
                        return True
    return False


def shared(a: Point, b: Point, c: Point, d: Point) -> tuple[float, float] | None:
    """Where the line c-d lies on a-b: metres from a to its start and end."""
    ends = [segment_position(p, a, b) for p in (c, d)]
    if any(away > MERGE_DISTANCE for _, away in ends):
        return None
    low, high = sorted(along for along, _ in ends)
    low, high = max(low, 0.0), min(high, math.dist(a, b))
    return (low, high) if high - low > 0.02 else None


def all_sheets(plan: Plan) -> list[Sheet]:
    """The same for all connected rooms, also those that are still flat, without gables in front.

    These are what the cuts and heights in the plan are about.
    """
    return list(_all_sheets(*_key(plan)))


def _key(plan: Plan):
    return (tuple(plan.points), tuple(plan.walls), tuple(sorted(plan.tops.items())),
            tuple(plan.folds), tuple((a.spot, tuple(sorted(a.tops.items()))) for a in plan.apart))


def _plan(points, walls, tops, folds, apart) -> Plan:
    return Plan(list(points), list(walls), tops=dict(tops), folds=list(folds),
                apart=[Apart(spot, dict(own)) for spot, own in apart])


@lru_cache(64)
def _all_sheets(points, walls, tops, folds, apart) -> tuple[Sheet, ...]:
    plan = _plan(points, walls, tops, folds, apart)
    found = outlines_of(plan)
    owners = []
    for fold in folds:  # The roof that the middle of the cut is in.
        middle = lerp(fold.points[0][:2], fold.points[-1][:2], 0.4999)
        owners.append(next((k for k, (rings, _) in enumerate(found) if _within(rings, middle)),
                           None))
    result = []
    for k, (rings, group) in enumerate(found):
        own = {n: fold for n, fold in enumerate(folds) if owners[n] in (k, None)}
        result.append(_sheet(plan, rings, group, own))
        _divide(result[-1])
    return tuple(result)


def outlines_of(plan: Plan) -> list[tuple[list[list[Point]], int]]:
    """The middle lines around connected rooms that share a roof, and the number of its heights.

    The first line is around all of it. More follow if there are other roofs in the middle.
    """
    layout = Layout(Plan(list(plan.points), list(plan.walls)))
    rooms = [r.centre for r in layout.rooms if not layout.enclosing_room(r)]
    groups = [next((n + 1 for n, a in enumerate(plan.apart) if contains(room, a.spot)), 0)
              for room in rooms]
    shapes = combine([rooms], lambda u: None if u[0] is None else groups[u[0]])
    return [([shape.points, *(h.points for h in shape.holes)], group)
            for group in sorted(shapes) for shape in shapes[group]]


def _within(rings, p) -> bool:
    return contains(rings[0], p) and not any(contains(hole, p) for hole in rings[1:])


def _on(sheet: Sheet, p) -> bool:
    return any(_between(p, sheet.points[i][:2], sheet.points[j][:2])
               for ring in sheet.rings for i, j in zip(ring, ring[1:] + ring[:1]))


def _between(p, a, b, reach: float = MERGE_DISTANCE) -> bool:
    along, away = segment_position(p, a, b)
    return away < reach and -reach < along < math.dist(a, b) + reach


def chord(rings: list[list[Point]], a: Point, b: Point) -> tuple[Point, Point] | None:
    """The line through a and b from wall to wall, where it is closest to those."""
    length = math.dist(a, b)
    if length < 1e-6:
        return None
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    stops = []
    for ring in rings:
        for p, q in zip(ring, ring[1:] + ring[:1]):
            hit = crossing(a, b, p, q)
            if hit and -1e-6 <= hit[1] <= 1 + 1e-6:
                stops.append(hit[0] * length)
    stops.sort()

    def at(t):
        return (a[0] + d[0] * t, a[1] + d[1] * t)

    spans: list[list[float]] = []
    for s, t in zip(stops, stops[1:]):
        middle = at((s + t) / 2)
        if t - s < 0.05 or not _within(rings, middle):
            continue
        beside = [(middle[0] - d[1] * k, middle[1] + d[0] * k) for k in (0.02, -0.02)]
        if not all(_within(rings, p) for p in beside):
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


def _line(rings, fold: Fold) -> tuple[Point, Point] | None:
    """Where a cut starts and ends: at the walls, or before those if it is loose there."""
    a, b = fold.points[0][:2], fold.points[-1][:2]
    ends = chord(rings, a, b)
    if ends is None:
        return None
    length = math.dist(*ends)
    along = [((p[0] - ends[0][0]) * (ends[1][0] - ends[0][0])
              + (p[1] - ends[0][1]) * (ends[1][1] - ends[0][1])) / length for p in (a, b)]
    start = a if fold.loose[0] and along[0] > MERGE_DISTANCE else ends[0]
    end = b if fold.loose[1] and along[1] < length - MERGE_DISTANCE else ends[1]
    return (start, end) if math.dist(start, end) > MERGE_DISTANCE else None


def _sheet(plan: Plan, rings, group: int, folds: dict[int, Fold], fronts=()) -> Sheet:
    """All points of a sheet with their heights, and the lines between them.

    The outside goes up to the ``fronts``.
    """
    points: list[tuple[float, float, float]] = []
    tops = plan.tops_of(group)

    def number(p):
        return next((i for i, q in enumerate(points) if math.dist(p, q[:2]) < MERGE_DISTANCE), None)

    def corner(p):
        for i, q in enumerate(plan.points):
            if math.dist(p, q) < MERGE_DISTANCE:
                if i in tops:
                    return tops[i]
                return max(w.height for w in plan.walls if i in (w.a, w.b))
        return max(w.height for w in plan.walls)

    around = []
    for ring in rings:
        around.append([*range(len(points), len(points) + len(ring))])
        points += [(*p, corner(p)) for p in ring]

    def insert(p, z=None):
        """Add a point to the outside, where it is in the middle of a wall."""
        found = number(p)
        if found is not None:
            return found
        for ring in around:
            for k, i in enumerate(ring):
                a, b = points[i], points[ring[(k + 1) % len(ring)]]
                if _between(p, a[:2], b[:2]):
                    share = segment_position(p, a[:2], b[:2])[0] / math.dist(a[:2], b[:2])
                    points.append((*p, a[2] + (b[2] - a[2]) * share if z is None else z))
                    ring.insert(k + 1, len(points) - 1)
                    return len(points) - 1
        return None

    # Where an inside wall meets a straight outside wall, nothing holds the roof down. Only the
    # corners and the ends of cuts have heights of their own.
    lines = {}
    for k, fold in folds.items():
        ends = _line(rings, fold)
        if ends and not any(all(_between(p, *other[0]) for p in ends) for other in lines.values()):
            lines[k] = ends, fold
    cuts: dict[int, list[int]] = {}
    for k, (ends, fold) in lines.items():
        on = []
        for p, (*_, z) in zip(ends, (fold.points[0], fold.points[-1])):
            i = insert(p, z)
            if i is None:  # It stops before the wall.
                points.append((*p, z))
                i = len(points) - 1
            on.append(i)
        if on[0] != on[1]:
            cuts[k] = on
    for front in fronts:
        for i in {i for ring in around for i in ring}:
            z = front.height(points[i][:2])
            if z is not None:
                points[i] = (*points[i][:2], z)
    for k in cuts:
        a, b = lines[k][0]
        for m in cuts:
            hit = crossing(a, b, *lines[m][0]) if m > k else None
            if hit and all(-ON < share * math.dist(*lines[n][0]) < math.dist(*lines[n][0]) + ON
                           for share, n in zip(hit, (k, m))):
                p = lerp(a, b, hit[0])
                if number(p) is None:
                    heights = [_knot(lines[n][1], lines[n][0], p) for n in (k, m)]
                    sure = [z for z, exact in heights if exact] or [z for z, _ in heights]
                    points.append((*p, sum(sure) / len(sure)))
    for k, on in cuts.items():
        a, b = (points[i][:2] for i in on)
        inner = [i for i in range(len(points))
                 if i not in on and _between(points[i][:2], a, b, ON)]
        cuts[k] = sorted([*on, *inner], key=lambda i: math.dist(points[i][:2], a))
    return Sheet(rings[0], points, around[0], cuts, holes=around[1:], group=group)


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
    edges = _edges(sheet)
    for cell in _cells(sheet, _linked(sheet, edges)):
        for piece in _flat_pieces(tuple(cell), tuple(sheet.points)):
            sheet.planes.append(_plane([sheet.points[i] for i in piece]))
            sheet.patches.append(([sheet.points[i][:2] for i in piece], len(sheet.planes) - 1))


def _edges(sheet: Sheet) -> set[tuple[int, int]]:
    """The lines around the sheet and along its cuts, without those that lead nowhere."""
    edges = {(min(i, j), max(i, j)) for ring in sheet.rings
             for i, j in zip(ring, ring[1:] + ring[:1])}
    edges |= {(min(i, j), max(i, j)) for on in sheet.cuts.values() for i, j in zip(on, on[1:])}
    count: dict[int, int] = {}
    for edge in edges:
        for i in edge:
            count[i] = count.get(i, 0) + 1
    ends = [i for i, n in count.items() if n == 1]
    while ends:
        i = ends.pop()
        edge = next((e for e in edges if i in e), None)
        if edge is None:
            continue
        edges.remove(edge)
        other = edge[0] + edge[1] - i
        count[other] -= 1
        if count[other] == 1:
            ends.append(other)
    return edges


def _walks(sheet: Sheet, edges) -> list[list[int]]:
    """The walks along the lines that keep the same area on their left."""
    points = sheet.points
    around: dict[int, list[int]] = {}
    for i, j in edges:
        around.setdefault(i, []).append(j)
        around.setdefault(j, []).append(i)
    for i, others in around.items():
        others.sort(key=lambda j: math.atan2(points[j][1] - points[i][1],
                                             points[j][0] - points[i][0]))
    walks, seen = [], set()
    for start in [*edges, *((j, i) for i, j in edges)]:
        if start in seen:
            continue
        walk, (i, j) = [], start
        while (i, j) not in seen:
            seen.add((i, j))
            walk.append(i)
            others = around[j]
            i, j = j, others[others.index(i) - 1]  # The sharpest turn to the left.
        walks.append(walk)
    return walks


def _cells(sheet: Sheet, edges) -> list[list[int]]:
    """The areas between the lines."""
    rings = [[sheet.points[i][:2] for i in ring] for ring in sheet.rings]
    result = []
    for walk in _walks(sheet, edges):
        outline = [sheet.points[i][:2] for i in walk]
        if len(walk) < 3 or area(outline) < 1e-6:
            continue
        a, b = outline[:2]
        length, middle = math.dist(a, b), lerp(a, b, 0.4999)
        inner = (middle[0] - (b[1] - a[1]) / length * 1e-4,
                 middle[1] + (b[0] - a[0]) / length * 1e-4)
        if _within(rings, inner):
            result.append(walk)
    return result


def _linked(sheet: Sheet, edges) -> set[tuple[int, int]]:
    """The same lines and more, so that no area has another one in the middle of it."""
    points = sheet.points
    rings = [[points[i][:2] for i in ring] for ring in sheet.rings]

    def free(i, j):
        a, b = points[i][:2], points[j][:2]
        if (min(i, j), max(i, j)) in edges or not _within(rings, lerp(a, b, 0.4999)):
            return False
        for k, m in edges:
            if any(n not in (i, j) and _between(points[n][:2], a, b, 1e-3) for n in (k, m)):
                return False
            hit = None if {i, j} & {k, m} else crossing(a, b, points[k][:2], points[m][:2])
            if hit and 0 < hit[0] < 1 and 0 < hit[1] < 1:
                return False
        return True

    def add(pairs) -> bool:
        for i, j in sorted(pairs, key=lambda e: math.dist(points[e[0]][:2], points[e[1]][:2])):
            if free(i, j):
                edges.add((min(i, j), max(i, j)))
                return True
        return False

    edges = set(edges)
    while True:  # Connect what stands on its own.
        group = {i: i for edge in edges for i in edge}
        for _ in group:
            for i, j in edges:
                group[i] = group[j] = min(group[i], group[j])
            if all(group[i] == group[j] for i, j in edges):
                break
        if len(set(group.values())) < 2 or not add(
                (i, j) for i in group for j in group if group[i] < group[j]):
            break
    while True:  # Lines that connect in one place only would still have the same area around them.
        walk = next((c for c in _cells(sheet, edges) if len(set(c)) < len(c)), None)
        if walk is None or not add((i, j) for i in set(walk) for j in set(walk) if i < j):
            break
    return edges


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
    more = []
    for around in sheet.rings:
        more += _beyond(sheet, [sheet.points[i][:2] for i in around], reach)
    return replace(sheet, patches=sheet.patches + more)


def _beyond(sheet: Sheet, ring: list[Point], reach: float) -> list[tuple[list[Point], int]]:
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
    return more


def capped(sheet: Sheet, level: float) -> Sheet:
    """The same sheet, but level where it would be higher than that."""
    patches = []
    planes = [*sheet.planes, (level, 0.0, 0.0)]
    for outline, n in sheet.patches:
        heights = [sheet.level(n, p) for p in outline]
        if max(heights) <= level + SAME:
            patches.append((outline, n))
        elif min(heights) >= level - SAME:
            patches.append((outline, len(planes) - 1))
        else:
            z, x, y = planes[n]
            away = (level - z) / (x * x + y * y)
            p = (x * away, y * away)  # On the line where it gets that high.
            for piece in convex_pieces(outline):
                for side, number in (((-x, -y), n), ((x, y), len(planes) - 1)):
                    part = clip(piece, p, side)
                    if len(part) > 2 and abs(area(part)) > 1e-7:
                        patches.append((part, number))
    return replace(sheet, planes=planes, patches=patches)


# Changes


def with_heights(plan: Plan, sheet: Sheet, heights: dict[int, float]) -> Plan:
    """The plan with points of a sheet, by number, at other heights."""
    result = plan.copy()
    heights = {i: round(z, 5) for i, z in heights.items()}
    for number in heights.keys() & sheet.rim:
        for i, p in enumerate(plan.points):
            if math.dist(p, sheet.points[number][:2]) < MERGE_DISTANCE:
                result.tops_of(sheet.group)[i] = heights[number]
    for k, on in sheet.cuts.items():
        if heights.keys() & set(on):  # All of its points, so that the others stay as they are.
            result.folds[k] = _fold(sheet, k, heights)
    return result


def _fold(sheet: Sheet, number: int, heights=None) -> Fold:
    """A cut of a sheet as it is stored in the plan."""
    on = sheet.cuts[number]
    rim = sheet.rim
    return Fold(tuple((*sheet.points[i][:2], (heights or {}).get(i, sheet.points[i][2]))
                      for i in on), (on[0] not in rim, on[-1] not in rim))


def with_cut(plan: Plan, a: Point, b: Point,
             loose: tuple[bool, bool] = (False, False)) -> Plan | None:
    """The plan with a cut through two points, which doesn't change its shape yet.

    It goes on to the walls, except at an end that is ``loose``.
    """
    fold = Fold(((*a, 0.0), (*b, 0.0)), loose)
    middle = lerp(a, b, 0.4999)
    for before in sorted(all_sheets(plan), key=lambda s: not s.covers(middle)):
        rings = [[before.points[i][:2] for i in ring] for ring in before.rings]
        ends = _line(rings, fold)
        if not ends:
            continue
        result = plan.copy()
        number = len(plan.folds)
        result.folds.append(Fold(tuple((*p, 0.0) for p in ends), loose))
        sheet = next((s for s in all_sheets(result) if number in s.cuts), None)
        if sheet is None:
            return None  # There is one already.

        def height(i):
            p = sheet.points[i][:2]
            z = _along_rim(before, p) if i in sheet.rim else before.height(p)
            return round(z or 0.0, 5)

        new = {i: height(i) for i in sheet.cuts[number]}
        result.folds[number] = _fold(sheet, number, new)
        for k in before.cuts:  # The cuts that it meets can bend there from now on.
            if new.keys() & set(sheet.cuts[k]):
                result.folds[k] = _with_knots(result.folds[k], [
                    (*sheet.points[i][:2], z) for i, z in new.items() if i in sheet.cuts[k][1:-1]])
        return result
    return None


def _with_knots(fold: Fold, knots) -> Fold:
    first, *middle, last = fold.points
    middle += [p for p in knots if all(math.dist(p[:2], q[:2]) > KNOT for q in middle)]
    middle.sort(key=lambda q: math.dist(q[:2], first[:2]))
    return Fold((first, *middle, last), fold.loose)


def stop_at(sheet: Sheet, a: Point, b: Point) -> Point | None:
    """The first place on the way from a past b where there is a cut."""
    length = math.dist(a, b)
    found = []
    for on in sheet.cuts.values():
        for i, j in zip(on, on[1:]):
            hit = crossing(a, b, sheet.points[i][:2], sheet.points[j][:2])
            if hit and hit[0] * length > 0.1 and -1e-6 <= hit[1] <= 1 + 1e-6:
                found.append(hit[0])
    return lerp(a, b, min(found)) if found else None


def hit(sheet: Sheet, origin, ray) -> tuple[float, float, float] | None:
    """The first place where a line of sight meets a sheet."""
    found = []
    for outline, n in sheet.patches:
        z, x, y = sheet.planes[n]
        falls = ray[2] - x * ray[0] - y * ray[1]
        if abs(falls) > 1e-9:
            t = (z + x * origin[0] + y * origin[1] - origin[2]) / falls
            p = tuple(o + r * t for o, r in zip(origin, ray))
            if t > 0 and contains(outline, p):
                found.append((t, p))
    return min(found)[1] if found else None


def _along_rim(sheet: Sheet, p: Point) -> float:
    for ring in sheet.rings:
        for i, j in zip(ring, ring[1:] + ring[:1]):
            a, b = sheet.points[i], sheet.points[j]
            if _between(p, a[:2], b[:2]):
                share = segment_position(p, a[:2], b[:2])[0] / math.dist(a[:2], b[:2])
                return a[2] + (b[2] - a[2]) * min(max(share, 0.0), 1.0)
    return sheet.height(p) or 0.0


def without_cut(plan: Plan, number: int) -> Plan:
    """The plan without a cut, and without those that only made sense with it."""
    before = _useful(plan)
    result = plan.copy()
    result.folds.pop(number)
    after = _useful(result)
    kept = [k - (k > number) for k in before if k != number]
    result.folds = [f for k, f in enumerate(result.folds) if k in after or k not in kept]
    return result


def _useful(plan: Plan) -> set[int]:
    """The cuts that divide their roof."""
    result = set()
    for sheet in all_sheets(plan):
        edges = _edges(sheet)
        result |= {k for k, on in sheet.cuts.items()
                   if any((min(e), max(e)) in edges for e in zip(on, on[1:]))}
    return result


def slid(plan: Plan, sheet: Sheet, number: int, by: Point) -> Plan | None:
    """The plan with a cut further to the side. It keeps its heights, and the cuts that stop
    at it follow. None if it doesn't fit there."""
    fold = _fold(sheet, number)
    a, b = fold.points[0][:2], fold.points[-1][:2]
    line = tuple((p[0] + by[0], p[1] + by[1]) for p in (a, b))
    ends = list(line)
    for end, i in enumerate((sheet.cuts[number][0], sheet.cuts[number][-1])):
        for k, on in sheet.cuts.items() if fold.loose[end] else ():
            if k != number and i in on[1:-1]:  # It stops at this one, and slides along it.
                c, d = (sheet.points[on[m]][:2] for m in (0, -1))
                hit = crossing(*line, c, d)
                if hit is None or not 0 < hit[1] < 1:
                    return None
                ends[end] = lerp(*line, hit[0])
    rings = [[sheet.points[i][:2] for i in ring] for ring in sheet.rings]
    fitted = _line(rings, Fold(tuple((*p, 0.0) for p in ends), fold.loose))
    if fitted is None or any(loose and math.dist(p, q) > ON
                             for p, q, loose in zip(fitted, ends, fold.loose)):
        return None
    result = plan.copy()
    result.folds[number] = Fold(tuple((*p, z[2]) for p, z in zip(
        fitted, (fold.points[0], fold.points[-1]))), fold.loose)
    knots = []
    for k, on in sheet.cuts.items():
        met = [i for i in on if i in sheet.cuts[number]] if k != number else []
        if not met:
            continue
        other = _fold(sheet, k)
        points = list(other.points)
        c, d = points[0][:2], points[-1][:2]
        hit = crossing(*line, c, d)
        for i in met:
            spot, height = lerp(c, d, hit[1]) if hit else None, sheet.points[i][2]
            if i == sheet.cuts[number][0] or i == sheet.cuts[number][-1]:
                end = 0 if i == sheet.cuts[number][0] else 1
                spot = fitted[end]
            if spot is None:
                return None
            m = on.index(i)
            if m in (0, len(on) - 1):
                if i in sheet.rim:
                    continue  # Both end at the same place on a wall.
                points[m] = (*spot, height)
            else:
                points[m] = (*spot, height)
            if not any(math.dist(spot, p) < ON for p in fitted):
                knots.append((*spot, height))
        points[1:-1] = sorted(points[1:-1], key=lambda p: math.dist(p[:2], points[0][:2]))
        result.folds[k] = Fold(tuple(points), other.loose)
    result.folds[number] = _with_knots(result.folds[number], knots)
    return result if _same_cuts(result, sheet) else None


def _same_cuts(plan: Plan, sheet: Sheet) -> bool:
    """Whether all cuts of a sheet are still there after a change."""
    found = {k for s in all_sheets(plan) for k in s.cuts}
    return sheet.cuts.keys() <= found


def with_point_at(plan: Plan, sheet: Sheet, number: int, p: Point) -> Plan | None:
    """The plan with a point of its cuts in another place. Everything that meets there follows.

    A point on a wall stays on it.
    """
    old = sheet.points[number]
    if number in sheet.rim:
        if any(math.dist(old[:2], q) < MERGE_DISTANCE for q in plan.points):
            return None  # A corner of the walls.
        ring = next(r for r in sheet.rings if number in r)
        k = ring.index(number)
        a, b = (sheet.points[ring[m % len(ring)]][:2] for m in (k - 1, k + 1))
        along = min(max(segment_position(p, a, b)[0], 0.05), math.dist(a, b) - 0.05)
        p = lerp(a, b, along / math.dist(a, b))
    elif not sheet.covers(p) or _on(sheet, p):
        return None
    result = plan.copy()
    for k, on in sheet.cuts.items():
        if number not in on:
            continue
        fold, m = _fold(sheet, k), on.index(number)
        points = list(fold.points)
        points[m] = (*p, old[2])
        if m in (0, len(on) - 1):
            first, last = points[0][:2], points[-1][:2]
            if math.dist(first, last) < 0.05:
                return None
            for i in range(1, len(points) - 1):  # The others stay on the line.
                spot = segment_position(points[i][:2], first, last)[0] / math.dist(first, last)
                if on[i] in sheet.rim or not 0 < spot < 1:
                    return None
                if sum(on[i] in o for o in sheet.cuts.values()) > 1:
                    here = _meeting(sheet, k, on[i], first, last)
                    spot = spot if here is None else here
                points[i] = (*lerp(first, last, spot), points[i][2])
            result.folds[k] = Fold(tuple(points), fold.loose)
        else:  # It bends there, so it becomes two.
            result.folds[k] = Fold(tuple(points[:m + 1]), (fold.loose[0], True))
            result.folds.append(Fold(tuple(points[m:]), (True, fold.loose[1])))
    return result if _same_cuts(result, sheet) else None


def _meeting(sheet: Sheet, cut: int, point: int, first: Point, last: Point) -> float | None:
    """Where a cut that turned meets the other one through one of its points now."""
    for k, on in sheet.cuts.items():
        if k != cut and point in on[1:-1]:
            hit = crossing(first, last, sheet.points[on[0]][:2], sheet.points[on[-1]][:2])
            if hit and 0 < hit[0] < 1:
                return hit[0]
    return None


def _level_run(sheet: Sheet, front: Front) -> tuple[Point, Point, float] | None:
    """The straight and level part of the outside around a gable, and how high it is."""
    for ring in sheet.rings:
        n = len(ring)
        corners = [sheet.points[i] for i in ring]
        for k in range(n):
            a, b = corners[k], corners[(k + 1) % n]
            across = (a[1] - b[1]) * front.inward[0] + (b[0] - a[0]) * front.inward[1]
            if across <= 0 or not _between(front.spot, a[:2], b[:2]) or abs(a[2] - b[2]) > 0.01:
                continue

            def goes_on(p, a=a, b=b):
                return abs(p[2] - a[2]) < 0.01 and (
                    segment_position(p, a[:2], b[:2])[1] < MERGE_DISTANCE)

            first, last = k, k + 1
            while last - first < n and goes_on(corners[(first - 1) % n]):
                first -= 1
            while last - first < n and goes_on(corners[(last + 1) % n]):
                last += 1
            return corners[first % n][:2], corners[last % n][:2], a[2]
    return None


def fit(sheet: Sheet, front: Front) -> Fitted | None:
    """A gable whose ridge runs into the slope behind the wall, at most as high as that goes.

    It gets smaller where it doesn't fit. None if no slope goes up from there.
    """
    run = _level_run(sheet, front)
    if run is None:
        return None
    a, b, base = run
    length = math.dist(a, b)
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    along = segment_position(front.spot, a, b)[0]
    p = lerp(a, b, along / length)
    plane = sheet.plane_at((p[0] - d[1] * 0.02, p[1] + d[0] * 0.02))
    if plane is None:
        return None
    _, x, y = sheet.planes[plane]
    uphill = -x * d[1] + y * d[0]
    if uphill < 0.05:
        return None
    inwards = (p[0] - d[1], p[1] + d[0])
    top = stop_at(sheet, p, inwards)
    farthest = math.dist(p, top) if top else math.inf
    ends = [segment_position(sheet.points[i][:2], a, b) for on in sheet.cuts.values()
            for i in (on[0], on[-1])]
    half = min(front.width / 2, along - 0.05, length - along - 0.05)
    while half > 0.3:
        deep = min(half * math.tan(math.radians(front.pitch)) / uphill, farthest)
        if farthest - deep < 0.1:
            deep = farthest  # Its ridge meets the one of the house.
        end = (p[0] - d[1] * deep, p[1] + d[0] * deep)
        feet = tuple(lerp(a, b, (along + side) / length) for side in (-half, half))
        spots = [lerp(q, end, t) for q in (*feet, p) for t in (0.03, 0.5, 0.97)]
        stops = [(q, stop_at(sheet, q, end)) for q in feet]
        crossed = any(stop and math.dist(q, stop) < math.dist(q, end) - 0.02 for q, stop in stops)
        taken = any(away < MERGE_DISTANCE and abs(u - along) < half - MERGE_DISTANCE
                    for u, away in ends)
        if not crossed and not taken and all(sheet.plane_at(q) == plane for q in spots):
            return Fitted(feet, p, end, base, base + deep * uphill)
        half *= 0.98
    return None


def front_at(sheet: Sheet, p: Point, width: float, pitch: float | None = None) -> Front | None:
    """A new gable around a place on an outside wall, as steep as the slope behind it."""
    for ring in sheet.rings:
        for i, j in zip(ring, ring[1:] + ring[:1]):
            a, b = sheet.points[i][:2], sheet.points[j][:2]
            if _between(p, a, b):
                length = math.dist(a, b)
                inward = ((a[1] - b[1]) / length, (b[0] - a[0]) / length)
                if pitch is None:
                    plane = sheet.plane_at((p[0] + inward[0] * 0.02, p[1] + inward[1] * 0.02))
                    pitch = 20.0 if plane is None else max(20.0, math.degrees(
                        math.atan(math.hypot(*sheet.planes[plane][1:]))))
                return Front(tuple(p), inward, width, pitch)
    return None


def flattened(plan: Plan, sheet: Sheet) -> Plan:
    """The plan with a level roof at the top of the walls, and no cuts."""
    result = plan.copy()
    result.folds = [f for k, f in enumerate(plan.folds) if k not in sheet.cuts]
    result.fronts = [f for f in plan.fronts if not _on(sheet, f.spot)]
    for i, p in enumerate(plan.points):
        if _on(sheet, p):
            result.tops_of(sheet.group)[i] = max(
                w.height for w in plan.walls if i in (w.a, w.b))
    return result


def without_shape(plan: Plan) -> Plan:
    """The plan with the roof that its rooms' settings give it."""
    result = plan.copy()
    result.tops, result.folds, result.apart = {}, [], []
    result.fronts, result.sections = [], []
    return result


# From a roof with slopes, and roofs for single rooms


def from_slopes(plan: Plan, sheet: Sheet, slopes, tolerance: float = 0.02) -> Plan | None:
    """The plan with a sheet that has the shape of a roof: outlines of its slopes with heights.

    None if it can't have that shape, because the roof has steps.
    """
    points: list[tuple[float, float, float]] = []

    def number(p):
        for i, q in enumerate(points):
            if math.dist(p[:2], q[:2]) < MERGE_DISTANCE:
                return i
        points.append(tuple(p))
        return len(points) - 1

    faces = [[number(p) for p in corners] for corners in slopes]
    for corners, face in zip(slopes, faces):
        if any(abs(points[i][2] - p[2]) > tolerance for i, p in zip(face, corners)):
            return None
    sides: dict[tuple[int, int], list[int]] = {}
    for n, face in enumerate(faces):
        for i, j in zip(face, face[1:] + face[:1]):
            if i == j:
                continue
            a, b = points[i][:2], points[j][:2]
            on = sorted((math.dist(a, points[k][:2]), k) for k in range(len(points))
                        if k in (i, j) or _between(points[k][:2], a, b, ON)
                        and math.dist(a, points[k][:2]) < math.dist(a, b))
            for (_, k), (_, m) in zip(on, on[1:]):
                sides.setdefault((min(k, m), max(k, m)), []).append(n)
    planes = [_plane([points[i] for i in dict.fromkeys(face)]) for face in faces]
    lines = []
    for (i, j), beside in sides.items():
        if _on(sheet, lerp(points[i][:2], points[j][:2], 0.5)):
            continue
        if len(beside) > 1 and math.dist(planes[beside[0]][1:], planes[beside[1]][1:]) < 1e-3:
            continue
        lines.append([i, j])
    joined = True
    while joined:  # Lines that go straight on are one cut.
        joined = False
        for one in lines:
            for other in lines:
                if one is other or joined:
                    continue
                for way in (other, other[::-1]):
                    a, b, c, d = (points[k][:2] for k in (one[0], one[-1], way[0], way[-1]))
                    if one[-1] == way[0] and segment_position(b, a, d)[1] < 2e-3 and (
                            (b[0] - a[0]) * (d[0] - c[0]) + (b[1] - a[1]) * (d[1] - c[1]) > 0):
                        one += way[1:]
                        lines.remove(other)
                        joined = True
                        break
            if joined:
                break
    result = plan.copy()
    tops = result.tops_of(sheet.group)
    for i, p in enumerate(plan.points):
        if _on(sheet, p):
            here = next((q[2] for q in points if math.dist(q[:2], p) < MERGE_DISTANCE), None)
            if here is not None:
                tops[i] = round(here, 5)
    for line in lines:
        ends = [not _on(sheet, points[k][:2]) for k in (line[0], line[-1])]
        result.folds.append(Fold(tuple((*points[k][:2], round(points[k][2], 5)) for k in line),
                                 tuple(ends)))
    made = next(s for s in all_sheets(result) if s.outline == sheet.outline)
    for face in faces:
        corners = [points[i] for i in face]
        middle = _centre([c[:2] for c in corners])
        plane = _plane(corners)
        now = made.height(middle)
        if now is None or abs(plane[0] + plane[1] * middle[0] + plane[2] * middle[1] - now) > 0.03:
            return None
    return result


def with_own_roof(plan: Plan, spot: Point, own: bool) -> Plan:
    """The plan where the room around a place has a roof of its own, or shares it again.

    Every roof keeps the shape that it had there, except that a room which shares again loses
    its own cuts and slopes from its outer walls to the roof beside it.
    """
    layout = Layout(Plan(list(plan.points), list(plan.walls)))
    room = next((r.centre for r in layout.rooms if contains(r.centre, spot)), None)
    if room is None or own == any(contains(room, a.spot) for a in plan.apart):
        return plan
    old = sheets_of(replace(plan, fronts=[]))
    result = plan.copy()
    result.folds = []
    if own:
        result.apart = [Apart(a.spot) for a in plan.apart] + [Apart(inner_point(room))]
    else:
        result.apart = [Apart(a.spot) for a in plan.apart if not contains(room, a.spot)]
    result.tops = {}
    alone = [s for s in old if not own and s.group and s.covers(spot)]
    for rings, group in outlines_of(result):
        _copy_shape(plan, [s for s in old if s not in alone], result, rings, group)
        for sheet in alone:  # Its outer walls stay, and it leans on the roof that it joins.
            if _within(rings, spot):
                tops = result.tops_of(group)
                for i, p in enumerate(plan.points):
                    if i not in tops and _on(sheet, p):
                        tops[i] = round(_along_rim(sheet, p), 5)
                for other in old:
                    if other is not sheet and _within(rings, inner_point(other.outline)):
                        result.folds += _seams(sheet, other)
    return result


def _seams(sheet: Sheet, other: Sheet) -> list[Fold]:
    """Cuts along the walls between two roofs, as high as the other one."""
    result = []
    for ring in sheet.rings:
        for i, j in zip(ring, ring[1:] + ring[:1]):
            a, b = sheet.points[i][:2], sheet.points[j][:2]
            length = math.dist(a, b)
            for around in other.rings:
                for k, m in zip(around, around[1:] + around[:1]):
                    part = shared(a, b, other.points[k][:2], other.points[m][:2])
                    if part:
                        p, q = (lerp(a, b, u / length) for u in part)
                        result.append(Fold(tuple((*r, round(_along_rim(other, r), 5))
                                                 for r in (p, q)), (True, True)))
    return result


def _copy_shape(plan: Plan, old: list[Sheet], result: Plan, rings, group: int) -> None:
    """Give a roof the heights and cuts that others had in the same place."""
    tops = result.tops_of(group)
    border = [(p, q) for ring in rings for p, q in zip(ring, ring[1:] + ring[:1])]
    for sheet in old:
        for i, p in enumerate(plan.points):
            near = [q for q in ((p[0] + x, p[1] + y) for x in (-0.03, 0.03) for y in (-0.03, 0.03))
                    if _within(rings, q) and sheet.covers(q)]
            if near and any(_between(p, a, b) for a, b in border):
                z = _along_rim(sheet, p) if _on(sheet, p) else sheet.height(p)
                if z is not None:
                    tops[i] = round(z, 5)
        for k in sheet.cuts:
            fold = _fold(sheet, k)
            a, b = fold.points[0][:2], fold.points[-1][:2]
            ends = chord(rings, a, b)
            if not ends:
                continue
            length = math.dist(a, b)
            stops = [min(max(((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1]))
                             / length, 0.0), length) for p in ends]
            if stops[1] - stops[0] < 0.05:
                continue
            spots = [lerp(a, b, t / length) for t in stops]
            points = [(*p, round(_knot(fold, (a, b), p)[0], 5)) for p in spots]
            between = [p for p in fold.points[1:-1]
                       if stops[0] + ON < math.dist(a, p[:2]) < stops[1] - ON]
            loose = tuple(not any(_between(p, *side) for side in border) for p in spots)
            result.folds.append(Fold((points[0], *between, points[1]), loose))


def inner_point(outline: list[Point]) -> Point:
    """A place well inside of a room."""
    best = (0.0, outline[0])
    xs = sorted({p[0] for p in outline})
    ys = sorted({p[1] for p in outline})
    for x in ((s + (t - s) * k) for s, t in zip(xs, xs[1:]) for k in (0.25, 0.5, 0.75)):
        for y in ((s + (t - s) * k) for s, t in zip(ys, ys[1:]) for k in (0.25, 0.5, 0.75)):
            if contains(outline, (x, y)):
                away = min(_away((x, y), a, b) for a, b in zip(outline, outline[1:] + outline[:1]))
                best = max(best, (away, (x, y)))
    return best[1]


def _away(p: Point, a: Point, b: Point) -> float:
    along = min(max(segment_position(p, a, b)[0], 0.0), math.dist(a, b))
    return math.dist(p, lerp(a, b, along / math.dist(a, b)))
