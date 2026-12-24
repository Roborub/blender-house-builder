"""Turns a floor plan into walls, floors, ceilings, a roof and trim. No ``bpy``.

The floor is at z = 0, so the walls stand on the plane they were drawn on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from .building_params import BuildingParams
from .attic import cut_face, cut_slope, cuts, follows, has_cap, planes, rise
from .attic import sheet_inside, slopes_above, vault, without
from .dormers import add_dormer, settle
from .eaves import RoofEdge, add_eaves, add_gable_vents, add_gutters, add_ridge_vents
from .exterior_params import ExteriorParams, StepParams
from .foundation import (
    DOOR_LANDING, PIER, add_base, add_piers, add_turned, pier_places, steps_collision,
    steps_mesh, union,
)
from .lids import add_steps, find_lids, lowered, slant
from .materials import (
    CEILING, FLOOR, FOUNDATION, PILLAR, PLASTER, ROOF, TRIM, WALL, choice, choices, in_room,
)
from .meshdata import MeshData
from .openings import Gable, Placed, columns, holes_on, reveal, wall_side
from .plan import Layout, Loop, Plan, area, contains, segment_position
from .polygons import (
    clip, convex_hull, convex_pieces, gable_edges, is_simple, mitres, roof_slopes, simplify,
)
from .regions import combine, joined, pieces, Shape, spread
from .shaped_roof import add_shaped, highest, lowest, raised_collision
from .shape import all_sheets, from_slopes, has_shape, inner_point
from .section_shape import add_section, fitted_fronts, frame, is_shaped, replaced_rooms
from .sections import cut_away, level_of, outlines_of, overlap, spaces_of, style_of, whole_lines
from .siding import add_corner_boards, add_gable_siding, add_siding, width_at
from .strips import add_strips
from .solids import DOWN, UP, prism, rectangle, square
from .supports import add_supports, collision as support_collision

GABLE = 90.0  # The slope of an upright end.
PARTS = ("Walls", "Floor", "Ceiling", "Roof", "Trim", "Supports", "Foundation", "Steps", "Siding",
         "Eaves", "Dormers")
TIER = 0.2  # Sections that start higher than others by more than this are walls to those.
PLAIN = ExteriorParams(foundation="NONE")
MIN_COLLISION_THICKNESS = 0.1


@dataclass
class Around:
    """What is above and below one storey of a building, as outlines on the plan."""

    above: list = field(default_factory=list)  # Rooms of the next storey.
    below: list | None = None  # Rooms with a ceiling in the storey below. None on the ground.
    floor_holes: list = field(default_factory=list)  # Where stairs come up.
    ceiling_holes: list = field(default_factory=list)  # Where stairs go up.
    lower: list = field(default_factory=list)  # Rooms further down, and the height of their top.
    ground: float = 0.0  # Height of the ground, below the floor.
    walls_below: Plan | None = None
    porches: list = field(default_factory=list)  # Outlines of the porches of this storey.
    steps: list = field(default_factory=list)  # Where there are steps that were put by hand.

    def height_below(self, p) -> float:
        """What supports stand on at a point: a roof further down, or the ground."""
        return max((top for outline, top in self.lower if contains(outline, p)),
                   default=self.ground)


def outlines(layout: Layout, styles, switch: str | None = None) -> list:
    """The middle lines of the walls around each room, for the storeys above and below."""
    return [r.centre for r, s in zip(layout.rooms, styles)
            if not _is_nested(layout, r) and (switch is None or getattr(s, switch))]


def build_parts(layout: Layout, params: BuildingParams, placed: list[Placed] = (),
                rooms: list[BuildingParams] | None = None, around: Around = Around(),
                exterior: ExteriorParams = PLAIN, problems: list | None = None,
                dormers=()) -> dict[str, MeshData]:
    """One mesh per part. Parts with nothing in them are left out.

    ``rooms`` has the settings of each of the layout's rooms, if they differ. ``exterior``
    is for the whole building. ``problems`` collects the roofs whose slopes don't meet.
    ``dormers`` are told where on the roof they end up.
    """
    parts = {name: MeshData() for name in PARTS}
    styles = rooms or [params] * len(layout.rooms)
    style_of = {id(r): s for r, s in zip(layout.rooms, styles)}
    base = base_level(params, styles, around, exterior)
    ground = ground_level(params, styles, exterior) if around.below is None else base
    heights = building_heights(layout)
    upper, kept = _without_low_walls(layout, heights)
    outer = choice(WALL, params.outside_material)
    number = {id(r): i for i, r in enumerate(layout.rooms)}
    inner = {}  # The settings and number of the room that each side of a wall faces.
    for i in range(len(layout.plan.walls)):
        for side in ((i, 0), (i, 1)):
            if layout.is_inside(side):
                loop = layout.loop_of[side]
                loop = loop if id(loop) in number else layout.enclosing_room(loop)
                inner[side] = style_of[id(loop)], number[id(loop)]
    tall = cuts(layout, placed)
    _walls(parts["Walls"], layout, base, placed, upper, kept, ground, outer, inner)
    edges: list[RoofEdge] = []
    if layout.sheets or layout.source.sections or any(s.roof != "NONE" for s in styles):
        roofs = layout
        if layout.curves:  # Seen from further away, so it can do with fewer faces.
            plan = layout.source.copy()
            plan.curve_steps = max(2, plan.curve_steps // 2)
            roofs = Layout(plan)
        if dormers:  # They depend on the slopes, and the slopes get holes for them.
            settle(dormers, roof_edges(roofs, styles, around.above), vaulted_rooms(layout, styles))
        standing = [d for d in dormers if not d.problem]
        _roofs(parts["Roof"], roofs, styles, building_heights(roofs), around.above, edges, outer,
               tall, [d.roof_hole for d in standing], layout)
        for dormer in standing:
            style = styles[max(0, dormer.room)]
            add_dormer(parts, dormer, exterior, choice(CEILING, style.ceiling_material))
    found = planes(edges) if any(s.vaulted for s in styles) else []
    add_siding(parts["Siding"], layout, base, placed, exterior)
    add_corner_boards(parts["Siding"], layout, base, exterior)

    islands: dict[int, list[Loop]] = {}
    for loop in layout.outsides:
        room = layout.enclosing_room(loop)
        if room:
            islands.setdefault(id(room), []).append(loop)
    for room in layout.rooms:
        height = heights[room.component]
        # A room standing free inside another one shares its floor and ceiling.
        if not _is_nested(layout, room):
            if style_of[id(room)].floor:
                for piece in _with_holes(simplify(room.points), around.floor_holes):
                    parts["Floor"].face([(*p, 0.0) for p in piece], UP,
                                        in_room(choice(FLOOR, style_of[id(room)].floor_material),
                                                number[id(room)]))
        for loop in [room, *islands.get(id(room), [])]:
            _trims(parts["Trim"], layout, loop, style_of[id(room)], height, placed,
                   number[id(room)])
    high = [replace(p, wall=kept.index(p.wall)) for p in placed if p.wall in kept]
    for loop in upper.loops:
        if not upper.is_inside(loop.sides[0]):
            continue
        below = layout.loop_of[(kept[loop.sides[0][0]], loop.sides[0][1])]
        height = heights[below.component]
        below = below if id(below) in number else layout.enclosing_room(below)
        style, room = style_of[id(below)], number[id(below)]
        if (follows(layout, below, style) and loop in upper.rooms
                and not _is_nested(upper, loop)):
            slopes = slopes_above(layout, below, style, found)
            vault(parts["Ceiling"], simplify(loop.points), height,
                  slopes, in_room(choice(CEILING, style.ceiling_material), room),
                  in_room(choice(PLASTER, style.wall_material), room), tall,
                  [*around.ceiling_holes, *(d.ceiling_hole for d in dormers if d.room == room)])
            if slopes:
                continue  # No crown, because the walls go on.
        elif layout.sheet_over(below):  # Only its walls go on.
            rise(parts["Ceiling"], sheet_inside(layout, below, style), loop.points, height,
                 in_room(choice(PLASTER, style.wall_material), room), tall)
            continue
        elif style.ceiling and loop in upper.rooms and not _is_nested(upper, loop):
            for piece in _with_holes(simplify(loop.points), around.ceiling_holes):
                parts["Ceiling"].face([(*p, height) for p in piece], DOWN,
                                      in_room(choice(CEILING, style.ceiling_material), room))
        _crown(parts["Trim"], upper, loop, style, height, high, room)
    lids = find_lids(edges)
    if lids:  # A roof section comes down into the rooms.
        for name in ("Walls", "Ceiling", "Siding", "Trim"):
            parts[name] = lowered(parts[name], lids)
        for i, (room, style) in enumerate(zip(layout.rooms, styles)):
            if style.ceiling and not _is_nested(layout, room):
                slant(parts["Ceiling"], simplify(room.points), heights[room.component], lids,
                      in_room(choice(CEILING, style.ceiling_material), i), around.ceiling_holes)
        add_steps(parts["Walls"], layout, footprint(layout), max(heights.values()), lids, outer,
                  choice(PLASTER, params.wall_material))
    if around.below is not None and base < 0:
        _underside(parts["Floor"], layout, styles, base, around)
        _shafts(parts["Floor"], layout, styles, base, around.floor_holes)
    if around.below is not None:
        for style, *overhang in _supported(layout, styles, around):
            made = MeshData()
            add_supports(made, *overhang, style, base, around.height_below)
            made.paint({WALL: outer, PILLAR: choice(PILLAR, style.pillar_material)})
            parts["Supports"].take(made, [True] * len(made.faces))
    else:
        _foundation(parts["Foundation"], layout, base, ground, exterior)
        for params_, point, inwards in door_steps(layout, placed, ground, around, exterior):
            add_turned(parts["Steps"], steps_mesh(params_, -ground), point, inwards)
    if problems is not None:
        problems += [edge for edge in edges if edge.failed]
    for edge in edges:
        made = MeshData() if edge.others else parts["Eaves"]
        add_eaves(made, edge, exterior)
        add_gutters(made, edge, exterior, lambda p: _spout_end(p, around, ground))
        add_ridge_vents(made, edge, exterior)
        add_gable_siding(made, edge, exterior, tall)
        add_gable_vents(made, edge, exterior, tall)
        if edge.others:
            made = cut_away(made, edge.others)
            if edge.lids and edge.gables:  # On the walls below a raised roof.
                made = lowered(made, edge.lids)
            parts["Eaves"].take(made, [True] * len(made.faces))
    if edges:
        add_strips(parts["Eaves"], layout, placed, exterior, max(s.roof_thickness for s in styles),
                   fitted_fronts(layout, heights, around.above))
    outdoors = {**choices(exterior), WALL: outer}
    for name in ("Floor", "Roof", "Foundation", "Siding", "Eaves", "Dormers"):
        parts[name].paint(outdoors)
    return {name: mesh for name, mesh in parts.items() if mesh.faces}


def ground_level(params: BuildingParams, styles, exterior: ExteriorParams) -> float:
    """Height of the ground, below the ground floor."""
    if exterior.foundation != "NONE":
        return -exterior.foundation_height
    return base_level(params, styles)


def _foundation(mesh: MeshData, layout: Layout, base: float, ground: float,
                exterior: ExteriorParams):
    if exterior.foundation == "NONE" or base - ground < 1e-3:
        return
    for points in footprint(layout):
        everywhere = [True] * len(points)
        if exterior.foundation == "SOLID":
            add_base(mesh, points, everywhere, exterior.foundation_ledge, base, ground,
                     FOUNDATION)
        else:
            add_piers(mesh, points, everywhere, exterior.pier_spacing, base, ground,
                      FOUNDATION)
            for piece in convex_pieces(points):
                mesh.face([(*p, base) for p in piece], DOWN, TRIM)


def footprint(layout: Layout) -> list:
    """The outside of the walls around connected rooms."""
    half_wall = None
    result = []
    for shape in union([r.centre for r in layout.rooms if not _is_nested(layout, r)]):
        half_wall = half_wall or _half_walls(layout)
        ends = zip(shape.points, shape.points[1:] + shape.points[:1])
        result.append(simplify(spread(shape.points, [half_wall(p, q) for p, q in ends])[0]))
    return result


def door_steps(layout: Layout, placed, ground: float, around: Around, exterior: ExteriorParams):
    """Settings, place and direction of the steps that outside doors get on their own."""
    if not exterior.door_steps or -ground < 0.1:
        return
    for p in placed:
        sides = [layout.is_inside((p.wall, s)) for s in (0, 1)]
        if p.params.kind != "DOOR" or p.problem or all(sides) or not any(sides):
            continue
        out = sides.index(False)
        d = layout.direction((p.wall, out))
        n = (-d[1], d[0])  # Out of the house.
        half = layout.plan.walls[p.wall].thickness / 2
        x, y = p.point(layout.plan)
        point = (x + n[0] * half, y + n[1] * half)
        beside = (point[0] + n[0] * 0.2, point[1] + n[1] * 0.2)
        if any(contains(outline, beside) for outline in around.porches):
            continue
        if any(math.dist(point, q) < 0.6 for q in around.steps):
            continue
        width = max(1.0, p.params.width + 2 * p.params.casing_width + 0.2)
        yield StepParams(width=width, landing=DOOR_LANDING.landing), point, (-n[0], -n[1])


def _spout_end(p, around: Around, ground: float) -> float | None:
    """Where a pipe down the wall ends, or None if there is no room for one."""
    if any(contains(outline, p) for outline in around.porches):
        return 0.0
    if around.below is None:
        return ground
    if any(contains(outline, p) for outline in around.below):
        return None
    return around.height_below(p)


def _with_holes(outline, holes) -> list:
    """The pieces of a floor or ceiling around the openings for stairs."""
    if not holes:
        return [outline]
    found = combine([[outline], holes], lambda u: u[0] is not None and u[1] is None or None)
    return [piece for shape in found.get(True, ()) for piece in pieces(shape)]


def overhangs(layout: Layout, styles, below, kind=lambda style: True):
    """The parts of a storey with nothing below, for each ``kind`` of room.

    Each is a kind, a shape, and how far every edge is from the middle of its wall to the
    outside. Holes in a shape are where the storey below fills a gap.
    """
    rooms = [(r.centre, s) for r, s in zip(layout.rooms, styles) if not _is_nested(layout, r)]
    found = combine([[outline for outline, _ in rooms], below],
                    lambda u: kind(rooms[u[0]][1]) if u[0] is not None and u[1] is None else None)
    half_wall = _half_walls(layout)
    result = []
    for key, shapes in found.items():
        for shape in shapes:
            n = len(shape.points)
            reach = [
                half_wall(shape.points[i], shape.points[(i + 1) % n])
                if shape.beside[i] == (None, None) else 0.0 for i in range(n)
            ]
            result.append((key, shape, reach))
    return result


def _supported(layout: Layout, styles, around: Around):
    """The overhangs that have supports, as add_supports wants them."""
    def kind(style):
        if style.support == "NONE":
            return None
        return (style.support, style.support_size, style.support_spacing, style.pillar_material)

    below = [] if around.walls_below is None else around.walls_below.walls
    half_below = _half_walls(Layout(around.walls_below)) if below else None
    for key, shape, reach in overhangs(layout, styles, around.below, kind):
        style = BuildingParams(support=key[0], support_size=key[1], support_spacing=key[2],
                               pillar_material=key[3])
        outside = [beside == (None, None) for beside in shape.beside]
        walls = [
            (p, q, half_below(p, q)) for part in (shape, *shape.holes) if half_below
            for p, q, beside in zip(part.points, part.points[1:] + part.points[:1], part.beside)
            if beside[1] is not None
        ]
        yield style, shape, reach, outside, walls


def _half_walls(layout: Layout):
    """Looks up half the width of the wall that an edge between rooms runs along."""
    solid = layout.without_loose_walls().plan
    lines = [(*solid.ends(w), w.thickness / 2) for w in solid.walls]

    def half_wall(p, q):
        middle = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        return -min((round(segment_position(middle, a, b)[1], 3), -half) for a, b, half in lines)[1]

    return half_wall


def _wall_slopes(layout: Layout):
    """Looks up the slope that was chosen for the roof above an edge between rooms."""
    walls = [(*layout.plan.ends(w), w.slope) for w in layout.plan.walls]
    if not any(slope for *_, slope in walls):
        return lambda p, q: 0.0

    def slope(p, q):
        middle = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        found = []
        for a, b, angle in walls:
            along, away = segment_position(middle, a, b)
            if -1e-3 <= along <= math.dist(a, b) + 1e-3:
                found.append((round(away, 3), -angle))
        return -min(found)[1] if found else 0.0

    return slope


def roof_edges(layout: Layout, styles, above, shaped: bool = True) -> list[RoofEdge]:
    """The roofs of a storey, to look up what they are like above each wall.

    Without ``shaped``, those that were shaped by hand only have their upright faces.
    """
    edges: list[RoofEdge] = []
    _roofs(MeshData(), layout, styles, building_heights(layout), above, edges, shaped=shaped,
           cut=False)
    return edges


def with_shape(plan: Plan, styles, above) -> Plan:
    """The plan with the roofs that its rooms' settings give it as sheets, to be shaped by hand.

    Those that were shaped before stay. So do roofs with steps, like next to the storey above.
    """
    layout = Layout(Plan(list(plan.points), list(plan.walls)))
    if len(layout.rooms) != len(styles):
        return plan
    shaped = [sheet.outline for sheet in all_sheets(plan) if has_shape(plan, sheet)]
    heights = building_heights(layout)
    slope_of = _wall_slopes(layout)
    for sheet in all_sheets(plan):
        if sheet.outline in shaped:
            continue
        rooms = [(r, s) for r, s in zip(layout.rooms, styles)
                 if not _is_nested(layout, r) and sheet.covers(inner_point(r.centre))]
        if not rooms or any(shape for shape in combine(
                [[r.centre for r, _ in rooms], above],
                lambda u: None if None in u else True).values()):
            continue
        level = heights[rooms[0][0].component]

        def kind(under, rooms=rooms):
            style = None if under[0] is None else rooms[under[0]][1]
            if style is None or style.roof == "NONE":
                return None
            return style.roof, 0.0 if style.roof == "FLAT" else style.roof_pitch

        slopes = []
        for (roof, pitch), shapes in combine([[r.centre for r, _ in rooms]], kind).items():
            params = BuildingParams(roof=roof, roof_pitch=pitch or 45.0)
            for shape in shapes:
                for hole in shape.holes:
                    shape = joined(shape, hole)
                nothing = [0.0] * len(shape.points)
                seams = {i for i, beside in enumerate(shape.beside) if beside is None}
                ends = zip(shape.points, shape.points[1:] + shape.points[:1])
                angles = [slope_of(p, q) if beside == (None,) else 0.0
                          for (p, q), beside in zip(ends, shape.beside)]
                _, edge, _, upright, _, _, found = roof_shape(
                    shape.points, nothing, nothing, seams, params, bool(shape.holes), angles)
                if found is None:
                    if roof == "FLAT":
                        continue
                    slopes = None  # It has no slopes that could be kept.
                    break
                steep = math.tan(math.radians(params.roof_pitch))
                slopes += [[(x, y, level + h * steep) for x, y, h in corners]
                           for k, corners in found if k not in upright]
            if slopes is None:
                break
        if slopes:
            plan = from_slopes(plan, sheet, slopes) or plan
    return plan


def pitch_above(edges: list[RoofEdge], layout: Layout, wall: int) -> float | None:
    """How steep the roof above an outside wall is: 90 for a gable, None without a roof."""
    found = _piece_above(edges, layout, wall)
    return found and found[0].pitches[found[1]]


def find_gables(layout: Layout, styles, above) -> dict[int, Gable]:
    """The gable above each wall that has one. The layout also learns where roof sections come
    down into the rooms."""
    if not layout.sheets and not layout.source.sections and not any(
            s.roof == "GABLE" for s in styles) and not any(
            w.slope for w in layout.source.walls):
        return {}
    edges = roof_edges(layout, styles, above, shaped=False)
    layout.lids = find_lids(edges)
    style_of = {id(r): s for r, s in zip(layout.rooms, styles)}
    result = {}
    for i in range(layout.straight):
        found = _piece_above(edges, layout, i)
        if not found or found[1] not in found[0].gables or not found[0].slopes:
            continue
        roof, k = found
        a, d = layout.start((i, 0)), layout.direction((i, 0))
        foot = [(x - a[0]) * d[0] + (y - a[1]) * d[1]
                for x, y in (roof.edge[k], roof.edge[(k + 1) % len(roof.edge)])]
        top = {round(u, 4): 0.0 for u in foot}
        for number, corners in roof.slopes:
            if number == k:
                for x, y, h in corners:
                    u = round((x - a[0]) * d[0] + (y - a[1]) * d[1], 4)
                    top[u] = max(top.get(u, 0.0), h)
        side = 0 if layout.is_inside((i, 0)) else 1
        room = style_of.get(id(layout.loop_of[(i, side)]))
        result[i] = Gable([(u, roof.low + h * roof.slope) for u, h in sorted(top.items())],
                          bool(room and follows(layout, layout.loop_of[(i, side)], room)))
    for i in range(layout.straight if layout.sheets else 0):  # Walls between rooms go up too.
        if i not in result and layout.is_inside((i, 0)) and layout.is_inside((i, 1)):
            top = highest(layout, i)
            if top:
                result[i] = Gable(top, True, roof=lowest(layout, i))
    for i, gable in result.items():
        found = set()
        for side in ((i, 0), (i, 1)):
            loop = layout.loop_of[side]
            style = style_of.get(id(loop if id(loop) in style_of else layout.enclosing_room(loop)))
            if layout.is_inside(side) and style and has_cap(style) and layout.sheet_over(loop):
                found.add(max(style.ceiling_height, layout.plan.walls[i].height))
        if found:
            result[i] = replace(gable, ceilings=tuple(sorted(found)))
    return result


def _piece_above(edges: list[RoofEdge], layout: Layout, wall: int):
    """The roof above an outside wall and the number of its edge there, or None."""
    outer = [s for s in (0, 1) if not layout.is_inside((wall, s))]
    if len(outer) != 1:
        return None
    d = layout.direction((wall, outer[0]))
    a, b = layout.plan.ends(layout.plan.walls[wall])
    half = layout.plan.walls[wall].thickness / 2
    p = ((a[0] + b[0]) / 2 - d[1] * half, (a[1] + b[1]) / 2 + d[0] * half)
    for roof in edges:
        n = len(roof.wall)
        for k in range(n):
            q, r = roof.wall[k], roof.wall[(k + 1) % n]
            if math.dist(q, r) < 1e-4:
                continue
            along, away = segment_position(p, q, r)
            if away < 0.01 and -1e-3 <= along <= math.dist(q, r) + 1e-3:
                return roof, k
    return None


def _underside(mesh: MeshData, layout: Layout, styles, base: float, around: Around):
    """The bottom of the floor where rooms hang over the storey below."""
    for _, shape, reach in overhangs(layout, styles, around.below):
        outline = spread(shape.points, reach)[0]
        for piece in pieces(Shape(outline, [], shape.holes)):
            for part in _with_holes(simplify(piece), around.floor_holes):
                mesh.face([(*p, base) for p in part], DOWN, TRIM)


def _shafts(mesh: MeshData, layout: Layout, styles, base: float, holes):
    """The cut edges of the floor around each opening for stairs."""
    rooms = [r.points for r, s in zip(layout.rooms, styles) if s.floor]
    found = combine([rooms, holes], lambda u: u[0] is not None and u[1] is not None or None)
    for shape in found.get(True, ()):
        for i, (room, hole) in enumerate(shape.beside):
            if hole is not None or room is None:
                continue
            a, b = shape.points[i], shape.points[(i + 1) % len(shape.points)]
            inward = (a[1] - b[1], b[0] - a[0], 0.0)
            mesh.face([(*a, base), (*b, base), (*b, 0.0), (*a, 0.0)], inward, TRIM)


def base_level(params: BuildingParams, styles, around: Around | None = None,
          exterior: ExteriorParams = PLAIN) -> float:
    """Height of the bottom of the floor and the outside walls."""
    floor = any(s.floor for s in styles) if styles else params.floor
    thickness = params.floor_thickness
    if around and around.below is None and exterior.foundation != "NONE":
        thickness = min(thickness, exterior.foundation_height)
    return -thickness if floor else 0.0


def build_collision(layout: Layout, params: BuildingParams, placed: list[Placed] = (),
                    rooms: list[BuildingParams] | None = None, around: Around = Around(),
                    exterior: ExteriorParams = PLAIN) -> dict[str, list[MeshData]]:
    """Convex pieces: walls with gaps for the doors, and as few as possible for each floor."""
    styles = rooms or [params] * len(layout.rooms)
    base = base_level(params, styles, around, exterior)
    ground = ground_level(params, styles, exterior) if around.below is None else base
    walls = []
    for i in range(len(layout.plan.walls)):
        low = base if layout.is_inside((i, 0)) or layout.is_inside((i, 1)) else ground
        walls += _wall_collision(layout, i, low, placed)
    floors = []
    low = -max(params.floor_thickness, MIN_COLLISION_THICKNESS)
    for room, style in zip(layout.rooms, styles):
        if style.floor and not _is_nested(layout, room):
            floors += [prism(piece, low, 0.0)
                       for part in _with_holes(simplify(room.points), around.floor_holes)
                       for piece in convex_pieces(part)]
    supports = []
    if around.below is not None:
        for style, shape, reach, outside, _ in _supported(layout, styles, around):
            supports += support_collision(shape, reach, outside, style, base,
                                          around.height_below, _convex, prism)
    bases, steps = [], []
    if around.below is None:
        if base - ground > 1e-3:
            for points in footprint(layout):
                if exterior.foundation == "SOLID":
                    bases += [prism(piece, ground, base) for piece in convex_pieces(points)]
                else:
                    bases += [prism(square(p, PIER), ground, base) for p in pier_places(
                        points, [True] * len(points), exterior.pier_spacing)]
        for params_, point, inwards in door_steps(layout, placed, ground, around, exterior):
            for piece in steps_collision(params_, -ground):
                steps.append(MeshData())
                add_turned(steps[-1], piece, point, inwards)
    found = (("Walls", walls), ("Floor", floors), ("Supports", supports), ("Foundation", bases),
             ("Steps", steps))
    return {name: pieces for name, pieces in found if pieces}


def _convex(shape: Shape) -> list:
    return [part for piece in pieces(shape) for part in convex_pieces(piece)]


def _wall_collision(layout: Layout, index: int, base: float, placed) -> list[MeshData]:
    wall = layout.plan.walls[index]
    rest = convex_hull(_footprint(layout, index))
    a, d = layout.start((index, 0)), layout.direction((index, 0))
    pieces = []
    doors = [h for h in holes_on(layout.plan, placed, (index, 0)) if h.door]
    if layout.sheets or layout.lids:
        found = raised_collision(layout, index, rest, base, doors)
        if found:
            return found
    for hole in doors:
        p, q = ((a[0] + d[0] * u, a[1] + d[1] * u) for u in (hole.u0, hole.u1))
        back = (-d[0], -d[1])
        pieces.append(prism(clip(rest, p, back), base, wall.height))
        rest = clip(rest, p, d)
        gap = clip(rest, q, back)
        pieces.append(prism(gap, hole.z1, wall.height))
        if base < -1e-4:
            pieces.append(prism(gap, base, 0.0))
        rest = clip(rest, q, d)
    return [*pieces, prism(rest, base, wall.height)]


def _is_nested(layout: Layout, room: Loop) -> bool:
    return layout.enclosing_room(room) is not None


def building_heights(layout: Layout) -> dict[int, float]:
    """The ceiling of connected rooms is level, on top of their tallest wall."""
    heights: dict[int, float] = {}
    for loop in layout.loops:
        heights[loop.component] = max(heights.get(loop.component, 0.0), loop.height)
    nested = {r.component: layout.enclosing_room(r) for r in layout.rooms}
    for component, around in nested.items():
        while around:
            heights[component] = heights[around.component]
            around = layout.enclosing_room(around)
    return heights


def _without_low_walls(layout: Layout, heights) -> tuple[Layout, list[int]]:
    """The layout up at the ceiling, where walls that end lower are not in the way.

    Also returns the original number of each wall in it.
    """
    kept = [
        i for i, w in enumerate(layout.plan.walls)
        if not (layout.is_inside((i, 0)) and layout.is_inside((i, 1)))
        or w.height > heights[layout.loop_of[(i, 0)].component] - 1e-4
    ]
    if len(kept) == len(layout.plan.walls):
        return layout, kept
    return Layout(Plan(layout.plan.points, [layout.plan.walls[i] for i in kept])), kept


# Walls


def _end(layout: Layout, side):
    """A wall's end, from its right corner to its left, as seen looking along it.

    Each point comes with the wall that the piece up to the next point leans on.
    The wall's own index means that nothing covers the piece.
    """
    left, right = layout.left[side], layout.right[side]
    after, before = layout.after[side], layout.before[side]
    if after == side:
        return [(right, side[0]), (left, None)]
    points = [(right, before[0])]
    if layout.gap_owner.get(before) == side:
        points = [(right, side[0]), (layout.left[before], before[0])]
    points.append((layout.start(side), after[0]))
    if layout.gap_owner.get(side) == side:
        points.append((layout.right[after], side[0]))
    points.append((left, None))
    return points


def _footprint(layout: Layout, index: int):
    """A wall seen from above, counter-clockwise."""
    points = []
    for side in ((index, 0), (index, 1)):
        points += [p for p, _ in _end(layout, side)][::-1]
    return points[::-1]


def _fill_above(layout: Layout, side, upper: Layout, kept):
    """How the walls beside a low wall's end carry on above it: outline and top, or None."""
    before, after = layout.before[side], layout.after[side]
    walls = layout.plan.walls
    if side[0] in kept or before[0] not in kept or after[0] not in kept:
        return None
    if before == after or {before, side} & set(layout.gap_owner):
        return None
    low, high = kept.index(before[0]), kept.index(after[0])
    if upper.after[(low, before[1])] != (high, after[1]) or (low, before[1]) in upper.gap_owner:
        return None
    top = min(walls[before[0]].height, walls[after[0]].height)
    outline = [layout.right[side], upper.left[(low, before[1])], layout.left[side]]
    return (outline, top) if top > walls[side[0]].height + 1e-4 else None


def _walls(mesh: MeshData, layout: Layout, base: float, placed, upper: Layout, kept,
           ground: float, outer: str, inner: dict):
    walls = layout.plan.walls
    # Walls outdoors stand on the ground, not on the foundation.
    bases = [base if layout.is_inside((i, 0)) or layout.is_inside((i, 1)) else ground
             for i in range(len(walls))]

    def plaster(side):
        """The finish of a side, or of the other one if that is the one indoors."""
        style, room = inner.get(side) or inner.get((side[0], 1 - side[1])) or (None, -1)
        return in_room(choice(PLASTER, style.wall_material), room) if style else outer

    def threshold(index):
        style, room = inner.get((index, 0)) or inner.get((index, 1)) or (None, -1)
        return in_room(choice(FLOOR, style.floor_material), room) if style else FLOOR

    fills = {}
    for i in range(len(walls)):
        for side in ((i, 0), (i, 1)):
            fill = _fill_above(layout, side, upper, kept)
            if fill:
                fills[side] = fill
    # Heights where a neighbouring face starts or stops, for each corner.
    levels: dict[tuple[float, float], set[float]] = {}

    def key(p):
        return (round(p[0], 4), round(p[1], 4))

    def surface(side):
        """Maps metres along and up one side to a point on it."""
        a, d = layout.start(side), layout.direction(side)
        out = walls[side[0]].thickness / 2
        return lambda u, z: (a[0] + d[0] * u - d[1] * out, a[1] + d[1] * u + d[0] * out, z)

    upright = []
    pierced = []
    for side, (outline, top) in fills.items():
        d = layout.direction(side)
        for p, q in zip(outline, outline[1:]):
            if math.dist(p, q) < 1e-4:
                continue
            normal = (p[1] - q[1], q[0] - p[0], 0.0)
            if normal[0] * d[0] + normal[1] * d[1] < 0:
                normal = (-normal[0], -normal[1], 0.0)
            upright.append((p, q, walls[side[0]].height, top, normal, plaster(side)))
    for i, wall in enumerate(walls):
        for side, back in (((i, 0), (i, 1)), ((i, 1), (i, 0))):
            inside = layout.is_inside(side)
            d = layout.direction(side)
            low = 0.0 if inside else bases[i]
            face = (layout.left[side], layout.right[back], low, wall.height,
                    (-d[1], d[0], 0.0), plaster(side) if inside else outer)
            holes = [h for h in holes_on(layout.plan, placed, side) if h.z0 < wall.height]
            if holes:
                pierced.append((side, holes, face))
            else:
                upright.append(face)
            points = _end(layout, side)
            for k, ((p, cover), (q, _)) in enumerate(zip(points, points[1:])):
                low = walls[cover].height
                neighbour = layout.before[side] if k == 0 else layout.after[side]
                if neighbour in fills and cover == neighbour[0]:
                    low = fills[neighbour][1]
                if cover == i:
                    # Bare from the floor up. The space beside it decides the finish.
                    inside = layout.is_inside(layout.before[side] if k == 0 else side)
                    low = 0.0 if inside else bases[i]
                if wall.height - low < 1e-4 or math.dist(p, q) < 1e-4:
                    continue
                normal = (p[1] - q[1], q[0] - p[0], 0.0)
                if normal[0] * d[0] + normal[1] * d[1] > 0:
                    normal = (-normal[0], -normal[1], 0.0)
                upright.append((p, q, low, wall.height, normal,
                                plaster(side) if inside else outer))
    for p, q, low, high, _, _ in [*upright, *(face for _, _, face in pierced)]:
        for corner in (p, q):
            levels.setdefault(key(corner), set()).update((low, high))
    unrolled = _unrolled(mesh, layout)
    for p, q, low, high, normal, material in upright:
        up = sorted(z for z in levels[key(q)] if low < z < high)
        down = sorted((z for z in levels[key(p)] if low < z < high), reverse=True)
        points = [(*p, low), (*q, low), *((*q, z) for z in up),
                  (*q, high), (*p, high), *((*p, z) for z in down)]
        island, start = unrolled.get((p, q), (None, None))
        mesh.face(points, normal, material, island, start)
    for side, holes, (p, q, low, high, normal, material) in pierced:
        a, d = layout.start(side), layout.direction(side)
        at = surface(side)
        ends = [(c[0] - a[0]) * d[0] + (c[1] - a[1]) * d[1] for c in (p, q)]
        if any(h.z1 > high for h in holes):  # Up into the gable.
            island = mesh.new_island()
            shape = [(ends[0], low), (ends[1], low), (ends[1], high), (ends[0], high)]
            for piece in without(shape, [h.outline for h in holes]):
                mesh.face([at(*c) for c in piece], normal, material, island)
        else:
            wall_side(mesh, at, holes, ends, low, high, (levels[key(p)], levels[key(q)]), normal,
                      material)
    for i, wall in enumerate(walls):
        holes = holes_on(layout.plan, placed, (i, 0))
        if holes:
            low = min(0.0 if layout.is_inside(s) else bases[i] for s in ((i, 0), (i, 1)))
            front, other, length = surface((i, 0)), surface((i, 1)), layout.plan.length(wall)
            high = max(wall.height, *(h.z1 + 1 for h in holes))
            reveal(mesh, front, lambda u, z: other(length - u, z), holes, low, high,
                   layout.direction((i, 0)), plaster((i, 0)), threshold(i))
        gable = layout.gables.get(i)
        if gable and (gable.ceilings or not gable.open):  # The space behind the window is no room, so close it.
            side = (i, 0) if layout.is_inside((i, 0)) else (i, 1)
            at, d = surface(side), layout.direction(side)
            for hole in holes_on(layout.plan, placed, side):
                if hole.z0 >= wall.height and gable.hollow(hole.z0):
                    mesh.face([at(*c) for c in hole.outline], (d[1], -d[0], 0.0), plaster(side))
    for i, wall in enumerate(walls):
        outline = _footprint(layout, i)
        for side in ((i, 0), (i, 1)):
            if side in fills:  # Stop where the walls beside it carry on.
                (right, corner, left), _ = fills[side]
                k = outline.index(layout.start(side))
                outline[k:k + 1] = [corner] if corner not in (right, left) else []
        for (index, end), holes, (p, q, *_) in pierced:
            if index == i:  # Match the corners along the top of the pierced side.
                k = next(k for k in range(len(outline)) if {outline[k - 1], outline[k]} == {p, q})
                at = surface((index, end))
                extra = [at(u, 0)[:2] for u in columns(holes)]
                outline[k:k] = sorted(extra, key=lambda c: math.dist(c, outline[k - 1]))
        through = [width_at(h, wall.height) for h in holes_on(layout.plan, placed, (i, 0))
                   if h.z0 < wall.height < h.z1]
        if through:
            a, d = layout.start((i, 0)), layout.direction((i, 0))
            strips = [rectangle(a, d, *ends, -wall.thickness, wall.thickness) for ends in through]
            for piece in without(simplify(outline), strips):
                mesh.face([(*p, wall.height) for p in piece], UP, plaster((i, 0)))
        else:
            mesh.face([(*p, wall.height) for p in outline], UP, plaster((i, 0)))
    for side, (outline, top) in fills.items():
        corners = [p for k, p in enumerate(outline) if math.dist(p, outline[k - 1]) > 1e-4]
        mesh.face([(*p, top) for p in [*corners, layout.start(side)]], UP, plaster(side))


def _unrolled(mesh: MeshData, layout: Layout):
    """The island and texture position of each face along a curve, by its two corners.

    The texture runs on from the straight wall before the curve.
    """
    result = {}
    for curve in layout.curves.values():
        for end, order in ((0, curve), (1, curve[::-1])):
            island = mesh.new_island()
            first = layout.left[(order[0], end)]
            before = layout.direction((order[0], end))
            wall = next(i for i in range(layout.straight) for s in (0, 1)
                        if math.dist(layout.start((i, s)), layout.start((order[0], end))) < 1e-9)
            d = layout.direction((wall, 0))
            if d[0] * before[0] + d[1] * before[1] < 0:
                d = (-d[0], -d[1])
            # Textures run to the right as seen from the front, which is against the side.
            start = -(first[0] * d[0] + first[1] * d[1])
            for i in order:
                p, q = layout.left[(i, end)], layout.right[(i, 1 - end)]
                result[(p, q)] = (island, start)
                start -= math.dist(p, q)
    return result


# Roof


def _roofs(mesh: MeshData, layout: Layout, styles, heights, above, edges=None, outer=WALL,
           tall=(), openings=(), walls: Layout | None = None, shaped: bool = True,
           cut: bool = True):
    """One roof over all connected rooms whose roofs have the same settings.

    There is none where the storey ``above`` stands. Next to it, the roof leans on it.
    ``edges`` collects what eaves and gutters need to know. Without ``cut``, only those are right,
    and roofs that overlap still go through each other.
    """
    number = {id(r): i for i, r in enumerate(layout.rooms)}
    rooms = [r for r in layout.rooms if not _is_nested(layout, r)]
    if layout.sheets:
        for made in add_shaped(mesh, layout, walls or layout, styles, above, outer, tall, openings,
                               shaped):
            if edges is not None:
                edges.append(made)
        rooms = [r for r in rooms if not layout.sheet_over(r)]

    drawn = [list(s.points) for s in layout.source.sections]
    replaced = replaced_rooms(rooms, layout.source.sections)

    def kind(under):
        """The settings of the roof here, or None without one."""
        room, storey, *covered = under
        if room is None or storey is not None:
            return None
        if covered and covered[0] is not None and room in replaced:
            return None
        style = styles[number[id(rooms[room])]]
        if style.roof == "NONE":
            return None
        pitch = 0.0 if style.roof == "FLAT" else style.roof_pitch
        return (style.roof, pitch, style.roof_overhang, style.roof_thickness,
                heights[rooms[room].component], style.roof_material)

    half_wall = _half_walls(layout)
    slope_of = _wall_slopes(layout)
    made_by: list[tuple[RoofEdge, MeshData]] = []
    raised = [level_of(one, layout, heights) for one in layout.source.sections]
    for i, (one, level) in enumerate(zip(layout.source.sections, raised)):
        higher = [s for s, z in zip(layout.source.sections, raised) if z > level + TIER]
        found = _shaped_section(i, layout, heights, level, above, outer, tall, openings) if (
            is_shaped(one) or one.fronts) else None
        made_by += found or _section(
            one, layout, heights, level, higher, above, outer, tall, openings)
    layers = [[r.centre for r in rooms], above, *([drawn] if drawn else [])]
    for key, shapes in combine(layers, kind).items():
        style = BuildingParams(roof=key[0], roof_pitch=key[1] or 45.0, roof_overhang=key[2],
                               roof_thickness=key[3], roof_material=key[5])
        for shape in shapes:
            for hole in shape.holes:
                shape = joined(shape, hole)
            points = shape.points
            wall, over, upright, angles = [], [], set(), []
            tiers = whole_lines(points, {
                i for i, beside in enumerate(shape.beside) if beside and any(
                    b is not None and raised[b] > key[4] + TIER for b in beside[2:])
                and kind(beside) is None})
            for i, beside in enumerate(shape.beside):
                p, q = points[i], points[(i + 1) % len(points)]
                angles.append(slope_of(p, q) if beside is not None and not any(
                    b is not None for b in beside) else 0.0)
                if beside is None or beside[1] is not None or i in tiers:
                    upright.add(i)
                    wall.append(0.0)
                    over.append(0.0)
                elif kind(beside) is not None:
                    wall.append(0.0)
                    over.append(0.0)
                else:
                    wall.append(half_wall(p, q))
                    over.append(key[2] if beside[0] is None else 0.0)
            target = MeshData() if drawn else mesh
            made = add_roof(target, points, wall, over, upright, key[4], style, bool(shape.holes),
                            outer, angles=angles, tall=tall, openings=openings)
            if drawn:
                made_by.append((made, target))
            elif edges is not None:
                edges.append(made)
    if made_by:
        _together(mesh, made_by, footprint(layout), edges, cut)


def _section(one, layout: Layout, heights, level, higher, above, outer, tall, openings):
    """The roof over a drawn outline, each piece with its mesh. If it is raised above the rooms,
    walls go up to it."""
    style = style_of(one.params)
    inside = [r for r in layout.rooms if not _is_nested(layout, r)]
    houses = footprint(layout)
    for shape in outlines_of(one, layout, level, above, higher):
        mesh = MeshData()
        roof = add_roof(mesh, shape.points, shape.wall, shape.over, shape.upright, level, style,
                        shape.holed, outer, angles=shape.angles, tall=tall, openings=openings)
        island = mesh.new_island()
        open_air = combine([[roof.wall], houses], lambda u: True if (
            u[0] is not None and u[1] is None) else None).get(True, ())
        for part in open_air:
            for piece in pieces(part):
                mesh.face([(*p, level) for p in piece], DOWN, TRIM, island)
        low = min((heights[r.component] for r in inside if overlap(roof.wall, r.centre) > 1e-4),
                  default=level)
        if low < level - 1e-3:
            for wall in _risers(mesh, roof, houses, low, level, outer, tall):
                wall.others = roof.others  # The same list, which is filled later.
                yield wall, MeshData()
        yield roof, mesh


def _shaped_section(number: int, layout: Layout, heights, level, above, outer, tall, openings):
    """The same for one that was shaped by hand or has gables in front, or None if it has the
    roof of its settings after all."""
    houses, mesh = footprint(layout), MeshData()
    made = frame(layout.source, number, layout, level, above)
    edges = add_section(mesh, made, layout, heights, above, outer, tall, openings, houses)
    if edges is None:
        return None
    low = min((heights[r.component] for r in layout.rooms
               if not _is_nested(layout, r) and overlap(edges[0].wall, r.centre) > 1e-4),
              default=level)
    if low < level - 1e-3:
        below = MeshData()
        for wall in _risers(below, edges[0], houses, low, level, outer, tall):
            wall.others, wall.lids = edges[0].others, edges[0].lids
            edges.append(wall)
        below = lowered(below, edges[0].lids)
        mesh.take(below, [True] * len(below.faces))
    return [(edges[0], mesh), *((edge, MeshData()) for edge in edges[1:])]


def _risers(mesh: MeshData, roof: RoofEdge, houses, low: float, level: float, outer, tall):
    """Walls below a raised roof, around the part of the house under its outline."""
    under = combine([[roof.wall], houses], lambda u: None if None in u else True)
    for shape in under.get(True, ()):
        for outline in (shape.points, *(hole.points for hole in shape.holes)):
            n, faces = len(outline), []
            for k, (a, b) in enumerate(zip(outline, outline[1:] + outline[:1])):
                corners = [(*a, 0.0), (*b, 0.0), (*b, level - low), (*a, level - low)]
                cut_face(mesh, [(x, y, low + z) for x, y, z in corners],
                         (b[1] - a[1], a[0] - b[0], 0.0), outer, tall)
                faces.append((k, corners))
            yield RoofEdge(outline, outline, [True] * n, set(range(n)), low, low, faces, 1.0,
                           rakes={k: 0.0 for k in range(n)}, pitches=[90.0] * n, shaped=True,
                           section=True)


def _together(mesh: MeshData, made, houses, edges, cut: bool) -> None:
    """Join roofs that overlap. The first of two that share a face keeps it."""
    solid = [roof.solid if roof.shaped else spaces_of(roof, houses) for roof, _ in made]
    for i, (roof, own) in enumerate(made):
        roof.section = True
        if solid[i] is not None:
            roof.others += [(space, j < i) for j, spaces in enumerate(solid)
                            if spaces and j != i for space in spaces]
        left = cut_away(own, roof.others) if roof.others and cut else own
        mesh.take(left, [True] * len(left.faces))
        if edges is not None:
            edges.append(roof)


def roof_shape(points, wall, over, upright, params: BuildingParams, holed: bool, angles=None):
    """The outline above the walls, the roof's edge, the wall below each of its pieces, its
    upright edges, how far it reaches over those, how steep each piece is, and its slopes.

    ``angles`` has the slope above each wall in degrees: 90 for a gable, 0 for what the roof
    has on its own. With slopes above some walls, a flat roof is upright above the others, or
    slopes there too if it can't close otherwise. A flat roof has no slopes.
    """
    angles = angles or [0.0] * len(points)
    ways = 1.0
    for _ in range(8):  # Less overhang where the edge would run into itself.
        outline, edge, numbers = spread(points, wall, [w + o * ways for w, o in zip(wall, over)])
        if holed or not any(over) or is_simple(edge):
            break
        ways /= 2
    flat = (outline, edge, numbers, set(), {}, [0.0] * len(edge), None)
    sloping = [angle for angle in angles if 0 < angle < GABLE]
    if params.roof != "FLAT":
        options = [[angle or params.roof_pitch for angle in angles]]
        if any(angles):  # If those don't meet, do without the chosen ones.
            options.append([params.roof_pitch] * len(angles))
    elif sloping:
        options = [[angle or other for angle in angles] for other in (GABLE, sloping[0])]
    else:
        return flat
    over = [o * ways for o in over]
    for chosen in options:
        for extra in (0.0, 0.004, 0.011, 0.023):  # A hair more can get past a tricky curve.
            found = _roof_shape(points, wall, over, upright, params, angles, chosen, extra)
            if found:
                return found
    return flat


def _roof_shape(points, wall, over, upright, params: BuildingParams, angles, chosen, extra):
    """The same for the slopes in ``chosen``, or None if they don't meet."""
    reach = [w + o + (extra if o or not upright else 0.0) for w, o in zip(wall, over)]
    gabled = {i for i, angle in enumerate(chosen) if angle >= GABLE}
    gabled |= {i for i in upright if over[i]}
    if params.roof == "GABLE":
        _, edge, starts = spread(points, wall, reach)
        free = {i for i in starts if i is not None and over[i]} or set(range(len(points)))
        gabled |= {i for i in {starts[k] for k in gable_edges(edge)} & free
                  if not angles[i] or chosen[i] != angles[i]}
    # A gable stands on its wall, and the roof reaches over it.
    reach = [wall[i] if i in gabled else r for i, r in enumerate(reach)]
    outline, edge, numbers = spread(points, wall, reach)
    ends = {k for k, i in enumerate(numbers) if i is None or i in upright or i in gabled}
    pitches = [GABLE if k in ends else chosen[i] for k, i in enumerate(numbers)]
    steep = math.tan(math.radians(params.roof_pitch))
    speeds = [steep / math.tan(math.radians(pitch)) for pitch in pitches]
    try:
        slopes = roof_slopes(edge, ends, speeds)
    except (ValueError, ZeroDivisionError):
        return None
    found = sum(area([c[:2] for c in corners]) for _, corners in slopes)
    if abs(found - area(edge)) > 0.01 * area(edge):
        return None
    rakes = {k: over[i] for k, i in enumerate(numbers) if i in gabled and over[i]}
    return outline, edge, numbers, ends, rakes, pitches, slopes


def add_roof(mesh: MeshData, points, wall, over, upright, z: float, params: BuildingParams,
             holed: bool = False, gable: str = WALL, hidden=(), angles=None, tall=(),
             openings=()) -> RoofEdge:
    """A closed roof, except above the rooms, where the ceiling hides it.

    The edges in ``hidden`` are inside something else and get no rim. ``openings`` are left out
    of the slopes.
    """
    outline, edge, numbers, ends, rakes, pitches, slopes = roof_shape(
        points, wall, over, upright, params, holed, angles)
    material = choice(ROOF, params.roof_material)
    top = z + params.roof_thickness
    n = len(edge)
    free = [i is not None and over[i] > 0 for i in numbers]
    rim = mesh.new_island()
    for i in range(n):
        j = (i + 1) % n
        a, b = edge[i], edge[j]
        if math.dist(a, b) < 1e-5 or numbers[i] in hidden:
            continue
        outward = (b[1] - a[1], a[0] - b[0], 0.0)
        cut_face(mesh, [(*a, z), (*b, z), (*b, top), (*a, top)], outward,
                 gable if i in rakes else TRIM, tall if i in ends else ())
        corners = [a, b, outline[j], outline[i]]
        corners = [c for k, c in enumerate(corners) if math.dist(c, corners[k - 1]) > 1e-5]
        if len(corners) > 2 and abs(area(corners)) > 1e-6:
            mesh.face([(*p, z) for p in corners], DOWN, TRIM, rim)
    failed = any(i is not None and angles[i] and pitches[k] not in (angles[i], GABLE)
                 for k, i in enumerate(numbers)) if angles else False
    if slopes is None:
        for piece in convex_pieces(edge) if holed else [edge]:
            mesh.face([(*p, top) for p in piece], UP, material)
        return RoofEdge(outline, edge, free, set(), z, top, [], 0.0, material,
                        pitches=pitches, failed=failed or params.roof != "FLAT")
    slope = math.tan(math.radians(params.roof_pitch))
    for i, corners in slopes:
        a, b = edge[i], edge[(i + 1) % n]
        outward = (b[1] - a[1], a[0] - b[0], 0.0) if i in ends else UP
        points = [(x, y, top + h * slope) for x, y, h in corners]
        if i in ends:
            cut_face(mesh, points, outward, gable, tall)
        else:
            cut_slope(mesh, points, material, openings)
        if i in rakes:
            _rake(mesh, points, outward, rakes[i], params.roof_thickness, material)
    return RoofEdge(outline, edge, free, ends, z, top, slopes, slope, material, rakes, pitches,
                    failed)


def vaulted_rooms(layout: Layout, styles) -> dict[int, list]:
    """The outlines of the rooms that follow the roof, by their number."""
    return {i: simplify(r.points) for i, (r, s) in enumerate(zip(layout.rooms, styles))
            if follows(layout, r, s)}


def _rake(mesh: MeshData, gable, outward, reach: float, thickness: float, material: str):
    """The part of a roof that hangs over a gable, along its slopes."""
    size = math.hypot(*outward)
    out = (outward[0] / size * reach, outward[1] / size * reach)
    foot = min(p[2] for p in gable)
    slopes = [(p, q) for p, q in zip(gable, gable[1:] + gable[:1])
              if math.dist(p[:2], q[:2]) > 1e-4 and max(p[2], q[2]) > foot + 1e-4]
    ends = [p for pair in slopes for p in pair]

    def at(p, away, drop):
        return (p[0] + out[0] * away, p[1] + out[1] * away, p[2] - thickness * drop)

    for p, q in slopes:
        along = math.dist(p[:2], q[:2])
        rise = (q[2] - p[2]) / along
        d = ((q[0] - p[0]) / along, (q[1] - p[1]) / along)
        up = (-d[0] * rise, -d[1] * rise, 1.0)
        for drop, normal, kind in ((0, up, material), (1, tuple(-c for c in up), TRIM)):
            mesh.face([at(p, 0, drop), at(q, 0, drop), at(q, 1, drop), at(p, 1, drop)],
                      normal, kind)
        mesh.face([at(p, 1, 0), at(q, 1, 0), at(q, 1, 1), at(p, 1, 1)], outward, TRIM)
        for end, sign in ((p, -1), (q, 1)):
            if ends.count(end) == 1:
                mesh.face([at(end, 0, 0), at(end, 1, 0), at(end, 1, 1), at(end, 0, 1)],
                          (d[0] * sign, d[1] * sign, 0.0), TRIM)


# Trim. A profile is a list of (distance from the wall, height) points, from the top
# down. It starts and ends on the wall, floor or ceiling, so its back stays open.


def _arc(centre, radius, start, end, steps):
    angles = [math.radians(start + (end - start) * i / steps) for i in range(steps + 1)]
    return [(centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a)) for a in angles]


def base_profile(kind: str, size: float):
    if kind == "QUARTER_ROUND":
        return _arc((0, 0), size, 90, 0, 4)
    depth = min(0.018, size * 0.4)
    board = [(0, size), (depth / 2, size), (depth, size * 0.9)]
    if kind == "BASEBOARD":
        return [*board, (depth, 0)]
    return board + _arc((depth, 0), min(0.02, size * 0.4), 90, 0, 4)


def middle_profile(kind: str, size: float):
    if kind == "HALF_ROUND":
        return _arc((0, 0), size / 2, 90, -90, 8)
    shape = ((0, 0.5), (0.3, 0.45), (0.4, 0.3), (0.3, 0.15), (0.22, -0.2), (0.12, -0.45), (0, -0.5))
    return [(d * size, z * size) for d, z in shape]


def crown_profile(kind: str, size: float):
    if kind == "COVE":
        return _arc((size, -size), size, 90, 180, 5)
    steps = 8
    curve = []
    for i in range(steps + 1):
        t = 1 - i / steps
        curve.append((0.12 + 0.68 * t, -0.88 + 0.74 * (t - 0.13 * math.sin(math.tau * t))))
    shape = [(0.9, 0), (0.9, -0.14), *curve, (0.12, -1), (0, -1)]
    return [(d * size, z * size) for d, z in shape]


def _trims(mesh: MeshData, layout: Layout, loop: Loop, params: BuildingParams, ceiling: float,
           placed, room: int):
    material = in_room(choice(TRIM, params.trim_material), room)

    def sweep(profile, z, needed):
        heights = [z + h for _, h in profile]
        edges = _edges_beside(layout, loop, placed, min(heights), max(heights))
        _sweep(mesh, edges, profile, z, needed, material)

    base = params.base_size if params.base_trim != "NONE" else 0.0
    crown = params.crown_size if params.crown_trim != "NONE" else 0.0
    lowest = min(ceiling, *(e.height for e in loop.outline))
    if base and base < lowest:
        sweep(base_profile(params.base_trim, base), 0.0, base)
    if params.middle_trim != "NONE":
        z, half = params.middle_height, params.middle_size / 2
        if base < z - half and z + half < ceiling - crown:
            sweep(middle_profile(params.middle_trim, 2 * half), z, z + half)


def _crown(mesh: MeshData, layout: Layout, loop: Loop, params: BuildingParams, ceiling: float,
           placed, room: int):
    if params.crown_trim == "NONE":
        return
    base = params.base_size if params.base_trim != "NONE" else 0.0
    if base + params.crown_size < ceiling:
        profile = crown_profile(params.crown_trim, params.crown_size)
        edges = _edges_beside(layout, loop, placed, ceiling - params.crown_size, ceiling)
        _sweep(mesh, edges, profile, ceiling, ceiling,
               in_room(choice(TRIM, params.trim_material), room))


def _edges_beside(layout: Layout, loop: Loop, placed, low: float, high: float):
    """The start, height and use of each piece of a room's outline.

    Pieces behind a door or window that reaches between ``low`` and ``high`` get no trim.
    """
    edges = []
    for e, after in zip(loop.outline, loop.outline[1:] + loop.outline[:1]):
        if math.dist(e.start, after.start) <= 1e-4:
            continue
        edges.append((e.start, e.height, True))
        if e.side is None:
            continue
        a, d = layout.start(e.side), layout.direction(e.side)
        first = (e.start[0] - a[0]) * d[0] + (e.start[1] - a[1]) * d[1]
        length = layout.plan.length(layout.plan.walls[e.side[0]])
        gaps = []
        for p in placed:
            side, below, above = p.cover()
            if p.wall != e.side[0] or p.problem:
                continue
            if p.z0 - below < high - 1e-4 and p.z1 + above > low + 1e-4:
                u0, u1 = p.extent(e.side[1], length)
                gaps.append((u0 - side, u1 + side))
        joined = []
        for u0, u1 in sorted(gaps):
            if joined and u0 < joined[-1][1] + 1e-3:
                joined[-1][1] = max(u1, joined[-1][1])
            else:
                joined.append([u0, u1])

        def at(u):
            return (e.start[0] + d[0] * (u - first), e.start[1] + d[1] * (u - first))

        for u0, u1 in joined:
            if u0 - first > 1e-3:
                edges.append((at(u0), e.height, False))
            else:
                edges[-1] = (e.start, e.height, False)
            if math.dist(at(u1), after.start) > 1e-3:
                edges.append((at(u1), e.height, True))
    return edges


def _sweep(mesh: MeshData, edges, profile, z: float, needed: float, material: str):
    """Run a profile along the walls that are at least ``needed`` high."""
    points = [start for start, _, _ in edges]
    corners = mitres(points)
    n = len(points)

    def at(i, d, height):
        return (points[i][0] + corners[i][0] * d, points[i][1] + corners[i][1] * d, z + height)

    deepest = max(d for d, _ in profile)

    def fits(i):
        """The wall is high enough, and long enough for the corners at both ends."""
        a, b = points[i], points[(i + 1) % n]
        p, q = at(i, deepest, 0), at((i + 1) % n, deepest, 0)
        along = (q[0] - p[0]) * (b[0] - a[0]) + (q[1] - p[1]) * (b[1] - a[1])
        return edges[i][2] and edges[i][1] >= needed - 1e-4 and along > 1e-6

    used = [fits(i) for i in range(n)]
    for i in range(n):
        if not used[i]:
            continue
        j = (i + 1) % n
        a, b = points[i], points[j]
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        for (d0, z0), (d1, z1) in zip(profile, profile[1:]):
            out, up = z0 - z1, d1 - d0
            face = [at(i, d0, z0), at(j, d0, z0), at(j, d1, z1), at(i, d1, z1)]
            mesh.face(face, (-d[1] * out, d[0] * out, up), material)
        on_wall = max(profile[0][0], profile[-1][0]) < 1e-9
        outline = profile if on_wall else [*profile, (0, 0)]
        if not used[i - 1]:
            mesh.face([at(i, *p) for p in outline], (-d[0], -d[1], 0.0), material)
        if not used[j]:
            mesh.face([at(j, *p) for p in outline], (d[0], d[1], 0.0), material)
