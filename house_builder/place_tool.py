"""The door and window tool: hover over a wall to see it there, click to keep it."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

import math

import bpy
from mathutils import Vector

from . import opening_objects as objects
from .dimensions import GAP, format_length, measure_lines
from .drawn import (
    all_plans, find_building, keep_open, plan_object, read_plan, rebuild,
)
from .opening_mesh import Region
from .opening_params import DOOR, WINDOW
from .openings import Opening, Placed, aim, free_length, pick, place, snap_centre
from .overlay import draw_lines, is_imperial, lift, screen_right
from .plan import Layout, nearest_wall, segment_position
from .viewport_tool import NAVIGATION, REACH_PIXELS, ViewportTool, is_tool_running

GOOD = (0.45, 0.8, 1.0, 1.0)
PICKED = (1.0, 0.85, 0.3, 1.0)
BAD = (1.0, 0.3, 0.25, 1.0)
KINDS = ((WINDOW, "Window", "Put windows in walls"), (DOOR, "Door", "Put doors in walls"))


def template(context, kind):
    """The settings for the next door or window."""
    scene = context.scene
    return scene.house_builder_door if kind == DOOR else scene.house_builder_window


class HOUSE_OT_place_opening(ViewportTool, bpy.types.Operator):
    bl_idname = "house_builder.place_opening"
    bl_label = "Place Doors and Windows"
    bl_description = "Move the mouse over a wall and click to cut a hole and place it"
    bl_options = {"UNDO"}

    kind: bpy.props.EnumProperty(items=KINDS, options={"SKIP_SAVE"})
    use: bpy.props.EnumProperty(
        items=(("NEW", "New", "Place new ones"),
               ("MOVE", "Move", "Move the selected one"),
               ("COPY", "Copy", "Place more like the selected one")),
        options={"SKIP_SAVE"},
    )

    @classmethod
    def description(cls, _context, properties):
        if properties.use == "MOVE":
            return "Move this one to another spot or wall"
        if properties.use == "COPY":
            return "Place more with the same settings"
        return cls.bl_description

    def invoke(self, context, event):
        selected = objects.find_opening(context.active_object)
        if self.use != "NEW" and selected is None:
            self.report({"ERROR"}, "Select a door or window first")
            return {"CANCELLED"}
        running = ViewportTool.active
        if (self.use == "NEW" and is_tool_running(context)
                and isinstance(running, HOUSE_OT_place_opening)):
            running.switch(context, self.kind)  # Pressed again in the panel.
            return {"CANCELLED"}
        self.make_way(context)
        if context.mode != "OBJECT":
            building = find_building(context.active_object)
            bpy.ops.object.mode_set(mode="OBJECT")
            if building:
                try:
                    rebuild(building)
                except ValueError as error:
                    self.report({"ERROR"}, str(error))
                    return {"CANCELLED"}
        plans = [o for o in all_plans() if o.visible_get() and o.data.edges]
        if not plans:
            self.report({"ERROR"}, "Draw some walls first")
            return {"CANCELLED"}

        # Names, because undo can replace every Blender object behind our back.
        self.building = None  # Of the preview.
        self.preview = None
        self.last = None  # The one to select in the end.
        self.moving = None  # The snapshot from before a move.
        self.hovered = None  # Building and name of the one under the mouse.
        self.flipped = False
        self.touched = set()  # Buildings that need a full rebuild in the end.
        self.history = []  # Building names with snapshots.
        self.message = ""
        self.spot = None
        self.changed = False
        if self.use == "COPY":
            self.kind = selected[objects.KIND_KEY]
            settings = objects.settings(selected)
            objects.write_settings(template(context, self.kind), settings.read(), settings.design)
        keep_open([find_building(o).name for o in plans])
        if self.use == "MOVE":
            self.pick_up(find_building(selected), selected)
        self.begin(context)
        if self.region_under(event):
            self.aim(context, event)
        return self.keep_going(context)

    def switch(self, context, kind):
        """Place the other kind from now on."""
        if self.moving or kind != self.kind:
            self.drop_preview()
        self.kind = kind
        self.refresh(context)

    def refresh(self, context):
        """The settings for new ones changed, so show them in the preview."""
        building, obj = self.current()
        if obj and not self.moving:
            settings = template(context, self.kind)
            objects.write_settings(objects.settings(obj), settings.read(), settings.design)
            self.show(building)
        self.keep_going(context)

    # Events

    def handle_event(self, context, event):
        if event.type == "Z" and (event.ctrl or event.oskey):
            if event.value == "PRESS":
                self.undo()
            return self.keep_going(context)
        if self.region_under(event) is None:
            return {"PASS_THROUGH"}  # Over a panel. The preview stays, to show its settings.
        if event.type in NAVIGATION:
            return {"PASS_THROUGH"}
        press = event.value == "PRESS"
        if event.type in {"MOUSEMOVE", "LEFT_CTRL", "RIGHT_CTRL", "LEFT_SHIFT", "RIGHT_SHIFT"}:
            self.aim(context, event)
        elif not press:
            pass
        elif event.type == "LEFTMOUSE":
            self.aim(context, event)
            self.click(event)
        elif event.type in {"ESC", "RIGHTMOUSE"} and self.moving:
            self.put_back()
        elif event.type in {"ESC", "RIGHTMOUSE", "RET", "NUMPAD_ENTER"}:
            return self.finish(context)
        elif event.type == "F":
            self.flipped = not self.flipped
            self.aim(context, event)
        elif event.type == "M":
            settings = context.scene.house_builder_wall
            settings.show_measurements = not settings.show_measurements
        elif event.type == "BACK_SPACE":
            self.undo()
        return self.keep_going(context)

    def aim(self, context, event):
        """Show the preview on the wall under the mouse, or find what is already there."""
        found = self.find_wall(event)
        self.hovered = None
        if found is None:
            if not self.moving:
                self.drop_preview()
            return
        building, layout, wall, along, z, side = found
        if not self.moving:
            present = [o for o in objects.objects_of(building) if o.name != self.preview]
            placed = place(layout, [objects.read(o) for o in present])
            index = pick(layout, placed, wall, along, z)
            if index is not None:
                self.drop_preview()
                self.hovered = (building.name, present[index].name)
                return
            if event.ctrl:
                self.drop_preview()
                return

        obj = self.current()[1]
        settings = objects.settings(obj) if self.moving else template(context, self.kind)
        params = settings.read()
        ruler = context.scene.house_builder_wall
        if event.shift:
            grid = reach = 0.0
        else:
            grid, reach = ruler.grid, 0.12
        centre = snap_centre(layout, params, wall, along, grid, reach)
        sides = [s for s in (0, 1) if not layout.is_inside((wall, s))]
        front = sides[0] if len(sides) == 1 else side  # Outer walls face outdoors.
        placed = Placed(params, wall, centre, 1 - front if self.flipped else front)
        opening = Opening(params, placed.point(layout.plan), placed.front(layout))
        spot = (building.name, repr(opening))
        if obj and spot == self.spot:
            return
        self.spot = spot
        if self.building != building.name:
            if self.moving:  # Take it along to the other building.
                name = settings.design
                old = bpy.data.collections[self.building]
                objects.delete(obj)
                rebuild(old, draft=True)
                obj = objects.create(building, plan_object(building), opening, name)
            else:
                self.drop_preview()
                obj = None
        if obj is None:
            obj = objects.create(building, plan_object(building), opening, settings.design)
        else:
            objects.move(building, obj, opening)
        self.building, self.preview = building.name, obj.name
        self.show(building)

    def find_wall(self, event):
        """The nearest wall under the mouse, over all visible buildings."""
        best = None
        for source in all_plans():
            if not source.visible_get():
                continue
            try:
                layout = Layout(read_plan(source))
            except ValueError:
                continue
            origin, ray = self.ray(event, source.matrix_world)
            hit = aim(layout, origin, ray) or self.near_top(layout, event, source, origin, ray)
            if hit and (best is None or hit[0] < best[0]):
                best = (hit[0], find_building(source), layout, *hit[1:])
        return best[1:] if best else None

    def near_top(self, layout, event, source, origin, ray):
        """Walls are thin from above, so the mouse may be a few pixels beside them."""
        plan = layout.plan
        if ray.z > -1e-3 * ray.length or not plan.walls:
            return None
        height = max(w.height for w in plan.walls)
        origin2, ray2 = self.ray(event, source.matrix_world, REACH_PIXELS)
        t, t2 = (height - origin.z) / ray.z, (height - origin2.z) / ray2.z
        if t < 0 or t2 < 0:
            return None
        point, beside = (origin + ray * t).xy, (origin2 + ray2 * t2).xy
        index = nearest_wall(plan, tuple(point), (point - beside).length)
        if index is None:
            return None
        a, b = plan.ends(plan.walls[index])
        d = layout.direction((index, 0))
        left = (point.x - a[0]) * -d[1] + (point.y - a[1]) * d[0]
        return t, index, segment_position(tuple(point), a, b)[0], None, 0 if left > 0 else 1

    def click(self, event):
        building, obj = self.current()
        if self.hovered:
            building = bpy.data.collections[self.hovered[0]]
            hovered = building.objects[self.hovered[1]]
            if event.ctrl:
                self.remember([building])
                objects.delete(hovered)
                rebuild(building)
                self.hovered = None
                self.changed = True
            else:
                self.pick_up(building, hovered)
        elif obj and not self.message:
            if self.moving:
                self.history.append(self.moving)
            else:
                self.history.append([(building.name, objects.snapshot(building, skip=obj))])
            self.last = (building.name, obj.name)
            self.changed = True
            self.moving = self.preview = self.building = self.spot = None
            self.flipped = False
            rebuild(building)

    # The one in hand

    def current(self):
        """The building and object of the preview, or the one being moved."""
        building = bpy.data.collections.get(self.building) if self.building else None
        obj = building.objects.get(self.preview) if building and self.preview else None
        return building, obj

    def show(self, building):
        self.touched.add(building.name)
        rebuild(building, draft=True)
        obj = self.current()[1]
        self.message = obj[objects.PROBLEM_KEY] if obj else ""

    def pick_up(self, building, obj):
        self.moving = [(o.name, objects.snapshot(o)) for o in self.buildings()]
        self.kind = obj[objects.KIND_KEY]
        source = plan_object(building)
        # Keep facing the way it does now.
        layout = Layout(read_plan(source))
        placed = place(layout, [objects.read(obj)])[0]
        sides = [s for s in (0, 1) if not layout.is_inside((placed.wall, s))]
        self.flipped = len(sides) == 1 and placed.front_side != sides[0]
        self.building, self.preview = building.name, obj.name
        self.hovered = self.spot = None

    @staticmethod
    def buildings():
        return [find_building(o) for o in all_plans()]

    def drop_preview(self):
        """Take away a new one that was not placed yet, or put a moved one back."""
        if self.moving:
            self.put_back()
            return
        building, obj = self.current()
        self.building = self.preview = self.spot = None
        self.message = ""
        if obj:
            objects.delete(obj)
            rebuild(building, draft=True)

    def put_back(self):
        moving, self.moving = self.moving, None
        self.building = self.preview = self.spot = None
        self.message = ""
        self.restore(moving)

    def remember(self, buildings):
        self.history.append([(b.name, objects.snapshot(b)) for b in buildings])

    def undo(self):
        if self.moving:
            self.put_back()
            return
        self.drop_preview()
        self.hovered = None
        if self.history:
            self.restore(self.history.pop())

    @staticmethod
    def restore(saved):
        for name, openings in saved:
            building = bpy.data.collections.get(name)
            if building and objects.snapshot(building) != openings:
                objects.restore(building, plan_object(building), openings)
                rebuild(building)

    # Ending

    def finish(self, context):
        self.drop_preview()
        self.end(context)
        keep_open([])
        for name in self.touched & set(bpy.data.collections.keys()):
            building = bpy.data.collections[name]
            try:
                rebuild(building)  # Previews leave out UVs and collision.
            except ValueError as error:
                self.report({"WARNING"}, str(error))
        building = bpy.data.collections.get(self.last[0]) if self.last else None
        obj = building.objects.get(self.last[1]) if building else None
        if obj:
            for other in context.selected_objects:
                other.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
        return {"FINISHED"} if self.changed else {"CANCELLED"}

    def cancel(self, context):
        """Blender is closing the window or loading another file."""
        self.drop_preview()
        keep_open([])
        self.end(context)

    # Feedback

    def show_status(self, context):
        self.set_keys(context, (
            ("MOUSE_LMB", "Place, or pick up to move"), ("EVENT_CTRL", "Click to remove"),
            ("EVENT_F", "Turn around"), ("EVENT_SHIFT", "No snapping"),
            ("EVENT_M", "Measurements"), ("EVENT_ESC", "Put back" if self.moving else "Finish"),
        ))
        noun = "Door" if self.kind == DOOR else "Window"
        parts = [f"Move {noun}" if self.moving else f"Place {noun}"]
        if self.message:
            parts.append(self.message)
        elif self.hovered:
            parts.append("Click to move it, Ctrl-click to remove it")
        elif self.current()[1] is None:
            parts.append("Move the mouse over a wall")
        self.area.header_text_set("   |   ".join(parts))

    def draw_preview(self):
        context = bpy.context
        if context.area != self.area:
            return
        building, obj = self.current()
        color = BAD if self.message else GOOD
        if self.hovered:
            building = bpy.data.collections.get(self.hovered[0])
            obj = building.objects.get(self.hovered[1]) if building else None
            color = PICKED
        if obj is None:
            return
        source = plan_object(building)
        try:
            layout = Layout(read_plan(source))
        except ValueError:
            return
        placed = place(layout, [objects.read(obj)])[0]
        if placed is None:
            return
        self.draw_outline(source.matrix_world, layout, placed, color)
        if not self.hovered:
            self.draw_distances(context, source.matrix_world, layout, placed, color)

    @staticmethod
    def draw_outline(matrix, layout, placed, color):
        d = layout.direction((placed.wall, 0))
        x, y = placed.point(layout.plan)
        half = layout.plan.walls[placed.wall].thickness / 2 + 0.004
        outline = Region.of(placed.params).outline()
        lines = []
        for away in (half, -half):
            ring = [
                matrix @ Vector((x + d[0] * u - d[1] * away, y + d[1] * u + d[0] * away,
                                 z + placed.z0))
                for u, z in outline
            ]
            for a, b in zip(ring, ring[1:] + ring[:1]):
                lines += [a, b]
        draw_lines(lines, color, 2, through=0.5)

    @staticmethod
    def draw_distances(context, matrix, layout, placed, color):
        """How much wall is left on both sides, on the floor."""
        size = context.scene.house_builder_wall.text_size
        a = layout.start((placed.wall, 0))
        d = layout.direction((placed.wall, 0))
        low, high = free_length(layout, placed.wall)
        u0, u1 = placed.extent(0, 0)
        side = 0 if layout.is_inside((placed.wall, 0)) else 1  # Other lengths are outdoors.
        offset = layout.plan.walls[placed.wall].thickness / 2 + GAP
        for start, end in ((low, u0), (u0, u1), (u1, high)):
            if end - start < 0.02:
                continue
            p, q = ((a[0] + d[0] * u, a[1] + d[1] * u) for u in (start, end))
            text = format_length(math.dist(p, q), is_imperial(context))
            if side:
                p, q = q, p
            lines = measure_lines(p, q, text, offset, size * 0.8, screen_right(matrix))
            draw_lines(lift(matrix, lines), color, 1.5, through=0.6)
