"""Splits the parts of a storey into objects for each room, for the export."""

from __future__ import annotations

from contextlib import contextmanager

import bmesh
import bpy

from .drawn import PART_KEY, ROOM, plan_object
from .meshes import remove

ROOM_KEY = "house_builder_room"  # The number of the room in its storey, or 0.


@contextmanager
def split_rooms(stack, parts):
    """Parts with rooms in them make way for one object per room, until this ends.

    Yields the new objects, by the part that they came from.
    """
    made: dict = {}
    try:
        for part in parts:
            pieces = _pieces(stack, part)
            if pieces:
                made[part] = pieces
        yield made
    finally:
        for pieces in made.values():
            for obj in pieces:
                remove(obj)


def _pieces(stack, part) -> list[bpy.types.Object]:
    layer = part.data.attributes.get(ROOM)
    if layer is None:
        return []
    numbers = [item.value for item in layer.data]
    storey = next(s for s in stack if part.name in s.objects)
    rooms = plan_object(storey).house_builder.rooms
    result = []
    for number in sorted(set(numbers)):
        label = f"{storey.name}_{part[PART_KEY]}"
        if number:  # The rest is in no room.
            label = f"{storey.name}_{rooms[number - 1].name}_{part[PART_KEY]}"
        obj = bpy.data.objects.new(label, _subset(part.data, numbers, number))
        obj.data.name = label
        obj[ROOM_KEY] = number
        obj.parent = part.parent
        storey.objects.link(obj)
        result.append(obj)
    return result


def _subset(mesh, numbers, number: int):
    """A mesh with only the faces of one room, and only the materials that those use."""
    result = mesh.copy()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.delete(bm, geom=[f for f, n in zip(bm.faces, numbers) if n != number],
                     context="FACES")
    used = sorted({f.material_index for f in bm.faces})
    for face in bm.faces:
        face.material_index = used.index(face.material_index)
    layer = bm.loops.layers.uv.get("Lightmap")
    if layer:  # The room fills its lightmap.
        corners = [loop[layer] for face in bm.faces for loop in face.loops]
        low = [min(c.uv[i] for c in corners) for i in (0, 1)]
        size = max(max(c.uv[i] for c in corners) - low[i] for i in (0, 1)) or 1.0
        for corner in corners:
            corner.uv = [(corner.uv[i] - low[i]) / size for i in (0, 1)]
    result.materials.clear()
    for i in used:
        result.materials.append(mesh.materials[i])
    bm.to_mesh(result)
    bm.free()
    return result
