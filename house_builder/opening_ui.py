"""The Doors and Windows panel."""

from __future__ import annotations

import bpy
from bpy.app.handlers import persistent
from bpy.props import EnumProperty, FloatProperty, PointerProperty

from . import exterior_objects, icons, stair_objects
from . import opening_objects as objects
from .drawn import all_plans, find_building, plan_object, read_plan, rebuild
from .material_ui import draw_material
from .opening_params import DESIGNS, DOOR, DOOR_SHAPES, WINDOW, OpeningParams, settings_of
from .openings import Opening
from .place_tool import KINDS, HOUSE_OT_place_opening, template
from .plan import lerp
from .properties import blender_property, plain
from .state import is_paused
from .viewport_tool import is_tool_running, running_tool


def _placing(context):
    """The running door and window tool, if any."""
    tool = running_tool(context)
    return tool if isinstance(tool, HOUSE_OT_place_opening) else None


def _changed(self, context):
    """A placed one changes at once. The tool's preview follows the settings for new ones."""
    if is_paused():
        return
    tool = _placing(context)
    if not isinstance(self.id_data, bpy.types.Object):
        if tool:
            tool.refresh(context)
        return
    building = find_building(self.id_data)
    if building is None:
        return
    objects.come_last(building, self.id_data)
    try:
        if tool:
            tool.show(building)
        else:
            rebuild(building)
    except ValueError as error:
        print(f"House Builder: {error}")


def _design_changed(self, context):
    if is_paused():
        return
    placed = isinstance(self.id_data, bpy.types.Object)
    objects.apply_design(self, self.kind, placed)
    if not placed and not _placing(context):
        _start_soon(context, self.kind)
    _changed(self, context)


def _start_soon(context, kind):
    """Picking a design starts the tool, once Blender is done with the menu."""
    window, area = context.window, context.area
    if bpy.app.background or area is None or area.type != "VIEW_3D":
        return

    def start():
        if any(p.data.edges for p in all_plans()):
            region = next(r for r in area.regions if r.type == "WINDOW")
            with bpy.context.temp_override(window=window, area=area, region=region):
                bpy.ops.house_builder.place_opening("INVOKE_DEFAULT", kind=kind)

    bpy.app.timers.register(start, first_interval=0.01)


def _position_changed(self, context):
    if is_paused() or not isinstance(self.id_data, bpy.types.Object):
        return
    obj = self.id_data
    building = find_building(obj)
    index = obj.get(objects.WALL_KEY, 0) - 1
    plan = read_plan(plan_object(building)) if building else None
    if plan is None or not 0 <= index < len(plan.walls):
        return
    wall = plan.walls[index]
    share = min(max(self.position / plan.length(wall), 0.0), 1.0)
    old = objects.read(obj)
    objects.move(building, obj, Opening(old.params, lerp(*plan.ends(wall), share), old.front))
    _changed(self, context)


def _group(kind: str, name: str):
    """A property group with the settings of one kind."""
    first = DESIGNS[kind][0][3]

    def items(_self, _context):
        return icons.design_items(kind)

    def read(self) -> OpeningParams:
        return OpeningParams(kind, **{
            f.name: plain(getattr(self, f.name)) for f in settings_of(kind)})

    properties = {
        f.name: blender_property(
            f, _changed, getattr(first, f.name),
            DOOR_SHAPES if kind == DOOR and f.name == "shape" else None,
        )
        for f in settings_of(kind)
    }
    properties["design"] = EnumProperty(
        name="Design", description="Click for all designs", items=items, update=_design_changed
    )
    properties["position"] = FloatProperty(
        name="Along Wall", description="From the start of the wall to the middle",
        min=0.0, soft_max=20.0, unit="LENGTH", update=_position_changed,
    )
    return type(name, (bpy.types.PropertyGroup,),
                {"__annotations__": properties, "read": read, "kind": kind, "params": OpeningParams})


HouseDoorSettings = _group(DOOR, "HouseDoorSettings")
HouseWindowSettings = _group(WINDOW, "HouseWindowSettings")


class _OpeningOperator:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return (objects.find_opening(context.active_object) is not None
                and not is_tool_running(context))

    def execute(self, context):
        obj = objects.find_opening(context.active_object)
        building = find_building(obj)
        try:
            self.run(context, building, obj)
            rebuild(building)
        except ValueError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class HOUSE_OT_flip_opening(_OpeningOperator, bpy.types.Operator):
    bl_idname = "house_builder.flip_opening"
    bl_label = "Turn Around"
    bl_description = "Swap the front and the back. A door then opens to the other side"

    def run(self, _context, building, obj):
        old = objects.read(obj)
        front = (-old.front[0], -old.front[1])
        objects.move(building, obj, Opening(old.params, old.point, front))


class HOUSE_PT_openings(bpy.types.Panel):
    bl_label = "Doors and Windows"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "House"
    bl_order = 2

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        tool = _placing(context)
        selected = None if tool else objects.find_opening(context.active_object)
        if tool and tool.moving:
            selected = tool.current()[1]

        grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        grid.scale_y = 1.4
        for kind, label, _ in KINDS:
            busy = tool is not None and tool.use in {"NEW", "COPY"} and tool.kind == kind
            button = grid.operator(HOUSE_OT_place_opening.bl_idname, text=f"Place {label}s",
                                   icon="ADD", depress=busy)
            button.kind = kind
        for use, text, icon in (("MOVE", "Move", "ARROW_LEFTRIGHT"), ("REMOVE", "Remove", "TRASH")):
            grid.operator(HOUSE_OT_place_opening.bl_idname, text=text, icon=icon,
                          depress=tool is not None and tool.use == use).use = use
        if tool and tool.use in {"MOVE", "REMOVE"} and not tool.moving:
            return  # There is nothing to set.

        if selected:
            settings = objects.settings(selected)
            noun = "door" if settings.kind == DOOR else "window"
            layout.label(text=f"Selected {noun}", icon="RESTRICT_SELECT_OFF")
            problem = selected.get(objects.PROBLEM_KEY)
            if problem:
                box = layout.box()
                box.alert = True
                box.label(text="No hole here", icon="ERROR")
                box.label(text=problem)
            if not tool:
                self.draw_actions(layout)
        else:
            scene = context.scene
            kind = tool.kind if tool else scene.house_builder_kind
            settings = template(context, kind)
            if tool is None:
                row = layout.row()
                row.use_property_split = False
                row.prop(scene, "house_builder_kind", expand=True)
        layout.template_icon_view(settings, "design", show_labels=True, scale=7, scale_popup=6)
        design = next(d for d in DESIGNS[settings.kind] if d[0] == settings.design)
        layout.label(text=f"{design[1]}: {design[2]}")
        draw_settings(layout, settings, selected is not None and tool is None)

    @staticmethod
    def draw_actions(layout):
        row = layout.row(align=True)
        row.operator(HOUSE_OT_flip_opening.bl_idname)
        row.operator(HOUSE_OT_place_opening.bl_idname, text="Place More").use = "COPY"


def draw_settings(layout, settings, placed: bool) -> None:
    """The settings of a door or window, without those that do nothing right now."""
    s = settings

    def group(*names, title=None):
        column = layout.column(align=True)
        if title:
            column.label(text=title)
        for name in names:
            column.prop(s, name)

    def materials(*names):
        column = layout.column(align=True)
        column.label(text="Materials")
        for name in names:
            draw_material(column, s, name)

    size = ["width", "height"]
    if s.kind == WINDOW:
        size.append("bottom")
    if placed:
        size.append("position")
    size.append("shape")
    if s.shape == "ARCH":
        size.append("arch_height")
    group(*size, title="Size")
    if s.kind == WINDOW:
        parts = ["sash_count"] if s.sashes in {"CASEMENT", "SLIDING"} else []
        group("sashes", *parts, "pattern", "columns", "rows", "bar_width", "border",
              title="Window Panels")
        group("casing_width", "casing_depth", "frame_width", title="Surround")
        if s.shape != "ROUND":
            group("sill", *(("sill_depth", "sill_height") if s.sill else ()), title="Sill")
        group("shutters")
        shutters = () if s.shutters == "NONE" else ("shutter_material",)
        materials("window_material", "glass_material", "trim_material", *shutters)
        return
    if s.face == "NONE":
        group("face", title="Door")
    else:
        names = ["face", "leaves"]
        if s.face == "PANELS":
            names += ["columns", "rows"]
            if s.rows > 1:
                names.append("panel_height")
            names.append("glass_rows")
            if s.glass_rows < s.rows:
                names.append("panel_style")
            names += ["bar_width", "border"]
        elif s.face == "PLANKS":
            names += ["columns", "braces"]
            if s.braces:
                names.append("rows")
        group(*names, title="Door")
        group("handle", *(("hinge_right",) if s.leaves == 1 else ()), "open_angle",
              title="Handle and Hinges")
    group("casing_width", "casing_depth", "frame_width", title="Surround")
    leaf = () if s.face == "NONE" else (
        "door_material", *(("glass_material",) if s.glass_rows else ()), "metal_material")
    materials(*leaf, "trim_material")


# Doors and windows that are deleted with Blender's own Delete


def _lost_some(building, source) -> bool:
    return any(kind.lost_some(building, source)
               for kind in (objects, stair_objects, exterior_objects))


def close_holes():
    """Close walls and floors where doors, windows or stairs were deleted by hand."""
    if is_tool_running(bpy.context):
        return
    for source in all_plans():
        building = find_building(source)
        if building and _lost_some(building, source):
            objects.drop_broken(building)
            stair_objects.drop_broken(building)
            try:
                rebuild(building)
            except ValueError as error:
                source[objects.COUNT_KEY] = len(objects.objects_of(building))
                source[stair_objects.COUNT_KEY] = len(stair_objects.objects_of(building))
                exterior_objects.note_count(building, source)
                print(f"House Builder: {error}")


@persistent
def _watch(scene, _depsgraph=None):
    if bpy.app.timers.is_registered(close_holes) or is_tool_running(bpy.context):
        return
    for source in all_plans():
        building = find_building(source)
        if building and _lost_some(building, source):
            bpy.app.timers.register(close_holes, first_interval=0.0)
            return


CLASSES = (
    HouseDoorSettings,
    HouseWindowSettings,
    HOUSE_OT_place_opening,
    HOUSE_OT_flip_opening,
    HOUSE_PT_openings,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    for owner in (bpy.types.Scene, bpy.types.Object):
        owner.house_builder_door = PointerProperty(type=HouseDoorSettings)
        owner.house_builder_window = PointerProperty(type=HouseWindowSettings)
    bpy.types.Scene.house_builder_kind = EnumProperty(name="Kind", items=KINDS)
    bpy.app.handlers.depsgraph_update_post.append(_watch)


def unregister():
    bpy.app.handlers.depsgraph_update_post.remove(_watch)
    if bpy.app.timers.is_registered(close_holes):
        bpy.app.timers.unregister(close_holes)
    del bpy.types.Scene.house_builder_kind
    for owner in (bpy.types.Scene, bpy.types.Object):
        del owner.house_builder_door
        del owner.house_builder_window
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    icons.unregister()
