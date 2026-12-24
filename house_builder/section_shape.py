"""Roof sections that were shaped by hand, or have gables in front. No ``bpy``.

The tools for shaping work on a plan with walls. So a section gets a plan of its own for them, its
frame, with walls along its outline that are as high as the roof starts. It starts as the roof that
the section has from its settings. ``whole`` puts the result back into the plan of the storey.

A section keeps its heights above the place where its roof starts, so they follow when that moves.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import lru_cache

from .attic import without
from .building_params import BuildingParams
from .lids import low_parts, overlapping, split
from .materials import TRIM
from .meshdata import MeshData, dot, face_normal
from .plan import Fold, Layout, Plan, Point, Wall, area, segment_position
from .polygons import convex_pieces, simplify
from .regions import combine, pieces
from .sections import (
    LEAST, Section, SectionParams, Space, along_any, level_of, outlines_of, overlap, section,
    style_of, touches,
)
from .shape import all_sheets, extended, from_slopes, grown, reach_of, sheets_of
from .shaped_roof import add_shaped
from .solids import DOWN


@dataclass(frozen=True)
class Part:
    """What a frame is of. ``number`` is None for the roof of rooms without a section."""

    number: int | None
    section: Section  # As the frame has it, which can end at the storey above.
    level: float
    base: tuple  # Its cuts and heights without a change by hand.
    storey: Plan


def is_shaped(one: Section) -> bool:
    """Whether it has cuts or heights of its own. Then its shape, pitch and direction rest."""
    return bool(one.tops or one.folds)


def _moved(folds, by: float) -> tuple[Fold, ...]:
    return tuple(Fold(tuple((x, y, round(z + by, 5)) for x, y, z in f.points), f.loose)
                 for f in folds)


def _state(plan: Plan) -> tuple:
    return tuple(sorted(plan.tops.items())), tuple(plan.folds)


def frames(plan: Plan, layout: Layout, styles, heights, above) -> list[Plan]:
    """The frames of all sections, and of the roofs that the other rooms have."""
    result = [frame(plan, k, layout, level_of(one, layout, heights), above)
              for k, one in enumerate(plan.sections)]
    return result + _room_frames(plan, layout, styles, heights, above)


def frame(plan: Plan, number: int, layout: Layout, level: float, above) -> Plan:
    one = plan.sections[number]
    if is_shaped(one):
        made = _framed(one.points, _halves(one.points, layout), level)
        made.tops = {i: z + level for i, z in one.tops}
        made.folds = list(_moved(one.folds, level))
        base = ()
    else:
        found = outlines_of(one, layout, level, above)
        found = found if len(found) == 1 and not found[0].holed else []
        params = style_of(one.params)
        # Where it can't lean on the storey above, it goes on below that.
        for shape in found + outlines_of(one, Layout(Plan()), level, []):
            halves = _halves(shape.points, layout)
            points, made = _started(
                tuple(shape.points), tuple(shape.angles), tuple(sorted(shape.upright)),
                params.roof, params.roof_pitch, level, max(halves) + params.roof_overhang, halves)
            if made.tops or params.roof == "FLAT":
                break
        made = made.copy()
        one, base = replace(one, points=points), _state(made)
    made.fronts = list(one.fronts)
    made.part = Part(number, one, level, base, plan)
    return made


def fitted_fronts(layout: Layout, heights, above) -> list[list]:
    """The gables in front of each section, as they turned out."""
    source, result = layout.source, []
    for k, one in enumerate(source.sections):
        if one.fronts:
            made = frame(source, k, layout, level_of(one, layout, heights), above)
            result += [list(sheet.fronts.values()) for sheet in sheets_of(made)]
    return result


def _halves(points, layout: Layout) -> tuple[float, ...]:
    """Half the width of the walls along each side."""
    walls = [(layout.plan.ends(w), w.thickness / 2) for w in layout.plan.walls]
    return tuple(max((half for ends, half in walls if touches(side, ends)), default=0.0)
                 for side in zip(points, [*points[1:], points[0]]))


def _framed(points, halves, level: float) -> Plan:
    n = len(points)
    return Plan(list(points), [Wall(k, (k + 1) % n, level, 2 * half)
                               for k, half in enumerate(halves)])


@lru_cache(64)
def _started(points, angles, upright, roof: str, pitch: float, level: float, reach: float,
             halves) -> tuple[tuple[Point, ...], Plan]:
    """An outline with the roof from its settings as cuts and heights.

    That roof starts at its edge, so above the walls it is higher already by the ``reach``.
    """
    from .building import roof_shape

    tidy = tuple(simplify(list(points)))
    if len(tidy) != len(points):
        halves = tuple(max(h for h, a, b in zip(halves, points, points[1:] + points[:1])
                           if segment_position(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), *side)[1]
                           < 0.01) for side in zip(tidy, tidy[1:] + tidy[:1]))
    plan = _framed(tidy, halves, level)
    nothing = [0.0] * len(points)
    params = BuildingParams(roof=roof, roof_pitch=pitch)
    _, _, _, ends, _, _, slopes = roof_shape(
        list(points), nothing, nothing, set(upright), params, False, list(angles))
    if slopes is None:
        return tidy, plan
    steep = math.tan(math.radians(pitch))
    slopes = [[(x, y, level + (h + reach) * steep) for x, y, h in corners]
              for k, corners in slopes if k not in ends]
    return tidy, from_slopes(plan, all_sheets(plan)[0], slopes) or plan


def replaced_rooms(rooms, sections) -> set[int]:
    """The rooms whose own roof makes way. Where sections only reach over a part of a room, its
    roof stays whole behind them."""
    return {i for i, r in enumerate(rooms)
            if sum(overlap(s.points, r.centre) for s in sections) > 0.49 * area(r.centre)}


def _room_frames(plan: Plan, layout: Layout, styles, heights, above) -> list[Plan]:
    rooms = [(r, s) for r, s in zip(layout.rooms, styles) if not layout.enclosing_room(r)]
    gone = replaced_rooms([r for r, _ in rooms], plan.sections)
    slope_of = {frozenset(layout.plan.ends(w)): w.slope for w in layout.plan.walls}

    def kind(under):
        if under[0] is None or under[0] in gone or under[1] is not None:
            return None
        room, style = rooms[under[0]]
        return None if style.roof == "NONE" else (
            style.roof, 0.0 if style.roof == "FLAT" else style.roof_pitch, style.roof_overhang,
            style.roof_thickness, heights[room.component], style.roof_material)

    result = []
    for key, shapes in combine([[r.centre for r, _ in rooms], above], kind).items():
        roof, pitch, overhang, thickness, level, material = key
        params = SectionParams("HIP" if roof == "NONE" else roof, 0, pitch or 35.0, 0.0,
                               overhang, thickness, material)
        for shape in shapes:
            if shape.holes:
                continue  # A section has no holes.
            points = shape.points
            upright = tuple(i for i, b in enumerate(shape.beside) if b is None or b[1] is not None)
            angles = tuple(slope_of.get(frozenset(side), 0.0)
                           for side in zip(points, points[1:] + points[:1]))
            halves = _halves(points, layout)
            for leaning in (upright, ()):
                tidy, made = _started(tuple(points), angles, leaning, roof, pitch or 35.0, level,
                                      max(halves) + overhang, halves)
                if made.tops:
                    break
            made = made.copy()
            made.part = Part(None, Section(tidy, params), level, _state(made), plan)
            result.append(made)
    return result


def whole(plan: Plan) -> Plan:
    """The plan of the storey, with what was changed in the frame of a section."""
    part = plan.part
    if part is None:
        return plan
    result = part.storey.copy()
    if part.number is None and not plan.fronts and _state(plan) in (part.base, ((), ())):
        return result  # The roof that the rooms have anyway.
    if part.number is not None and _state(plan) == part.base:
        one = replace(result.sections[part.number], fronts=tuple(plan.fronts))
    else:
        one = replace(
            part.section, tops=tuple((i, round(z - part.level, 5))
                                     for i, z in sorted(plan.tops.items())),
            folds=_moved(plan.folds, -part.level), fronts=tuple(plan.fronts))
        if not is_shaped(one) and part.number is not None:  # Back to its settings.
            one = replace(one, points=result.sections[part.number].points)
    if part.number is None:
        result.sections.append(one)
    else:
        result.sections[part.number] = one
    return result


# Building


def add_section(mesh: MeshData, made: Plan, layout: Layout, heights, above, outer: str, tall,
                openings, houses) -> list | None:
    """The roof of a frame, and the walls up to it. None if it has the shape of its settings.

    The first of the results is the roof itself. It comes with the space that it takes.
    """
    one, level = made.part.section, made.part.level
    if not (is_shaped(one) or one.fronts) or not sheets_of(made):
        return None
    style = style_of(one.params)
    inside = Layout(made)
    for k, wall in enumerate(inside.plan.walls):  # The walls of the house stay below it.
        inside.plan.walls[k] = replace(wall, height=level)
    edges = add_shaped(mesh, inside, inside, [style] * len(inside.rooms), [], outer, tall, openings)
    main = next(e for e in edges if e.slopes and not e.gables)
    island = mesh.new_island()
    open_air = combine([[main.wall], houses], lambda u: True if (
        u[0] is not None and u[1] is None) else None).get(True, ())
    sheet = sheets_of(made)[0]
    wide = extended(sheet, reach_of(made, style.roof_overhang))
    low = low_parts(wide.slopes(), level)
    for piece in (q for part in open_air for p in pieces(part) for q in convex_pieces(p)):
        for part in without(piece, [outline for outline, _ in low]) if low else [piece]:
            mesh.face([(*p, level) for p in part], DOWN, TRIM, island)
        for outline, slope in low:  # The roof itself closes it there.
            for part in overlapping(piece, outline):
                mesh.face([(*p, slope(p)) for p in part], DOWN, TRIM)
    main.solid = _spaces(wide, main, level, houses, style.roof_thickness)
    taken = _taken(layout, heights, above, level)
    main.others += [(space, True) for space in _solid(taken)]
    # A bit more than the roof, for what is on the walls.
    main.lids = low_parts(extended(sheet, reach_of(made, style.roof_overhang) + 0.1).slopes(),
                          level, [outline for outline, _ in taken])
    for edge in edges:
        edge.others = main.others  # The same list, which gets the other roofs later.
    return [main, *(e for e in edges if e is not main)]


def _spaces(sheet, main, level: float, houses, thick: float) -> list[Space]:
    """All that is inside of a roof. Above the houses that goes down into the rooms."""
    result = []
    lines = (main.edge, main.wall, *houses)
    for outline, plane in sheet.patches:
        if abs(area(outline)) < LEAST:
            continue
        outline = outline if area(outline) > 0 else outline[::-1]
        points = [(*p, sheet.level(plane, p)) for p in outline]
        n = face_normal(points)
        n = n if n[2] > 0 else tuple(-c for c in n)
        foot = dot(n, points[0])

        def kind(under):
            if under[0] is None or under[1] is None:
                return None
            return "EDGE" if under[2] is None else "HOUSE" if under[3] is not None else "OPEN"

        parts = [(where, q) for where, shapes in combine(
            [[outline], [main.edge], [main.wall], houses], kind).items()
            for s in shapes for p in pieces(s) for q in convex_pieces(p)]
        for where, whole_piece in parts:
            both = [(where, whole_piece)]
            if where == "OPEN":  # Below its walls it is only as thick as its edge.
                both = zip(("OPEN", "EDGE"), split(
                    whole_piece, lambda p, plane=plane: sheet.level(plane, p), level))
            for where, piece in both:
                if not piece:
                    continue
                planes = [(n, foot + thick * n[2], True)]
                if where == "EDGE":
                    planes.append((tuple(-c for c in n), -foot, True))
                elif where == "OPEN":
                    planes.append(((0.0, 0.0, -1.0), -level, True))
                planes += _sides(piece, lines)
                result.append(Space(planes))
    return result


def _sides(outline, lines):
    for a, b in zip(outline, outline[1:] + outline[:1]):
        length = math.dist(a, b)
        if length > 1e-7:
            out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length, 0.0)
            middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            yield out, dot(out, (*a, 0.0)), along_any(middle, lines)


def _taken(layout: Layout, heights, above, level: float):
    """Where no roof can be: in the storey above, and in rooms that are higher than it starts.
    The outlines, and how high those rooms are."""
    solid = [(list(outline), None) for outline in above]
    half = max((w.thickness for w in layout.plan.walls), default=0.0) / 2
    solid += [(grown(simplify(r.centre), half), heights[r.component])
              for r in layout.rooms if heights[r.component] > level + 0.01]
    return solid


def _solid(taken):
    for outline, top in taken:
        for piece in convex_pieces(outline if area(outline) > 0 else outline[::-1]):
            planes = list(_sides(piece, [outline]))
            yield Space(planes if top is None else [*planes, ((0.0, 0.0, 1.0), top, True)])


# Changing the outline, and roofs that were shaped before there were sections


def reshaped(one: Section, points) -> Section | None:
    """The section with another outline. Its cuts and gables follow the corners."""
    made = section(points, one.params, one.name)
    if made is None or not (is_shaped(one) or one.fronts):
        return made
    old, new = list(one.points), list(made.points)
    if len(old) != len(new):  # The cuts stay where they are, as far as they can.
        near = [min(range(len(old)), key=lambda k: math.dist(old[k], p)) for p in new]
        tops = dict(one.tops)
        kept = tuple((i, tops[k]) for i, k in enumerate(near) if k in tops)
        return replace(made, tops=kept, folds=one.folds, fronts=one.fronts)
    shift = min(range(len(old)), key=lambda s: sum(  # It may start at another corner.
        math.dist(p, new[(k + s) % len(new)]) for k, p in enumerate(old)))
    new = new[shift:] + new[:shift]
    made = replace(made, points=tuple(new))

    def follow(p):
        return tuple(round(c, 5) for c in _followed(p, old, new))

    folds = tuple(Fold(tuple((*follow(q[:2]), q[2]) for q in f.points), f.loose)
                  for f in one.folds)
    fronts = []
    for front in one.fronts:
        k = min(range(len(old)), key=lambda k: _away(front.spot, old[k], old[(k + 1) % len(old)]))
        a, b = new[k], new[(k + 1) % len(new)]
        length = math.dist(a, b)
        fronts.append(replace(front, spot=follow(front.spot), inward=(
            (a[1] - b[1]) / length, (b[0] - a[0]) / length)))
    return replace(made, tops=one.tops, folds=folds, fronts=tuple(fronts))


def _away(p, a, b) -> float:
    along, away = segment_position(p, a, b)
    return math.hypot(away, max(0.0, -along, along - math.dist(a, b)))


def _followed(p: Point, old, new) -> Point:
    """Where a point goes when the corners around it move: by its mean value coordinates."""
    n = len(old)
    for k in range(n):
        a, b = old[k], old[(k + 1) % n]
        if _away(p, a, b) < 0.01:
            share = min(max(segment_position(p, a, b)[0] / math.dist(a, b), 0.0), 1.0)
            c, d = new[k], new[(k + 1) % n]
            return c[0] + (d[0] - c[0]) * share, c[1] + (d[1] - c[1]) * share
    halves = []
    for k in range(n):
        u, v = ((q[0] - p[0], q[1] - p[1]) for q in (old[k], old[(k + 1) % n]))
        halves.append(math.tan(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]) / 2))
    weights = [(halves[k - 1] + halves[k]) / math.dist(p, old[k]) for k in range(n)]
    total = sum(weights)
    return tuple(sum(w * q[k] for w, q in zip(weights, new)) / total for k in (0, 1))


def with_section(plan: Plan, made: Section, styles=()) -> Plan:
    """The plan with a new section. If its roof was shaped by hand before, that becomes sections
    too, except where the new one covers most of it."""
    result = plan.copy()
    sheets = [] if plan.sections else sheets_of(replace(plan, fronts=[]))
    if sheets and not any(s.holes for s in sheets):
        layout = Layout(Plan(list(plan.points), list(plan.walls)))
        for sheet in sheets:
            points = [sheet.points[i][:2] for i in sheet.ring]
            corners = tuple(simplify(points))
            if overlap(points, made.points) > 0.5 * area(points):
                continue
            style = next((s for r, s in zip(layout.rooms, styles)
                          if overlap(r.centre, points) > 0.05 and s.roof != "NONE"),
                         BuildingParams())
            params = SectionParams(
                "HIP", 0, min(max(style.roof_pitch, 5.0), 70.0), 0.0, style.roof_overhang,
                style.roof_thickness, style.roof_material)
            level = max(w.height for w in plan.walls)
            heights = {p[:2]: p[2] for p in sheet.points}
            folds = [f for k, f in enumerate(plan.folds) if k in sheet.cuts]
            result.sections.append(Section(
                corners, params, "", tuple((i, round(heights[p] - level, 5))
                                           for i, p in enumerate(corners)),
                _moved(folds, -level),
                tuple(f for f in plan.fronts if any(
                    _away(f.spot, a, b) < 0.02 for a, b in zip(points, points[1:] + points[:1])))))
        result.tops, result.folds, result.apart, result.fronts = {}, [], [], []
    result.sections.append(made)
    return result
