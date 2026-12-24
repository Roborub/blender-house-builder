"""Draws the measurements of every visible plan in the 3D viewport."""

from __future__ import annotations

import math

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from .dimensions import GAP, plan_lines, text_lines
from . import room_records
from .drawn import all_plans, find_building, plan_key, plan_object, read_plan
from .opening_mesh import Region
from .plan import Layout
from .storeys import storeys

COLOR = (1.0, 0.72, 0.2, 1.0)
ROOM_COLOR = (0.25, 0.65, 1.0)
GUIDE_ON = (0.4, 1.0, 0.45, 1.0)
GUIDE_OFF = (0.8, 0.8, 0.8, 0.6)
ALIGNED = (1.0, 0.25, 0.85, 1.0)
LIFT = 0.01  # Above the floor, so the lines don't flicker.

_handle = None
_cache: dict = {}


def line_batch(points):
    """Pairs of 3D points, ready to be drawn as lines again and again."""
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    return batch_for_shader(shader, "LINES", {"pos": points})


def draw_lines(points, color, width=1.5, through=0.25):
    """Draw pairs of 3D points as lines, faint where something is in front of them."""
    if points:
        draw_batch(line_batch(points), color, width, through)


def draw_batch(batch, color, width=1.5, through=0.25):
    region = bpy.context.region
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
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


def draw_points(points, color, pixels):
    """Draw squares of a fixed size on the screen, in front of everything."""
    region, view = bpy.context.region, bpy.context.region_data
    if not points or not view:
        return
    right = view.view_matrix.inverted().to_3x3() @ Vector((1, 0, 0))
    away = view.perspective_matrix[3]
    size = pixels / (region.width * view.window_matrix[0][0])  # Half of it, where away is 1.
    ends = []
    for p in points:
        far = away[0] * p[0] + away[1] * p[1] + away[2] * p[2] + away[3]
        if far > 0:
            ends += [Vector(p) - right * size * far, Vector(p) + right * size * far]
    draw_lines(ends, color, pixels, through=1.0)


def draw_faces(faces, color) -> None:
    """Tint flat outlines of 3D points, in front of everything."""
    points, corners = [], []
    for face in faces:
        corners += [[len(points) + i for i in three] for three in tessellate_polygon([face])]
        points += face
    if not corners:
        return
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": points}, indices=corners)
    gpu.state.blend_set("ALPHA")
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.blend_set("NONE")


def opening_lines(matrix, layout, placed):
    """The outline of a door or window on both sides of its wall."""
    d = layout.direction((placed.wall, 0))
    x, y = placed.point(layout.plan)
    half = layout.plan.walls[placed.wall].thickness / 2 + 0.004
    outline = Region.of(placed.params).outline()
    lines = []
    for away in (half, -half):
        ring = [
            matrix @ Vector((x + d[0] * u - d[1] * away, y + d[1] * u + d[0] * away,
                             z + placed.z0))
            for u, z in outline
        ]
        for a, b in zip(ring, ring[1:] + ring[:1]):
            lines += [a, b]
    return lines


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


def _from_above(context, matrix) -> bool:
    away = matrix.to_3x3().inverted_safe() @ (
        context.region_data.view_rotation @ Vector((0, 0, 1)))
    return abs(away.normalized().z) > 0.7


def draw_guides(context, matrix, span, point, side=1) -> None:
    """Mark the halves, thirds and quarters of a wall, and name the one that ``point`` is on.

    From above, the name lies on a side of the wall: 0 is left, seen from the start of the span.
    """
    size = context.scene.house_builder_wall.text_size
    d = ((span.b[0] - span.a[0]) / span.length, (span.b[1] - span.a[1]) / span.length)
    n = (d[1], -d[0]) if side else (-d[1], d[0])
    right = screen_right(matrix)
    if d[0] * right[0] + d[1] * right[1] < 0:
        d = (-d[0], -d[1])
    up = (-d[1], d[0])
    above = _from_above(context, matrix)  # Then the text lies flat.

    def line(p, *ends):
        return [matrix @ Vector((p[0] + n[0] * out, p[1] + n[1] * out, z)) for out, z in ends]

    top = span.height + LIFT
    face = span.half + LIFT
    for p, text in span.marks():
        on = math.dist(p, point) < 1e-3
        reach = face + (size if on else size / 3)
        lines = line(p, (-reach, top), (reach, top), (-face, LIFT), (-face, top),
                     (face, LIFT), (face, top))
        if on:
            for ends in text_lines(text, (0, 0), (1, 0), size):
                for u, v in ends:
                    x, y = p[0] + d[0] * u, p[1] + d[1] * u
                    if above:  # Past the measurements, which are beside the wall.
                        out = span.half + GAP + 1.7 * size
                        lines.append(matrix @ Vector(
                            (x + n[0] * out + up[0] * v, y + n[1] * out + up[1] * v, top)))
                    else:
                        lines.append(matrix @ Vector((x, y, top + 1.3 * size + v)))
        draw_lines(lines, GUIDE_ON if on else GUIDE_OFF, 2.5 if on else 1, through=0.6)


def draw_alignment(context, matrix, layout, placed, marks) -> None:
    """Show which doors and windows one lines up with, and which gaps are equal."""
    a, d = layout.start((placed.wall, 0)), layout.direction((placed.wall, 0))
    wall = layout.plan.walls[placed.wall]
    tick = context.scene.house_builder_wall.text_size / 2
    middle = (placed.z0 + placed.z1) / 2
    top = wall.height + LIFT
    above = _from_above(context, matrix)
    lines = []
    for away in (wall.thickness / 2 + LIFT, -wall.thickness / 2 - LIFT):
        def at(u, z, out=0.0):
            shift = away + math.copysign(out, away)
            return matrix @ Vector((a[0] + d[0] * u - d[1] * shift,
                                    a[1] + d[1] * u + d[0] * shift, z))

        for mark in marks:
            if mark.line is not None:
                low, high = min(placed.z0, mark.rise[0]), max(placed.z1, mark.rise[1])
                lines += [at(mark.line, low), at(mark.line, high)]
                for z in (*mark.rise, placed.z0, placed.z1):
                    lines += [at(mark.line - tick, z), at(mark.line + tick, z)]
                if above:  # The line is only a dot.
                    lines += [at(mark.line, top), at(mark.line, top, 4 * tick)]
            for start, end in mark.gaps:
                z, out = (top, tick) if above else (middle, 0.0)
                lines += [at(start, z, out), at(end, z, out)]
                for u in (start, end):
                    lines += ([at(u, z), at(u, z, 2 * tick)] if above
                              else [at(u, z - tick), at(u, z + tick)])
    draw_lines(lines, ALIGNED, 2.5, through=0.6)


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
        defaults, matrix = settings.read(), obj.matrix_world
        key = (plan_key(obj, defaults), repr(matrix), settings.text_size, is_imperial(context),
               screen_right(matrix))
        if key[0] is None or _cache.get(obj.name, (None,))[0] != key:
            try:
                lines = plan_lines(Layout(read_plan(obj, defaults)), key[2], key[3], key[4])
            except ValueError:  # A wall that is too short, in the middle of an edit.
                lines = []
            _cache[obj.name] = (key, line_batch(lift(matrix, lines)) if lines else None)
        if _cache[obj.name][1]:
            draw_batch(_cache[obj.name][1], COLOR)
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
