"""The Blender materials of each kind. All buildings share them.

The first of a kind is homebuilder_Wall_1, homebuilder_Floor_1 and so on. The prefix tells them
apart from the other materials in a file. The user can rename the rest, so they are recognised
by a mark and not by their names.
"""

from __future__ import annotations

import bpy
from bpy.app.handlers import persistent

from .materials import LOOKS, OLD_NAMES, kind_of, name_of

KIND_KEY = "house_builder_kind"
FIRST_KEY = "house_builder_first"
PREFIX = "homebuilder_"


def of_kind(kind: str) -> list[bpy.types.Material]:
    return [m for m in bpy.data.materials if m.get(KIND_KEY) == kind]


def first(kind: str) -> bpy.types.Material:
    """The material that everything of a kind has until another one is chosen."""
    found = next((m for m in of_kind(kind) if m.get(FIRST_KEY)), None)
    if found:
        return found
    name = f"{PREFIX}{kind}_1"
    old = next((old for old, k in OLD_NAMES.items() if k == kind), "")
    material = bpy.data.materials.get(name) or bpy.data.materials.get(old)
    if material is None:
        material = _new(name, *LOOKS[kind])
    material.name = name
    material[KIND_KEY], material[FIRST_KEY] = kind, True
    return material


def add(kind: str) -> bpy.types.Material:
    """Another material of a kind: homebuilder_Wall_2 after homebuilder_Wall_1."""
    first(kind)
    number = 2
    while f"{PREFIX}{kind}_{number}" in bpy.data.materials:
        number += 1
    color, roughness, opacity = LOOKS[kind]
    # A bit different, to tell them apart until the user changes the colour.
    share = (0.55, 1.25, 0.8, 1.5)[number % 4]
    tint = ((1.1, 1.0, 0.85), (0.85, 1.0, 1.15), (0.9, 1.1, 0.9))[number % 3]
    color = tuple(min(0.95, c * share * t) for c, t in zip(color, tint))
    material = _new(f"{PREFIX}{kind}_{number}", color, roughness, opacity)
    material[KIND_KEY] = kind
    return material


def find(choice: str) -> bpy.types.Material:
    """The material of a face, by its kind or by its kind and name."""
    name = name_of(choice)
    return (name and bpy.data.materials.get(name)) or first(kind_of(choice))


def name_for(material) -> str:
    """What settings call a material. The first of a kind has no name there."""
    return "" if material is None or material.get(FIRST_KEY) else material.name


def get_short_name(material) -> str:
    return material.name.removeprefix(PREFIX)


def set_short_name(material, name: str) -> None:
    name = name.strip().removeprefix(PREFIX)
    if name:
        material.name = PREFIX + name


@persistent
def add_prefixes(*_args) -> None:
    """For materials from version 0.8.0, and those renamed in Blender's own lists."""
    for material in list(bpy.data.materials):
        if (material.get(KIND_KEY) and not material.library
                and not material.name.startswith(PREFIX)):
            set_short_name(material, material.name)


def shader_of(material):
    tree = material.node_tree
    return tree and next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def _new(name, color, roughness, opacity):
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, opacity)
    if not material.node_tree:  # Always on from Blender 5.0.
        material.use_nodes = True
    shader = shader_of(material)
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = roughness
    if opacity < 1:
        shader.inputs["Alpha"].default_value = opacity
        material.surface_render_method = "BLENDED"
    return material


def get_color(material):
    return material.diffuse_color[:3]


def set_color(material, color) -> None:
    """For the viewport and for renders."""
    material.diffuse_color = (*color, material.diffuse_color[3])
    shader = shader_of(material)
    if shader:
        shader.inputs["Base Color"].default_value = (*color, 1.0)
