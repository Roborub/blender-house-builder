"""Draws the measurements of every visible plan in the 3D viewport."""

from __future__ import annotations

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from .dimensions import plan_lines
from . import room_records
from .drawn import all_plans, find_building, plan_object, read_plan
from .plan import Layout
from .storeys import storeys

COLOR = (1.0, 0.72, 0.2, 1.0)
ROOM_COLOR = (0.25, 0.65, 1.0)
LIFT = 0.01  # Above the floor, so the lines don't flicker.

_handle = None
_cache: dict = {}


def draw_lines(points, color, width=1.5, through=0.25):
    """Draw pairs of 3D points as lines, faint where something is in front of them."""
    if not points:
        return
    region = bpy.context.region
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    batch = batch_for_shader(shader, "LINES", {"pos": points})
    gpu.state.blend_set("ALPHA")
    shader.bind()
    shader.uniform_float("viewportSize", (region.width, region.height))
    shader.uniform_float("lineWidth", width * bpy.context.preferences.system.ui_scale)
    if through:
        shader.uniform_float("color", (*color[:3], color[3] * through))
        batch.draw(shader)
    gpu.state.depth_test_set("LESS_EQUAL")
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.depth_test_set("NONE")
    gpu.state.blend_set("NONE")


def draw_room(source, room, strength=0.3):
    """Tint a room's floor, and outline it, in front of everything."""
    outline = [Vector((*p, LIFT)) for p in room_records.outline(room)]
    if len(outline) < 3:
        return
    points = [source.matrix_world @ p for p in outline]
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": points},
                             indices=tessellate_polygon([outline]))
    gpu.state.blend_set("ALPHA")
    shader.bind()
    shader.uniform_float("color", (*ROOM_COLOR, strength))
    batch.draw(shader)
    gpu.state.blend_set("NONE")
    lines = [q for pair in zip(points, points[1:] + points[:1]) for q in pair]
    draw_lines(lines, (*ROOM_COLOR, 1.0), 3, 1.0)


def _draw_active_room(context):
    building = find_building(context.active_object)
    source = building and plan_object(building)
    if source and source.mode == "OBJECT" and source.visible_get():
        room = room_records.active(source.house_builder)
        if room:
            draw_room(source, room)


def screen_right(matrix) -> tuple[float, float]:
    """The direction on a plan that points right on screen, rounded to a quarter turn."""
    view = bpy.context.region_data.view_matrix.inverted().to_3x3()
    right = matrix.to_3x3().inverted_safe() @ (view @ Vector((1, 0, 0)))
    if abs(right.x) >= abs(right.y):
        return (1, 0) if right.x > 0 else (-1, 0)
    return (0, 1) if right.y > 0 else (0, -1)


def is_imperial(context) -> bool:
    return context.scene.unit_settings.system == "IMPERIAL"


def lift(matrix, lines):
    return [matrix @ Vector((*p, LIFT)) for line in lines for p in line]


def _draw():
    context = bpy.context
    settings = context.scene.house_builder_wall
    if not context.space_data.overlay.show_overlays:
        return
    _draw_active_room(context)
    if not settings.show_measurements:
        return
    names = set()
    here = find_building(context.active_object)
    others = {plan_object(s) for s in storeys(here) if s != here} if here else ()
    for obj in all_plans():
        if not obj.visible_get() or obj in others:  # Only the storey that is worked on.
            continue
        names.add(obj.name)
        plan = read_plan(obj, settings.read())
        matrix = obj.matrix_world
        key = (repr(plan), repr(matrix), settings.text_size, is_imperial(context),
               screen_right(matrix))
        if _cache.get(obj.name, (None,))[0] != key:
            try:
                lines = plan_lines(Layout(plan), key[2], key[3], key[4])
            except ValueError:  # A wall that is too short, in the middle of an edit.
                lines = []
            _cache[obj.name] = (key, lift(matrix, lines))
        draw_lines(_cache[obj.name][1], COLOR)
    for name in set(_cache) - names:
        del _cache[name]


def register():
    global _handle
    if not bpy.app.background:
        _handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")


def unregister():
    global _handle
    if _handle:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, "WINDOW")
        _handle = None
    _cache.clear()
