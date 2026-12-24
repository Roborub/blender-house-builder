"""The Front Gable mode of the wall tools: gables in front of a roof, drawn along their wall."""

from __future__ import annotations

import math
from dataclasses import replace

import bpy
from mathutils import Vector

from .dimensions import format_length
from .drawn import all_plans, find_building, plan_object, read_plan, roofs_of
from .guides import Mark, Span, parts, strongest
from .overlay import draw_guides, draw_lines, draw_points, is_imperial
from .plan import segment_position
from .shape import all_sheets, front_at, sheets_of
from .slope_mode import (
    BAD_COLOR, CUT_COLOR, HELD_COLOR, HOVER_COLOR, LINE_PIXELS, POINT_PIXELS, SHAPE_COLOR,
)
from .viewport_tool import DRAG_PIXELS

FRONT_KEYS = {"A", "DEL", "X"}
WIDTH = 3.0
NARROWEST = 0.6
FLATTEST, STEEPEST = 10.0, 75.0


class FrontMode:
    """What is under the mouse is in ``part``: a new gable (NEW), or the FOOT, PEAK or whole
    (BODY) of one that is there. ``shown`` is that gable with how it fits the roof."""

    shown = None
    span = mark = None  # The wall that is divided by guides, and the place on it.
    width, pitch = WIDTH, None  # Of the last gable, for the next one. No pitch follows the slope.

    def press_front_key(self, key):
        building = bpy.data.collections.get(self.building) if self.building else None
        if key == "A":
            self.reset_shape()
        elif building and self.part and self.part["number"] is not None:
            plan = self.plan.copy()
            del plan.fronts[self.part["number"]]
            self.change(building, plan)
            self.clear_shape()

    # Finding

    def find_front(self, event):
        """The gable under the mouse, or the wall for a new one. Its corners win."""
        self.clear_shape()
        if event.type == "MOUSEMOVE":
            self.told = ""
        mouse = self.mouse(event)
        eye = self.area.spaces.active.region_3d.view_matrix.inverted().translation
        found = []
        for source in all_plans():
            if not source.visible_get():
                continue
            matrix = source.matrix_world
            try:
                old = read_plan(source)
                shapes = [(plan, sheet) for plan, _ in roofs_of(find_building(source))
                          for sheet in sheets_of(plan)]
            except ValueError:
                continue
            for plan, sheet in shapes:
                for number, fitted in sheet.fronts.items():
                    feet = [(*p, fitted.base) for p in fitted.feet]
                    peak, end = (*fitted.peak, fitted.top), (*fitted.end, fitted.top)
                    away = (matrix @ Vector(peak) - eye).length

                    def add(rank, kind, spot, foot=None, where=(source, old, plan, sheet, number),
                            away=away):
                        found.append((rank, away, len(found), kind, spot, foot, *where))

                    for kind, p, foot in (("PEAK", peak, None), ("FOOT", feet[0], 0),
                                          ("FOOT", feet[1], 1)):
                        seen = self.on_screen(matrix, p)
                        if seen and math.dist(seen, mouse) < POINT_PIXELS:
                            add(0, kind, p, foot)
                    for p, q in ((peak, end), *((foot, top) for foot in feet
                                                for top in (peak, end))):
                        a, b = self.on_screen(matrix, p), self.on_screen(matrix, q)
                        if a and b and math.dist(a, b) > 1:
                            along, beside = segment_position(mouse, a, b)
                            if beside < LINE_PIXELS and 0 <= along <= math.dist(a, b):
                                add(1, "BODY", (*fitted.peak, fitted.base))
        if found:
            _, _, _, kind, spot, foot, source, self.old, self.plan, self.sheet, number = min(
                found, key=lambda f: f[:3])
            self.building = find_building(source).name
            self.take_front(kind, number, spot, foot)
            return
        self.find_side(event)
        if not self.part:
            return
        spot = self.part["spot"]
        for sheet in sheets_of(self.plan):
            for number, fitted in sheet.fronts.items():
                along, away = segment_position(spot[:2], *fitted.feet)
                if away < 0.05 and 0 < along < fitted.width:
                    self.sheet = sheet
                    self.take_front("BODY", number, (*fitted.peak, fitted.base))
                    return
        self.aim_front(event)

    def take_front(self, kind, number, spot, foot=None):
        self.cut = None
        self.message = ""
        self.part = {"kind": kind, "number": number, "cut": None, "spot": spot, "foot": foot,
                     "from": self.sheet.fronts[number]}
        self.shown = self.plan.fronts[number], self.sheet.fronts[number]

    def aim_front(self, event):
        """A new gable around the place on the wall under the mouse."""
        side, spot = self.part["points"], self.part["spot"]
        a, b = (self.sheet.points[i][:2] for i in (side[0], side[-1]))
        self.cut = None
        along = self.snap_along(event, a, b, segment_position(spot[:2], a, b)[0], spot[2])
        length = math.dist(a, b)
        p = tuple(s + (e - s) * along / length for s, e in zip(a, b))
        base = self.sheet.points[side[0]][2]
        self.part = {"kind": "NEW", "number": None, "cut": None, "spot": (*p, base),
                     "wall": (a, b)}
        front = front_at(self.sheet, p, self.width, self.pitch)
        fitted = self.fit_front(front)[1] if front else None
        if fitted is None:
            self.message = self.why_not(p)
        else:
            self.shown = front, fitted

    def why_not(self, p):
        """Why no gable fits at a place on the wall."""
        front = front_at(self.sheet, p, WIDTH)
        if front and not self.sheet.cuts:
            return "This roof has no slopes of its own yet. Make them with Slope Roof first"
        if front:
            inner = [c + d * 0.02 for c, d in zip(p, front.inward)]
            plane = self.sheet.plane_at(inner)
            if plane is not None:
                _, x, y = self.sheet.planes[plane]
                if x * front.inward[0] + y * front.inward[1] < 0.05:
                    return "A front gable needs a roof that slopes up from this wall"
        return "There is no room for a front gable here"

    def snap_along(self, event, a, b, along, z, others=()):
        """A distance along a wall: at a guide, or on the grid."""
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        settings = bpy.context.scene.house_builder_wall
        self.guided = not (event.shift or event.ctrl)
        self.span = Span(a, b, 0.1, z)
        guide = self.mark = None
        if self.guided:
            matrix = plan_object(bpy.data.collections[self.building]).matrix_world
            near, beside = (self.on_screen(matrix, (
                a[0] + d[0] * u, a[1] + d[1] * u, z)) for u in (along, along + 0.1))
            if near and beside:
                reach = max(0.02, 1.2 / max(math.dist(near, beside), 0.01))
                marks = [*parts(0.0, length), *(Mark(u) for u in others)]
                for p in self.plan.points:
                    u = (p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]
                    if 0.1 < u < length - 0.1:
                        marks.append(Mark(u))
                guide = strongest(marks, along, reach)
        if guide is not None:
            along = guide
        elif not event.shift and settings.grid:
            along = round(along / settings.grid) * settings.grid
        along = min(max(along, 0.0), length)
        self.mark = (a[0] + d[0] * along, a[1] + d[1] * along)
        return along

    # Changing

    def fit_front(self, front, number=None):
        """The plan with a gable, new or changed, and how it turned out there.

        It comes last, so that it gets out of the way of the others.
        """
        plan = self.plan.copy()
        if number is not None:
            del plan.fronts[number]
        plan.fronts.append(front)
        for sheet in sheets_of(plan):
            fitted = sheet.fronts.get(len(plan.fronts) - 1)
            if fitted:
                # What fits is what it is from now on, also when the roof grows later.
                plan.fronts[-1] = replace(front, width=fitted.width, pitch=fitted.pitch)
                return plan, fitted
        return None, None

    def click_front(self, building, event):
        if self.part:
            self.pick_up(building, event)
            peak = self.part["kind"] == "PEAK"
            self.start = self.height_at(event) if peak else self.on_wall(event)

    def place_front(self, building):
        """A click that didn't drag: a gable as wide as the last one."""
        front = self.shown[0] if self.shown else None
        self.put_back()
        plan = self.fit_front(front)[0] if front else None
        if plan:
            self.change(building, plan)
            self.clear_shape()

    def add_front(self, building, spot):
        """For the key in the Slope Roof mode."""
        front = front_at(self.sheet, spot, self.width, self.pitch)
        plan = self.fit_front(front)[0] if front else None
        if plan is None:
            self.told = self.why_not(spot)
            return
        self.change(building, plan)
        self.clear_shape()

    def wall_of(self):
        """The wall of the gable that is held, from its left end to its right end from outside."""
        if self.part["kind"] == "NEW":
            return self.part["wall"]
        side = self.side_at(self.sheet, self.part["from"].peak)
        return tuple(self.sheet.points[i][:2] for i in (side[0], side[-1]))

    def on_wall(self, event):
        """How far along the wall the mouse is, at the height of what is held."""
        a, b = self.wall_of()
        length = math.dist(a, b)
        axis = Vector(((b[0] - a[0]) / length, (b[1] - a[1]) / length, 0))
        frame = plan_object(bpy.data.collections[self.building]).matrix_world
        origin, ray = self.ray(event, frame)
        ray.normalize()
        slant = axis.dot(ray)
        if 1 - slant * slant < 0.01:
            return None
        gap = origin - Vector((*a, self.part["spot"][2]))
        return (axis.dot(gap) - slant * ray.dot(gap)) / (1 - slant * slant)

    def drag_front(self, building, event):
        part = self.part
        if self.pressed and math.dist(self.pressed, (event.mouse_x, event.mouse_y)) < (
                DRAG_PIXELS if part["kind"] == "NEW" else 4) and not self.typed:
            return
        typed = None
        if self.typed:
            try:
                typed = float(self.typed)
            except ValueError:
                return
            if part["kind"] != "PEAK" and is_imperial(bpy.context):
                typed *= 0.3048
        a, b = self.wall_of()
        length = math.dist(a, b)
        front = self.shown[0] if self.shown else front_at(
            self.sheet, part["spot"][:2], self.width, self.pitch)
        if front is None:
            return
        if part["kind"] == "PEAK":
            front = self.with_peak(event, front, typed)
        else:
            now = self.on_wall(event)
            if now is None or self.start is None:
                return
            here = segment_position(part["spot"][:2], a, b)[0]
            if part["kind"] == "BODY":
                offset = now - self.start
                middle = here + math.copysign(typed, offset) if typed is not None else (
                    self.snap_along(event, a, b, here + offset, part["spot"][2]))
                width = part["from"].width
            else:
                fixed = here if part["kind"] == "NEW" else segment_position(
                    part["from"].feet[1 - part["foot"]], a, b)[0]
                moved = now if part["kind"] == "NEW" else here + now - self.start
                side = math.copysign(1.0, moved - fixed)
                if typed is None:
                    # As far from the other end of the wall as the fixed foot, too.
                    moved = self.snap_along(event, a, b, moved, part["spot"][2], [length - fixed])
                    typed = abs(moved - fixed)
                width = max(typed, NARROWEST)
                middle = fixed + side * width / 2
            spot = tuple(s + (e - s) * middle / length for s, e in zip(a, b))
            front = replace(front, spot=spot, width=width)
        if front is None or self.held.get("front") == front:
            return
        self.held["front"] = front
        plan, fitted = self.fit_front(front, part["number"])
        if plan is None:
            self.message = "It doesn't fit there"
            return
        self.shown = front, fitted
        self.show_plan(building, plan)

    def with_peak(self, event, front, typed):
        """As steep as the mouse is high. Whole degrees, or like the other slopes."""
        fitted = self.part["from"]
        if typed is None:
            now = self.height_at(event)
            if now is None or self.start is None:
                self.message = "Turn the view, because from straight above there is no up and down"
                return None
            rise = fitted.top + now - self.start - fitted.base
            typed = math.degrees(math.atan2(max(rise, 0.0), fitted.width / 2))
            if not event.shift:
                slopes = [f.pitch for f in self.sheet.fronts.values() if f != fitted]
                for sheet in all_sheets(self.plan):
                    if sheet.outline == self.sheet.outline:
                        slopes += [math.degrees(math.atan(math.hypot(*p[1:])))
                                   for p in sheet.planes]
                near = min(slopes, key=lambda v: abs(v - typed), default=typed)
                typed = near if abs(near - typed) < 1.5 and near >= FLATTEST else round(typed)
        return replace(front, pitch=min(max(typed, FLATTEST), STEEPEST))

    def keep_front(self):
        """Remember how a gable was when it is dropped, for the next one."""
        edit = self.held["edit"] if self.held else None
        if edit and not self.message:
            front = self.held["shape"].fronts[-1]
            self.width, self.pitch = front.width, front.pitch

    # Feedback

    def front_text(self, context):
        if self.told:
            return [self.told]
        if not self.shown or self.message:
            return []
        front, fitted = self.shown
        text = [f"Gable {format_length(fitted.width, is_imperial(context))} wide, "
                f"{round(fitted.pitch)}\N{DEGREE SIGN}"]
        if fitted.width < front.width - 0.01:
            text.append("No wider fits here")
        elif fitted.pitch < front.pitch - 0.5:
            text.append("As high as the roof behind it")
        return text

    def front_keys(self):
        kind = self.part["kind"] if self.part else None
        if self.held:
            typed = {"PEAK": "Type the degrees, then Enter",
                     "BODY": "Type a distance, then Enter"}.get(kind, "Type a width, then Enter")
            return [("MOUSE_LMB", "Drop"), ("EVENT_RETURN", typed),
                    ("EVENT_CTRL", "Ignore guides"), ("EVENT_SHIFT", "No snapping")]
        what = {"PEAK": "Drag up or down for the steepness", "FOOT": "Drag for the width",
                "BODY": "Drag along the wall"}.get(
                    kind, "Drag along a wall from side to side, or click for the same width again")
        keys = [("MOUSE_LMB", what)]
        if self.part and self.part["number"] is not None:
            keys.append(("EVENT_X", "Remove this gable"))
        return keys + [("EVENT_A", "Automatic roof")]

    def draw_fronts(self):
        """All gables with their corners, and the one under the mouse."""
        for source in all_plans():
            if source.visible_get():
                try:
                    sheets = [s for plan in self.shapes_now(source) for s in sheets_of(plan)]
                except ValueError:
                    continue
                self.draw_fitted(source.matrix_world, sheets, 2, 7)
        building = bpy.data.collections.get(self.building) if self.building else None
        if not building or not self.part:
            return
        matrix = plan_object(building).matrix_world
        kind = self.part["kind"]
        if self.held and self.held.get("shape"):
            self.draw_roof(matrix, self.held_roof())
        if self.shown:
            color = BAD_COLOR if self.message else HELD_COLOR if self.held else (
                CUT_COLOR if kind == "NEW" else HOVER_COLOR)
            fitted = self.shown[1]
            self.draw_front(matrix, fitted, color, 3, 9)
            if not self.held and kind in {"PEAK", "FOOT"}:
                self.draw_point(matrix, self.part["spot"], color, 13)
        if self.guided and self.mark and (kind == "NEW" or self.held and kind != "PEAK"):
            draw_guides(bpy.context, matrix, self.span, self.mark)

    @staticmethod
    def draw_front(matrix, fitted, color, width, pixels):
        lines, points = _lines_of(matrix, fitted)
        draw_lines(lines, color, width, through=0.7)
        draw_points(points, color, pixels)

    @staticmethod
    def draw_fitted(matrix, sheets, width, pixels):
        """All gables of some roofs at once."""
        lines, points = [], []
        for sheet in sheets:
            for fitted in sheet.fronts.values():
                more = _lines_of(matrix, fitted)
                lines, points = lines + more[0], points + more[1]
        draw_lines(lines, SHAPE_COLOR, width, through=0.7)
        if pixels:
            draw_points(points, SHAPE_COLOR, pixels)


def _lines_of(matrix, fitted):
    """The edges of a gable, and its corners."""
    feet = [matrix @ Vector((*p, fitted.base)) for p in fitted.feet]
    peak, end = (matrix @ Vector((*p, fitted.top)) for p in (fitted.peak, fitted.end))
    lines = [peak, end]
    for foot in feet:
        lines += [foot, peak, foot, end]
    return lines, [*feet, peak]
