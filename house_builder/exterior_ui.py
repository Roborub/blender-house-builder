"""The Exterior panel."""

from __future__ import annotations

from dataclasses import fields

import bpy
from bpy.props import PointerProperty

from . import exterior_objects as objects
from .drawn import find_building, plan_object, rebuild
from .exterior_params import (
    ExteriorParams, FireplaceParams, PorchParams, StepParams, VentParams,
)
from .exterior_tool import TOOLS, HOUSE_OT_exterior
from .material_ui import draw_material
from .properties import blender_property, read_params
from .state import is_paused
from .storeys import ground, number
from .viewport_tool import running_tool


def _changed(self, _context):
    if is_paused() or not isinstance(self.id_data, bpy.types.Object):
        return
    building = find_building(self.id_data)
    if building:
        try:
            rebuild(building)
        except ValueError as error:
            print(f"House Builder: {error}")


def _group(cls, name: str):
    """A property group with the settings of a dataclass."""
    def read(self):
        return read_params(cls, self)

    properties = {f.name: blender_property(f, update=_changed) for f in fields(cls)}
    return type(name, (bpy.types.PropertyGroup,), {"__annotations__": properties, "read": read, "params": cls})


GROUPS = {
    "exterior": _group(ExteriorParams, "HouseExteriorSettings"),
    "porch": _group(PorchParams, "HousePorchSettings"),
    "steps": _group(StepParams, "HouseStepSettings"),
    "vent": _group(VentParams, "HouseVentSettings"),
    "fireplace": _group(FireplaceParams, "HouseFireplaceSettings"),
}


class HOUSE_PT_exterior(bpy.types.Panel):
    bl_label = "Exterior"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"
    bl_order = 4

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        tool = running_tool(context)
        tool = tool if isinstance(tool, HOUSE_OT_exterior) else None
        grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        grid.scale_y = 1.4
        for kind, text, icon, _ in TOOLS:
            button = grid.operator(HOUSE_OT_exterior.bl_idname, text=text, icon=icon,
                                   depress=bool(tool and tool.use == "NEW" and tool.kind == kind))
            button.kind, button.use = kind, "NEW"
        for use, text, icon in (("MOVE", "Move", "ARROW_LEFTRIGHT"), ("REMOVE", "Remove", "TRASH")):
            grid.operator(HOUSE_OT_exterior.bl_idname, text=text, icon=icon,
                          depress=bool(tool and tool.use == use)).use = use

        selected = None if tool else objects.find_fixture(context.active_object)
        building = find_building(context.active_object)
        if selected or tool and tool.use == "NEW":
            kind = selected[objects.KIND_KEY] if selected else tool.kind
            noun = {"PORCH": "porch", "STEPS": "steps", "VENT": "vent",
                    "FIREPLACE": "fireplace"}[kind]
            box = layout.box()
            box.label(text=f"Selected {noun}" if selected else f"New {noun}",
                      icon="RESTRICT_SELECT_OFF" if selected else "ADD")
            problem = selected and selected.get(objects.PROBLEM_KEY)
            if problem:
                row = box.row()
                row.alert = True
                row.label(text=problem, icon="ERROR")
            upstairs = building is not None and number(building) > 0
            DRAW[kind](box, objects.group_of(selected or context.scene, kind), upstairs)
        owner = plan_object(ground(building)) if building else context.scene
        layout.label(text="Whole house" if building else "For new buildings",
                     icon="HOME" if building else "ADD")
        draw_house(layout, owner.house_builder_exterior,
                   owner.house_builder if building else owner.house_builder_new)


def _column(layout, settings, *names):
    column = layout.column(align=True)
    for name in names:
        if name.endswith("material"):
            draw_material(column, settings, name)
        else:
            column.prop(settings, name)
    return column


def draw_house(layout, s, building) -> None:
    if s.foundation == "NONE":
        _column(layout, s, "foundation")
    else:
        _column(layout, s, "foundation", "foundation_height",
                "foundation_ledge" if s.foundation == "SOLID" else "pier_spacing",
                "foundation_material")
    _column(layout, s, "door_steps")
    column = _column(layout, s, "siding", *(("siding_size",) if s.siding != "NONE" else ()))
    draw_material(column, building, "outside_material")
    _column(layout, s, "corner_boards", *(("corner_width",) if s.corner_boards else ()))
    spaced = s.eaves not in {"BOXED", "CORNICE"}
    _column(layout, s, "eaves", *(("eaves_spacing",) if spaced else ()), "trim_material")
    _column(layout, s, "gutters", *(("downspouts",) if s.gutters else ()), "gutter_material")
    _column(layout, s, "ridge_vent", "gable_vent")


def draw_porch(layout, s, upstairs: bool) -> None:
    _column(layout, s, "deck_material")
    if upstairs:
        _column(layout, s, "support")
    else:
        _column(layout, s, "base", "base_material")
    _column(layout, s, "railing", *(("railing_height",) if s.railing != "NONE" else ()),
            "trim_material")
    if s.roof == "NONE":
        _column(layout, s, "roof")
        return
    sloped = ("roof_pitch",) if s.roof in {"SHED", "HIP", "GABLE"} else ()
    covered = ("roof_material",) if s.roof != "PERGOLA" else ()
    _column(layout, s, "roof", "roof_height", *sloped, "roof_overhang", *covered)
    _column(layout, s, "posts", "post_size", "post_spacing", "post_material")


def draw_steps(layout, s, _upstairs: bool) -> None:
    _column(layout, s, "width", "tread", "riser", "landing", "material")
    _column(layout, s, "railing", *(("railing_height",) if s.railing != "NONE" else ()))


def draw_vent(layout, s, _upstairs: bool) -> None:
    _column(layout, s, "shape", "size", "height", "material")


def draw_fireplace(layout, s, _upstairs: bool) -> None:
    _column(layout, s, "width", "depth", "opening_width", "opening_height", "hearth", "material")
    _column(layout, s, "mantel", "mantel_height", "full_height")
    if s.chimney == "NONE":
        _column(layout, s, "chimney")
    else:
        _column(layout, s, "chimney", "chimney_width",
                *(("chimney_depth",) if s.chimney == "OUTSIDE" else ()), "chimney_extra", "cap",
                "pots", "chimney_material")


DRAW = {"PORCH": draw_porch, "STEPS": draw_steps, "VENT": draw_vent, "FIREPLACE": draw_fireplace}
CLASSES = (*GROUPS.values(), HOUSE_OT_exterior, HOUSE_PT_exterior)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    for owner in (bpy.types.Scene, bpy.types.Object):
        for name, group in GROUPS.items():
            setattr(owner, f"house_builder_{name}", PointerProperty(type=group))


def unregister():
    for owner in (bpy.types.Scene, bpy.types.Object):
        for name in GROUPS:
            delattr(owner, f"house_builder_{name}")
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
