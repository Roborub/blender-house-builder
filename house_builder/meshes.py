"""Creates Blender meshes and materials from generated geometry."""

from __future__ import annotations

from array import array
from hashlib import blake2b
from itertools import chain

import bpy

from .looks import find
from .materials import LOOKS, kind_of
from .meshdata import MeshData

ROLE_KEY = "house_builder_role"
MADE_KEY = "house_builder_made"  # What the current mesh was made from.
SHAPE_KEY = "house_builder_shape"  # What it looked like then.
SMOOTH_ANGLE = 0.6  # Radians.
_ORDER = list(LOOKS)


def with_role(collection, prefix: str) -> list[bpy.types.Object]:
    """Generated objects whose role starts with ``prefix``, in order."""
    found = [o for o in collection.objects if str(o.get(ROLE_KEY, "")).startswith(prefix)]
    return sorted(found, key=lambda o: (o[ROLE_KEY], o.name))


def new_mesh(name, data: MeshData):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(data.vertices, [], data.faces)
    mesh.update()
    return mesh


def fingerprint(data: MeshData, *settings) -> str:
    """Tells whether a mesh would come out the same as before."""
    made = blake2b(digest_size=12)
    made.update(array("d", chain.from_iterable(data.vertices)).tobytes())
    made.update(array("i", chain.from_iterable(data.faces)).tobytes())
    made.update(array("i", map(len, data.faces)).tobytes())
    made.update(array("i", data.islands).tobytes())
    made.update(repr((data.materials, data.rooms, data._shifts, settings)).encode())
    return made.hexdigest()


def is_current(obj, key: str, data: MeshData, uvs: bool = True) -> bool:
    """Whether an object still has the mesh that ``remember`` was told about.

    Making meshes takes most of the time of a rebuild, and most parts stay the same.
    """
    if obj is None or obj.get(MADE_KEY) not in ((f"{key} uv",) if uvs else (key, f"{key} uv")):
        return False
    mesh = obj.data
    if obj.get(SHAPE_KEY) != _shape(mesh):  # Edited by hand.
        return False
    return [m for m in mesh.materials] == [find(m) for m in _used(data)]


def remember(obj, key: str, uvs: bool = True) -> None:
    obj[MADE_KEY] = f"{key} uv" if uvs else key
    obj[SHAPE_KEY] = _shape(obj.data)


def _shape(mesh) -> str:
    places = array("f", bytes(12 * len(mesh.vertices)))
    mesh.vertices.foreach_get("co", places)
    counts = len(mesh.vertices), len(mesh.edges), len(mesh.polygons), len(mesh.uv_layers)
    return blake2b(places.tobytes() + repr(counts).encode(), digest_size=12).hexdigest()


def _used(data: MeshData) -> list[str]:
    return sorted(set(data.materials), key=lambda m: (_ORDER.index(kind_of(m)), m))


def remove(obj) -> None:
    """Delete an object and its mesh."""
    mesh = obj.data
    bpy.data.objects.remove(obj)
    if mesh and mesh.users == 0:
        bpy.data.meshes.remove(mesh)


def swap_mesh(obj, mesh) -> None:
    """Replace an object's mesh. The new one takes over the old one's name."""
    old = obj.data
    obj.data = mesh
    if old.users == 0:
        name = old.name
        bpy.data.meshes.remove(old)
        mesh.name = name


def smooth(mesh, angle: float = SMOOTH_ANGLE) -> None:
    """Round off curves, but keep real corners sharp."""
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    mesh.set_sharp_from_angle(angle=angle)


def add_surface(mesh, data: MeshData, texture_size: float, uvs: bool = True):
    """Give a mesh its materials and UV maps. Previews can do without ``uvs``."""
    if not data.faces:
        return
    used = _used(data)
    for material in used:
        mesh.materials.append(find(material))
    mesh.polygons.foreach_set("material_index", [used.index(m) for m in data.materials])
    flats = data.flats() if uvs else None
    maps = () if not uvs else (
        ("UVMap", data.tiling_uvs(texture_size, flats)),
        ("Lightmap", data.lightmap_uvs(flats)),
    )
    for name, corners in maps:
        layer = mesh.uv_layers.new(name=name)
        layer.data.foreach_set("uv", [c for face in corners for uv in face for c in uv])
    if maps:
        mesh.uv_layers.active_index = 0
    mesh.update()
