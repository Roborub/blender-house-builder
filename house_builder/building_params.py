"""Settings of a drawn building. No ``bpy``.

The Blender panel builds its options from these classes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .materials import CEILING, FLOOR, PILLAR, PLASTER, ROOF, TRIM, WALL
from .params import material_setting, setting

NONE = ("NONE", "None", "Leave it out")
ROOFS = (
    NONE,
    ("FLAT", "Flat", "A flat slab"),
    ("HIP", "Hip", "Slopes up from every wall"),
    ("GABLE", "Gable", "Slopes up from the long walls, with upright ends"),
)
BASE_TRIMS = (
    NONE,
    ("QUARTER_ROUND", "Quarter Round", "A rounded strip in the corner of floor and wall"),
    ("BASEBOARD", "Baseboard", "A flat board with a slanted top"),
    ("BOTH", "Baseboard + Quarter Round", "A baseboard with a quarter round in front"),
)
MIDDLE_TRIMS = (
    NONE,
    ("HALF_ROUND", "Half Round", "A rounded strip"),
    ("CHAIR_RAIL", "Chair Rail", "A stepped moulding"),
)
CROWN_TRIMS = (
    NONE,
    ("COVE", "Cove", "A hollow curve from wall to ceiling"),
    ("CLASSIC", "Classic", "An S-shaped crown moulding"),
)
SUPPORTS = (
    ("NONE", "Free Standing", "Nothing underneath. The floor carries itself"),
    ("PILLARS", "Pillars", "Round pillars along the outer edges"),
    ("POSTS", "Posts", "Square posts along the outer edges"),
    ("ARCHES", "Arches", "Square pillars with round arches between them"),
    ("BRACKETS", "Brackets Under", "Slanted braces on the wall below"),
    ("CORBELS", "Corbels", "Curved blocks on the wall below"),
    ("BEAMS", "Beams", "Beams that stick out of the wall below"),
    ("SOLID", "Solid Base", "Closed walls down to the ground"),
)


@dataclass(frozen=True)
class WallSettings:
    """What the wall tool gives each new wall."""

    wall_height: float = setting(2.7, "Height", "Height of the wall above the floor", 0.1, 10.0)
    wall_thickness: float = setting(0.15, "Width", "Thickness of the wall", 0.02, 1.0)


@dataclass(frozen=True)
class BuildingParams:
    """Everything about a building except its walls. Lengths are metres.

    Each room has its own values for the settings in ``ROOM_SETTINGS``.
    """

    floor: bool = setting(True, "Floor", "Add a floor to every room", unit="NONE")
    floor_thickness: float = setting(
        0.15, "Thickness", "How far the outside walls reach below the floor", 0.0, 1.5
    )
    ceiling: bool = setting(True, "Ceiling", "Add a ceiling to every room", unit="NONE")
    vaulted: bool = setting(
        False, "Follow Roof", "The ceiling follows the slopes of the roof", unit="NONE"
    )
    flat_ceiling: bool = setting(
        False, "Flat Ceiling", "Where the roof was shaped by hand, the ceiling is level from a "
        "height on, with an attic above it", unit="NONE"
    )
    ceiling_height: float = setting(
        2.7, "Ceiling Height", "Height of the flat ceiling. It follows the roof where that is lower",
        0.5, 20.0
    )
    roof: str = setting("HIP", "Roof", "Shape of the roof", unit="NONE", items=ROOFS)
    roof_pitch: float = setting(30.0, "Pitch", "Roof slope in degrees", 5.0, 60.0, "NONE")
    roof_overhang: float = setting(
        0.3, "Overhang", "How far the roof extends past the walls", 0.0, 1.5
    )
    roof_thickness: float = setting(0.2, "Edge", "Height of the roof's edge", 0.02, 1.0)
    curve_steps: int = setting(
        12, "Curve Steps", "Flat pieces in a quarter turn of a curved wall", 2, 48, "NONE"
    )
    base_trim: str = setting(
        "QUARTER_ROUND", "Floor Trim", "Trim where wall meets floor", unit="NONE", items=BASE_TRIMS
    )
    base_size: float = setting(0.05, "Size", "Height of the floor trim", 0.01, 0.4)
    middle_trim: str = setting(
        "HALF_ROUND", "Middle Trim", "Trim along the middle of the wall", unit="NONE",
        items=MIDDLE_TRIMS,
    )
    middle_size: float = setting(0.06, "Size", "Height of the middle trim", 0.01, 0.3)
    middle_height: float = setting(
        0.9, "Position", "Height of the middle trim above the floor", 0.1, 9.0
    )
    crown_trim: str = setting(
        "CLASSIC", "Ceiling Trim", "Crown moulding where wall meets ceiling", unit="NONE",
        items=CROWN_TRIMS,
    )
    crown_size: float = setting(0.1, "Size", "Height of the crown", 0.02, 0.4)
    support: str = setting(
        "NONE", "Support", "What carries the parts of a room with no room below", unit="NONE",
        items=SUPPORTS,
    )
    support_size: float = setting(0.3, "Size", "Width of the supports", 0.05, 1.5)
    support_spacing: float = setting(
        2.5, "Spacing", "The most that supports are apart from each other", 0.3, 10.0
    )
    wall_material: str = material_setting(PLASTER, "Walls")
    floor_material: str = material_setting(FLOOR, "Floor")
    ceiling_material: str = material_setting(CEILING, "Ceiling")
    trim_material: str = material_setting(TRIM, "Trim")
    roof_material: str = material_setting(ROOF, "Roof")
    pillar_material: str = material_setting(PILLAR, "Supports")
    outside_material: str = material_setting(WALL, "Outside Walls")
    texture_size: float = setting(
        2.0, "Texture Size", "Metres covered by one repeat of a tiling texture", 0.25, 10.0
    )


ROOM_SETTINGS = (
    "floor", "ceiling", "vaulted", "flat_ceiling", "ceiling_height", "roof",
    "roof_pitch", "roof_overhang", "roof_thickness", "base_trim",
    "base_size", "middle_trim", "middle_size", "middle_height", "crown_trim", "crown_size",
    "support", "support_size", "support_spacing", "wall_material", "floor_material",
    "ceiling_material", "trim_material", "roof_material", "pillar_material",
)
