"""Turns settings dataclasses into Blender properties and back."""

from __future__ import annotations

from dataclasses import fields

from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty


def blender_property(f, update=None, default=None, items=None):
    meta = f.metadata
    options = {"name": meta["label"], "description": meta["description"],
               "default": f.default if default is None else default}
    if update:
        options["update"] = update
    if meta["items"]:
        return EnumProperty(items=items or meta["items"], **options)
    if isinstance(f.default, bool):
        return BoolProperty(**options)
    options.update(min=meta["min"], max=meta["max"])
    if isinstance(f.default, int):
        return IntProperty(**options)
    return FloatProperty(unit=meta["unit"], **options)


def read_params(cls, source):
    """Copy a property group into its dataclass, without single-precision noise."""
    values = {f.name: getattr(source, f.name) for f in fields(cls)}
    return cls(**{k: round(v, 5) if isinstance(v, float) else v for k, v in values.items()})
