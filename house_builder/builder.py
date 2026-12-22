"""Creates Blender objects from generated meshes."""

from __future__ import annotations

import bpy

from . import building, geometry
from .meshdata import MeshData
from .params import HouseParams

PARAMS_KEY = "house_builder_params"
ROLE_KEY = "house_builder_role"

# Base colour, roughness.
LOOKS = {
    geometry.WALL: ((0.72, 0.62, 0.46), 0.9),
    geometry.ROOF: ((0.25, 0.07, 0.05), 0.8),
    geometry.TRIM: ((0.8, 0.79, 0.75), 0.6),
    geometry.GLASS: ((0.03, 0.05, 0.07), 0.1),
    geometry.DOOR: ((0.06, 0.16, 0.18), 0.5),
    geometry.STONE: ((0.27, 0.26, 0.25), 0.95),
    building.PLASTER: ((0.62, 0.66, 0.62), 0.9),
    building.FLOOR: ((0.3, 0.16, 0.08), 0.5),
    building.CEILING: ((0.85, 0.85, 0.83), 0.95),
}


def build_house(params: HouseParams, name: str = "House", location=(0.0, 0.0, 0.0)):
    """Build every LOD and the collision meshes in a new collection, and return it."""
    # Build all geometry first, so bad parameters leave the scene untouched.
    lods = [geometry.build_lod(params, i) for i in range(geometry.LOD_COUNT)]
    hulls = geometry.build_collision(params)

    collection = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(collection)
    collection[PARAMS_KEY] = params.to_json()
    name = collection.name  # Blender adds .001 if the name was taken.

    for i, data in enumerate(lods):
        obj = _object(collection, f"{name}_LOD{i}", f"LOD{i}", data, location)
        add_surface(obj.data, data, params.texture_size)
        obj.hide_viewport = obj.hide_render = i > 0
    for i, data in enumerate(hulls):
        obj = _object(collection, f"{name}_Collision_{i:02d}", "COLLISION", data, location)
        obj.display_type = "WIRE"
        obj.hide_viewport = obj.hide_render = True
    return collection


def find_house(obj) -> bpy.types.Collection | None:
    """The generated house that an object belongs to."""
    if obj is None:
        return None
    return next((c for c in obj.users_collection if PARAMS_KEY in c), None)


def house_params(collection) -> HouseParams:
    return HouseParams.from_json(collection[PARAMS_KEY])


def house_objects(collection, prefix: str) -> list[bpy.types.Object]:
    """Objects whose role starts with ``LOD``, ``PART`` or ``COLLISION``, in order."""
    found = [o for o in collection.objects if str(o.get(ROLE_KEY, "")).startswith(prefix)]
    return sorted(found, key=lambda o: (o[ROLE_KEY], o.name))


def rebuild_house(collection, params: HouseParams):
    """Replace a house's generated objects, keeping its name and transform.

    Anything else the user put in the collection stays.
    """
    params.validate()
    lod0 = house_objects(collection, "LOD0")
    # Blender only refreshes matrix_world on a depsgraph update, so copy the inputs.
    place = None
    if lod0:
        place = (lod0[0].parent, lod0[0].matrix_parent_inverse.copy(), lod0[0].matrix_basis.copy())
    name = collection.name
    fresh = build_house(params, name + "_new")

    for obj in house_objects(collection, "LOD") + house_objects(collection, "COLLISION"):
        mesh = obj.data
        bpy.data.objects.remove(obj)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    for obj in list(fresh.objects):
        fresh.objects.unlink(obj)
        collection.objects.link(obj)
        obj.name = obj.data.name = obj.name.replace(name + "_new", name, 1)
        if place:
            obj.parent, obj.matrix_parent_inverse, obj.matrix_basis = place
    bpy.data.collections.remove(fresh)
    collection[PARAMS_KEY] = params.to_json()
    return collection


def new_mesh(name, data: MeshData):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(data.vertices, [], data.faces)
    mesh.update()
    return mesh


def _object(collection, name, role, data: MeshData, location):
    obj = bpy.data.objects.new(name, new_mesh(name, data))
    obj[ROLE_KEY] = role
    obj.location = location
    collection.objects.link(obj)
    return obj


def add_surface(mesh, data: MeshData, texture_size: float):
    used = [m for m in LOOKS if m in data.materials]
    for material in used:
        mesh.materials.append(_material(material))
    mesh.polygons.foreach_set("material_index", [used.index(m) for m in data.materials])
    for name, uvs in (
        ("UVMap", data.tiling_uvs(texture_size)),
        ("Lightmap", data.lightmap_uvs()),
    ):
        layer = mesh.uv_layers.new(name=name)
        layer.data.foreach_set("uv", [c for face in uvs for uv in face for c in uv])
    mesh.uv_layers.active_index = 0
    mesh.update()


def _material(kind: str):
    """Materials are shared by all houses, so editing one restyles every house."""
    name = f"M_House_{kind}"
    material = bpy.data.materials.get(name)
    if material:
        return material
    color, roughness = LOOKS[kind]
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, 1.0)
    if not material.node_tree:  # Always on from Blender 5.0.
        material.use_nodes = True
    shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = roughness
    return material
