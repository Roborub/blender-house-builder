"""The stairs tool: shows the stairs under the mouse, and a click builds them."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

import math

import bpy
from mathutils import Vector

from . import stair_objects as objects
from .drawn import all_plans, climb, find_building, keep_open, plan_object, read_plan, rebuild
from .overlay import draw_lines
from .plan import Layout, contains, crossing
from .snapping import snap_outline
from .stairs import layout as stair_layout
from .stairs import opening
from .storeys import neighbours
from .viewport_tool import DRAG_PIXELS, NAVIGATION, REACH_PIXELS, ViewportTool, is_tool_running

GOOD = (0.45, 0.8, 1.0, 1.0)
PICKED = (1.0, 0.85, 0.3, 1.0)
BAD = (1.0, 0.3, 0.25, 1.0)
OUT = 0.8  # Room to step off at the top.
HOLE = (0.4, 1.0, 0.45, 1.0)


class HOUSE_OT_place_stairs(ViewportTool, bpy.types.Operator):
    bl_idname = "house_builder.place_stairs"
    bl_label = "Place Stairs"
    bl_options = {"UNDO"}

    use: bpy.props.EnumProperty(
        items=(("NEW", "New", "Click where stairs start, and drag to where they go"),
               ("MOVE", "Move", "Click or drag stairs to move them"),
               ("REMOVE", "Remove", "Click stairs to remove them. The floor above closes again")),
        options={"SKIP_SAVE"},
    )

    @classmethod
    def description(cls, _context, properties):
        return {"NEW": "Click where stairs should start, and drag to where they should go. They "
                       "cut an opening in the floor above",
                "MOVE": "Click or drag stairs to move them",
                "REMOVE": "Click stairs to remove them. The floor above closes again",
                }[properties.use]

    def invoke(self, context, event):
        running = ViewportTool.active
        if is_tool_running(context) and isinstance(running, HOUSE_OT_place_stairs):
            running.moving = None  # Pressed again in the panel.
            running.use = self.use
            running.keep_going(context)
            return {"CANCELLED"}
        self.make_way(context)
        plans = self.visible_plans(context)
        if not plans:
            return {"CANCELLED"}
        # Names, because undo can replace every Blender object behind our back.
        here = find_building(context.active_object)
        self.home = here.name if here and plan_object(here) in plans else None
        self.building = self.hovered = self.moving = self.last = None
        self.point, self.angle = None, 0.0
        self.pressed = None
        self.history = []
        self.message = ""
        keep_open([find_building(o).name for o in plans])
        self.begin(context)
        if self.region_under(event):
            self.aim(context, event)
        return self.keep_going(context)

    # Events

    def handle_event(self, context, event):
        if event.type == "Z" and (event.ctrl or event.oskey):
            if event.value == "PRESS":
                self.undo()
            return self.keep_going(context)
        if self.region_under(event) is None and self.pressed is None:
            return {"PASS_THROUGH"}
        if event.type in NAVIGATION:
            return {"PASS_THROUGH"}
        press = event.value == "PRESS"
        if event.type in {"MOUSEMOVE", "LEFT_SHIFT", "RIGHT_SHIFT"}:
            self.aim(context, event)
        elif event.type == "LEFTMOUSE" and event.value == "RELEASE":
            pressed, self.pressed = self.pressed, None
            if pressed and (self.use == "NEW" or self.far_from(pressed, event)):
                self.drop()
        elif not press:
            pass
        elif event.type == "LEFTMOUSE":
            self.aim(context, event)
            self.click(event)
        elif event.type == "R":
            self.angle = _tidy(self.angle + math.pi / 2 * (-1 if event.shift else 1))
            self.aim(context, event)
        elif event.type == "F":
            settings = self.settings(context)
            settings.turn_left = not settings.turn_left
        elif event.type == "BACK_SPACE":
            self.undo()
        elif event.type in {"ESC", "RIGHTMOUSE"} and self.moving:
            self.moving = self.pressed = None
        elif event.type in {"ESC", "RIGHTMOUSE", "RET", "NUMPAD_ENTER"}:
            self.finish(context)
            return {"FINISHED"} if self.history else {"CANCELLED"}
        else:
            return {"PASS_THROUGH"}
        return self.keep_going(context)

    @staticmethod
    def far_from(pressed, event):
        return math.dist(pressed, (event.mouse_x, event.mouse_y)) > DRAG_PIXELS

    def settings(self, context):
        obj = self.object_of(self.moving) if self.moving else None
        return obj.house_builder_stairs if obj else context.scene.house_builder_stairs

    @staticmethod
    def object_of(found):
        return bpy.data.objects.get(found) if found else None

    def aim(self, context, event):
        self.message = ""
        if self.use != "NEW" and not self.moving:
            self.hovered = self.find_stairs(event)
            return
        building = self.storey(event)
        if building is None:
            return
        self.building = building.name
        source = plan_object(building)
        cursor = self.on_floor(event, source.matrix_world)
        if cursor is None:
            self.point = None
            return
        if self.pressed and self.use == "NEW":  # Dragging turns them.
            if self.far_from(self.pressed, event) and self.point:
                dx, dy = cursor[0] - self.point[0], cursor[1] - self.point[1]
                step = math.pi / 12 if event.shift else math.pi / 2
                self.angle = _tidy(round(math.atan2(-dx, dy) / step) * step)
        else:
            grid = 0.0 if event.shift else context.scene.house_builder_wall.grid
            self.point = tuple(round(c / grid) * grid if grid else c for c in cursor)
        plan = read_plan(source)
        rise, slab = climb(building)
        self.stairs = stair_layout(self.settings(context).read(), rise)
        self.slab = slab
        flat = Layout(plan)
        if not event.shift:
            beside = self.on_floor(event, source.matrix_world, REACH_PIXELS)
            reach = max(0.2, math.dist(cursor, beside)) if beside else 0.2
            points = [p for o in self.stairs.outline for p in o] + self.way_out(OUT)
            (x0, x1), (y0, y1) = ((min(c), max(c)) for c in zip(*points))
            box = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            shift = snap_outline(flat.plan, self.point,
                                 objects.turned(box, self.point, self.angle), reach)
            self.point = (self.point[0] + shift[0], self.point[1] + shift[1])
        if self.blocked(flat.plan):
            self.message = "The stairs run into a wall"
        elif self.is_shut_in(neighbours(building)[1] or building):
            self.message = "The stairs end right in front of a wall"
        elif neighbours(building)[1] is None:
            self.message = "Add a floor on top to open the ceiling"

    def storey(self, event):
        """The storey to put stairs on: the one that is worked on, or the one under the mouse."""
        if self.moving:
            return find_building(self.object_of(self.moving))
        if self.home and self.home in bpy.data.collections:
            return bpy.data.collections[self.home]
        for source in all_plans():
            if source.visible_get():
                point = self.on_floor(event, source.matrix_world)
                if point and any(contains(r.centre, point) for r in Layout(read_plan(source)).rooms):
                    return find_building(source)
        return find_building(next((o for o in all_plans() if o.visible_get()), None))

    def blocked(self, plan) -> bool:
        """Whether a wall stands in the way of the steps."""
        for step in self.stairs.steps:
            x, y = (sum(p[k] for p in step.outline) / len(step.outline) for k in (0, 1))
            small = [(x + (p[0] - x) * 0.9, y + (p[1] - y) * 0.9) for p in step.outline]
            small = objects.turned(small, self.point, self.angle)
            for wall in plan.walls:
                a, b = plan.ends(wall)
                if contains(small, a) or contains(small, b):
                    return True
                for p, q in zip(small, small[1:] + small[:1]):
                    hit = crossing(p, q, a, b)
                    if hit and 0 < hit[0] < 1 and 0 < hit[1] < 1:
                        return True
        return False

    def way_out(self, distance):
        """Points this far from the top step, in the way that people leave it."""
        a, b = self.stairs.exit
        length = math.dist(a, b)
        out = ((a[1] - b[1]) / length * distance, (b[0] - a[0]) / length * distance)
        return [(p[0] + out[0], p[1] + out[1]) for p in (a, b)]

    def is_shut_in(self, storey) -> bool:
        plan = read_plan(plan_object(storey))
        near, far = [
            objects.turned([[(p[k] + q[k]) / 2 for k in (0, 1)]], self.point, self.angle)[0]
            for p, q in (self.stairs.exit, self.way_out(OUT / 2))]
        hits = [crossing(near, far, *plan.ends(w)) for w in plan.walls]
        return any(h and 0 < h[0] < 1 and 0 < h[1] < 1 for h in hits)

    def find_stairs(self, event):
        """The stairs under the mouse, judged by the tops of their steps."""
        best = None
        for source in all_plans():
            if not source.visible_get():
                continue
            building = find_building(source)
            origin, _ = self.ray(event, source.matrix_world)
            for obj in objects.objects_of(building):
                params = obj.house_builder_stairs.read()
                for step in stair_layout(params, climb(building)[0]).steps:
                    for z in (step.top, step.top / 2, 0.0):
                        point = self.on_floor(event, source.matrix_world, z=z)
                        outline = objects.turned(step.outline, *objects.place_of(obj))
                        if point and contains(outline, point):
                            away = (origin - Vector((*point, z))).length
                            if best is None or away < best[0]:
                                best = (away, obj.name)
        return best[1] if best else None

    def click(self, event):
        if self.moving:
            self.drop()
        elif self.use == "NEW":
            if self.point:
                self.pressed = (event.mouse_x, event.mouse_y)
        elif self.hovered:
            obj = self.object_of(self.hovered)
            building = find_building(obj)
            if self.use == "REMOVE":
                self.remember(building)
                bpy.data.objects.remove(obj)
                objects.drop_broken(building)
                self.rebuild(building)
                self.hovered = None
            else:
                self.moving, self.hovered = self.hovered, None
                self.point, self.angle = objects.place_of(obj)
                self.pressed = (event.mouse_x, event.mouse_y)

    def drop(self):
        """Build the stairs, or move them, to where the preview is."""
        building = bpy.data.collections.get(self.building) if self.building else None
        if building is None or self.point is None:
            return
        self.remember(building)
        obj = self.object_of(self.moving)
        if obj:
            objects.put(obj, self.point, self.angle)
        else:
            params = bpy.context.scene.house_builder_stairs.read()
            obj = objects.create(building, plan_object(building), params, self.point, self.angle)
        self.last = obj.name
        self.moving = self.pressed = None
        self.rebuild(building)

    def rebuild(self, building):
        try:
            rebuild(building)
        except ValueError as error:
            self.message = str(error)

    def remember(self, building):
        self.history.append((building.name, objects.snapshot(building)))

    def undo(self):
        self.moving = self.pressed = self.hovered = None
        if self.history:
            name, saved = self.history.pop()
            building = bpy.data.collections.get(name)
            if building:
                objects.restore(building, plan_object(building), saved)
                self.rebuild(building)

    # Ending

    def finish(self, context):
        self.end(context)
        keep_open([])
        obj = self.object_of(self.last)
        if obj and obj.visible_get():
            for other in context.selected_objects:
                other.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj

    def cancel(self, context):
        """Blender is closing the window or loading another file."""
        keep_open([])
        self.end(context)

    # Feedback

    def show_status(self, context):
        if self.use == "NEW" or self.moving:
            keys = [("MOUSE_LMB", "Drop" if self.moving else "Place, or drag to turn them"),
                    ("EVENT_R", "Turn"), ("EVENT_F", "Turn left / right"),
                    ("EVENT_SHIFT", "No snapping")]
        else:
            keys = [("MOUSE_LMB", "Pick up" if self.use == "MOVE" else "Remove")]
        self.set_keys(context, [*keys, ("EVENT_ESC", "Put back" if self.moving else "Finish")])
        label = {"NEW": "Place Stairs", "MOVE": "Move Stairs", "REMOVE": "Remove Stairs"}[self.use]
        hint = {"NEW": "Click where they start", "MOVE": "Click or drag stairs",
                "REMOVE": "Click stairs to remove them"}[self.use]
        self.area.header_text_set("  |  ".join([label, self.message or hint]))

    def draw_preview(self):
        if bpy.context.area != self.area:
            return
        if self.use != "NEW" and not self.moving:
            obj = self.object_of(self.hovered)
            if obj:
                building = find_building(obj)
                stairs = stair_layout(obj.house_builder_stairs.read(), climb(building)[0])
                self.draw_steps(plan_object(building), stairs, *objects.place_of(obj),
                                BAD if self.use == "REMOVE" else PICKED)
            return
        building = bpy.data.collections.get(self.building) if self.building else None
        if building is None or self.point is None:
            return
        source = plan_object(building)
        bad = self.message.startswith("The stairs")
        self.draw_steps(source, self.stairs, self.point, self.angle, BAD if bad else GOOD)
        params = self.settings(bpy.context).read()
        for hole in opening(self.stairs, params, self.slab):
            line = [source.matrix_world @ Vector((*p, self.stairs.rise))
                    for p in objects.turned(hole, self.point, self.angle)]
            draw_lines([q for pair in zip(line, line[1:] + line[:1]) for q in pair], HOLE, 2, 0.6)

    @staticmethod
    def draw_steps(source, stairs, point, angle, color):
        lines = []
        before = 0.0
        for step in stairs.steps:
            outline = objects.turned(step.outline, point, angle)
            top = [source.matrix_world @ Vector((*p, step.top + 0.005)) for p in outline]
            low = [source.matrix_world @ Vector((*p, before)) for p in outline[:2]]
            lines += [q for pair in zip(top, top[1:] + top[:1]) for q in pair]
            lines += [low[0], top[0], low[1], top[1]]
            before = step.top
        draw_lines(lines, color, 2, 0.6)


def _tidy(angle):
    return math.remainder(angle, math.tau)
