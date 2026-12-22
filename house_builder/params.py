"""How a setting is described once, for the panel and for the code. No ``bpy``."""

from __future__ import annotations

from dataclasses import field


def setting(default, label, description, low=None, high=None, unit="LENGTH", items=None):
    return field(
        default=default,
        metadata={
            "label": label,
            "description": description,
            "min": low,
            "max": high,
            "unit": unit,
            "items": items,
        },
    )
