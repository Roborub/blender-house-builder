"""Choosing, adding and renaming materials."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

from dataclasses import fields

import bpy

from . import looks
from .materials import LOOKS

TITLES = {
    "ExteriorWall": "Outside Walls", "Wall": "Walls", "Floor": "Floors", "Ceiling": "Ceilings",
    "Roof": "Roofs", "Door": "Doors", "Window": "Window Frames", "Pillar": "Pillars and Posts",
    "Deck": "Porch Floors", "Soot": "Fire Box",
}


def draw_material(layout, settings, name: str, note: str = "") -> None:
    """A material setting with a button that adds another one.

    The class of ``settings`` says in ``params`` which dataclass it was made from.
    """
    kind = next(f for f in fields(settings.params) if f.name == name).metadata["material"]
    row = layout.row(align=True)
    if getattr(settings, name) or note:
        row.prop(settings, name)
    else:
        usual = next((m.name for m in looks.of_kind(kind) if m.get(looks.FIRST_KEY)), f"{kind}_1")
        row.prop(settings, name, placeholder=usual)
    if note:
        row.label(text=note)
    button = row.operator(HOUSE_OT_add_material.bl_idname, text="", icon="ADD")
    button.kind = kind
    button.in_scene = isinstance(settings.id_data, bpy.types.Scene)
    button.owner = settings.id_data.name
    button.path = settings.path_from_id()
    button.setting = name


class HOUSE_OT_add_material(bpy.types.Operator):
    bl_idname = "house_builder.add_material"
    bl_label = "Add Material"
    bl_description = "Add another material and use it here. Rename it in the Materials panel"
    bl_options = {"REGISTER", "UNDO"}

    kind: bpy.props.StringProperty(options={"HIDDEN"})
    in_scene: bpy.props.BoolProperty(options={"HIDDEN", "SKIP_SAVE"})
    owner: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    path: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    setting: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        return cls.bl_description if properties.owner else (
            "Add another material, to choose for a room or another part")

    def execute(self, _context):
        if self.kind not in LOOKS:
            return {"CANCELLED"}
        material = looks.add(self.kind)
        if self.owner:
            owners = bpy.data.scenes if self.in_scene else bpy.data.objects
            setattr(owners[self.owner].path_resolve(self.path), self.setting, material)
        else:
            material.use_fake_user = True  # Kept with the file until it is used.
        self.report({"INFO"}, f"Added {material.name}")
        return {"FINISHED"}


class HOUSE_PT_materials(bpy.types.Panel):
    bl_label = "Materials"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"
    bl_order = 5
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, _context):
        layout = self.layout
        shown = [(kind, looks.of_kind(kind)) for kind in LOOKS]
        if not any(found for _, found in shown):
            layout.label(text="Draw a building first", icon="INFO")
        for kind, found in shown:
            if not found:
                continue
            column = layout.column(align=True)
            row = column.row()
            row.label(text=TITLES.get(kind, kind))
            row.operator(HOUSE_OT_add_material.bl_idname, text="", icon="ADD",
                         emboss=False).kind = kind
            for material in found:
                row = column.split(factor=0.75, align=True)
                row.prop(material, "name", text="", icon="MATERIAL")
                row.prop(material, "house_builder_color", text="")


CLASSES = (HOUSE_OT_add_material, HOUSE_PT_materials)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Material.house_builder_color = bpy.props.FloatVectorProperty(
        name="Color", description="Color in the viewport and in renders", subtype="COLOR",
        size=3, min=0.0, max=1.0, get=looks.get_color, set=looks.set_color,
    )


def unregister():
    del bpy.types.Material.house_builder_color
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
