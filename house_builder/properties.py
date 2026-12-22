"""Turns settings dataclasses into Blender properties and back."""

from __future__ import annotations

from dataclasses import fields

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty

from .looks import KIND_KEY, name_for


def blender_property(f, update=None, default=None, items=None):
    meta = f.metadata
    options = {"name": meta["label"], "description": meta["description"],
               "default": f.default if default is None else default}
    if update:
        options["update"] = update
    if meta["material"]:
        del options["default"]
        kind = meta["material"]
        return PointerProperty(type=bpy.types.Material, **options,
                               poll=lambda _self, m: m.get(KIND_KEY, kind) == kind)
    if meta["items"]:
        return EnumProperty(items=items or meta["items"], **options)
    if isinstance(f.default, bool):
        return BoolProperty(**options)
    options.update(min=meta["min"], max=meta["max"])
    if isinstance(f.default, int):
        return IntProperty(**options)
    return FloatProperty(unit=meta["unit"], **options)


def plain(value):
    """A property's value as the dataclasses have it, without single-precision noise."""
    if value is None or isinstance(value, bpy.types.Material):
        return name_for(value)
    return round(value, 5) if isinstance(value, float) else value


def read_params(cls, source):
    """Copy a property group into its dataclass."""
    return cls(**{f.name: plain(getattr(source, f.name)) for f in fields(cls)})


def assign(group, name: str, value) -> None:
    """Set a property to a value from a dataclass. Materials go by their names there."""
    if group.bl_rna.properties[name].type == "POINTER" and isinstance(value, str):
        value = bpy.data.materials.get(value) if value else None
    setattr(group, name, value)


def write_params(group, params, skip=()) -> None:
    for f in fields(params):
        if f.name not in skip:
            assign(group, f.name, getattr(params, f.name))
