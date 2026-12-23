"""The Slope Roof mode of the wall tools: cuts across the house, and walls that go up and down."""

from __future__ import annotations

import math

import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from . import opening_objects as objects
from .dimensions import format_length
from .drawn import all_plans, find_building, plan_object, read_plan, rebuild
from .guides import Mark, Span, parts, strongest
from .overlay import draw_guides, draw_lines, is_imperial
from .plan import MERGE_DISTANCE, segment_position
from .shape import LOWEST, all_sheets, holed, with_cut, with_heights, without_cut, without_shape
from .wall_edit import Edit

POINT_PIXELS, LINE_PIXELS, EDGE_PIXELS = 13, 8, 16
LEVEL_PIXELS = 9  # From how far away other heights pull.
STEP = 0.05
HIGHEST = 30.0
CUT_COLOR = (1.0, 0.72, 0.2, 1.0)  # Like the loop cuts of Blender.
SHAPE_COLOR = (0.9, 0.95, 1.0, 0.75)
HOVER_COLOR = (1.0, 0.85, 0.3, 1.0)
HELD_COLOR = (0.45, 0.8, 1.0, 1.0)
BAD_COLOR = (1.0, 0.3, 0.25, 1.0)


class SlopeMode:
    """What is under the mouse is in ``part``: the kind, the points of the sheet that move, and
    where it was taken. A wall also has the place for a new cut in ``cut``."""

    sheet = part = cut = None

    def clear_shape(self):
        self.sheet = self.part = self.cut = None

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
        mouse = self.mouse(event)
        eye = self.area.spaces.active.region_3d.view_matrix.inverted().translation
        points, lines, edges = [], [], []
        for source in all_plans():
            if not source.visible_get():
                continue
            matrix = source.matrix_world
            try:
                plan = read_plan(source)
                sheets = all_sheets(plan)
            except ValueError:
                continue
            for sheet in sheets:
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
                            crossed = sum(i in other for other in sheet.cuts.values()) > 1
                            points.append((round(math.dist(seen[i], mouse) / 4), away[i], len(points),
                                           source, plan, sheet, "POINT", number,
                                           [i] if crossed else on, sheet.points[i], i))
                    for i, j in zip(on, on[1:]):
                        hit = between(i, j, LINE_PIXELS)
                        if hit:
                            lines.append((0, hit[0], len(lines), source, plan, sheet, "CUT",
                                          number, on, hit[1], (i, j)))
                for i, j in zip(sheet.ring, sheet.ring[1:] + sheet.ring[:1]):
                    hit = between(i, j, EDGE_PIXELS)
                    if hit:
                        edges.append((hit[0], source, plan, sheet, hit[1]))
        found = min(points or lines, default=None, key=lambda f: f[:3])
        if found:
            _, _, _, source, self.plan, self.sheet, kind, number, moved, spot, alone = found
            self.building = find_building(source).name
            self.part = {"kind": kind, "cut": number, "points": moved, "spot": spot,
                         "alone": [alone] if kind == "POINT" else list(alone)}
            return
        self.find_side(event, edges)

    def find_side(self, event, edges):
        """The outside wall under the mouse, or whose top is near it."""
        hit = self.find_wall(event)
        if hit:
            building, layout, wall, along, z, _ = hit
            a, d = layout.start((wall, 0)), layout.direction((wall, 0))
            p = (a[0] + d[0] * along, a[1] + d[1] * along)
            self.building, self.plan = building.name, layout.source
            self.sheet = next((s for s in all_sheets(self.plan)
                               if self.side_at(s, p) is not None), None)
            if self.sheet is None:
                if layout.is_inside((wall, 0)) and layout.is_inside((wall, 1)):
                    self.message = "Point at an outside wall"
                elif wall >= layout.straight:
                    self.message = "Point at a straight wall, not at a rounded corner"
                elif holed(self.plan, p):
                    self.message = "A roof around a courtyard can't be shaped yet"
                else:
                    self.message = "Only the walls of a closed room can be shaped"
                return
            top = self.sheet.points[self.side_at(self.sheet, p)[0]][2] if z is None else z
            spot = (*p, top)
        elif edges:
            _, source, self.plan, self.sheet, spot = min(edges, key=lambda e: e[0])
            self.building = find_building(source).name
        else:
            return
        side = self.side_at(self.sheet, spot[:2])
        self.part = {"kind": "WALL", "cut": None, "points": side, "alone": side, "spot": spot}
        self.aim_cut(event, spot, side)

    @staticmethod
    def side_at(sheet, p):
        """The points of a sheet along the straight outside wall at ``p``, in order."""
        ring = [sheet.points[i] for i in sheet.ring]
        n = len(ring)
        corners = [k for k in range(n) if segment_position(
            ring[k][:2], ring[k - 1][:2], ring[(k + 1) % n][:2])[1] > MERGE_DISTANCE / 2]
        for k, m in zip(corners, corners[1:] + corners[:1]):
            a, b = ring[k][:2], ring[m][:2]
            along, away = segment_position(p, a, b)
            if away < 0.05 and -0.05 < along < math.dist(a, b) + 0.05:
                count = (m - k) % n
                return [sheet.ring[(k + step) % n] for step in range(count + 1)]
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
        plan = with_cut(self.plan, p, inwards)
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
        if self.part:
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
        now = self.height_at(event)
        if now is None or self.start is None:
            self.message = "Turn the view, because from straight above there is no up and down"
            return
        if self.pressed and math.dist(self.pressed, (event.mouse_x, event.mouse_y)) < 4:
            return
        part, sheet = self.part, self.sheet
        moved = part["alone"] if event.ctrl else part["points"]
        old = {i: sheet.points[i][2] for i in moved}
        lead = part["alone"][0] if part["kind"] == "POINT" else max(moved, key=lambda i: old[i])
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
        plan = with_heights(self.plan, sheet, new)
        self.held["edit"] = Edit(plan, [plan.ends(w) for w in plan.walls], [])
        self.message = self.note = ""
        try:
            rebuild(building, plan, draft=True, roof=True)
        except ValueError as error:
            self.message = str(error)
            return
        blocked = sum(bool(o[objects.PROBLEM_KEY]) for o in objects.objects_of(building))
        if blocked:
            self.note = (f"{blocked} doors or windows don't fit" if blocked > 1
                         else "1 door or window doesn't fit")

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
        if not self.part:
            return []
        imperial = is_imperial(context)
        sheet = self.shown_sheet()
        if sheet is None:
            return []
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
        edit = self.held["edit"] if self.held else None
        if edit is None:
            return self.sheet
        outline = self.sheet.outline
        return next((s for s in all_sheets(edit.plan) if s.outline == outline), None)

    def shape_keys(self):
        if self.held:
            keys = [("MOUSE_LMB", "Drop"), ("EVENT_RETURN", "Type a height, then Enter"),
                    ("EVENT_SHIFT", "No snapping")]
            return keys + [("EVENT_CTRL", "Only this point")] * (self.part["kind"] != "WALL")
        keys = [("MOUSE_LMB", "Click a wall to cut, drag a wall or cut up or down")]
        if self.part and self.part["cut"] is not None:
            keys.append(("EVENT_X", "Remove this cut"))
        return keys + [("EVENT_A", "Automatic roof"), ("EVENT_CTRL", "Ignore guides"),
                       ("EVENT_SHIFT", "No snapping")]

    def draw_shape(self):
        """All cuts with their points, and what is under the mouse."""
        context = bpy.context
        for source in all_plans():
            if source.visible_get():
                building = find_building(source).name
                held = self.held and building == self.building
                try:
                    sheets = all_sheets(self.held["edit"].plan if held and self.held["edit"]
                                        else read_plan(source))
                except ValueError:
                    continue
                for sheet in sheets:
                    self.draw_cuts(source.matrix_world, sheet)
        building = bpy.data.collections.get(self.building) if self.building else None
        sheet = self.shown_sheet() if building and self.part and self.sheet else None
        if sheet is None:
            return
        matrix = plan_object(building).matrix_world
        color = BAD_COLOR if self.message else HELD_COLOR if self.held else HOVER_COLOR
        kind, points = self.part["kind"], self.part["points"]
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
        for i in self.part["alone"] if kind == "POINT" else points:
            self.draw_point(matrix, sheet.points[i], color, 9)

    def draw_cuts(self, matrix, sheet):
        for on in sheet.cuts.values():
            lines = [sheet.points[i] for pair in zip(on, on[1:]) for i in pair]
            draw_lines([matrix @ Vector(p) for p in lines], SHAPE_COLOR, 2, through=0.7)
            for i in on:
                self.draw_point(matrix, sheet.points[i], SHAPE_COLOR, 6)

    def draw_new_cut(self, context, matrix):
        """Up the wall, across the top and down the other side."""
        fold = self.cut["fold"].points
        path = [(*fold[0][:2], 0.0), *fold, (*fold[-1][:2], 0.0)]
        lines = [p for pair in zip(path, path[1:]) for p in pair]
        draw_lines([matrix @ Vector(p) for p in lines], CUT_COLOR, 3, through=0.8)
        for p in fold:
            self.draw_point(matrix, p, CUT_COLOR, 7)
        if self.guided:
            draw_guides(context, matrix, self.cut["span"], self.cut["spot"])

    def draw_point(self, matrix, p, color, pixels):
        """A square of a fixed size on the screen."""
        view = self.area.spaces.active.region_3d
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        middle = matrix @ Vector(p)
        spot = self.on_screen(matrix, p)
        if spot is None:
            return
        half = pixels / 2
        ends = [view3d_utils.region_2d_to_location_3d(region, view, (spot[0] + x, spot[1]), middle)
                for x in (-half, half)]
        draw_lines(ends, color, pixels, through=1.0)
