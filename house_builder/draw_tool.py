"""The Draw Walls tool: click out walls in the viewport and the building follows."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

import math

import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from .dimensions import GAP, format_length, measure_lines
from .drawn import (
    find_building,
    keep_open,
    new_building,
    plan_object,
    read_plan,
    rebuild,
    remove_building,
)
from .overlay import draw_lines, is_imperial, lift, screen_right
from .plan import Plan
from .snapping import nearest_wall, snap

GHOST = (0.45, 0.8, 1.0, 1.0)
CLOSE = (0.4, 1.0, 0.45, 1.0)
ERASE = (1.0, 0.3, 0.25, 1.0)
REACH_PIXELS = 14
DRAG_PIXELS = 12
DIGITS = {
    **{name: str(i) for i, name in enumerate(
        ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE"))},
    **{f"NUMPAD_{i}": str(i) for i in range(10)},
    "PERIOD": ".", "NUMPAD_PERIOD": ".", "COMMA": ".",
}
NAVIGATION = {
    "MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE",
    "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM", "HOME", "TIMER",
    "NDOF_MOTION", "INBETWEEN_MOUSEMOVE", "WINDOW_DEACTIVATE",
    *(f"NUMPAD_{i}" for i in range(10)), "NUMPAD_PERIOD",
}


class HOUSE_OT_draw_walls(bpy.types.Operator):
    bl_idname = "house_builder.draw_walls"
    bl_label = "Draw Walls"
    bl_description = "Click in the viewport to draw walls. Closed rooms get a floor and roof"
    bl_options = {"UNDO"}

    mode: bpy.props.EnumProperty(
        items=(("WALL", "Wall", "One wall after another"),
               ("ROOM", "Room", "Four walls from two corners")),
        options={"SKIP_SAVE"},
    )
    new: bpy.props.BoolProperty(
        name="New Building", description="Start a new building", options={"SKIP_SAVE"}
    )

    active = None  # The running tool, if any.

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"

    def invoke(self, context, event):
        if is_drawing(context):  # The panel's buttons switch the running tool.
            HOUSE_OT_draw_walls.active.switch(context, self.mode, self.new)
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        building = None if self.new else find_building(context.active_object)
        # Names, because undo can replace every Blender object behind our back.
        self.building = building.name if building else None
        self.area = context.area
        self.plan = Plan()
        self.frame = Matrix.Identity(4)
        if building:
            source = plan_object(building)
            self.frame = source.matrix_world.copy()
            self.plan = read_plan(source, self.settings(context).read())
            keep_open(building.name)
            try:
                rebuild(building, self.plan)
            except ValueError as error:
                keep_open(None)
                self.report({"ERROR"}, str(error))
                return {"CANCELLED"}
        self.history: list[tuple[Plan, tuple | None]] = []
        self.start = None
        self.pressed = None
        self.typed = ""
        self.message = ""
        self.cursor = None
        self.target = None
        self.erasing = None
        self.changed = False
        self.aim(context, event)
        self.handle = bpy.types.SpaceView3D.draw_handler_add(
            self.draw_preview, (), "WINDOW", "POST_VIEW"
        )
        context.window.cursor_modal_set("CROSSHAIR")
        context.window_manager.modal_handler_add(self)
        HOUSE_OT_draw_walls.active = self
        self.show_status(context)
        return {"RUNNING_MODAL"}

    @staticmethod
    def settings(context):
        return context.scene.house_builder_wall

    def switch(self, context, mode, new):
        self.stop_chain()
        self.mode = mode
        if new:
            self.close_building()
            self.building, self.plan, self.history = None, Plan(), []
            self.frame = Matrix.Identity(4)
        self.keep_going(context)

    # Events

    def modal(self, context, event):
        if self.building and self.building not in bpy.data.collections:
            return self.finish(context)
        if event.type == "Z" and (event.ctrl or event.oskey):
            if event.value == "PRESS":
                self.undo(context)
            return self.keep_going(context)
        region = self.region_under(event)
        if region is None and self.pressed is None:
            return {"PASS_THROUGH"}  # Over a panel, so its settings stay usable.
        if event.type in NAVIGATION and not (event.type in DIGITS and self.start):
            return {"PASS_THROUGH"}

        press = event.value == "PRESS"
        if event.type in {"MOUSEMOVE", "LEFT_CTRL", "RIGHT_CTRL", "LEFT_SHIFT", "RIGHT_SHIFT"}:
            self.aim(context, event)
        elif event.type == "LEFTMOUSE":
            self.aim(context, event)
            if press:
                self.click(context, event)
            elif event.value == "RELEASE":
                self.release(context, event)
        elif not press:
            pass
        elif event.type in {"ESC", "RIGHTMOUSE"}:
            if self.start is None:
                return self.finish(context)
            self.stop_chain()
        elif event.type in {"RET", "NUMPAD_ENTER"}:
            if self.start is None:
                return self.finish(context)
            if self.typed:
                self.aim(context, event)
                self.place(context)
            else:
                self.stop_chain()
        elif event.type == "BACK_SPACE":
            if self.typed:
                self.typed = self.typed[:-1]
                self.aim(context, event)
            else:
                self.undo(context)
        elif self.start and (event.type in DIGITS or event.type == "X"):
            self.typed += DIGITS.get(event.type, "x")
            self.aim(context, event)
        elif event.type == "R":
            self.mode = "ROOM" if self.mode == "WALL" else "WALL"
            self.stop_chain()
        elif event.type == "M":
            settings = self.settings(context)
            settings.show_measurements = not settings.show_measurements
        return self.keep_going(context)

    def keep_going(self, context):
        self.show_status(context)
        self.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def region_under(self, event):
        """The viewport region under the mouse, or None over anything else."""
        found = None
        for region in self.area.regions:
            inside = (0 <= event.mouse_x - region.x < region.width
                      and 0 <= event.mouse_y - region.y < region.height)
            if not inside or region.width <= 1 or region.height <= 1:
                continue
            if region.type == "WINDOW":
                found = region
            elif region.type in {"UI", "TOOLS", "HEADER", "TOOL_HEADER", "ASSET_SHELF"}:
                return None
        return found

    def aim(self, context, event):
        """Update the point that a click would place."""
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        view = self.area.spaces.active.region_3d
        pixel = (event.mouse_x - region.x, event.mouse_y - region.y)
        self.target = self.erasing = None
        self.cursor = self.on_plan(region, view, pixel)
        if self.cursor is None:
            return
        beside = self.on_plan(region, view, (pixel[0] + REACH_PIXELS, pixel[1]))
        reach = math.dist(self.cursor, beside) if beside else 0.1
        if event.ctrl and self.start is None:
            self.erasing = nearest_wall(self.plan, self.cursor, reach)
            return
        settings = self.settings(context)
        self.target = snap(
            self.plan if not event.shift else Plan(), self.cursor, self.start, reach,
            0.0 if event.shift else settings.grid,
            settings.snap_angles and not event.shift and self.mode == "WALL",
        )

    def on_plan(self, region, view, pixel):
        origin = view3d_utils.region_2d_to_origin_3d(region, view, pixel)
        ray = view3d_utils.region_2d_to_vector_3d(region, view, pixel)
        inverse = self.frame.inverted()
        origin, ray = inverse @ origin, inverse.to_3x3() @ ray
        if abs(ray.z) < 1e-4:
            return None
        distance = -origin.z / ray.z
        if distance < 0 and view.is_perspective:
            return None  # Above the horizon.
        p = origin + ray * distance
        return (p.x, p.y)

    def click(self, context, event):
        self.pressed = None
        if self.erasing is not None:
            self.remember()
            self.plan.remove_wall(self.erasing)
            self.apply(context)
            self.erasing = None
        elif self.target is None:
            return
        elif self.start is None:
            self.begin(self.target.point)
            self.pressed = (event.mouse_x, event.mouse_y)
        else:
            self.place(context)

    def release(self, context, event):
        """Dragging works too: the wall ends where the button is let go."""
        pressed, self.pressed = self.pressed, None
        if pressed and self.start and self.target:
            if math.dist(pressed, (event.mouse_x, event.mouse_y)) > DRAG_PIXELS:
                self.place(context)

    # Walls

    def begin(self, point):
        if self.building is None and not self.plan.walls:
            # The first point becomes the building's origin.
            self.frame = self.frame @ Matrix.Translation((*point, 0.0))
            point = (0.0, 0.0)
        self.start = point
        self.message = ""

    def stop_chain(self):
        self.start = self.pressed = None
        self.typed = ""

    def remember(self):
        self.history.append((self.plan.copy(), self.start))

    def undo(self, context):
        if not self.history:
            self.stop_chain()
            return
        self.typed = ""
        self.plan, self.start = self.history.pop()
        self.apply(context)

    def end_point(self):
        """Where the wall or room being drawn ends, with typed lengths applied."""
        if self.start is None or self.target is None:
            return None
        end = self.target.point
        try:
            lengths = [float(t) * self.typed_unit() for t in self.typed.split("x") if t]
        except ValueError:
            lengths = []
        dx, dy = end[0] - self.start[0], end[1] - self.start[1]
        if self.mode == "ROOM":
            if lengths:
                dx = math.copysign(lengths[0], dx)
            if len(lengths) > 1:
                dy = math.copysign(lengths[1], dy)
        elif lengths and math.hypot(dx, dy) > 0:
            factor = lengths[0] / math.hypot(dx, dy)
            dx, dy = dx * factor, dy * factor
        elif lengths:
            dx = lengths[0]
        return (self.start[0] + dx, self.start[1] + dy)

    @staticmethod
    def typed_unit() -> float:
        return 0.3048 if is_imperial(bpy.context) else 1.0

    def segments(self):
        """The walls that a click would add."""
        end = self.end_point()
        if end is None:
            return []
        (x0, y0), (x1, y1) = self.start, end
        if self.mode == "WALL":
            return [(self.start, end)] if math.dist(self.start, end) > 0.01 else []
        if min(abs(x1 - x0), abs(y1 - y0)) < 0.01:
            return []
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if (x1 - x0) * (y1 - y0) < 0:
            corners.reverse()
        return list(zip(corners, corners[1:] + corners[:1]))

    def place(self, context):
        segments = self.segments()
        if not segments:
            return
        end = segments[0][1]
        connects = self.mode == "ROOM" or any(math.dist(end, p) < 0.01 for p in self.plan.points)
        if self.target.kind == "WALL" and not self.typed:
            connects = True
        self.remember()
        settings = self.settings(context)
        for p, q in segments:
            self.plan.add_wall(p, q, settings.wall_height, settings.wall_thickness)
        if not self.apply(context):
            self.plan, self.start = self.history.pop()
            return
        if connects:
            self.stop_chain()
        else:
            self.start, self.typed = end, ""

    def apply(self, context) -> bool:
        """Show the plan in the scene. Returns False if it can't be built."""
        self.message = ""
        try:
            building = bpy.data.collections.get(self.building) if self.building else None
            if building is None:
                building = new_building(self.frame)
                self.building = building.name
                keep_open(self.building)
            rebuild(building, self.plan)
        except ValueError as error:
            self.message = str(error)
            return False
        self.changed = True
        return True

    # Ending

    def finish(self, context):
        self.clean_up(context)
        building = self.close_building()
        if building is None:
            return {"FINISHED"} if self.changed else {"CANCELLED"}
        for obj in context.selected_objects:
            obj.select_set(False)
        source = plan_object(building)
        source.select_set(True)
        context.view_layer.objects.active = source
        return {"FINISHED"} if self.changed else {"CANCELLED"}

    def close_building(self):
        """Put the roof on, or remove a building that has no walls left."""
        keep_open(None)
        building = bpy.data.collections.get(self.building) if self.building else None
        if building and not self.plan.walls:
            remove_building(building)
            return None
        if building:
            rebuild(building, self.plan)
        return building

    def cancel(self, context):
        """Blender is closing the window or loading another file."""
        keep_open(None)
        self.clean_up(context)

    def clean_up(self, context):
        HOUSE_OT_draw_walls.active = None
        bpy.types.SpaceView3D.draw_handler_remove(self.handle, "WINDOW")
        context.workspace.status_text_set(None)
        self.area.header_text_set(None)
        context.window.cursor_modal_restore()
        self.area.tag_redraw()

    # Feedback

    def show_status(self, context):
        def keys(header, _context):
            layout = header.layout
            for icon, text in (
                ("MOUSE_LMB", "Place"), ("EVENT_RETURN", "Type a length, then Enter"),
                ("EVENT_CTRL", "Click a wall to remove it"), ("EVENT_SHIFT", "No snapping"),
                ("EVENT_R", "Room / wall"), ("EVENT_M", "Measurements"),
                ("EVENT_ESC", "Stop, then finish"),
            ):
                layout.label(text=text, icon=icon)

        context.workspace.status_text_set(keys)
        parts = ["Draw Rooms" if self.mode == "ROOM" else "Draw Walls"]
        segments = self.segments()
        if self.typed:
            parts.append(f"Length: {self.typed}_")
        elif segments:
            imperial = is_imperial(context)
            sizes = [format_length(math.dist(*s), imperial) for s in segments[:2]]
            parts.append(" x ".join(sizes))
        elif self.erasing is not None:
            parts.append("Click to remove this wall")
        elif self.start is None:
            parts.append("Click to start")
        if self.message:
            parts.append(self.message)
        self.area.header_text_set("   |   ".join(parts))

    def draw_preview(self):
        context = bpy.context
        if context.area != self.area:
            return
        settings = self.settings(context)
        height = settings.wall_height

        def at(p, z=0.01):
            return self.frame @ Vector((*p, z))

        if self.erasing is not None and self.erasing < len(self.plan.walls):
            wall = self.plan.walls[self.erasing]
            box = self.box(*self.plan.ends(wall), wall.thickness, wall.height)
            draw_lines([at(p, z) for p, z in box], ERASE, 3, through=1)
        segments = self.segments()
        closes = self.target is not None and self.target.kind and not self.typed
        color = CLOSE if closes else GHOST
        for p, q in segments:
            box = self.box(p, q, settings.wall_thickness, height)
            draw_lines([at(p, z) for p, z in box], color, 2, through=0.6)
            text = format_length(math.dist(p, q), is_imperial(context))
            # Rooms run counter-clockwise, so their right side is the outside.
            lines = measure_lines(q, p, text, settings.wall_thickness / 2 + GAP,
                                  settings.text_size, screen_right(self.frame))
            draw_lines(lift(self.frame, lines), color, 2, through=1)
        if self.target:
            size = 0.12
            x, y = self.end_point() if segments else self.target.point
            cross = [(x - size, y), (x + size, y), (x, y - size), (x, y + size)]
            draw_lines([at(p) for p in cross], color, 2.5, through=1)
            if self.target.guide and segments and not self.typed:
                draw_lines([at((x, y)), at(self.target.guide)], CLOSE, 1, through=1)

    @staticmethod
    def box(p, q, thickness, height):
        """The edges of a straight wall, as pairs of points."""
        length = math.dist(p, q)
        n = (-(q[1] - p[1]) / length * thickness / 2, (q[0] - p[0]) / length * thickness / 2)
        ring = [(p[0] + n[0], p[1] + n[1]), (q[0] + n[0], q[1] + n[1]),
                (q[0] - n[0], q[1] - n[1]), (p[0] - n[0], p[1] - n[1])]
        points = []
        for a, b in zip(ring, ring[1:] + ring[:1]):
            points += [(a, 0.01), (b, 0.01), (a, height), (b, height), (a, 0.01), (a, height)]
        return points


def is_drawing(context) -> bool:
    """Whether the tool is running. Asks Blender, in case it ended with an error."""
    return HOUSE_OT_draw_walls.active is not None and any(
        operator.bl_idname == "HOUSE_BUILDER_OT_draw_walls"
        for window in context.window_manager.windows for operator in window.modal_operators
    )
