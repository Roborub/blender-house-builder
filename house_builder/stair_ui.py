"""The Stairs panel."""

from __future__ import annotations

from dataclasses import fields

import bpy
from bpy.props import PointerProperty

from .drawn import find_building, rebuild
from .material_ui import draw_material
from .properties import blender_property, read_params
from .stair_objects import find_stairs
from .stair_params import StairParams
from .stair_tool import HOUSE_OT_place_stairs
from .state import is_paused
from .viewport_tool import running_tool


def _changed(self, context):
    if is_paused() or not isinstance(self.id_data, bpy.types.Object):
        return
    building = find_building(self.id_data)
    if building:
        try:
            rebuild(building)
        except ValueError as error:
            print(f"House Builder: {error}")


class HouseStairSettings(bpy.types.PropertyGroup):
    __annotations__ = {f.name: blender_property(f, update=_changed) for f in fields(StairParams)}

    params = StairParams

    def read(self) -> StairParams:
        return read_params(StairParams, self)


class HOUSE_PT_stairs(bpy.types.Panel):
    bl_label = "Stairs"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"
    bl_order = 3

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        tool = running_tool(context)
        use = tool.use if isinstance(tool, HOUSE_OT_place_stairs) else None
        name = HOUSE_OT_place_stairs.bl_idname
        layout.operator(name, icon="ADD", depress=use == "NEW").use = "NEW"
        row = layout.row(align=True)
        row.operator(name, text="Move", icon="ARROW_LEFTRIGHT", depress=use == "MOVE").use = "MOVE"
        row.operator(name, text="Remove", icon="TRASH", depress=use == "REMOVE").use = "REMOVE"
        obj = find_stairs(context.active_object)
        settings = obj.house_builder_stairs if obj else context.scene.house_builder_stairs
        layout.label(text=obj.name if obj else "For new stairs", icon="OBJECT_DATA" if obj else "ADD")

        column = layout.column(align=True)
        column.prop(settings, "shape")
        if settings.shape != "STRAIGHT":
            column.prop(settings, "turn_left")
        column.prop(settings, "build")
        column = layout.column(align=True)
        for key in ("width", "tread", "riser", "headroom"):
            column.prop(settings, key)
        column = layout.column(align=True)
        column.prop(settings, "railing")
        if settings.railing != "NONE":
            column.prop(settings, "railing_height")
            column = layout.column(align=True, heading="Sides")
            column.prop(settings, "railing_left")
            column.prop(settings, "railing_right")
            column.prop(settings, "railing_top")
        column = layout.column(align=True)
        for key in ("step_material", "side_material", "trim_material"):
            draw_material(column, settings, key)


CLASSES = (HouseStairSettings, HOUSE_OT_place_stairs, HOUSE_PT_stairs)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    for owner in (bpy.types.Scene, bpy.types.Object):
        owner.house_builder_stairs = PointerProperty(type=HouseStairSettings)


def unregister():
    for owner in (bpy.types.Scene, bpy.types.Object):
        del owner.house_builder_stairs
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
