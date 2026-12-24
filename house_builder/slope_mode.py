"""The Slope Roof mode of the wall tools: cuts across the house, and walls that go up and down."""

from __future__ import annotations

import math

import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from .dimensions import format_length
from .drawn import (
    PART_KEY, all_plans, find_building, plan_object, read_plan, roofs_of,
)
from .guides import Mark, Span, parts, strongest
from .overlay import draw_faces, draw_guides, draw_lines, draw_points, is_imperial
from .plan import MERGE_DISTANCE, area, segment_position
from .shape import (
    LOWEST, all_sheets, flattened, hit, sheets_of, slid, stop_at, with_cut, with_heights,
    with_point_at, without_cut, without_shape,
)
from .section_shape import whole
from .wall_edit import Edit

POINT_PIXELS, LINE_PIXELS, EDGE_PIXELS = 13, 8, 16
SHAPE_KEYS = {"A", "D", "DEL", "F", "G", "S", "T", "X"}
LEVEL_PIXELS = 9  # From how far away other heights pull.
STEP = 0.05
HIGHEST = 30.0
CUT_COLOR = (1.0, 0.72, 0.2, 1.0)  # Like the loop cuts of Blender.
SHAPE_COLOR = (0.9, 0.95, 1.0, 0.75)
HOVER_COLOR = (1.0, 0.85, 0.3, 1.0)
HELD_COLOR = (0.45, 0.8, 1.0, 1.0)
BAD_COLOR = (1.0, 0.3, 0.25, 1.0)


def roofs_on(building) -> list:
    """All the roofs of a storey that can be shaped: pairs of a plan and one of its sheets."""
    return [(plan, sheet) for plan, sheets in roofs_of(building) for sheet in sheets]


class SlopeMode:
    """What is under the mouse is in ``part``: the kind, the points of the sheet that move, and
    where it was taken. A wall also has the place for a new cut in ``cut``."""

    sheet = part = cut = None
    old = None  # The plan before its roof was turned into cuts.
    stopping = False  # Whether new cuts stop at the next one.
    told = ""  # Why a key did nothing, until the mouse moves on.
    drawing = None  # A cut between two places: where it starts, and where the mouse is.

    def clear_shape(self):
        self.sheet = self.part = self.cut = self.old = self.shown = None

    def press_key(self, event):
        """The keys for cuts, while nothing is held."""
        key = event.type
        if key == "A":
            self.reset_shape()
        elif key == "S":
            self.stopping = not self.stopping
        elif key == "D":
            self.drawing = None if self.drawing else {"start": None, "spot": None}
            self.clear_shape()
        elif key == "G":
            self.slide(event)
        elif key == "F":
            self.add_gable()
        elif key == "T":
            self.level_roof()
        else:
            self.remove_cut()

    # Finding

    def on_screen(self, matrix, p):
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        view = self.area.spaces.active.region_3d
        found = view3d_utils.location_3d_to_region_2d(region, view, matrix @ Vector(p))
        return tuple(found) if found else None

    def mouse(self, event):
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        return event.mouse_x - region.x, event.mouse_y - region.y

    def find_shape(self, event):
        """The point, cut or wall under the mouse. Points win, because they are the smallest."""
        self.clear_shape()
        if event.type == "MOUSEMOVE":
            self.told = ""
        if self.drawing:
            self.aim_line(event)
            return
        mouse = self.mouse(event)
        eye = self.area.spaces.active.region_3d.view_matrix.inverted().translation
        points, lines = [], []
        for source in all_plans():
            if not source.visible_get():
                continue
            matrix = source.matrix_world
            try:
                old = read_plan(source)
                shapes = roofs_on(find_building(source))
            except ValueError:
                continue
            for plan, sheet in shapes:
                seen = [self.on_screen(matrix, p) for p in sheet.points]
                away = [(matrix @ Vector(p) - eye).length for p in sheet.points]

                def between(i, j, reach, seen=seen, away=away, sheet=sheet):
                    if seen[i] is None or seen[j] is None or math.dist(seen[i], seen[j]) < 1:
                        return None
                    along, beside = segment_position(mouse, seen[i], seen[j])
                    share = along / math.dist(seen[i], seen[j])
                    if beside > reach or not 0 <= share <= 1:
                        return None
                    spot = [a + (b - a) * share for a, b in zip(sheet.points[i], sheet.points[j])]
                    return away[i] + (away[j] - away[i]) * share, spot

                for number, on in sheet.cuts.items():
                    for i in on:
                        if seen[i] and math.dist(seen[i], mouse) < POINT_PIXELS:
                            points.append((round(math.dist(seen[i], mouse) / 4), away[i], len(points),
                                           source, old, plan, sheet, "POINT", number,
                                           self.with_point(plan, sheet, number, i),
                                           sheet.points[i], i))
                    for i, j in zip(on, on[1:]):
                        found = between(i, j, LINE_PIXELS)
                        if found:
                            lines.append((0, found[0], len(lines), source, old, plan, sheet, "CUT",
                                          number, self.with_line(plan, sheet, number), found[1],
                                          (i, j)))
        found = min(points or lines, default=None, key=lambda f: f[:3])
        if found:
            _, _, _, source, self.old, self.plan, self.sheet, kind, number, moved, spot, alone = found
            self.building = find_building(source).name
            self.part = {"kind": kind, "cut": number, "points": moved, "spot": spot,
                         "alone": [alone] if kind == "POINT" else list(alone)}
            return
        self.find_side(event)

    def edges_near(self, event):
        """The tops of outside walls close to the mouse, with how far they are from the viewer."""
        mouse, result = self.mouse(event), []
        eye = self.area.spaces.active.region_3d.view_matrix.inverted().translation
        for source in all_plans():
            if not source.visible_get():
                continue
            matrix = source.matrix_world
            try:
                old = read_plan(source)
                shapes = roofs_on(find_building(source))
            except ValueError:
                continue
            for plan, sheet in shapes:
                for p, q in ((sheet.points[i], sheet.points[j]) for ring in sheet.rings
                             for i, j in zip(ring, ring[1:] + ring[:1])):
                    a, b = self.on_screen(matrix, p), self.on_screen(matrix, q)
                    if a is None or b is None or math.dist(a, b) < 1:
                        continue
                    along, beside = segment_position(mouse, a, b)
                    share = along / math.dist(a, b)
                    if beside < EDGE_PIXELS and 0 <= share <= 1:
                        spot = [c + (d - c) * share for c, d in zip(p, q)]
                        away = (matrix @ Vector(spot) - eye).length
                        result.append((away, source, old, plan, sheet, spot))
        return result

    def roof_under(self, event):
        """The roof under the mouse on a storey with sections, as the nearest edge of it. Walls
        and other roofs behind it don't count."""
        for source in all_plans():
            if not source.visible_get():
                continue
            frame, building = source.matrix_world, find_building(source)
            origin, ray = (frame @ v for v in self.ray(event, frame))
            seen, place, _, _, obj, _ = bpy.context.scene.ray_cast(
                bpy.context.evaluated_depsgraph_get(), origin, (ray - frame.translation).normalized())
            if not seen or find_building(obj) != building or obj.get(PART_KEY) not in {
                    "Roof", "Eaves"}:
                continue
            try:
                old = read_plan(source)
                shapes = roofs_on(building) if old.sections else []
                p = tuple(frame.inverted() @ place)
                over = [(sheet.height(p), plan, sheet) for plan, sheet in shapes
                        if sheet.covers(p)]
            except ValueError:
                continue
            _, plan, sheet = max(over, key=lambda f: f[0] or 0.0, default=(0.0, None, None))
            if sheet is None:
                continue
            best = None
            for ring in sheet.rings:
                for i, j in zip(ring, ring[1:] + ring[:1]):
                    a, b = sheet.points[i], sheet.points[j]
                    along, away = segment_position(p[:2], a[:2], b[:2])
                    share = along / math.dist(a[:2], b[:2])
                    if 0 <= share <= 1 and (best is None or away < best[0]):
                        best = away, [c + (d - c) * share for c, d in zip(a, b)]
            if best:
                return 0.0, source, old, plan, sheet, best[1]
        return None

    @staticmethod
    def with_point(plan, sheet, number, i):
        """The points that go up and down with one of a cut: all, if it only crosses the house."""
        on = sheet.cuts[number]
        crossed = sum(i in other for other in sheet.cuts.values()) > 1
        return [i] if crossed or not {on[0], on[-1]} <= sheet.rim or any(
            math.dist(sheet.points[i][:2], p) < MERGE_DISTANCE for p in plan.points) else on

    @staticmethod
    def with_line(plan, sheet, number):
        """The points that go up and down with a whole cut.

        Where it stops halfway another one, that one stays. If it comes from a wall and stops on
        the way, only one end moves: the one at the wall, or the other one from a corner.
        """
        on, rim = sheet.cuts[number], sheet.rim
        if (on[0] in rim) != (on[-1] in rim):
            wall, inner = (on[0], on[-1]) if on[0] in rim else (on[-1], on[0])
            corner = any(math.dist(sheet.points[wall][:2], p) < MERGE_DISTANCE for p in plan.points)
            return [inner if corner else wall]
        held = {i for k, other in sheet.cuts.items() if k != number for i in other[1:-1]}
        return [i for i in on if i in rim or i not in held or i in on[1:-1]] or on

    def find_side(self, event):
        """The outside wall under the mouse, or whose top is near it."""
        found = self.find_wall(event)
        nearest = min(self.edges_near(event), key=lambda e: e[0], default=None)
        # Roof sections can stand apart from the walls, and in front of them.
        if nearest is None or nearest[2].sections:
            nearest = nearest or self.roof_under(event)
        if nearest and nearest[2].sections:
            found = None
        if found:
            building, layout, wall, along, z, _ = found
            a, d = layout.start((wall, 0)), layout.direction((wall, 0))
            p = (a[0] + d[0] * along, a[1] + d[1] * along)
            self.building, self.old = building.name, layout.source.copy()
            shapes = [(plan, s) for plan, s in roofs_on(building)
                      if self.side_at(s, p) is not None]
            self.plan, self.sheet = min(shapes, default=(self.old, None), key=lambda f: (
                round(abs(f[1].points[self.side_at(f[1], p)[0]][2] - (z or 0.0)), 1),
                area(f[1].outline)))  # Of the roofs at this wall.
            if self.sheet is None:
                if self.old.sections:
                    self.message = "Point at the edge of a roof"
                elif layout.is_inside((wall, 0)) and layout.is_inside((wall, 1)):
                    self.message = "Point at an outside wall"
                elif wall >= layout.straight:
                    self.message = "Point at a straight wall, not at a rounded corner"
                else:
                    self.message = "Only the walls of a closed room can be shaped"
                return
            top = self.sheet.points[self.side_at(self.sheet, p)[0]][2] if z is None else z
            spot = (*p, top)
        elif nearest:
            _, source, self.old, self.plan, self.sheet, spot = nearest
            self.building = find_building(source).name
        else:
            return
        side = self.side_at(self.sheet, spot[:2])
        self.part = {"kind": "WALL", "cut": None, "points": side, "alone": side, "spot": spot}
        self.aim_cut(event, spot, side)

    @staticmethod
    def side_at(sheet, p):
        """The points of a sheet along the straight outside wall at ``p``, in order."""
        for numbers in sheet.rings:
            ring = [sheet.points[i] for i in numbers]
            n = len(ring)
            corners = [k for k in range(n) if segment_position(
                ring[k][:2], ring[k - 1][:2], ring[(k + 1) % n][:2])[1] > MERGE_DISTANCE / 2]
            for k, m in zip(corners, corners[1:] + corners[:1]):
                a, b = ring[k][:2], ring[m][:2]
                along, away = segment_position(p, a, b)
                if away < 0.05 and -0.05 < along < math.dist(a, b) + 0.05:
                    count = (m - k) % n
                    return [numbers[(k + step) % n] for step in range(count + 1)]
        return None

    def aim_cut(self, event, spot, side):
        """Where a cut across from this place would go."""
        a, b = (self.sheet.points[i][:2] for i in (side[0], side[-1]))
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        along = segment_position(spot[:2], a, b)[0]
        source = plan_object(bpy.data.collections[self.building])
        near, beside = (self.on_screen(source.matrix_world, (
            spot[0] + d[0] * u, spot[1] + d[1] * u, spot[2])) for u in (0.0, 0.1))
        settings = bpy.context.scene.house_builder_wall
        guide = None
        self.guided = not (event.shift or event.ctrl)
        if self.guided and near and beside:
            reach = max(0.02, 1.2 / max(math.dist(near, beside), 0.01))  # Twelve pixels.
            marks = parts(0.0, length)
            for p in self.plan.points:  # In line with the corners of other walls.
                u = (p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]
                if 0.1 < u < length - 0.1:
                    marks.append(Mark(u))
            guide = strongest(marks, along, reach)
        if guide is not None:
            along = guide
        elif not event.shift and settings.grid:
            along = round(along / settings.grid) * settings.grid
        if not 0.1 < along < length - 0.1:
            return
        p = (a[0] + d[0] * along, a[1] + d[1] * along)
        inwards = (p[0] - d[1], p[1] + d[0])
        stop = stop_at(self.sheet, p, inwards) if self.stopping else None
        plan = with_cut(self.plan, p, stop or inwards, (False, stop is not None))
        if plan is None:
            return
        fold = plan.folds[-1]
        ends = [q[:2] for q in (fold.points[0], fold.points[-1])]
        for on in self.sheet.cuts.values():  # Too close to another one to work with.
            line = [self.sheet.points[i][:2] for i in (on[0], on[-1])]
            if all(segment_position(q, *line)[1] < 0.1 for q in ends):
                return
        self.cut = {"plan": plan, "fold": fold, "spot": p, "span": Span(a, b, 0.1, spot[2])}

    # Changing

    def click_shape(self, building, event):
        if self.drawing:
            self.click_line(building)
        elif self.part:
            self.pick_up(building, event)
            self.start = self.height_at(event)

    def add_cut(self, building):
        """A click that didn't drag the wall: cut there."""
        cut = self.cut
        self.held = None
        if cut:
            self.change(building, cut["plan"])
        elif not self.message:
            self.message = "A cut doesn't fit here"

    def remove_cut(self):
        building = bpy.data.collections.get(self.building) if self.building else None
        if building and self.part and self.part["cut"] is not None:
            number = self.part["cut"]
            if self.held:
                self.put_back()
            self.change(building, without_cut(self.plan, number))
            self.clear_shape()

    def add_gable(self):
        """A gable in front of the roof. The Front Gable mode changes it."""
        building = bpy.data.collections.get(self.building) if self.building else None
        if not building or not self.part or self.part["kind"] != "WALL" or self.message:
            return
        self.add_front(building, self.cut["spot"] if self.cut else self.part["spot"][:2])

    def level_roof(self):
        """A flat roof at the top of the walls, to start again without the hips and ridges."""
        building = bpy.data.collections.get(self.building) if self.building else None
        if building and self.sheet is not None:
            self.change(building, flattened(self.plan, self.sheet))
            self.clear_shape()

    # Sliding

    def slide(self, event):
        """Take the cut or point under the mouse, to move it sideways."""
        building = bpy.data.collections.get(self.building) if self.building else None
        if not building or not self.part or self.part["cut"] is None or self.message:
            return
        self.pick_up(building, event)
        self.pressed = None  # It follows the mouse without a button.
        self.held["slide"] = True
        self.start = self.on_level(event)

    def on_level(self, event):
        """Where the mouse is at the height of what is held."""
        frame = plan_object(bpy.data.collections[self.building]).matrix_world
        return self.on_floor(event, frame, z=self.part["spot"][2])

    def drag_sideways(self, building, event):
        now = self.on_level(event)
        if now is None or self.start is None:
            return
        part, sheet = self.part, self.sheet
        by = (now[0] - self.start[0], now[1] - self.start[1])
        grid = 0.0 if event.shift else bpy.context.scene.house_builder_wall.grid
        guided = not (event.shift or event.ctrl)
        reach = self.reach(event, plan_object(building).matrix_world) if guided else 0.0
        others = [p[:2] for i, p in enumerate(sheet.points) if i not in sheet.cuts[part["cut"]]]
        others += [tuple(sum(c) / len(sheet.outline) for c in zip(*sheet.outline))]
        if part["kind"] == "POINT":
            number = part["alone"][0]
            others = [p[:2] for i, p in enumerate(sheet.points) if i != number]
            old = sheet.points[number]
            spot = []
            for k in (0, 1):  # In line with other points, or on the grid.
                value = old[k] + by[k]
                near = min((p[k] for p in others), key=lambda v: abs(v - value), default=value)
                spot.append(near if abs(near - value) < reach
                            else round(value / grid) * grid if grid else value)
            self.offset = math.dist(old[:2], spot)
            plan = with_point_at(self.plan, sheet, number, tuple(spot))
        else:
            on = sheet.cuts[part["cut"]]
            a, b = (sheet.points[i][:2] for i in (on[0], on[-1]))
            length = math.dist(a, b)
            side = ((a[1] - b[1]) / length, (b[0] - a[0]) / length)
            offset = by[0] * side[0] + by[1] * side[1]
            if self.typed:
                try:
                    offset = math.copysign(float(self.typed) * (
                        0.3048 if is_imperial(bpy.context) else 1.0), offset)
                except ValueError:
                    return
            else:
                lines = [(p[0] - a[0]) * side[0] + (p[1] - a[1]) * side[1] for p in others]
                near = min(lines, key=lambda v: abs(v - offset))
                offset = near if abs(near - offset) < reach else (
                    round(offset / grid) * grid if grid else offset)
            self.offset = abs(offset)
            plan = slid(self.plan, sheet, part["cut"], (side[0] * offset, side[1] * offset))
        if plan is None:
            self.message = "It doesn't fit there"
            return
        self.show_plan(building, plan)

    # Drawing a cut between two places

    def aim_line(self, event):
        """The place on a roof under the mouse: a point, a place on a line, or anywhere."""
        mouse = self.mouse(event)
        start = self.drawing["start"]
        self.drawing["spot"] = None
        best = None
        for source in all_plans():
            if not source.visible_get() or (start and find_building(source).name != self.building):
                continue
            matrix = source.matrix_world
            try:
                old = read_plan(source)
                shapes = roofs_on(find_building(source))
            except ValueError:
                continue
            for number, (plan, sheet) in enumerate(shapes):
                if start and number != self.drawing["sheet"]:
                    continue
                seen = [self.on_screen(matrix, p) for p in sheet.points]
                found = []
                for i, p in enumerate(seen):
                    if p and math.dist(p, mouse) < POINT_PIXELS:
                        found.append((0, math.dist(p, mouse), sheet.points[i]))
                lines = [(i, j) for on in [*(r + r[:1] for r in sheet.rings), *sheet.cuts.values()]
                         for i, j in zip(on, on[1:])]
                for i, j in lines:
                    if seen[i] is None or seen[j] is None or math.dist(seen[i], seen[j]) < 1:
                        continue
                    along, beside = segment_position(mouse, seen[i], seen[j])
                    share = along / math.dist(seen[i], seen[j])
                    if beside < LINE_PIXELS and 0 <= share <= 1:
                        if not event.shift:
                            share = self.snap_share(event, share, seen[i], seen[j])
                        p, q = sheet.points[i], sheet.points[j]
                        found.append((1, beside, tuple(a + (b - a) * share for a, b in zip(p, q))))
                origin, ray = self.ray(event, matrix)
                p = hit(sheet, origin, ray)
                if p:
                    grid = 0.0 if event.shift else bpy.context.scene.house_builder_wall.grid
                    q = tuple(round(c / grid) * grid for c in p[:2]) if grid else p[:2]
                    z = sheet.height(q)
                    found.append((2, 0.0, (*q, z) if z is not None else p))
                for kind, away, p in found:
                    if best is None or (kind, away) < best[:2]:
                        best = kind, away, p, source, old, plan, sheet, number
        if best:
            _, _, spot, source, self.old, self.plan, self.sheet, number = best
            self.building = find_building(source).name
            self.drawing["spot"] = spot
            if not start:
                self.drawing["sheet"] = number

    @staticmethod
    def snap_share(event, share, a, b):
        """The middle of a line and its quarters pull."""
        if event.ctrl:
            return share
        near = min((k / 4 for k in range(5)), key=lambda v: abs(v - share))
        return near if abs(near - share) * math.dist(a, b) < 10 else share

    def click_line(self, building):
        spot, start = self.drawing["spot"], self.drawing["start"]
        if spot is None:
            return
        if start is None:
            self.drawing["start"] = spot
            return
        if math.dist(start[:2], spot[:2]) < 0.1:
            return
        rim = self.sheet.rim
        ends = [any(math.dist(p[:2], self.sheet.points[i][:2]) < MERGE_DISTANCE for i in rim)
                or self.side_at(self.sheet, p[:2]) is not None for p in (start, spot)]
        plan = with_cut(self.plan, start[:2], spot[:2], tuple(not end for end in ends))
        if plan is None:
            self.told = "A cut doesn't fit here"
            return
        self.change(building, plan)
        self.drawing = {"start": None, "spot": None}

    def reset_shape(self):
        """Back to the roof that the settings of the rooms give."""
        building = bpy.data.collections.get(self.building) if self.building else None
        if building and self.sheet is not None:
            if self.held:
                self.put_back()
            self.change(building, without_shape(self.plan))
            self.clear_shape()

    def height_at(self, event):
        """How high the mouse is on the upright line through what is held."""
        frame = plan_object(bpy.data.collections[self.building]).matrix_world
        origin, ray = self.ray(event, frame)
        ray.normalize()
        gap = origin - Vector(self.part["spot"])
        slant = ray.z
        if 1 - slant * slant < 0.01:
            return None  # Looking straight down.
        return (gap.z - slant * ray.dot(gap)) / (1 - slant * slant)

    def drag_shape(self, building, event):
        if self.held.get("slide"):
            self.drag_sideways(building, event)
            return
        now = self.height_at(event)
        if now is None or self.start is None:
            self.message = "Turn the view, because from straight above there is no up and down"
            return
        if self.pressed and math.dist(self.pressed, (event.mouse_x, event.mouse_y)) < 4:
            return
        part, sheet = self.part, self.sheet
        moved = part["alone"] if event.ctrl else part["points"]
        if event.ctrl and part["kind"] == "WALL":
            moved = range(len(sheet.points))  # The whole roof.
        old = {i: sheet.points[i][2] for i in moved}
        lead = part["alone"][0] if part["kind"] == "POINT" else max(
            part["points"], key=lambda i: old[i])
        height = old[lead] + now - self.start
        typed = None
        if self.typed:
            try:
                typed = float(self.typed) * (0.3048 if is_imperial(bpy.context) else 1.0)
            except ValueError:
                return
            height = typed
        elif not event.shift:
            height = self.snap_height(building, height, moved)
        height = min(max(height, LOWEST), HIGHEST)
        # A point brings its cut to one height. A wall or a cut keeps its own ups and downs.
        change = height - old[lead]
        new = {i: height if part["kind"] == "POINT" else max(LOWEST, z + change)
               for i, z in old.items()}
        self.offset = height
        if self.held.get("heights") == new:
            return
        self.held["heights"] = new
        self.show_plan(building, with_heights(self.plan, sheet, new))

    def show_plan(self, building, plan):
        """Show the roof with a change that isn't finished yet. It is only drawn, because building
        it takes too long to follow the mouse on a large house."""
        self.held["shape"] = plan
        plan = whole(plan)
        self.held["edit"] = Edit(plan, [plan.ends(w) for w in plan.walls], [])
        self.message = ""

    def snap_height(self, building, height, moved):
        """In steps, or level with another point."""
        matrix = plan_object(building).matrix_world
        x, y, z = self.part["spot"]
        ends = [self.on_screen(matrix, (x, y, z + up)) for up in (0.0, 0.1)]
        reach = 0.0
        if None not in ends:
            reach = min(0.3, 0.1 * LEVEL_PIXELS / max(math.dist(*ends), 0.01))
        levels = {p[2] for i, p in enumerate(self.sheet.points) if i not in moved}
        levels |= {w.height for w in self.plan.walls}
        near = min(levels, key=lambda v: abs(v - height), default=None)
        if near is not None and abs(near - height) < max(reach, STEP / 2):
            return near
        return round(height / STEP) * STEP

    # Feedback

    def shape_text(self, context):
        """The height of what is under the mouse, and how steep the slopes beside it are."""
        if self.drawing:
            return ["Click where the cut ends" if self.drawing["start"]
                    else "Click where the cut starts"] + [self.told] * bool(self.told)
        if self.told:
            return [self.told]
        if not self.part:
            return []
        imperial = is_imperial(context)
        sheet = self.shown_sheet()
        if sheet is None:
            return []
        if self.held and self.held.get("slide"):
            return [f"Sideways {format_length(self.offset, imperial)}"]
        i = max(self.part["alone"], key=lambda i: sheet.points[i][2])
        text = [f"{'Wall' if self.part['kind'] == 'WALL' else 'Cut'} "
                f"{format_length(sheet.points[i][2], imperial)}"]
        slopes = []
        for k, (outline, plane) in enumerate(sheet.patches):
            if any(math.dist(p, sheet.points[i][:2]) < 1e-3 for p in outline):
                angle = round(math.degrees(math.atan(math.hypot(*sheet.planes[plane][1:]))))
                if angle and angle not in slopes:
                    slopes.append(angle)
        if slopes:
            text.append(" and ".join(f"{a}\N{DEGREE SIGN}" for a in slopes[:3]))
        return text

    def shown_sheet(self):
        """The sheet with the change that is going on."""
        plan = self.held.get("shape") if self.held else None
        if plan is None:
            return self.sheet
        outline = self.sheet.outline
        return next((s for s in all_sheets(plan) if s.outline == outline), None)

    def shapes_now(self, source):
        """The plans of the roofs of a storey, with the change that is going on."""
        building = find_building(source)
        plan = self.held.get("shape") if self.held and building.name == self.building else None
        if plan and plan.part is None:
            return [plan]
        shapes = [p for p, _ in roofs_of(building)]
        if plan is None:
            return shapes
        return [plan if p.part.number == plan.part.number and p.part.section.points
                == plan.part.section.points else p for p in shapes]

    def shape_keys(self):
        if self.drawing:
            return [("MOUSE_LMB", "Start or end of the cut"), ("EVENT_D", "Stop drawing"),
                    ("EVENT_SHIFT", "No snapping")]
        if self.held and self.held.get("slide"):
            return [("MOUSE_LMB", "Drop"), ("EVENT_CTRL", "Ignore guides"),
                    ("EVENT_SHIFT", "No snapping")]
        if self.held:
            keys = [("MOUSE_LMB", "Drop"), ("EVENT_RETURN", "Type a height, then Enter"),
                    ("EVENT_SHIFT", "No snapping")]
            return keys + [("EVENT_CTRL", "The whole roof" if self.part["kind"] == "WALL"
                            else "Only this point")]
        keys = [("MOUSE_LMB", "Click a wall to cut, drag a wall or cut up or down")]
        if self.part and self.part["cut"] is not None:
            keys += [("EVENT_G", "Move sideways"), ("EVENT_X", "Remove this cut")]
        elif self.part:
            keys += [("EVENT_S", "Cut to the other wall" if self.stopping
                      else "Stop at the next cut"), ("EVENT_F", "Front gable")]
        return keys + [("EVENT_D", "Draw a cut"), ("EVENT_T", "Flat top"),
                       ("EVENT_A", "Automatic roof")]

    def draw_shape(self):
        """All cuts with their points, and what is under the mouse."""
        context = bpy.context
        for source in all_plans():
            if source.visible_get():
                try:
                    shapes = self.shapes_now(source)
                    sheets = [s for plan in shapes for s in all_sheets(plan)]
                    shaped = [s for plan in shapes for s in sheets_of(plan)]
                except ValueError:
                    continue
                self.draw_fitted(source.matrix_world, shaped, 1.5, 0)
                self.draw_cuts(source.matrix_world, sheets)
        building = bpy.data.collections.get(self.building) if self.building else None
        if self.drawing:
            if building and self.sheet and self.drawing["spot"]:
                self.draw_line_preview(plan_object(building).matrix_world)
            return
        sheet = self.shown_sheet() if building and self.part and self.sheet else None
        if sheet is None:
            return
        matrix = plan_object(building).matrix_world
        color = BAD_COLOR if self.message else HELD_COLOR if self.held else HOVER_COLOR
        kind, points = self.part["kind"], self.part["points"]
        if self.held and self.held.get("shape"):
            self.draw_roof(matrix, self.held_roof())
        if self.held and self.held.get("slide"):  # Its points have other numbers on the way.
            on = sheet.cuts.get(self.part["cut"], [])
            lines = [sheet.points[i] for pair in zip(on, on[1:]) for i in pair]
            draw_lines([matrix @ Vector(p) for p in lines], color, 5, through=0.9)
            return
        if kind == "WALL":
            if self.cut and not self.held:
                self.draw_new_cut(context, matrix)
            lines = [sheet.points[i] for pair in zip(points, points[1:]) for i in pair]
            draw_lines([matrix @ Vector(p) for p in lines], color, 4 if self.held else 2.5,
                       through=0.7)
            return
        if len(points) > 1:
            lines = [sheet.points[i] for pair in zip(points, points[1:]) for i in pair]
            draw_lines([matrix @ Vector(p) for p in lines], color, 5, through=0.9)
        draw_points([matrix @ Vector(sheet.points[i]) for i in (
            self.part["alone"] if kind == "POINT" else points)], color, 9)

    def held_roof(self):
        """The sheets of the roof that is being changed, with its gables."""
        plan = self.held["shape"]
        sheets = sheets_of(plan) or all_sheets(plan)
        return [s for s in sheets if s.outline == self.sheet.outline] or sheets

    @staticmethod
    def draw_roof(matrix, sheets):
        """What a roof will look like: its slopes, and its walls down to the floor."""
        for sheet in sheets:
            faces = [[matrix @ Vector((*p, sheet.level(plane, p))) for p in patch]
                     for patch, plane in sheet.patches]
            draw_faces(faces, (*HELD_COLOR[:3], 0.25))
            lines = [q for face in faces for pair in zip(face, face[1:] + face[:1]) for q in pair]
            for i in sheet.rim:
                lines += [matrix @ Vector((*sheet.points[i][:2], 0.0)),
                          matrix @ Vector(sheet.points[i])]
            draw_lines(lines, HELD_COLOR, 1.5, through=0.8)

    @staticmethod
    def draw_cuts(matrix, sheets):
        lines, points = [], []
        for sheet in sheets:
            for on in sheet.cuts.values():
                spots = [matrix @ Vector(sheet.points[i]) for i in on]
                lines += [p for pair in zip(spots, spots[1:]) for p in pair]
                points += spots
        draw_lines(lines, SHAPE_COLOR, 2, through=0.7)
        draw_points(points, SHAPE_COLOR, 6)

    def draw_line_preview(self, matrix):
        """The cut from where it starts to the mouse, over the slopes."""
        start, spot = self.drawing["start"], self.drawing["spot"]
        if start and math.dist(start[:2], spot[:2]) > 0.01:
            a, b = start[:2], spot[:2]
            length = math.dist(a, b)
            path = [(a[0] + (b[0] - a[0]) * u / length, a[1] + (b[1] - a[1]) * u / length, z)
                    for u, z in self.sheet.profile(a, b)]
            path = [start, *path, spot]
            lines = [p for pair in zip(path, path[1:]) for p in pair]
            draw_lines([matrix @ Vector(p) for p in lines], CUT_COLOR, 3, through=0.8)
            self.draw_point(matrix, start, CUT_COLOR, 8)
        self.draw_point(matrix, spot, CUT_COLOR, 9)

    def draw_new_cut(self, context, matrix):
        """Up the wall, across the top and down the other side."""
        fold = self.cut["fold"].points
        path = [(*fold[0][:2], 0.0), *fold]
        if not self.cut["fold"].loose[1]:
            path.append((*fold[-1][:2], 0.0))
        lines = [p for pair in zip(path, path[1:]) for p in pair]
        draw_lines([matrix @ Vector(p) for p in lines], CUT_COLOR, 3, through=0.8)
        draw_points([matrix @ Vector(p) for p in fold], CUT_COLOR, 7)
        if self.guided:
            draw_guides(context, matrix, self.cut["span"], self.cut["spot"])

    @staticmethod
    def draw_point(matrix, p, color, pixels):
        draw_points([matrix @ Vector(p)], color, pixels)
