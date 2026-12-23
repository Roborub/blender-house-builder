"""Porches and balconies: floor, base, railings, posts and roof. No ``bpy``.

A porch is an outline on the plan. Whatever the house covers of it is left out, so it
always ends at the walls.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from .attic import carve
from .building import PLAIN, add_roof, joined, roof_shape
from .building_params import BuildingParams
from .exterior_params import ExteriorParams, PorchParams
from .foundation import add_base, add_piers, pier_places, union
from .materials import DECK, FLOOR, FOUNDATION, PILLAR, TRIM, WALL, choices
from .meshdata import MeshData
from .plan import Point, area, contains, segment_position
from .polygons import convex_pieces, gable_edges, is_simple, simplify
from .regions import Shape, combine, spread
from .sections import overlap
from .siding import add_gable_siding
from .solids import DOWN, UP, block, frustum, pillar, prism, rectangle, slab, square
from .stair_params import StairParams
from .stairs import railing as stair_railing
from .stairs import strip
from .supports import add_supports
from .supports import collision as support_collision

OPEN, HOUSE, BELOW, CUT = "OPEN", "HOUSE", "BELOW", "CUT"
NEWEL = 0.09  # Posts of a railing without a roof.
NEWEL_SPACING = 1.8
RAIL_INSET = 0.03  # From the edge of the floor to the posts.
BEAM = 0.2
OWN_ROOFS = {"SHED", "HIP", "GABLE", "FLAT"}
SMALLEST = 0.05  # Square metres. Slivers beside a wall are left out.
FAR = 4.0  # The most that a gable reaches into the roof of the house.


@dataclass
class Site:
    """What a porch stands next to."""

    house: list = field(default_factory=list)  # Outside of the walls of this storey.
    walls: list = field(default_factory=list)  # Ends and half the width of each wall.
    base: float = -0.15  # Underside of the floor.
    ground: float = -0.45
    ledge: float = 0.0
    below: list | None = None  # Outside of the storey below. None on the ground floor.
    height_below: Callable[[Point], float] | None = None
    above: list = field(default_factory=list)  # Outside of the storey above.
    ceiling: float = 2.7
    roof: BuildingParams = BuildingParams()  # Of the house.
    steps: list = field(default_factory=list)  # Middle and width of steps along the edges.
    outer: str = WALL  # Material of the outside walls.
    exterior: ExteriorParams = PLAIN
    spaces: list = field(default_factory=list)  # Under the slopes in rooms. See attic.py.
    sections: list = field(default_factory=list)  # Outlines of roof sections and their heights.

    def low(self, p: Point) -> float:
        return self.height_below(p) if self.height_below else self.ground


@dataclass
class Deck:
    """One piece of a porch. ``sides[i]`` is what the edge from point i on is next to."""

    points: list[Point]
    sides: list[str]

    def edge(self, i: int) -> tuple[Point, Point]:
        return self.points[i], self.points[(i + 1) % len(self.points)]

    @property
    def open(self) -> list[bool]:
        return [s == OPEN for s in self.sides]


def flush(outline: list[Point], walls) -> list[Point]:
    """Line up edges that continue the middle of a wall with the outside of that wall."""
    outline = simplify(outline)
    reach = []
    for p, q in zip(outline, outline[1:] + outline[:1]):
        length = math.dist(p, q)
        best = 0.0
        for a, b, half in walls:
            ends = [segment_position(c, p, q) for c in (a, b)]
            if max(away for _, away in ends) > 2e-3:
                continue
            along = sorted(u for u, _ in ends)
            if abs(along[0] - length) < 0.01 or abs(along[1]) < 0.01:
                best = max(best, half)
        reach.append(best)
    return spread(outline, reach)[0]


def _split(outline, blocks, sides) -> list[Shape]:
    """The parts of an outline outside of all ``blocks``. ``sides`` names each layer."""
    found = combine([[outline], *blocks], lambda u: True if u[0] is not None and all(
        b is None for b in u[1:]) else None)
    result = []
    for shape in found.get(True, ()):
        beside = []
        for under in shape.beside:
            layer = next((k for k, b in enumerate(under[1:]) if b is not None), None)
            beside.append(OPEN if layer is None else sides[layer])
        holes = [Shape(h.points, [HOUSE] * len(h.points)) for h in shape.holes]
        result.append(Shape(shape.points, beside, holes))
    return result


def decks(outline: list[Point], site: Site) -> list[Deck]:
    result = []
    for shape in _split(flush(outline, site.walls), [site.house], [HOUSE]):
        for hole in shape.holes:
            shape = joined(shape, hole)
        size = sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(
            shape.points, shape.points[1:] + shape.points[:1])) / 2
        if size > SMALLEST:
            result.append(Deck(shape.points, [s or CUT for s in shape.beside]))
    return result


def join(outlines: list[list[Point]]) -> list[list[Point]]:
    """Outlines that overlap or touch, as one."""
    return [simplify(shape.points) for shape in union(outlines)]


def nearest_edge(found: list[Deck], point: Point, reach: float):
    """The open edge closest to a point: its ends and metres along it."""
    best = None
    for deck in found:
        for i, side in enumerate(deck.sides):
            p, q = deck.edge(i)
            if side != OPEN or math.dist(p, q) < 0.3:
                continue
            along, _ = segment_position(point, p, q)
            along = min(max(along, 0.0), math.dist(p, q))
            t = along / math.dist(p, q)
            away = math.dist(point, (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
            if away < reach and (best is None or away < best[0]):
                best = (away, p, q, along)
    return best and best[1:]


def turn_to(inwards) -> float:
    """The angle at which +Y points this way."""
    return math.atan2(-inwards[0], inwards[1])


def entry_of(found, doors, width: float):
    """Where a new porch gets its steps: place and angle."""
    edges = []
    for deck in found:
        walls = [i for i, s in enumerate(deck.sides) if s != OPEN]
        for i, side in enumerate(deck.sides):
            p, q = deck.edge(i)
            length = math.dist(p, q)
            if side != OPEN or length < min(width, 0.8):
                continue
            d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
            faces = 0.0  # How much it looks away from the house.
            for k in walls:
                a, b = deck.edge(k)
                faces += (a[0] - b[0]) * d[0] + (a[1] - b[1]) * d[1]
            edges.append((round(faces, 3), round(length, 3), p, q, d))
    if not edges:
        return None
    _, length, p, q, d = max(edges)
    along = length / 2
    beside = []
    for door in doors:
        u, away = segment_position(door, p, q)
        if width / 2 <= u <= length - width / 2:
            beside.append((away, u))
    if beside and min(beside)[0] < 8.0:
        along = min(beside)[1]
    return (p[0] + d[0] * along, p[1] + d[1] * along), turn_to((-d[1], d[0]))


def moved_edge(outline, i: int, by: float):
    """An outline with one edge moved outwards, or None if nothing sensible is left."""
    n = len(outline)
    a, b = outline[i], outline[(i + 1) % n]
    length = math.dist(a, b)
    out = ((b[1] - a[1]) / length * by, (a[0] - b[0]) / length * by)
    result = list(outline)
    for k in (i, (i + 1) % n):
        result[k] = (round(result[k][0] + out[0], 5), round(result[k][1] + out[1], 5))
    if any(math.dist(p, q) < 0.05 for p, q in zip(result, result[1:] + result[:1])):
        return None
    size = sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(result, result[1:] + result[:1])) / 2
    return result if size > 0.1 and is_simple(result) else None


# Mesh


def porch_parts(outline: list[Point], chosen: PorchParams, site: Site) -> dict[str, MeshData]:
    """Meshes under the names that build_parts uses, and "Deck" for the floor."""
    parts = {name: MeshData()
             for name in ("Deck", "Foundation", "Supports", "Railings", "Roof")}
    for deck in decks(outline, site):
        params = under_section(deck, chosen, site)
        _floor(parts, deck, params, site)
        if site.below is not None:
            for shape, reach, outside, walls, style in _hanging(deck, params, site):
                add_supports(parts["Supports"], shape, reach, outside, walls, style, site.base,
                             site.low)
        roofed = params.roof != "NONE"
        height = _roof_height(params, site, deck)
        for post in posts(deck, params, site):
            _post(parts, post, params, height if roofed else None)
        if params.railing != "NONE":
            for p, q in bays(deck, params, site):
                add_fence(parts["Railings"], p, q, params.railing, params.railing_height)
        if roofed:
            _beams(parts["Railings"], deck, params, height)
            if params.roof == "PERGOLA":
                _pergola(parts["Railings"], deck, params, height)
            elif params.roof != "SECTION":
                _roof(parts["Roof"], deck, params, site, height)
    if site.spaces:
        parts["Roof"] = carve(parts["Roof"], site.spaces)
    looks = choices(chosen)
    looks[FLOOR] = looks[TRIM]  # Handrails.
    for mesh in parts.values():
        mesh.paint({**looks, WALL: site.outer})
    return parts


def _floor(parts, deck: Deck, params: PorchParams, site: Site):
    mesh, base = parts["Deck"], parts["Foundation"]
    island = mesh.new_island()
    for piece in convex_pieces(deck.points):
        mesh.face([(*p, 0.0) for p in piece], UP, DECK, island)
    for i, side in enumerate(deck.sides):
        a, b = deck.edge(i)
        if side == OPEN and site.base < -1e-3:
            base.face([(*a, site.base), (*b, site.base), (*b, 0.0), (*a, 0.0)],
                      (b[1] - a[1], a[0] - b[0], 0.0), TRIM)
    if site.below is None and params.base == "SOLID":
        add_base(base, deck.points, deck.open, site.ledge, site.base, site.ground,
                 FOUNDATION, [site.ledge if s == HOUSE else 0.0 for s in deck.sides])
        return
    under = mesh.new_island()
    for piece in convex_pieces(deck.points):
        mesh.face([(*p, site.base) for p in piece], DOWN, DECK, under)
    if site.below is None:
        add_piers(base, deck.points, deck.open, max(params.post_spacing, 1.0), site.base,
                  site.ground, FOUNDATION)


def _hanging(deck: Deck, params: PorchParams, site: Site):
    """The parts of a balcony with no room below, as add_supports wants them."""
    if params.support == "NONE":
        return
    style = BuildingParams(
        support=params.support, support_size=max(params.post_size, 0.12) * (
            1.0 if params.support in {"PILLARS", "POSTS"} else 1.6),
        support_spacing=min(params.post_spacing, 1.5) if params.support in {
            "BRACKETS", "CORBELS", "BEAMS"} else params.post_spacing)
    for shape in _split(deck.points, [site.house, site.below], [HOUSE, BELOW]):
        walls = []
        ends = list(zip(shape.points, shape.points[1:] + shape.points[:1]))
        outside = [side == OPEN and not _along_house(deck, p, q)
                   for side, (p, q) in zip(shape.beside, ends)]
        for (p, q), out in zip(ends, outside):
            middle = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            length = math.dist(p, q)
            behind = (middle[0] + (q[1] - p[1]) / length * 0.05,
                      middle[1] - (q[0] - p[0]) / length * 0.05)
            if not out and any(contains(b, behind) for b in site.below):
                walls.append((p, q, 0.0))
        yield Shape(shape.points, shape.beside), [0.0] * len(ends), outside, walls, style


def _along_house(deck: Deck, p, q) -> bool:
    middle = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
    for i, side in enumerate(deck.sides):
        a, b = deck.edge(i)
        along, away = segment_position(middle, a, b)
        if side != OPEN and away < 1e-3 and 0 < along < math.dist(a, b):
            return True
    return False


# Posts and railings


@dataclass(frozen=True)
class Post:
    point: Point
    direction: Point
    carries: bool  # Up to the roof, or only for the railing.


def _post_size(params: PorchParams) -> float:
    return params.post_size if params.roof != "NONE" else min(NEWEL, params.post_size)


def _gaps(deck: Deck, i: int, site: Site):
    """Where steps leave an edge open, in metres along it."""
    p, q = deck.edge(i)
    length = math.dist(p, q)
    result = []
    for point, width in site.steps:
        along, away = segment_position(point, p, q)
        if away < 0.05 and -0.05 < along < length + 0.05:
            result.append((max(0.0, along - width / 2), min(length, along + width / 2)))
    return sorted(result)


def _rows(deck: Deck, params: PorchParams, site: Site):
    """For each open edge: where it starts, its direction, posts along it, and gaps."""
    size = _post_size(params)
    inset = size / 2 + RAIL_INSET
    n = len(deck.points)
    line, numbers = spread(deck.points, [-inset if o else 0.0 for o in deck.open])
    starts = {i: k for k, i in enumerate(numbers) if i is not None}
    spacing = params.post_spacing if params.roof != "NONE" else NEWEL_SPACING
    for i in range(n):
        if deck.sides[i] != OPEN:
            continue
        a, b = line[starts[i]], line[(starts[i] + 1) % len(line)]
        length = math.dist(a, b)
        if length < 2 * size:
            continue
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        p, _ = deck.edge(i)
        shift = (a[0] - p[0]) * d[0] + (a[1] - p[1]) * d[1]
        first = 0.0 if deck.sides[i - 1] == OPEN else size / 2
        last = length if deck.sides[(i + 1) % n] == OPEN else length - size / 2
        gaps = [(g0 - shift, g1 - shift) for g0, g1 in _gaps(deck, i, site)]
        count = max(1, math.ceil((last - first) / spacing - 1e-6))
        places = [first + (last - first) * k / count for k in range(1, count)]
        places = [u for u in places if all(u < g0 - 0.5 or u > g1 + 0.5 for g0, g1 in gaps)]
        for g0, g1 in gaps:
            places += [u for u in (g0 - size / 2, g1 + size / 2)
                       if first + size < u < last - size]
        yield a, d, sorted([first, *places, last]), gaps


def posts(deck: Deck, params: PorchParams, site: Site) -> list[Post]:
    if params.roof == "NONE" and params.railing == "NONE":
        return []
    result: list[Post] = []
    for a, d, places, _ in _rows(deck, params, site):
        for u in places:
            p = (a[0] + d[0] * u, a[1] + d[1] * u)
            if all(math.dist(p, other.point) > 0.02 for other in result):
                result.append(Post(p, d, params.roof != "NONE"))
    return result


def bays(deck: Deck, params: PorchParams, site: Site):
    """The ends of each piece of railing between two posts."""
    half = _post_size(params) / 2
    if params.roof != "NONE" and params.posts == "TAPERED":
        half *= 2.0
    for a, d, places, gaps in _rows(deck, params, site):
        for u, v in zip(places, places[1:]):
            middle = (u + v) / 2
            if v - u < 2 * half + 0.05 or any(g0 < middle < g1 for g0, g1 in gaps):
                continue
            yield tuple((a[0] + d[0] * w, a[1] + d[1] * w) for w in (u + half, v - half))


def _post(parts, post: Post, params: PorchParams, height: float | None):
    mesh = parts["Railings" if height is None else "Supports"]
    size, p, d = _post_size(params), post.point, post.direction
    if height is None:
        top = params.railing_height + 0.08
        block(mesh, square(p, size, d), 0.0, top, TRIM, (False, False))
        block(mesh, square(p, size + 0.03, d), top, top + 0.03, TRIM)
        return
    high = height - BEAM
    if params.posts in {"SQUARE", "ROUND"}:
        pillar(mesh, p, size, 0.0, high, params.posts == "ROUND", d)
    elif params.posts == "SLIM":
        block(mesh, square(p, size, d), 0.0, high, PILLAR, (False, False))
    else:
        foot = min(params.railing_height + 0.05, high * 0.5)
        wide = size * 2.0
        block(parts["Foundation"], square(p, wide, d), 0.0, foot, FOUNDATION, (False, True))
        block(mesh, square(p, wide + 0.06, d), foot, foot + 0.05, PILLAR)
        frustum(mesh, square(p, size * 1.4, d), square(p, size * 0.9, d), foot + 0.05,
                high - 0.05, PILLAR, (False, False))
        block(mesh, square(p, size * 1.2, d), high - 0.05, high, PILLAR, (True, False))


def add_fence(mesh: MeshData, p: Point, q: Point, kind: str, height: float) -> None:
    """A straight piece of railing on the floor."""
    if kind in {"BALUSTERS", "GLASS", "SOLID"}:
        stair_railing(mesh, [(p, 0.0), (q, 0.0)], StairParams(railing=kind, railing_height=height))
        return
    length = math.dist(p, q)
    d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)

    def board(u0, u1, z0, z1, thick, shift=0.0):
        outline = rectangle(p, d, u0, u1, shift - thick / 2, shift + thick / 2)
        block(mesh, outline, z0, z1, TRIM)

    if kind == "PICKET":
        for z in (0.2, height - 0.25):
            board(0.0, length, z, z + 0.07, 0.03)
        count = max(1, round(length / 0.14))
        side = (-d[1], d[0])
        for k in range(count):  # In front of the rails, with a pointed top.
            u = length * (k + 0.5) / count
            away = -0.025
            middle = (p[0] + d[0] * u + side[0] * away, p[1] + d[1] * u + side[1] * away)
            slab(mesh, [(-0.04, 0.05), (0.04, 0.05), (0.04, height - 0.05), (0.0, height),
                        (-0.04, height - 0.05)], middle, d, 0.02, TRIM)
    elif kind == "RAILS":
        for k in range(3):
            z = 0.2 + (height - 0.32) * k / 2
            board(0.0, length, z, z + 0.12, 0.03)
    else:
        low, high = 0.1, height - 0.06
        board(0.0, length, high, height, 0.06)
        board(0.0, length, low - 0.05, low, 0.05)
        count = max(1, round(length / 1.0))
        for k in range(count):
            u0, u1 = length * k / count, length * (k + 1) / count
            if k:
                board(u0 - 0.02, u0 + 0.02, low, high, 0.045)
            across = 0.045 / 2 * math.dist((u0, low), (u1, high)) / (high - low)
            for a, b, thick in ((u0, u1, 0.03), (u1, u0, 0.024)):
                slab(mesh, [(max(u0, min(u1, x)), z) for x, z in (
                    (a - across, low), (a + across, low), (b + across, high), (b - across, high))],
                    p, d, thick, TRIM)


# Roof


def _sections_over(deck: Deck, site: Site) -> list[float]:
    """The heights of the roof sections that cover most of a porch."""
    size = area(deck.points)
    return [level for outline, level in site.sections
            if overlap(outline, deck.points) > 0.5 * size]


def under_section(deck: Deck, params: PorchParams, site: Site) -> PorchParams:
    """A roof section takes the place of the porch's own roof, so that there is only one."""
    if params.roof in OWN_ROOFS and _sections_over(deck, site):
        return replace(params, roof="SECTION")
    return params


def is_under_section(outline, params: PorchParams, site: Site) -> bool:
    return any(under_section(deck, params, site) != params for deck in decks(outline, site))


def _roof_height(params: PorchParams, site: Site, deck: Deck) -> float:
    """Where the underside of the roof is."""
    if params.roof == "SECTION":
        return min(_sections_over(deck, site), default=params.roof_height)
    if params.roof == "GABLE" and not site.above and site.roof.roof in {"HIP", "GABLE"}:
        return site.ceiling + 0.01  # Level with the main roof, so that they grow together.
    return params.roof_height


def _beams(mesh, deck: Deck, params: PorchParams, height: float):
    """A beam on top of the posts, along the open edges."""
    size = _post_size(params)
    inset = size / 2 + RAIL_INSET
    line, numbers = spread(deck.points, [-inset if o else 0.0 for o in deck.open])
    n = len(line)
    is_open = [i is None or deck.open[i] for i in numbers]
    start = next((k for k in range(n) if is_open[k] and not is_open[k - 1]), 0)
    chain: list[Point] = []
    for step in range(n + 1):
        k = (start + step) % n
        if step < n and is_open[k]:
            chain = chain or [line[k]]
            if math.dist(line[(k + 1) % n], chain[-1]) > 1e-4:
                chain.append(line[(k + 1) % n])
        else:
            if len(chain) > 1:
                strip(mesh, chain, [height - BEAM] * len(chain), [height] * len(chain),
                      size * 0.8, TRIM)
            chain = []


def _pergola(mesh, deck: Deck, params: PorchParams, height: float):
    """Rafters that lie on the beams, away from the house."""
    longest = max(
        range(len(deck.points)),
        key=lambda i: (deck.sides[i] == HOUSE, math.dist(*deck.edge(i))))
    a, b = deck.edge(longest)
    length = math.dist(a, b)
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    n = (-d[1], d[0])
    us = [(p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1] for p in deck.points]
    low, high = min(us) + 0.1, max(us) - 0.1
    count = max(1, round((high - low) / 0.45))
    for k in range(count + 1):
        u = low + (high - low) * k / count
        hits = []
        for i in range(len(deck.points)):
            p, q = deck.edge(i)
            up, uq = ((c[0] - a[0]) * d[0] + (c[1] - a[1]) * d[1] for c in (p, q))
            if (up > u) != (uq > u):
                t = (u - up) / (uq - up)
                x, y = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
                hits.append(((x - a[0]) * n[0] + (y - a[1]) * n[1],
                             params.roof_overhang if deck.sides[i] == OPEN else 0.0))
        hits.sort()
        for (v0, out0), (v1, out1) in zip(hits[::2], hits[1::2]):
            v0, v1 = v0 - out0, v1 + out1
            if v1 - v0 < 0.2:
                continue
            origin = (a[0] + d[0] * u, a[1] + d[1] * u)
            cut0, cut1 = (min(0.08, o) for o in (out0, out1))
            slab(mesh, [(v0 + cut0, height), (v1 - cut1, height), (v1, height + 0.06),
                        (v1, height + 0.14), (v0, height + 0.14), (v0, height + 0.06)],
                 origin, n, 0.05, TRIM)


def _roof(mesh, deck: Deck, params: PorchParams, site: Site, height: float):
    n = len(deck.points)
    edges = [deck.edge(i) for i in range(n)]
    directions = [((q[0] - p[0]) / math.dist(p, q), (q[1] - p[1]) / math.dist(p, q))
                  for p, q in edges]
    houses = [i for i in range(n) if deck.sides[i] == HOUSE]
    main = max(houses, key=lambda i: math.dist(*edges[i]), default=None)
    upright = {i for i in range(n) if deck.sides[i] != OPEN}

    def across(i, j):
        return abs(directions[i][0] * directions[j][1] - directions[i][1] * directions[j][0])

    ends: set[int] = set()
    if params.roof == "SHED":
        for i in range(n):
            before, after = (i - 1) % n, (i + 1) % n
            if deck.sides[i] == OPEN:
                ends |= {i for j in (before, after) if deck.sides[j] == HOUSE
                         and across(i, j) > 0.5 and math.dist(*edges[j]) > 0.3}
        if main is None:
            low = max(range(n), key=lambda i: math.dist(*edges[i]))
            ends = set(range(n)) - {low}
    elif params.roof == "GABLE":
        if main is None:
            ends = gable_edges(deck.points)
        else:
            ends = {i for i in range(n) if deck.sides[i] == OPEN and across(i, main) < 0.3
                    and math.dist(*edges[i]) > 0.5 and directions[i][0] * directions[main][0]
                    + directions[i][1] * directions[main][1] < 0}
    if len(upright | ends) == n:
        ends = set()  # At least one side has to slope.
    over = [params.roof_overhang if o else 0.0 for o in deck.open]
    wall = [0.0] * n
    style = BuildingParams(roof="FLAT" if params.roof == "FLAT" else "HIP",
                           roof_pitch=params.roof_pitch, roof_thickness=0.15,
                           roof_material=params.roof_material)
    slopes = roof_shape(deck.points, wall, over, upright | ends, style, False)[-1]
    hidden = set(upright)
    if slopes:
        rise = max(c[2] for _, corners in slopes for c in corners)
        house = site.roof
        slope = math.tan(math.radians(params.roof_pitch))
        beside = main is not None and any(contains(o, _behind(*edges[main])) for o in site.above)
        if params.roof == "GABLE" and height > site.ceiling and main is not None:
            steep = math.tan(math.radians(house.roof_pitch))
            reach = min(FAR, rise * slope / steep + 0.3)
            wall = [reach if i == main else 0.0 for i in range(n)]
        elif not beside and main is not None and house.roof in {"HIP", "GABLE"}:
            # Meet the edge of the main roof instead of rising through it.
            top = site.ceiling + house.roof_thickness * 0.6
            free = max(0.2, rise - house.roof_overhang)
            slope = min(slope, max(0.02, (top - height - style.roof_thickness) / free))
        style = replace(style, roof_pitch=math.degrees(math.atan(slope)))
    edge = add_roof(mesh, deck.points, wall, over, upright | ends, height, style,
                    holed=CUT in deck.sides, hidden=hidden)
    add_gable_siding(mesh, edge, site.exterior)
    island = mesh.new_island()
    for piece in convex_pieces(deck.points):
        mesh.face([(*p, height) for p in piece], DOWN, TRIM, island)


def _behind(p, q, distance=0.3) -> Point:
    """A point across an edge, on its outside."""
    length = math.dist(p, q)
    return ((p[0] + q[0]) / 2 + (q[1] - p[1]) / length * distance,
            (p[1] + q[1]) / 2 - (q[0] - p[0]) / length * distance)


def porch_collision(outline, chosen: PorchParams, site: Site) -> list[MeshData]:
    result = []
    for deck in decks(outline, site):
        params = under_section(deck, chosen, site)
        low = site.ground if site.below is None and params.base == "SOLID" else site.base
        low = min(low, -0.1)
        result += [prism(piece, low, 0.0) for piece in convex_pieces(deck.points)]
        if site.below is None and params.base != "SOLID" and site.base - site.ground > 0.05:
            result += [prism(square(p, 0.35), site.ground, site.base) for p in pier_places(
                deck.points, deck.open, max(params.post_spacing, 1.0))]
        if site.below is not None:
            for shape, reach, outside, _, style in _hanging(deck, params, site):
                result += support_collision(
                    shape, reach, outside, style, site.base, site.low,
                    lambda s: convex_pieces(s.points), prism)
        if params.roof != "NONE":
            size = _post_size(params) * (2.0 if params.posts == "TAPERED" else 1.0)
            result += [prism(square(post.point, size, post.direction), 0.0,
                             _roof_height(params, site, deck)) for post in posts(deck, params, site)]
        if params.railing != "NONE":
            for p, q in bays(deck, params, site):
                length = math.dist(p, q)
                d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
                result.append(prism(rectangle(p, d, 0.0, length, -0.05, 0.05), 0.0,
                                    params.railing_height))
    return result
