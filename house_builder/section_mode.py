"""The Roof Section mode of the wall tools: outlines that each get a roof of their own."""

from __future__ import annotations

import math
from dataclasses import replace

import bpy
from mathutils import Vector

from . import exterior_objects as fixtures
from . import section_records
from .building import building_heights
from .dimensions import format_length
from .drawn import (
    all_plans, find_building, known, outlines_above, plan_object, read_plan, roof_of_section,
    with_section,
)
from .overlay import draw_lines, draw_points, is_imperial
from .plan import Plan, Wall, segment_position
from .polygons import is_simple
from .porch import moved_edge
from .section_shape import is_shaped, reshaped
from .sections import level_of, section, section_at, turned
from .slope_mode import (
    BAD_COLOR, CUT_COLOR, HELD_COLOR, HOVER_COLOR, LINE_PIXELS, POINT_PIXELS, SHAPE_COLOR,
)
from .snapping import snap
from .viewport_tool import DRAG_PIXELS

SECTION_KEYS = {"L", "R", "X", "DEL", "UP_ARROW", "DOWN_ARROW"}
LOWEST, HIGHEST = -3.0, 10.0


class SectionMode:
    """What is under the mouse is in ``part``: the CORNER, EDGE or MIDDLE of the chosen section,
    or a place for a NEW one. ``line`` has the corners of an outline that is being clicked."""

    line = None
    level = 0.0  # Where new sections are drawn: on top of the walls.
    levels = ()  # Of the sections of the plan under the mouse.

    @property
    def chosen(self) -> int | None:
        """The section that the panel shows too."""
        building = bpy.data.collections.get(self.building) if self.building else None
        if building is None:
            return None
        i = plan_object(building).house_builder.active_section
        return i if 0 <= i < len(self.plan.sections) else None

    def choose(self, building, index: int | None):
        plan_object(building).house_builder.active_section = -1 if index is None else index

    # Finding

    def find_section(self, context, event):
        """Corners win over edges. Everywhere else a new section can start."""
        self.clear_shape()
        building = self.line_building() or self.building_for(context)
        if building is None:
            return
        self.look_at(building)
        source = plan_object(building)
        matrix, mouse = source.matrix_world, self.mouse(event)
        if self.line is not None:
            self.part = {"kind": "LINE", "spot": self.snapped(
                event, building, self.level, self.line[-1] if self.line else None)}
            return
        if self.chosen is not None and not event.ctrl:
            one, level = self.plan.sections[self.chosen], self.levels[self.chosen]
            seen = [self.on_screen(matrix, (*p, level)) for p in one.points]
            middle = self.on_screen(matrix, (*centre(one.points), level))
            found = [(math.dist(p, mouse), "CORNER", i) for i, p in enumerate(seen) if p]
            if middle:
                found.append((math.dist(middle, mouse), "MIDDLE", 0))
            away, kind, i = min(found, default=(POINT_PIXELS, None, 0))
            if away >= POINT_PIXELS:
                kind = None
                for i, (a, b) in enumerate(zip(seen, seen[1:] + seen[:1])):
                    if a and b and math.dist(a, b) > 1:
                        along, beside = segment_position(mouse, a, b)
                        if beside < LINE_PIXELS and 0 <= along <= math.dist(a, b):
                            kind = "EDGE"
                            break
            if kind:
                spot = one.points[i] if kind == "CORNER" else centre(one.points)
                self.part = {"kind": kind, "number": self.chosen, "index": i, "spot": spot}
                return
        spot = self.snapped(event, building, self.level)
        if spot is not None:
            self.part = {"kind": "NEW", "number": self.section_under(event, building),
                         "spot": spot}

    def line_building(self):
        return bpy.data.collections.get(self.building) if self.line is not None and (
            self.building) else None

    def building_for(self, context):
        """The storey that is worked on. Its panel is open, too."""
        shown = [find_building(o) for o in all_plans() if o.visible_get() and o.data.edges]
        active = find_building(context.active_object)
        last = bpy.data.collections.get(self.building) if self.building else None
        return next((b for b in (active, last) if b and b in shown), shown[-1] if shown else None)

    def look_at(self, building):
        self.building = building.name
        self.plan = read_plan(plan_object(building))
        self.level = max((w.height for w in self.plan.walls), default=2.7)
        try:
            layout = known(building).layout
            heights = building_heights(layout)
            self.levels = [level_of(s, layout, heights) for s in self.plan.sections]
        except ValueError:
            self.levels = [self.level] * len(self.plan.sections)

    def section_under(self, event, building):
        """The section whose roof is under the mouse, or whose outline is."""
        frame = plan_object(building).matrix_world
        origin, ray = (frame @ v for v in self.ray(event, frame))
        ray = ray - frame.translation
        hit, place, *_ = bpy.context.scene.ray_cast(
            bpy.context.evaluated_depsgraph_get(), origin, ray.normalized())
        if hit:
            p = frame.inverted() @ place
            if p.z > self.level - 0.5:
                found = section_at(self.plan.sections, (p.x, p.y))
                if found is not None:
                    return found
        for i, level in enumerate(self.levels):
            p = self.on_floor(event, frame, z=level)
            if p and section_at(self.plan.sections[i:i + 1], p) is not None:
                return i
        return None

    def snapped(self, event, building, level, start=None, leave=None):
        """The place under the mouse: at a corner, on a wall, in line with others or on the grid.
        The storey above, porches and other sections count as well, but not section ``leave``."""
        frame = plan_object(building).matrix_world
        cursor = self.on_floor(event, frame, z=level)
        if cursor is None:
            return None
        return self.snap_to(event, building, cursor, start, leave)

    def snap_to(self, event, building, cursor, start=None, leave=None):
        settings = bpy.context.scene.house_builder_wall
        if event.shift:
            return cursor
        frame = plan_object(building).matrix_world
        plan = Plan(list(self.plan.points), list(self.plan.walls))
        outlines = [s.points for i, s in enumerate(self.plan.sections) if i != leave]
        porches = [fixtures.outline_of(o) for o in fixtures.objects_of(building, "PORCH")]
        for outline in [*outlines, *outlines_above(building), *porches]:
            first = len(plan.points)
            plan.points += [tuple(p) for p in outline]
            count = len(outline)
            plan.walls += [Wall(first + k, first + (k + 1) % count, self.level, 0.0)
                           for k in range(count)]
        reach = self.reach(event, frame)
        if start is not None:
            return snap(plan, cursor, start, reach, settings.grid, settings.snap_angles).point
        found = snap(plan, cursor, None, reach, settings.grid, False)
        if found.kind:
            return found.point
        spot = []
        for axis in (0, 1):  # In line with other corners.
            near = min((p[axis] for p in plan.points), default=math.inf,
                       key=lambda v: abs(v - cursor[axis]))
            spot.append(near if abs(near - cursor[axis]) < reach else found.point[axis])
        return tuple(spot)

    # Changing

    def section_key(self, context, event) -> bool:
        """Handle a key, and tell whether it was one for this mode."""
        key = event.type
        building = bpy.data.collections.get(self.building) if self.building else None
        if self.held or building is None:
            return False
        if self.line is not None:
            if key in {"RET", "NUMPAD_ENTER"}:
                self.close_line(building)
            elif key == "BACK_SPACE" and self.line:
                self.line.pop()
            elif key in {"ESC", "RIGHTMOUSE", "L", "BACK_SPACE"}:
                self.line = None
            else:
                return False
        elif key not in SECTION_KEYS:
            return False
        elif key == "L":
            self.line = []
        elif self.chosen is None:
            self.told = "Click a section first"
        elif key in {"X", "DEL"}:
            self.remove_section(building)
        elif key == "R" and is_shaped(self.plan.sections[self.chosen]):
            self.told = "This roof was shaped by hand. Automatic Roof in the panel undoes that"
        else:
            one = self.plan.sections[self.chosen]
            if key == "R":
                one = turned(one)
            else:
                step = 0.1524 if is_imperial(context) else 0.1
                height = one.params.height + (step if key == "UP_ARROW" else -step)
                height = min(max(round(height / step) * step, LOWEST), HIGHEST)
                one = replace(one, params=replace(one.params, height=round(height, 5)))
            self.swap_section(building, self.chosen, one)
        self.aim(context, event)
        return True

    def swap_section(self, building, index, one):
        plan = self.plan.copy()
        plan.sections[index] = one
        self.change(building, plan)

    def remove_section(self, building):
        plan = self.plan.copy()
        del plan.sections[self.chosen]
        self.change(building, plan)
        self.choose(building, None)

    def close_line(self, building):
        made = self.made_of(building, self.line)
        if made is None:
            self.told = "Those lines enclose no area"
            return
        plan = with_section(building, self.plan, made)
        self.line = None
        self.change(building, plan)
        self.choose(building, len(plan.sections) - 1)

    def made_of(self, building, points):
        if len(points) < 3 or not is_simple(points):
            return None
        return section(points, section_records.usual(plan_object(building).house_builder))

    def click_section(self, building, event):
        part = self.part
        if not part or part["spot"] is None:
            return
        if part["kind"] == "LINE":
            spot = part["spot"]
            if len(self.line) > 2 and math.dist(spot, self.line[0]) < 0.05:
                self.close_line(building)
            elif not self.line or math.dist(spot, self.line[-1]) > 0.05:
                self.line.append(spot)
            return
        self.pick_up(building, event)
        level = self.level if part["kind"] == "NEW" else self.levels[part["number"]]
        self.start = self.on_floor(event, plan_object(building).matrix_world, z=level)

    def pick_section(self, building):
        """A click that didn't drag chooses what is there."""
        number = self.part["number"]
        self.put_back()
        self.choose(building, number)

    def drag_section(self, building, event):
        part = self.part
        if self.pressed and math.dist(self.pressed, (event.mouse_x, event.mouse_y)) < (
                DRAG_PIXELS if part["kind"] == "NEW" else 4):
            return
        plan = self.plan.copy()
        if part["kind"] == "NEW":
            spot = self.snapped(event, building, self.level)
            if spot is None:
                return
            made = self.made_of(building, box(part["spot"], spot))
            if made:
                plan = with_section(building, plan, made)
                self.held["section"] = len(plan.sections) - 1
        else:
            number = part["number"]
            made = self.dragged(building, event, part, number)
            if made:
                plan.sections[number] = made
                self.held["section"] = number
        if made is None:
            self.message = "Too small"
            return
        if self.held.get("shown") == made and not self.message:
            return
        self.held["shown"] = made
        self.show_plan(building, plan)
        try:
            self.held["roof"] = roof_of_section(building, plan, self.held["section"])
        except ValueError:
            self.held["roof"] = []

    def dragged(self, building, event, part, number):
        one, level = self.plan.sections[number], self.levels[number]
        now = self.on_floor(event, plan_object(building).matrix_world, z=level)
        if now is None or self.start is None:
            return one
        points, i = list(one.points), part["index"]
        by = (now[0] - self.start[0], now[1] - self.start[1])
        if part["kind"] == "EDGE":
            a, b = points[i], points[(i + 1) % len(points)]
            length = math.dist(a, b)
            out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
            away = by[0] * out[0] + by[1] * out[1]
            along = segment_position(now, a, b)[0]
            foot = tuple(p + (q - p) * along / length + o * away for p, q, o in zip(a, b, out))
            spot = self.snap_to(event, building, foot, leave=number)
            away = (spot[0] - a[0]) * out[0] + (spot[1] - a[1]) * out[1]
            points = moved_edge(points, i, away)
        elif part["kind"] == "MIDDLE":
            corner = min(points, key=lambda p: math.dist(p, self.start))
            spot = self.snap_to(
                event, building, (corner[0] + by[0], corner[1] + by[1]), leave=number)
            points = [(p[0] + spot[0] - corner[0], p[1] + spot[1] - corner[1]) for p in points]
        else:
            p = points[i]
            spot = self.snap_to(event, building, (p[0] + by[0], p[1] + by[1]), leave=number)
            if is_box(points) and not event.ctrl:
                before, across, after = points[i - 1], points[i - 2], points[(i + 1) % 4]
                for k, corner in (((i - 1) % 4, before), ((i + 1) % 4, after)):
                    size = math.dist(across, corner)
                    d = ((corner[0] - across[0]) / size, (corner[1] - across[1]) / size)
                    u = (spot[0] - across[0]) * d[0] + (spot[1] - across[1]) * d[1]
                    points[k] = (across[0] + d[0] * u, across[1] + d[1] * u)
            points[i] = spot
        if points is None or not is_simple(points):
            return None
        return reshaped(one, points)

    # Feedback

    def section_text(self, context):
        if self.told:
            return [self.told]
        imperial = is_imperial(context)
        if self.line is not None:
            if self.line and self.part and self.part["spot"]:
                return [format_length(math.dist(self.line[-1], self.part["spot"]), imperial)]
            return ["Click the corners of the roof section"]
        one = self.held.get("shown") if self.held else (
            self.plan.sections[self.chosen] if self.chosen is not None else None)
        if one is None:
            return []
        text = [one.name] if one.name else []
        if is_box(one.points):
            text.append(" x ".join(format_length(math.dist(*one.points[k:k + 2]), imperial)
                                   for k in (0, 1)))
        if one.params.height:
            text.append(f"Raised {format_length(one.params.height, imperial)}"
                        if one.params.height > 0 else
                        f"Lowered {format_length(-one.params.height, imperial)}")
        return text

    def section_keys(self):
        if self.line is not None:
            return [("MOUSE_LMB", "Click the corners, and the first one again to close"),
                    ("EVENT_RETURN", "Close"), ("EVENT_SHIFT", "No snapping")]
        if self.held:
            corner = [("EVENT_CTRL", "Only this corner")] if self.part["kind"] == "CORNER" else []
            return [("MOUSE_LMB", "Drop"), *corner, ("EVENT_SHIFT", "No snapping")]
        what = {"CORNER": "Drag this corner", "EDGE": "Drag this side",
                "MIDDLE": "Drag the section"}.get(
                    self.part["kind"] if self.part else None,
                    "Drag a rectangle for a new section, or click one to change it")
        keys = [("MOUSE_LMB", what), ("EVENT_L", "Draw lines instead")]
        if self.chosen is not None:
            keys += [("EVENT_R", "Turn"), ("EVENT_UP_ARROW", "Raise"),
                     ("EVENT_DOWN_ARROW", "Lower"), ("EVENT_X", "Remove")]
        return keys

    def draw_sections(self):
        """All outlines, the chosen one with its corners, and what is being drawn."""
        building = bpy.data.collections.get(self.building) if self.building else None
        if building is None:
            return
        matrix = plan_object(building).matrix_world

        def ring(points, level, color, width):
            points = [matrix @ Vector((*p, level)) for p in points]
            draw_lines([p for pair in zip(points, points[1:] + points[:1]) for p in pair],
                       color, width, through=0.7)

        edit = self.held["edit"] if self.held else None
        self.draw_roof(matrix, self.held.get("roof", ()) if self.held else ())
        sections = edit.plan.sections if edit else self.plan.sections
        chosen = self.held.get("section") if edit else self.chosen
        for i, one in enumerate(sections):
            level = self.levels[i] if i < len(self.levels) else self.level
            if i != chosen:
                ring(one.points, level, SHAPE_COLOR, 2)
                continue
            color = BAD_COLOR if self.message else HELD_COLOR if self.held else HOVER_COLOR
            ring(one.points, level, color, 3)
            draw_points([matrix @ Vector((*p, level)) for p in (
                *one.points, centre(one.points))], color, 9)
        part = self.part
        if not part or part["spot"] is None or self.held:
            return
        if self.line:
            points = [matrix @ Vector((*p, self.level)) for p in (*self.line, part["spot"])]
            draw_lines([p for pair in zip(points, points[1:]) for p in pair], CUT_COLOR, 3,
                       through=0.7)
            draw_points([matrix @ Vector((*p, self.level)) for p in self.line], CUT_COLOR, 9)
        if part["kind"] in {"NEW", "LINE"}:
            self.draw_point(matrix, (*part["spot"], self.level), CUT_COLOR, 9)
        elif part["kind"] == "EDGE":
            points = sections[part["number"]].points
            i, level = part["index"], self.levels[part["number"]]
            draw_lines([matrix @ Vector((*points[k % len(points)], level)) for k in (i, i + 1)],
                       CUT_COLOR, 5, through=0.7)
        else:
            self.draw_point(matrix, (*part["spot"], self.levels[part["number"]]), CUT_COLOR, 13)


def centre(points):
    return tuple(sum(p[k] for p in points) / len(points) for k in (0, 1))


def box(p, q):
    return [p, (q[0], p[1]), q, (p[0], q[1])]


def is_box(points) -> bool:
    """Whether an outline is a rectangle, at any angle."""
    if len(points) != 4:
        return False
    a, b, c, d = points
    return math.dist(centre([a, c]), centre([b, d])) < 1e-3 and (
        abs(math.dist(a, c) - math.dist(b, d)) < 1e-3)
