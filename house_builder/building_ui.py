"""The panels for walls, rooms and export."""

from __future__ import annotations

from dataclasses import fields

import bpy
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty,
    StringProperty,
)

from . import exterior_ui, material_ui, opening_ui, overlay, room_records, stair_ui
from . import section_ui
from .building_params import ROOM_SETTINGS, BuildingParams, WallSettings
from .draw_tool import HOUSE_OT_draw_walls
from .edit_tool import MODES, HOUSE_OT_edit_walls
from .drawn import (
    HEIGHT,
    SHAPED,
    THICKNESS,
    find_building,
    own_roof,
    plan_object,
    rebuild,
    show_covers,
)
from .export import ENGINES, export_building, save_unity_importer
from .meshes import with_role
from .overlay import is_imperial
from .plan import area
from .properties import blender_property, read_params
from .room_tool import (
    HOUSE_OT_own_roof, HOUSE_OT_pick_room, HOUSE_OT_remove_room, draw_hint, draw_rooms,
)
from .sections import SectionParams
from .state import is_paused, paused
from .storey_ui import CLASSES as STOREY_CLASSES
from .storey_ui import draw_storeys
from .storeys import ground, is_cut_open, show_up_to, storeys
from .viewport_tool import is_tool_running, running_tool


def _redraw(self, context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _restyle(self, context):
    """A building's settings apply at once. New buildings' settings belong to a scene."""
    if is_paused() or not isinstance(self.id_data, bpy.types.Object):
        return
    building = find_building(self.id_data)
    if building:
        try:
            rebuild(building)
        except ValueError as error:
            print(f"House Builder: {error}")


def _restyle_rooms(name):
    """Changing a setting for the whole building changes it for every room."""
    def update(self, context):
        if not is_paused():
            with paused():
                for room in self.rooms:
                    setattr(room, name, getattr(self, name))
        _restyle(self, context)

    return update


def _pick_room(self, context):
    if not is_paused():
        self.room_scope = "ONE"
    _redraw(self, context)


def _show_roof(self, context):
    building = find_building(self.id_data) if isinstance(self.id_data, bpy.types.Object) else None
    for storey in storeys(building) if building else ():
        show_covers(storey)


def _show_above(self, context):
    building = find_building(context.active_object)
    if building and find_building(self.id_data) == ground(building):
        show_up_to(building, self.show_above)
        _show_roof(self, context)


class HouseWallSettings(bpy.types.PropertyGroup):
    __annotations__ = {
        **{f.name: blender_property(f) for f in fields(WallSettings)},
        "grid": FloatProperty(
            name="Grid", description="Wall lengths and positions snap to this", default=0.1,
            min=0.0, max=5.0, unit="LENGTH",
        ),
        "snap_angles": BoolProperty(
            name="45° Angles", description="Keep new walls to steps of 45 degrees", default=True
        ),
        "show_measurements": BoolProperty(
            name="Measurements", description="Show the length of every wall on the floor plane",
            default=True, update=_redraw,
        ),
        "text_size": FloatProperty(
            name="Text Size", description="Height of the measurement text", default=0.22,
            min=0.05, max=2.0, unit="LENGTH", update=_redraw,
        ),
    }

    def read(self) -> WallSettings:
        return read_params(WallSettings, self)


class HouseRoom(bpy.types.PropertyGroup):
    """A closed loop of walls. ``name`` is built in."""

    __annotations__ = {
        **{f.name: blender_property(f, update=_restyle) for f in fields(BuildingParams)
           if f.name in ROOM_SETTINGS},
        "shape": StringProperty(options={"HIDDEN"}),  # The outline, to recognise it by.
    }
    params = BuildingParams


class HouseRoofSection(bpy.types.PropertyGroup):
    """A part of the roof with an outline of its own. ``name`` is built in."""

    __annotations__ = {
        **{f.name: blender_property(f, update=_restyle) for f in fields(SectionParams)},
        "shape": StringProperty(options={"HIDDEN"}),  # Its corners.
    }
    params = SectionParams


class HouseBuildingSettings(bpy.types.PropertyGroup):
    __annotations__ = {
        **{f.name: blender_property(
            f, update=_restyle_rooms(f.name) if f.name in ROOM_SETTINGS else _restyle)
           for f in fields(BuildingParams)},
        "rooms": CollectionProperty(type=HouseRoom),
        "active_room": IntProperty(
            name="Room", description="Click to highlight the room and change only its settings. "
            "Double-click to rename it", update=_pick_room,
        ),
        "roof_sections": CollectionProperty(type=HouseRoofSection),
        "active_section": IntProperty(
            name="Roof Section", description="Click to change the section's settings. "
            "Double-click to rename it", default=-1, update=_redraw,
        ),
        "room_scope": EnumProperty(
            name="Change",
            items=(("ALL", "All Rooms", "The settings below change every room"),
                   ("ONE", "Selected Room", "The settings below change only the room that is "
                    "highlighted")),
            update=_redraw,
        ),
        "show_roof": BoolProperty(
            name="Show Roof",
            description="Turn off to hide the roof and ceiling. Exports include them either way",
            default=True, update=_show_roof,
        ),
        "show_above": BoolProperty(
            name="Show Floors Above",
            description="Show the whole building instead of looking into the floor you work on",
            default=False, update=_show_above,
        ),
    }

    params = BuildingParams

    def read(self) -> BuildingParams:
        return read_params(BuildingParams, self)


class HouseExportSettings(bpy.types.PropertyGroup):
    __annotations__ = {
        "engine": EnumProperty(name="Engine", items=ENGINES),
        "directory": StringProperty(
            name="Folder", description="Folder for exported files", default="//exports",
            subtype="DIR_PATH",
        ),
        "separate_rooms": BoolProperty(
            name="Separate Rooms",
            description="Give the walls, floor, ceiling and trim of every room objects of their "
            "own, so that the game can hide rooms that are out of sight. It stays one file",
            default=False,
        ),
    }


class _BuildingOperator:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return find_building(context.active_object) is not None and not is_tool_running(context)

    def execute(self, context):
        try:
            self.run(context, find_building(context.active_object))
        except (ValueError, OSError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class HOUSE_OT_edit_plan(_BuildingOperator, bpy.types.Operator):
    bl_idname = "house_builder.edit_plan"
    bl_label = "Edit Points"
    bl_description = "Move, add or delete the plan's points and edges, then press again to rebuild"

    def run(self, context, building):
        source = plan_object(building)
        if source.mode == "EDIT":
            bpy.ops.object.mode_set(mode="OBJECT")
            rebuild(building)
            return
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in context.selected_objects:
            obj.select_set(False)
        source.select_set(True)
        context.view_layer.objects.active = source
        bpy.ops.object.mode_set(mode="EDIT")


class HOUSE_OT_resize_walls(_BuildingOperator, bpy.types.Operator):
    bl_idname = "house_builder.resize_walls"
    bl_label = "Apply to Walls"
    bl_description = (
        "Give the building's walls this height and width. While editing points, only the "
        "selected walls"
    )

    def run(self, context, building):
        source = plan_object(building)
        size = context.scene.house_builder_wall.read()
        editing = source.mode == "EDIT"
        if editing:
            bpy.ops.object.mode_set(mode="OBJECT")
        mesh = source.data
        before = {}
        try:
            for key, value in ((HEIGHT, size.wall_height), (THICKNESS, size.wall_thickness)):
                data = mesh.attributes[key].data
                before[key] = [d.value for d in data]
                for edge, item in zip(mesh.edges, data):
                    if edge.select or not editing:
                        item.value = value
            rebuild(building)
        except ValueError:
            for key, values in before.items():
                mesh.attributes[key].data.foreach_set("value", values)
            raise
        finally:
            if editing:
                bpy.ops.object.mode_set(mode="EDIT")


class HOUSE_OT_export_building(_BuildingOperator, bpy.types.Operator):
    bl_idname = "house_builder.export_building"
    bl_label = "Export Building"
    bl_description = "Export the selected building with its collision, centred on its first point"
    bl_options = {"REGISTER"}

    def run(self, context, building):
        settings = context.scene.house_builder
        if settings.directory.startswith("//") and not bpy.data.filepath:
            raise ValueError("Save the .blend file first, or choose a full export folder")
        path = export_building(building, bpy.path.abspath(settings.directory), settings.engine,
                               settings.separate_rooms)
        self.report({"INFO"}, f"Exported {path.name}")


class HOUSE_PT_floor_plan(bpy.types.Panel):
    bl_label = "Floor Plan"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        settings = context.scene.house_builder_wall
        building = find_building(context.active_object)

        if building:
            draw_storeys(layout, building)
        tool = running_tool(context)
        grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        grid.scale_y = 1.4
        drawing = tool.mode if isinstance(tool, HOUSE_OT_draw_walls) else None
        for mode, text, icon in (("WALL", "Draw Walls", "GREASEPENCIL"),
                                 ("ROOM", "Draw Room", "MESH_PLANE")):
            grid.operator(HOUSE_OT_draw_walls.bl_idname, text=text, icon=icon,
                          depress=drawing == mode).mode = mode
        editing = tool.mode if isinstance(tool, HOUSE_OT_edit_walls) else None
        for mode, text, _, icon, _ in MODES:
            grid.operator(HOUSE_OT_edit_walls.bl_idname, text=text, icon=icon,
                          depress=editing == mode).mode = mode
        if building:
            button = layout.operator(
                HOUSE_OT_draw_walls.bl_idname, text="Start Another Building", icon="ADD"
            )
            button.new = True

        column = layout.column(align=True)
        for f in fields(WallSettings):
            column.prop(settings, f.name)
        if building:
            column.operator(HOUSE_OT_resize_walls.bl_idname)
        column = layout.column(align=True)
        column.prop(settings, "grid")
        column.prop(settings, "snap_angles")
        column.prop(settings, "show_measurements")
        if settings.show_measurements:
            column.prop(settings, "text_size")
        if building:
            editing = plan_object(building).mode == "EDIT"
            layout.operator(
                HOUSE_OT_edit_plan.bl_idname, depress=editing, icon="EDITMODE_HLT",
                text="Finish Editing" if editing else "Edit Points",
            )


class HOUSE_UL_rooms(bpy.types.UIList):
    def draw_item(self, _context, layout, data, item, _icon, _active, _name, index=0, _flag=0):
        chosen = data.room_scope == "ONE" and index == data.active_room
        layout.prop(item, "name", text="", emboss=False,
                    icon="RADIOBUT_ON" if chosen else "RADIOBUT_OFF")
        size = abs(area(room_records.outline(item)))
        text = f"{size * 10.7639:.0f} sq ft" if is_imperial(bpy.context) else f"{size:.1f} m²"
        row = layout.row()
        row.alignment = "RIGHT"
        row.label(text=text)


class HOUSE_PT_building(bpy.types.Panel):
    bl_label = "Rooms and Roof"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"
    bl_order = 1

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        building = find_building(context.active_object)
        if building:
            settings = plan_object(building).house_builder
            layout.label(text=ground(building).name, icon="HOME")
            row = layout.row()  # Floors above that are hidden leave the roof off too.
            row.enabled = not is_cut_open(building)
            row.prop(plan_object(ground(building)).house_builder, "show_roof")
            whole = settings
            settings = draw_rooms(layout, context, whole, can_remove=True)
        else:
            whole = settings = context.scene.house_builder_new
            layout.label(text="For new buildings", icon="ADD")
            draw_hint(layout)

        def group(switch, *names):
            column = layout.column(align=True)
            row = column.row(align=True)
            row.prop(settings, switch)
            if settings is whole and room_records.differs(whole, switch):
                row.label(text="Mixed")  # Beside it, so that nothing moves under the mouse.
            if getattr(settings, switch) not in (False, "NONE"):
                for name in names:
                    column.prop(settings, name)

        group("floor", *(("floor_thickness",) if settings is whole else ()))
        shaped = building and plan_object(building).get(SHAPED)
        flat = ("flat_ceiling", "ceiling_height") if settings.flat_ceiling else ("flat_ceiling",)
        group("ceiling", *(flat if shaped else ("vaulted",)))
        pitch = () if settings.roof == "FLAT" else ("roof_pitch",)
        group("roof", *pitch, "roof_overhang", "roof_thickness")
        if building and settings is not whole and len(whole.rooms) > 1:
            source = plan_object(building)
            layout.operator(HOUSE_OT_own_roof.bl_idname, icon="MOD_BUILD", depress=own_roof(
                source, room_records.outline(settings)))
        group("base_trim", "base_size")
        group("middle_trim", "middle_size", "middle_height")
        group("crown_trim", "crown_size")
        if building and building != ground(building):
            layout.label(text="Where nothing is below")
            group("support", "support_size", "support_spacing")
        if settings is whole:
            column = layout.column(align=True)
            column.prop(settings, "curve_steps")
            column.prop(settings, "texture_size")

        if building:
            box = layout.box()
            triangles = sum(
                len(p.vertices) - 2
                for role in ("PART", "OPENING", "LEAF", "STAIRS", "EXTERIOR")
                for s in storeys(building) for o in with_role(s, role) for p in o.data.polygons
            )
            box.label(text=f"{triangles} triangles")
            box.prop(context.scene.house_builder, "engine")
            box.prop(context.scene.house_builder, "directory")
            box.prop(context.scene.house_builder, "separate_rooms")
            box.operator(HOUSE_OT_export_building.bl_idname, icon="EXPORT")
            if context.scene.house_builder.engine == "UNITY":
                box.operator(HOUSE_OT_save_unity_importer.bl_idname, icon="FILE_SCRIPT")


class HOUSE_OT_save_unity_importer(bpy.types.Operator):
    bl_idname = "house_builder.save_unity_importer"
    bl_label = "Add Unity Import Script"
    bl_description = (
        "Put a script in an Editor folder inside the export folder, which has to be in your Unity "
        "project's Assets. When Unity imports a house, it adds the Mesh Collider, hides the "
        "collision, marks everything but doors as static and uses your materials with the same names"
    )

    def execute(self, context):
        directory = context.scene.house_builder.directory
        if directory.startswith("//") and not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend file first, or choose a full export folder")
            return {"CANCELLED"}
        try:
            path = save_unity_importer(bpy.path.abspath(directory))
        except OSError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Saved {path}")
        return {"FINISHED"}


CLASSES = (
    *STOREY_CLASSES,
    HouseWallSettings,
    HouseRoom,
    HouseRoofSection,
    HouseBuildingSettings,
    HouseExportSettings,
    HOUSE_OT_draw_walls,
    HOUSE_OT_edit_walls,
    HOUSE_OT_pick_room,
    HOUSE_OT_remove_room,
    HOUSE_OT_own_roof,
    HOUSE_OT_edit_plan,
    HOUSE_OT_resize_walls,
    HOUSE_OT_export_building,
    HOUSE_OT_save_unity_importer,
    HOUSE_UL_rooms,
    HOUSE_PT_floor_plan,
    HOUSE_PT_building,
    *section_ui.CLASSES,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.house_builder_wall = PointerProperty(type=HouseWallSettings)
    bpy.types.Scene.house_builder_new = PointerProperty(type=HouseBuildingSettings)
    bpy.types.Object.house_builder = PointerProperty(type=HouseBuildingSettings)
    bpy.types.Scene.house_builder = PointerProperty(type=HouseExportSettings)
    opening_ui.register()
    stair_ui.register()
    exterior_ui.register()
    material_ui.register()
    overlay.register()


def unregister():
    overlay.unregister()
    material_ui.unregister()
    exterior_ui.unregister()
    stair_ui.unregister()
    opening_ui.unregister()
    del bpy.types.Scene.house_builder
    del bpy.types.Object.house_builder
    del bpy.types.Scene.house_builder_new
    del bpy.types.Scene.house_builder_wall
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
