"""The Roof Sections panel: the list of them, and the settings of the chosen one."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

from dataclasses import replace

import bpy

from .drawn import find_building, plan_object, read_plan, rebuild
from .edit_tool import HOUSE_OT_edit_walls
from .section_records import read_one
from .section_shape import is_shaped
from .viewport_tool import running_tool


class HOUSE_OT_remove_section(bpy.types.Operator):
    bl_idname = "house_builder.remove_section"
    bl_label = "Remove Section"
    bl_description = "Remove this roof section. Rooms without one get their own roof again"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        building = find_building(context.active_object)
        if building is None:
            return False
        settings = plan_object(building).house_builder
        tool = running_tool(context)
        return 0 <= settings.active_section < len(settings.roof_sections) and (
            tool is None or isinstance(tool, HOUSE_OT_edit_walls) and tool.mode == "SECTION")

    def execute(self, context):
        building = find_building(context.active_object)
        tool = running_tool(context)
        if tool:
            tool.put_back()
            tool.look_at(building)
            tool.remove_section(building)
            return {"FINISHED"}
        source = plan_object(building)
        plan = read_plan(source)
        del plan.sections[source.house_builder.active_section]
        try:
            rebuild(building, plan)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class HOUSE_OT_reset_section(bpy.types.Operator):
    bl_idname = "house_builder.reset_section"
    bl_label = "Automatic Roof"
    bl_description = ("Undo what was done by hand to this roof section, and give it the roof from "
                      "its settings again")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return HOUSE_OT_remove_section.poll(context)

    def execute(self, context):
        building = find_building(context.active_object)
        tool = running_tool(context)
        number = plan_object(building).house_builder.active_section
        plan = read_plan(plan_object(building))
        one = replace(plan.sections[number], tops=(), folds=(), fronts=())
        if tool:
            tool.put_back()
            tool.look_at(building)
            tool.swap_section(building, number, one)
            return {"FINISHED"}
        plan.sections[number] = one
        rebuild(building, plan)
        return {"FINISHED"}


class HOUSE_UL_sections(bpy.types.UIList):
    def draw_item(self, _context, layout, data, item, _icon, _active, _name, index=0, _flag=0):
        chosen = index == data.active_section
        layout.prop(item, "name", text="", emboss=False,
                    icon="RADIOBUT_ON" if chosen else "RADIOBUT_OFF")


class HOUSE_PT_sections(bpy.types.Panel):
    bl_label = "Roof Sections"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"
    bl_order = 0  # Right below the tools, because the other panels are long.

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        building = find_building(context.active_object)
        tool = running_tool(context)
        drawing = isinstance(tool, HOUSE_OT_edit_walls) and tool.mode == "SECTION"
        row = layout.row()
        row.scale_y = 1.4
        row.operator(HOUSE_OT_edit_walls.bl_idname, text="Draw Roof Section",
                     icon="MOD_BUILD", depress=drawing).mode = "SECTION"
        settings = plan_object(building).house_builder if building else None
        if settings is None or not settings.roof_sections:
            column = layout.column(align=True)
            column.label(text="Drag rectangles over the plan.")
            column.label(text="Each one gets its own roof.")
            return
        row = layout.row()
        row.template_list("HOUSE_UL_sections", "", settings, "roof_sections", settings,
                          "active_section", rows=3)
        row.column().operator(HOUSE_OT_remove_section.bl_idname, text="", icon="REMOVE")
        if not 0 <= settings.active_section < len(settings.roof_sections):
            layout.label(text="Click a section to change it")
            return
        one = settings.roof_sections[settings.active_section]
        made = read_one(one)
        by_hand = made is not None and is_shaped(made)
        column = layout.column(align=True)
        if by_hand:
            column.label(text="Its slopes were shaped by hand", icon="IPO_LINEAR")
        else:
            column.prop(one, "roof")
            if one.roof in {"GABLE", "SHED"}:
                column.prop(one, "turn")
            if one.roof != "FLAT":
                column.prop(one, "roof_pitch")
        if by_hand or made and made.fronts:
            column.operator(HOUSE_OT_reset_section.bl_idname, icon="LOOP_BACK")
        column = layout.column(align=True)
        for name in ("height", "roof_overhang", "roof_thickness"):
            column.prop(one, name)


CLASSES = (HOUSE_OT_remove_section, HOUSE_OT_reset_section, HOUSE_UL_sections, HOUSE_PT_sections)
