"""The tool that picks a room in the viewport, to change its settings."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

import bpy

from . import exterior_objects, room_records, stair_objects
from .drawn import (
    all_plans, clear_away, find_building, keep_open, own_roof, plan_object, read_plan, rebuild,
    set_own_roof,
)
from .meshes import remove
from .overlay import draw_room
from .plan import Layout, contains
from .storey_ui import StoreyOperator, go_to
from .storeys import neighbours
from .viewport_tool import NAVIGATION, ViewportTool, is_tool_running, running_tool
from .wall_edit import walls_of_room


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


class HOUSE_OT_remove_room(StoreyOperator, bpy.types.Operator):
    bl_idname = "house_builder.remove_room"
    bl_label = "Remove Room"
    bl_description = (
        "Remove the selected room with its walls, doors, windows and stairs. Walls that it "
        "shares with another room stay"
    )

    @classmethod
    def poll(cls, context):
        building = find_building(context.active_object)
        if building is None:
            return False
        if room_records.active(plan_object(building).house_builder) is None:
            cls.poll_message_set("Select a room in the list first")
            return False
        return True

    def run(self, context, building):
        source = plan_object(building)
        settings = source.house_builder
        rebuild(building)  # The points may have been edited by hand.
        plan = read_plan(source)
        layout = Layout(plan)
        record = room_records.active(settings)
        if record is None:
            raise ValueError("Select a room in the list first")
        name = record.name
        matches = room_records.match(settings, layout)
        room = next(r for r, (i, same) in zip(layout.rooms, matches)
                    if same and i == settings.active_room)
        walls = walls_of_room(layout, room)
        if not walls:
            raise ValueError(f"Other rooms use all the walls of {name}. Use Remove Wall to join "
                             "it to one of them")
        plan.remove_walls(walls)
        inside = stair_objects.objects_of(building) + exterior_objects.objects_of(
            building, "FIREPLACE")
        for obj in inside:
            if contains(room.centre, tuple(obj.location.xy)):
                remove(obj)
        settings.room_scope = "ALL"  # So that a second click can't remove another room.
        rebuild(building, plan)
        self.report({"INFO"}, f"Removed {name}")
        if plan.walls:
            go_to(context, building)
            return
        below = neighbours(building)[0]
        if not clear_away(building):
            go_to(context, building)
        elif below:
            go_to(context, below)


class HOUSE_OT_own_roof(StoreyOperator, bpy.types.Operator):
    bl_idname = "house_builder.own_roof"
    bl_label = "Separate Roof"
    bl_description = (
        "Give the selected room a roof of its own, which can be lower or higher than the one beside "
        "it, like on a garage. Raise or lower it with Slope Roof: hold Ctrl and drag one of its "
        "walls. Press again to let it share the roof"
    )

    poll = HOUSE_OT_remove_room.poll

    def run(self, context, building):
        source = plan_object(building)
        rebuild(building)  # The points may have been edited by hand.
        outline = room_records.outline(room_records.active(source.house_builder))
        set_own_roof(building, outline, not own_roof(source, outline))
        go_to(context, building)


def draw_hint(layout) -> None:
    """Say why no rooms are listed, when there is a building but it isn't selected."""
    if running_tool(bpy.context):
        return  # A click does something else now.
    if any(source.house_builder.rooms for source in all_plans()):
        layout.label(text="Click a building to see its rooms", icon="INFO")


def draw_rooms(layout, context, settings, can_remove=False):
    """The rooms of a storey in a panel. Returns the settings to show below: one room's or all."""
    if not settings.rooms:
        return settings
    layout.template_list("HOUSE_UL_rooms", "", settings, "rooms", settings, "active_room",
                         rows=min(6, max(3, len(settings.rooms))))
    picking = isinstance(running_tool(context), HOUSE_OT_pick_room)
    row = layout.row(align=True)
    row.operator(HOUSE_OT_pick_room.bl_idname, icon="EYEDROPPER", depress=picking)
    if can_remove:
        row.operator(HOUSE_OT_remove_room.bl_idname, icon="TRASH")
    row = layout.row()
    row.use_property_split = False
    row.prop(settings, "room_scope", expand=True)
    return room_records.active(settings) or settings
