"""What the wall tool and the door and window tool have in common."""

import bpy
from bpy_extras import view3d_utils

NAVIGATION = {
    "MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE",
    "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM", "HOME", "TIMER",
    "NDOF_MOTION", "INBETWEEN_MOUSEMOVE", "WINDOW_DEACTIVATE",
    *(f"NUMPAD_{i}" for i in range(10)), "NUMPAD_PERIOD",
}
REACH_PIXELS = 14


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

    def on_floor(self, event, frame, shift=0):
        """The point on the floor plane under the mouse, or None above the horizon."""
        origin, ray = self.ray(event, frame, shift)
        if abs(ray.z) < 1e-4:
            return None
        distance = -origin.z / ray.z
        if distance < 0 and self.area.spaces.active.region_3d.is_perspective:
            return None
        p = origin + ray * distance
        return (p.x, p.y)

    def set_keys(self, context, keys):
        """Explain the keys in the status bar."""
        def draw(header, _context):
            for icon, text in keys:
                header.layout.label(text=text, icon=icon)

        context.workspace.status_text_set(draw)


def is_tool_running(context) -> bool:
    """Whether a tool is running. Asks Blender, in case it ended with an error."""
    names = {"HOUSE_BUILDER_OT_draw_walls", "HOUSE_BUILDER_OT_place_opening"}
    return ViewportTool.active is not None and any(
        operator.bl_idname in names
        for window in context.window_manager.windows for operator in window.modal_operators
    )
