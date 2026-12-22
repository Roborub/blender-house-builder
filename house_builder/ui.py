"""The House tab in the 3D viewport sidebar."""

from __future__ import annotations

from dataclasses import fields

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from .builder import build_house, find_house, house_objects, house_params, rebuild_house
from .export import ENGINES, export_house
from .params import HouseParams


def _property(f):
    meta = f.metadata
    options = {"name": meta["label"], "description": meta["description"], "default": f.default}
    if isinstance(f.default, bool):
        return BoolProperty(**options)
    options.update(min=meta["min"], max=meta["max"])
    if isinstance(f.default, int):
        return IntProperty(**options)
    return FloatProperty(unit=meta["unit"], **options)


class HouseSettings(bpy.types.PropertyGroup):
    __annotations__ = {
        **{f.name: _property(f) for f in fields(HouseParams)},
        "seed": IntProperty(name="Seed", description="Seed for Randomize", default=1, min=0),
        "engine": EnumProperty(name="Engine", items=ENGINES),
        "directory": StringProperty(
            name="Folder", description="Export folder", subtype="DIR_PATH", default="//exports"
        ),
    }

    def read(self) -> HouseParams:
        return HouseParams(**{f.name: getattr(self, f.name) for f in fields(HouseParams)})

    def write(self, params: HouseParams) -> None:
        for f in fields(HouseParams):
            setattr(self, f.name, getattr(params, f.name))


class _HouseOperator:
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            self.run(context, context.scene.house_builder)
        except (ValueError, OSError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class _NeedsHouse(_HouseOperator):
    @classmethod
    def poll(cls, context):
        return find_house(context.active_object) is not None


class HOUSE_OT_create(_HouseOperator, bpy.types.Operator):
    bl_idname = "house_builder.create"
    bl_label = "Create House"
    bl_description = "Create a new house at the 3D cursor"

    def run(self, context, settings):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        house = build_house(settings.read(), location=context.scene.cursor.location)
        _activate(context, house)


class HOUSE_OT_update(_NeedsHouse, bpy.types.Operator):
    bl_idname = "house_builder.update"
    bl_label = "Update Selected"
    bl_description = "Rebuild the selected house with these settings. Manual mesh edits are lost"

    def run(self, context, settings):
        params = settings.read()
        params.validate()
        house = find_house(context.active_object)
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        _activate(context, rebuild_house(house, params))


class HOUSE_OT_load(_NeedsHouse, bpy.types.Operator):
    bl_idname = "house_builder.load"
    bl_label = "Load From Selected"
    bl_description = "Copy the selected house's settings into this panel"

    def run(self, context, settings):
        settings.write(house_params(find_house(context.active_object)))


class HOUSE_OT_randomize(_HouseOperator, bpy.types.Operator):
    bl_idname = "house_builder.randomize"
    bl_label = "Randomize"
    bl_description = "Fill in random settings from the seed, then move to the next seed"

    def run(self, context, settings):
        settings.write(HouseParams.random(settings.seed))
        settings.seed += 1


class HOUSE_OT_export(_NeedsHouse, bpy.types.Operator):
    bl_idname = "house_builder.export"
    bl_label = "Export Selected"
    bl_description = "Export the selected house, centred on the origin"
    bl_options = {"REGISTER"}

    def run(self, context, settings):
        if settings.directory.startswith("//") and not bpy.data.filepath:
            raise ValueError("Save the .blend file first, or choose a full export folder")
        house = find_house(context.active_object)
        paths = export_house(house, bpy.path.abspath(settings.directory), settings.engine)
        self.report({"INFO"}, "Exported " + ", ".join(p.name for p in paths))


class HOUSE_PT_panel(bpy.types.Panel):
    bl_label = "House Builder"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        settings = context.scene.house_builder

        column = layout.column(align=True)
        for f in fields(HouseParams):
            column.prop(settings, f.name)

        row = layout.row(align=True)
        row.prop(settings, "seed")
        row.operator(HOUSE_OT_randomize.bl_idname, text="", icon="FILE_REFRESH")

        column = layout.column()
        column.operator(HOUSE_OT_create.bl_idname, icon="HOME")
        column.operator(HOUSE_OT_update.bl_idname)
        column.operator(HOUSE_OT_load.bl_idname)

        box = layout.box()
        house = find_house(context.active_object)
        if house:
            for obj in house_objects(house, "LOD"):
                triangles = sum(len(p.vertices) - 2 for p in obj.data.polygons)
                box.label(text=f"{obj.name}: {triangles} triangles")
        box.prop(settings, "engine")
        box.prop(settings, "directory")
        box.operator(HOUSE_OT_export.bl_idname, icon="EXPORT")


def _activate(context, house):
    for obj in context.selected_objects:
        obj.select_set(False)
    lod0 = house_objects(house, "LOD0")[0]
    lod0.select_set(True)
    context.view_layer.objects.active = lod0


CLASSES = (
    HouseSettings,
    HOUSE_OT_create,
    HOUSE_OT_update,
    HOUSE_OT_load,
    HOUSE_OT_randomize,
    HOUSE_OT_export,
    HOUSE_PT_panel,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.house_builder = PointerProperty(type=HouseSettings)


def unregister():
    del bpy.types.Scene.house_builder
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
