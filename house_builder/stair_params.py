"""Every setting of a staircase. No ``bpy``."""

from __future__ import annotations

from dataclasses import dataclass

from .materials import FLOOR, PLASTER, TRIM
from .params import material_setting, setting

SHAPES = (
    ("STRAIGHT", "Straight", "One flight"),
    ("L", "L-Shaped", "Two flights with a square landing at the corner"),
    ("U", "U-Shaped", "Two flights side by side, with a landing at the turn"),
    ("SPIRAL", "Spiral", "Wedges around a pole"),
)
BUILDS = (
    ("SOLID", "Closed", "Solid down to the floor"),
    ("OPEN", "Open", "Boards on beams, or on the pole of a spiral"),
    ("FLOATING", "Floating", "Thick boards without beams"),
)
RAILINGS = (
    ("NONE", "None", "No railing"),
    ("BALUSTERS", "Balusters", "A handrail on thin posts"),
    ("GLASS", "Glass", "A handrail above glass panels"),
    ("SOLID", "Solid", "A low wall with a handrail on top"),
)


@dataclass(frozen=True)
class StairParams:
    """Lengths are metres. The height comes from the storey."""

    shape: str = setting("STRAIGHT", "Shape", "How the stairs turn", unit="NONE", items=SHAPES)
    turn_left: bool = setting(False, "Turn Left", "Turn the other way", unit="NONE")
    width: float = setting(1.0, "Width", "Width of the steps", 0.5, 4.0)
    tread: float = setting(0.26, "Step Depth", "How deep each step is", 0.15, 0.6)
    riser: float = setting(
        0.19, "Step Height", "The highest that a step may be. The number of steps follows from it",
        0.1, 0.3,
    )
    build: str = setting("SOLID", "Build", "What carries the steps", unit="NONE", items=BUILDS)
    railing: str = setting(
        "BALUSTERS", "Railing", "What keeps people from falling off", unit="NONE", items=RAILINGS
    )
    railing_left: bool = setting(True, "Left", "Railing on the left, going up", unit="NONE")
    railing_right: bool = setting(True, "Right", "Railing on the right, going up", unit="NONE")
    railing_top: bool = setting(
        True, "Around Opening", "Railing on the floor above, around the opening", unit="NONE"
    )
    railing_height: float = setting(0.95, "Railing Height", "Height of the handrail", 0.4, 1.5)
    headroom: float = setting(
        2.0, "Headroom", "Free height above the steps. More makes the opening longer", 1.5, 3.0
    )
    step_material: str = material_setting(FLOOR, "Steps")
    side_material: str = material_setting(PLASTER, "Sides")
    trim_material: str = material_setting(TRIM, "Trim")
