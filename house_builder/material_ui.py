"""The House Materials tab: choosing, adding and renaming materials."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

from dataclasses import fields

import bpy

from . import exterior_objects, looks, opening_objects, room_records, stair_objects
from .drawn import find_building, plan_object
from .exterior_tool import HOUSE_OT_exterior
from .materials import LOOKS
from .opening_params import DOOR, WINDOW
from .place_tool import HOUSE_OT_place_opening
from .room_tool import draw_hint, draw_rooms
from .stair_tool import HOUSE_OT_place_stairs
from .storeys import ground, number
from .viewport_tool import running_tool

TAB = "House Materials"

TITLES = {
    "ExteriorWall": "Outside Walls", "Wall": "Walls", "Floor": "Floors", "Ceiling": "Ceilings",
    "Roof": "Roofs", "Door": "Doors", "Window": "Window Frames", "Pillar": "Pillars and Posts",
    "Deck": "Porch Floors", "Soot": "Fire Box",
}


def draw_material(layout, settings, name: str, note: str = "") -> None:
    """A material setting with a button that adds another one.

    The class of ``settings`` says in ``params`` which dataclass it was made from.
    """
    setting = next(f for f in fields(settings.params) if f.name == name)
    kind = setting.metadata["material"]
    column = layout.column(align=True)  # The name above, because the materials' names are long.
    row = column.row()
    row.label(text=setting.metadata["label"])
    if note:
        row.label(text=note)
    row = column.row(align=True)
    if getattr(settings, name) or note:
        row.prop(settings, name, text="")
    else:
        usual = next((m.name for m in looks.of_kind(kind) if m.get(looks.FIRST_KEY)),
                     f"{looks.PREFIX}{kind}_1")
        row.prop(settings, name, text="", placeholder=usual)
    button = row.operator(HOUSE_OT_add_material.bl_idname, text="", icon="ADD")
    button.kind = kind
    button.in_scene = isinstance(settings.id_data, bpy.types.Scene)
    button.owner = settings.id_data.name
    button.path = settings.path_from_id()
    button.setting = name


class HOUSE_OT_add_material(bpy.types.Operator):
    bl_idname = "house_builder.add_material"
    bl_label = "Add Material"
    bl_description = "Add another material and use it here. Rename it under All Materials"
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


def names_for(kind: str, s, upstairs: bool = False) -> tuple[str, ...]:
    """The material settings of a kind of thing, without those that do nothing right now."""
    if kind == WINDOW:
        shutters = ("shutter_material",) if s.shutters != "NONE" else ()
        return "window_material", "glass_material", "trim_material", *shutters
    if kind == DOOR:
        if s.face == "NONE":
            return ("trim_material",)
        glass = ("glass_material",) if s.glass_rows else ()
        return "door_material", *glass, "metal_material", "trim_material"
    if kind == "STAIRS":
        return "step_material", "side_material", "trim_material"
    if kind == "PORCH":
        base = () if upstairs else ("base_material",)
        roof = () if s.roof in {"NONE", "PERGOLA", "SECTION"} else ("roof_material",)
        posts = () if s.roof == "NONE" else ("post_material",)
        return "deck_material", *base, "trim_material", *roof, *posts
    if kind == "FIREPLACE":
        return "material", *(("chimney_material",) if s.chimney != "NONE" else ())
    if kind == "DORMER":
        return "window_material", "glass_material"
    return ("material",)


TEMPLATES = (  # What the tools place next, and where a scene has its settings.
    (DOOR, "Doors", "door"), (WINDOW, "Windows", "window"), ("STAIRS", "Stairs", "stairs"),
    ("PORCH", "Porches", "porch"), ("STEPS", "Steps", "steps"), ("VENT", "Roof Vents", "vent"),
    ("DORMER", "Dormers", "dormer"), ("FIREPLACE", "Fireplaces", "fireplace"),
)


def selected_part(obj):
    """The kind and the settings of the selected door, stairs, porch or the like."""
    opening = opening_objects.find_opening(obj)
    if opening:
        settings = opening_objects.settings(opening)
        return settings.kind, settings
    stairs = stair_objects.find_stairs(obj)
    if stairs:
        return "STAIRS", stairs.house_builder_stairs
    fixture = exterior_objects.find_fixture(obj)
    if fixture:
        kind = fixture[exterior_objects.KIND_KEY]
        return kind, exterior_objects.group_of(fixture, kind)
    return None


def tool_kind(context) -> str | None:
    """What the running tool is about to place."""
    tool = running_tool(context)
    if getattr(tool, "use", None) not in {"NEW", "COPY"}:
        return None
    if isinstance(tool, HOUSE_OT_place_stairs):
        return "STAIRS"
    return tool.kind if isinstance(tool, (HOUSE_OT_place_opening, HOUSE_OT_exterior)) else None


class MaterialPanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = TAB


class HOUSE_PT_room_materials(MaterialPanel, bpy.types.Panel):
    bl_label = "Rooms"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        building = find_building(context.active_object)
        if building:
            whole = plan_object(building).house_builder
            settings = draw_rooms(layout, context, whole)
        else:
            whole = settings = context.scene.house_builder_new
            layout.label(text="For new buildings", icon="ADD")
            draw_hint(layout)
        names = ["wall_material", "floor_material", "ceiling_material", "trim_material",
                 "roof_material"]
        if building and building != ground(building) and settings.support != "NONE":
            names.append("pillar_material")
        for name in names:
            mixed = settings is whole and room_records.differs(whole, name)
            draw_material(layout, settings, name, "Mixed" if mixed else "")
        for section in whole.roof_sections if building else ():
            column = layout.column(align=True)
            column.label(text=section.name, icon="MOD_BUILD")
            draw_material(column, section, "roof_material")


class HOUSE_PT_outside_materials(MaterialPanel, bpy.types.Panel):
    bl_label = "Outside"
    bl_order = 1

    def draw(self, context):
        layout = self.layout
        building = find_building(context.active_object)
        if building:
            settings = plan_object(building).house_builder
            exterior = plan_object(ground(building)).house_builder_exterior
        else:
            settings = context.scene.house_builder_new
            exterior = context.scene.house_builder_exterior
            layout.label(text="For new buildings", icon="ADD")
        draw_material(layout, settings, "outside_material")
        draw_material(layout, exterior, "trim_material")
        if exterior.gutters:
            draw_material(layout, exterior, "gutter_material")
        if exterior.gable_strips:
            draw_material(layout, exterior, "strip_material")
        if exterior.foundation != "NONE":
            draw_material(layout, exterior, "foundation_material")


class HOUSE_PT_part_materials(MaterialPanel, bpy.types.Panel):
    bl_label = "Doors, Stairs, Porches…"
    bl_order = 2

    def draw(self, context):
        layout = self.layout
        placing = tool_kind(context)
        part = None if placing else selected_part(context.active_object)
        if part:
            kind, settings = part
            layout.label(text=f"Selected {kind.lower()}", icon="RESTRICT_SELECT_OFF")
        else:
            layout.label(text="Select one to change it", icon="INFO")
            row = layout.row()
            row.enabled = not placing
            row.prop(context.window_manager, "house_builder_part", text="New")
            kind = placing or context.window_manager.house_builder_part
            name = next(name for key, _, name in TEMPLATES if key == kind)
            settings = getattr(context.scene, f"house_builder_{name}")
        building = find_building(context.active_object)
        upstairs = building is not None and number(building) > 0
        for name in names_for(kind, settings, upstairs):
            draw_material(layout, settings, name)


class HOUSE_PT_materials(MaterialPanel, bpy.types.Panel):
    bl_label = "All Materials"
    bl_order = 3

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
                row.prop(material, "house_builder_name", text="", icon="MATERIAL")
                row.prop(material, "house_builder_color", text="")


CLASSES = (HOUSE_OT_add_material, HOUSE_PT_room_materials, HOUSE_PT_outside_materials,
           HOUSE_PT_part_materials, HOUSE_PT_materials)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.house_builder_part = bpy.props.EnumProperty(
        name="New", description="Which new parts to choose materials for",
        items=[(kind, label, "") for kind, label, _ in TEMPLATES],
    )
    bpy.types.Material.house_builder_name = bpy.props.StringProperty(
        name="Name", description=f"Name of the material, which has {looks.PREFIX} in front",
        get=looks.get_short_name, set=looks.set_short_name,
    )
    bpy.types.Material.house_builder_color = bpy.props.FloatVectorProperty(
        name="Color", description="Color in the viewport and in renders", subtype="COLOR",
        size=3, min=0.0, max=1.0, get=looks.get_color, set=looks.set_color,
    )
    bpy.app.handlers.load_post.append(looks.add_prefixes)
    # The file that is open already, once Blender lets add-ons change it.
    bpy.app.timers.register(looks.add_prefixes, first_interval=0.0)


def unregister():
    if bpy.app.timers.is_registered(looks.add_prefixes):
        bpy.app.timers.unregister(looks.add_prefixes)
    bpy.app.handlers.load_post.remove(looks.add_prefixes)
    del bpy.types.Material.house_builder_name
    del bpy.types.WindowManager.house_builder_part
    del bpy.types.Material.house_builder_color
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
