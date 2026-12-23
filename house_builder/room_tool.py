"""The tool that picks a room in the viewport, to change its settings."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

import bpy

from . import room_records
from .drawn import all_plans, find_building, keep_open
from .overlay import draw_room
from .viewport_tool import NAVIGATION, ViewportTool, is_tool_running, running_tool


class HOUSE_OT_pick_room(ViewportTool, bpy.types.Operator):
    bl_idname = "house_builder.pick_room"
    bl_label = "Pick Room"
    bl_description = "Click a room in the viewport to highlight it and change its settings"
    bl_options = {"UNDO"}

    def invoke(self, context, event):
        running = ViewportTool.active
        if is_tool_running(context) and isinstance(running, HOUSE_OT_pick_room):
            self.make_way(context)  # Pressed again in the panel.
            return {"CANCELLED"}
        self.make_way(context)
        plans = self.visible_plans(context)
        if not plans:
            return {"CANCELLED"}
        self.found = None  # Plan object's name and room number.
        keep_open([find_building(o).name for o in plans])
        self.begin(context)
        if self.region_under(event):
            self.aim(event)
        return self.keep_going(context)

    def handle_event(self, context, event):
        if self.region_under(event) is None or event.type in NAVIGATION:
            return {"PASS_THROUGH"}
        if event.type == "MOUSEMOVE":
            self.aim(event)
        elif event.value == "PRESS" and event.type == "LEFTMOUSE":
            self.aim(event)
            if self.found:
                name, index = self.found
                source = bpy.data.objects[name]
                for obj in context.selected_objects:
                    obj.select_set(False)
                source.select_set(True)
                context.view_layer.objects.active = source
                source.house_builder.active_room = index
        elif event.value == "PRESS" and event.type in {"ESC", "RIGHTMOUSE", "RET",
                                                       "NUMPAD_ENTER"}:
            self.finish(context)
            return {"FINISHED"}
        else:
            return {"PASS_THROUGH"}
        return self.keep_going(context)

    def aim(self, event):
        """Find the room whose floor is under the mouse. The nearest storey wins."""
        self.found = None
        nearest = None
        for source in all_plans():
            if not source.visible_get():
                continue
            point = self.on_floor(event, source.matrix_world)
            index = room_records.room_at(source.house_builder, point) if point else None
            if index is None:
                continue
            origin, _ = self.ray(event, source.matrix_world)
            distance = ((origin.x - point[0]) ** 2 + (origin.y - point[1]) ** 2 + origin.z ** 2)
            if nearest is None or distance < nearest:
                nearest, self.found = distance, (source.name, index)

    def finish(self, context):
        keep_open(())
        self.end(context)

    def show_status(self, context):
        text = "Pick Room  |  Click a room"
        if self.found:
            text = f"Pick Room  |  {self.room().name}"
        self.area.header_text_set(text)
        self.set_keys(context, [("MOUSE_LMB", "Pick a room"), ("EVENT_ESC", "Finish")])

    def room(self):
        name, index = self.found
        return bpy.data.objects[name].house_builder.rooms[index]

    def draw_preview(self):
        if self.found and self.found[0] in bpy.data.objects:
            source = bpy.data.objects[self.found[0]]
            if self.found[1] < len(source.house_builder.rooms):
                draw_room(source, self.room(), 0.15)


def draw_rooms(layout, context, settings):
    """The rooms of a storey in a panel. Returns the settings to show below: one room's or all."""
    if not settings.rooms:
        return settings
    layout.template_list("HOUSE_UL_rooms", "", settings, "rooms", settings, "active_room",
                         rows=min(6, max(3, len(settings.rooms))))
    picking = isinstance(running_tool(context), HOUSE_OT_pick_room)
    layout.operator(HOUSE_OT_pick_room.bl_idname, icon="EYEDROPPER", depress=picking)
    row = layout.row()
    row.use_property_split = False
    row.prop(settings, "room_scope", expand=True)
    return room_records.active(settings) or settings
