"""Creates Blender meshes and materials from generated geometry."""

from __future__ import annotations

import bpy

from .materials import LOOKS
from .meshdata import MeshData

ROLE_KEY = "house_builder_role"
SMOOTH_ANGLE = 0.6  # Radians.


def with_role(collection, prefix: str) -> list[bpy.types.Object]:
    """Generated objects whose role starts with ``prefix``, in order."""
    found = [o for o in collection.objects if str(o.get(ROLE_KEY, "")).startswith(prefix)]
    return sorted(found, key=lambda o: (o[ROLE_KEY], o.name))


def new_mesh(name, data: MeshData):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(data.vertices, [], data.faces)
    mesh.update()
    return mesh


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
    used = [m for m in LOOKS if m in data.materials]
    for material in used:
        mesh.materials.append(_material(material))
    mesh.polygons.foreach_set("material_index", [used.index(m) for m in data.materials])
    maps = () if not uvs else (
        ("UVMap", data.tiling_uvs(texture_size)),
        ("Lightmap", data.lightmap_uvs()),
    )
    for name, corners in maps:
        layer = mesh.uv_layers.new(name=name)
        layer.data.foreach_set("uv", [c for face in corners for uv in face for c in uv])
    if maps:
        mesh.uv_layers.active_index = 0
    mesh.update()


def _material(kind: str):
    """Materials are shared by all buildings, so editing one restyles them all."""
    name = f"M_House_{kind}"
    material = bpy.data.materials.get(name)
    if material:
        return material
    color, roughness, opacity = LOOKS[kind]
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, opacity)
    if not material.node_tree:  # Always on from Blender 5.0.
        material.use_nodes = True
    shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = roughness
    if opacity < 1:
        shader.inputs["Alpha"].default_value = opacity
        material.surface_render_method = "BLENDED"
    return material
