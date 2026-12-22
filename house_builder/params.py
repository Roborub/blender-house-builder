"""How a setting is described once, for the panel and for the code. No ``bpy``."""

from __future__ import annotations

from dataclasses import field


def setting(default, label, description, low=None, high=None, unit="LENGTH", items=None,
            material=None):
    return field(
        default=default,
        metadata={
            "label": label,
            "description": description,
            "min": low,
            "max": high,
            "unit": unit,
            "items": items,
            "material": material,
        },
    )


def material_setting(kind, label, description="Material. Press + to add another one"):
    """The name of a material of one kind. Empty means the first one."""
    return setting("", label, description, unit="NONE", material=kind)
