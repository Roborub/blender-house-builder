"""What the interactive tools have in common."""

import math

import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from .drawn import all_plans, find_building, plan_object, read_plan, rebuild
from .openings import aim
from .plan import Layout, nearest_wall, segment_position

NAVIGATION = {
    "MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE",
    "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM", "HOME", "TIMER",
    "NDOF_MOTION", "INBETWEEN_MOUSEMOVE", "WINDOW_DEACTIVATE",
    *(f"NUMPAD_{i}" for i in range(10)), "NUMPAD_PERIOD",
}
REACH_PIXELS = 14
LEAST_PULL = 0.12  # In metres, so the grid can't keep it from a guide.
PULL_PIXELS = 12  # How close the mouse gets to a guide before it catches.
DRAG_PIXELS = 12  # Moving further than this with the button held is a drag.
DIGITS = {
    **{name: str(i) for i, name in enumerate(
        ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE"))},
    **{f"NUMPAD_{i}": str(i) for i in range(10)},
    "PERIOD": ".", "NUMPAD_PERIOD": ".", "COMMA": ".",
}


class ViewportTool:
    """A tool that runs in one 3D viewport and leaves its panels usable."""

    active = None  # The running tool, if any.

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"

    @staticmethod
    def make_way(context):
        """Finish the tool that is running now."""
        if is_tool_running(context):
            tool = ViewportTool.active
            tool.finish(context)
            tool.stopped = True

    def visible_plans(self, context):
        """Leave Edit Mode and list the plans to work on. Reports why if there are none."""
        if context.mode != "OBJECT":
            building = find_building(context.active_object)
            bpy.ops.object.mode_set(mode="OBJECT")
            if building:
                try:
                    rebuild(building)
                except ValueError as error:
                    self.report({"ERROR"}, str(error))
                    return []
        plans = [o for o in all_plans() if o.visible_get() and o.data.edges]
        if not plans:
            self.report({"ERROR"}, "Draw some walls first")
        return plans

    def begin(self, context):
        self.stopped = False
        self.area = context.area
        self.handle = bpy.types.SpaceView3D.draw_handler_add(
            self.draw_preview, (), "WINDOW", "POST_VIEW"
        )
        context.window.cursor_modal_set("CROSSHAIR")
        context.window_manager.modal_handler_add(self)
        ViewportTool.active = self

    def end(self, context):
        ViewportTool.active = None
        bpy.types.SpaceView3D.draw_handler_remove(self.handle, "WINDOW")
        context.workspace.status_text_set(None)
        self.area.header_text_set(None)
        context.window.cursor_modal_restore()
        self.area.tag_redraw()

    def modal(self, context, event):
        if self.stopped:
            return {"FINISHED"}
        return self.handle_event(context, event)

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

    def ray(self, event, frame, shift=0):
        """The line of sight through the mouse, in the space of ``frame``."""
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        view = self.area.spaces.active.region_3d
        pixel = (event.mouse_x - region.x + shift, event.mouse_y - region.y)
        origin = view3d_utils.region_2d_to_origin_3d(region, view, pixel)
        ray = view3d_utils.region_2d_to_vector_3d(region, view, pixel)
        inverse = frame.inverted()
        return inverse @ origin, inverse.to_3x3() @ ray

    def on_floor(self, event, frame, shift=0, z=0.0):
        """The point under the mouse at height ``z``, or None above the horizon."""
        origin, ray = self.ray(event, frame, shift)
        if abs(ray.z) < 1e-4:
            return None
        distance = (z - origin.z) / ray.z
        if distance < 0 and self.area.spaces.active.region_3d.is_perspective:
            return None
        p = origin + ray * distance
        return (p.x, p.y)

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

    def pull(self, event, building, layout, wall, along, z):
        """How far the guides on a wall reach, in metres, so that it feels the same at any zoom."""
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        view = self.area.spaces.active.region_3d
        matrix = plan_object(building).matrix_world
        a, d = layout.start((wall, 0)), layout.direction((wall, 0))
        z = layout.plan.walls[wall].height if z is None else z
        here, there = (
            view3d_utils.location_3d_to_region_2d(
                region, view, matrix @ Vector((a[0] + d[0] * u, a[1] + d[1] * u, z)))
            for u in (along, along + 0.1))
        if here is None or there is None:
            return LEAST_PULL
        return max(LEAST_PULL, 0.1 * PULL_PIXELS / max((there - here).length, 0.01))

    def set_keys(self, context, keys):
        """Explain the keys in the status bar."""
        def draw(header, _context):
            for icon, text in keys:
                header.layout.label(text=text, icon=icon)

        context.workspace.status_text_set(draw)


def running_tool(context):
    """The tool at work, if any."""
    return ViewportTool.active if is_tool_running(context) else None


def is_tool_running(context) -> bool:
    """Whether a tool is running. Asks Blender, in case it ended with an error."""
    names = {"HOUSE_BUILDER_OT_draw_walls", "HOUSE_BUILDER_OT_edit_walls",
             "HOUSE_BUILDER_OT_place_opening", "HOUSE_BUILDER_OT_pick_room",
             "HOUSE_BUILDER_OT_place_stairs", "HOUSE_BUILDER_OT_exterior"}
    return ViewportTool.active is not None and any(
        operator.bl_idname in names
        for window in context.window_manager.windows for operator in window.modal_operators
    )


def box_lines(p, q, thickness, height):
    """The edges of a straight wall, as pairs of points."""
    length = math.dist(p, q)
    n = (-(q[1] - p[1]) / length * thickness / 2, (q[0] - p[0]) / length * thickness / 2)
    ring = [(p[0] + n[0], p[1] + n[1]), (q[0] + n[0], q[1] + n[1]),
            (q[0] - n[0], q[1] - n[1]), (p[0] - n[0], p[1] - n[1])]
    points = []
    for a, b in zip(ring, ring[1:] + ring[:1]):
        points += [(a, 0.01), (b, 0.01), (a, height), (b, height), (a, 0.01), (a, height)]
    return points
