"""Sorts the faces of a building into objects that each have one kind of material. No ``bpy``.

With only the first material of every kind, no object needs more than one.
"""

from __future__ import annotations

from .materials import CEILING, FLOOR, METAL, PLASTER, ROOF, STRIP, TRIM, WALL, kind_of
from .meshdata import MeshData

OBJECTS = (
    "Walls", "ExteriorWalls", "Floor", "Ceiling", "Roof", "RoofTrim", "Gables", "Dormers", "Trim",
    "ExteriorTrim", "Supports", "Foundation", "Steps", "Siding", "Gutters", "GableStrips",
    "Railings",
)
ON_ROOF = ("Ceiling", "Roof", "RoofTrim", "Gables", "Dormers", "Gutters",
           "GableStrips")  # Hides the rooms.

# Where the faces of a part go, by their kind of material. The others stay.
_MOVES = {
    "Walls": {WALL: "ExteriorWalls", FLOOR: "Floor", PLASTER: "Walls"},
    "Floor": {TRIM: "ExteriorTrim", FLOOR: "Floor"},
    "Ceiling": {CEILING: "Ceiling", PLASTER: "Walls"},
    "Roof": {TRIM: "RoofTrim", WALL: "Gables", ROOF: "Roof"},
    "Dormers": {TRIM: "RoofTrim", ROOF: "Roof", WALL: "Dormers"},
    "Supports": {WALL: "ExteriorWalls"},
    "Foundation": {TRIM: "ExteriorTrim"},
    "Siding": {TRIM: "ExteriorTrim"},
    "Eaves": {TRIM: "RoofTrim", ROOF: "Roof", METAL: "Gutters", WALL: "Gables",
              STRIP: "GableStrips"},
}


def merge(parts: dict[str, MeshData], more: dict[str, MeshData]) -> None:
    """Add the meshes of a porch to those of its storey."""
    for name, mesh in more.items():
        parts.setdefault(name, MeshData()).take(mesh, [True] * len(mesh.faces))


def divide(parts: dict[str, MeshData]) -> dict[str, MeshData]:
    """The meshes of the objects, from those that build_parts makes."""
    result = {name: MeshData() for name in OBJECTS}
    for name, mesh in parts.items():
        kinds = [kind_of(m) for m in mesh.materials]
        moves = _MOVES.get(name, {})
        for kind in dict.fromkeys(kinds):
            result[moves.get(kind, name)].take(mesh, [k == kind for k in kinds])
    return {name: mesh for name, mesh in result.items() if mesh.faces}


def hull_object(part: str, names) -> str:
    """The object that a piece of collision belongs to."""
    if part not in names and part in {"Walls", "Supports"}:
        return "ExteriorWalls" if "ExteriorWalls" in names else "Walls"
    if part not in names and part in {"Roof", "Ceiling", "Dormers"}:
        return next((n for n in ("Roof", "Gables", "Ceiling", "Walls") if n in names), part)
    return part
