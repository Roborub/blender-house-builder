"""The buttons that add floors and switch between them."""

# Blender reads the operators' annotations, so no ``from __future__`` here.

import bpy

from .drawn import add_storey, find_building, plan_object, remove_storey, show_covers
from .storeys import ground, number, show_up_to, storeys
from .viewport_tool import ViewportTool


def label(storey) -> str:
    i = number(storey)
    return f"Floor {i + 1}" if i else "Ground Floor"


def go_to(context, storey) -> None:
    """Make a storey the one that tools and settings work on, and look into it."""
    everything = plan_object(ground(storey)).house_builder.show_above
    show_up_to(storey, everything)
    for other in storeys(storey):
        show_covers(other)
    context.view_layer.update()
    for obj in context.selected_objects:
        obj.select_set(False)
    source = plan_object(storey)
    source.select_set(True)
    context.view_layer.objects.active = source


class _StoreyOperator:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_building(context.active_object) is not None

    def execute(self, context):
        ViewportTool.make_way(context)
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            self.run(context, find_building(context.active_object))
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class HOUSE_OT_add_storey(_StoreyOperator, bpy.types.Operator):
    bl_idname = "house_builder.add_storey"
    bl_label = "Add Floor"
    bl_description = (
        "Put another floor on top. It starts with the outside walls of the floor below, and "
        "the roof moves up"
    )

    def run(self, context, building):
        go_to(context, add_storey(building))


class HOUSE_OT_remove_storey(_StoreyOperator, bpy.types.Operator):
    bl_idname = "house_builder.remove_storey"
    bl_label = "Remove Floor"
    bl_description = "Remove this floor with everything on it. The floors above come down"

    index: bpy.props.IntProperty(options={"SKIP_SAVE", "HIDDEN"})

    def run(self, context, building):
        stack = storeys(building)
        if not 0 < self.index < len(stack):
            raise ValueError("The ground floor stays. Remove its walls instead")
        first = stack[0]
        here = min(number(building), len(stack) - 2)
        remove_storey(stack[self.index])
        go_to(context, storeys(first)[here])


class HOUSE_OT_go_to_storey(_StoreyOperator, bpy.types.Operator):
    bl_idname = "house_builder.go_to_storey"
    bl_label = "Go to Floor"
    bl_description = "Work on this floor. The floors above are hidden, unless Show Floors Above is on"

    index: bpy.props.IntProperty(options={"SKIP_SAVE", "HIDDEN"})

    def run(self, context, building):
        stack = storeys(building)
        go_to(context, stack[min(self.index, len(stack) - 1)])


def draw_storeys(layout, building) -> None:
    """The floors of a building, the highest one on top."""
    stack = storeys(building)
    column = layout.column(align=True)
    for storey in reversed(stack):
        row = column.row(align=True)
        i = number(storey)
        row.operator(HOUSE_OT_go_to_storey.bl_idname, text=label(storey), icon="HOME" if not i
                     else "TRIA_UP", depress=storey == building).index = i
        if i:
            row.operator(HOUSE_OT_remove_storey.bl_idname, text="", icon="X").index = i
    column.operator(HOUSE_OT_add_storey.bl_idname, icon="ADD")
    if len(stack) > 1:
        layout.prop(plan_object(stack[0]).house_builder, "show_above")


CLASSES = (HOUSE_OT_add_storey, HOUSE_OT_remove_storey, HOUSE_OT_go_to_storey)
