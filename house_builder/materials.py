"""The kinds of materials that buildings use. No ``bpy``.

Every kind starts with one material, such as Wall_1, and more can be added. A face has
either a kind, for its first material, or a choice: a kind with the name of a material.
"""

from __future__ import annotations

from dataclasses import fields

WALL, PLASTER, FLOOR, CEILING, ROOF = "ExteriorWall", "Wall", "Floor", "Ceiling", "Roof"
TRIM, DOOR, WINDOW, GLASS, METAL = "Trim", "Door", "Window", "Glass", "Metal"
PILLAR, FOUNDATION, DECK, STEPS = "Pillar", "Foundation", "Deck", "Steps"
FIREPLACE, CHIMNEY, SOOT, SHUTTER = "Fireplace", "Chimney", "Soot", "Shutter"
STRIP = "GableStrip"

# Base colour, roughness, opacity.
LOOKS = {
    WALL: ((0.72, 0.62, 0.46), 0.9, 1.0),
    PLASTER: ((0.62, 0.66, 0.62), 0.9, 1.0),
    FLOOR: ((0.3, 0.16, 0.08), 0.5, 1.0),
    CEILING: ((0.85, 0.85, 0.83), 0.95, 1.0),
    ROOF: ((0.25, 0.07, 0.05), 0.8, 1.0),
    TRIM: ((0.8, 0.79, 0.75), 0.6, 1.0),
    DOOR: ((0.3, 0.13, 0.05), 0.5, 1.0),
    WINDOW: ((0.75, 0.75, 0.73), 0.5, 1.0),
    SHUTTER: ((0.09, 0.16, 0.2), 0.6, 1.0),
    GLASS: ((0.35, 0.55, 0.65), 0.05, 0.3),
    METAL: ((0.35, 0.3, 0.2), 0.3, 1.0),
    STRIP: ((0.03, 0.032, 0.036), 0.4, 1.0),
    PILLAR: ((0.78, 0.77, 0.73), 0.6, 1.0),
    FOUNDATION: ((0.42, 0.41, 0.39), 0.9, 1.0),
    DECK: ((0.34, 0.24, 0.16), 0.8, 1.0),
    STEPS: ((0.45, 0.44, 0.42), 0.9, 1.0),
    FIREPLACE: ((0.36, 0.12, 0.08), 0.9, 1.0),
    CHIMNEY: ((0.33, 0.12, 0.08), 0.9, 1.0),
    SOOT: ((0.02, 0.018, 0.016), 1.0, 1.0),
}
OLD_NAMES = {  # Up to version 0.7 all names began with M_House_.
    f"M_House_{old}": kind
    for old, kind in (("Wall", WALL), ("Plaster", PLASTER), *(
        (k, k) for k in (FLOOR, CEILING, ROOF, TRIM, DOOR, WINDOW, GLASS, METAL)))
}


def choice(kind: str, name: str) -> str:
    """What a face gets for a chosen material. Without a name, the first of its kind."""
    return f"{kind}/{name}" if name else kind


def in_room(material: str, room: int) -> str:
    """Tells a mesh which room a face belongs to, together with its material."""
    return f"{material}\n{room}"


def kind_of(material: str) -> str:
    return material.split("/", 1)[0]


def name_of(material: str) -> str:
    return material.split("/", 1)[1] if "/" in material else ""


def choices(params) -> dict[str, str]:
    """The materials that a settings object chooses, by kind."""
    return {
        f.metadata["material"]: choice(f.metadata["material"], getattr(params, f.name))
        for f in fields(params) if f.metadata.get("material")
    }
