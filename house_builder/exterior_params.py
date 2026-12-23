"""Settings of everything on the outside of a building. No ``bpy``."""

from __future__ import annotations

from dataclasses import dataclass

from .materials import (
    CHIMNEY, DECK, FIREPLACE, FOUNDATION, GLASS, METAL, PILLAR, ROOF, STEPS, STRIP, TRIM,
    WINDOW,
)
from .opening_params import DESIGNS
from .params import material_setting, setting
from .stair_params import RAILINGS

FOUNDATIONS = (
    ("NONE", "None", "The walls stand on the ground"),
    ("SOLID", "Solid", "A closed base under all walls"),
    ("PIERS", "Piers", "Short pillars with open space between them"),
)
SIDINGS = (
    ("NONE", "Plain", "Smooth walls"),
    ("LAP", "Lap Siding", "Slanted boards that overlap"),
    ("SHIPLAP", "Shiplap", "Flat boards with a groove between them"),
    ("BATTENS", "Board and Batten", "Flat walls with upright strips"),
    ("LOGS", "Logs", "Rounded logs on top of each other"),
)
EAVES = (
    ("BOXED", "Plain", "A flat underside"),
    ("RAFTERS", "Rafter Tails", "The ends of the rafters show"),
    ("BRACKETS", "Brackets", "Curved brackets on the wall"),
    ("CORNICE", "Cornice", "A moulding along the wall"),
    ("DENTILS", "Dentils", "A moulding with a row of small blocks"),
)
BASES = (
    ("SOLID", "Solid", "Closed down to the ground, like the foundation"),
    ("OPEN", "Open", "On short posts"),
)
POSTS = (
    ("SQUARE", "Square", "Square posts"),
    ("ROUND", "Round", "Round columns"),
    ("SLIM", "Slim", "Plain posts without a foot or head"),
    ("TAPERED", "Tapered", "Tapered columns on wide feet"),
)
FENCES = (
    *RAILINGS,
    ("PICKET", "Picket Fence", "Pointed boards"),
    ("RAILS", "Ranch Fence", "Boards that run along"),
    ("CROSS", "Crossed", "Crossing bars between two rails"),
)
PORCH_ROOFS = (
    ("NONE", "None", "Open to the sky"),
    ("SHED", "Shed", "Slopes away from the house"),
    ("HIP", "Hip", "Slopes to every open side"),
    ("GABLE", "Gable", "A pointed front"),
    ("FLAT", "Flat", "A flat slab"),
    ("PERGOLA", "Pergola", "Open beams"),
    ("SECTION", "Roof Section", "No roof of its own. The posts go up to a roof section above the porch"),
)
BALCONY_SUPPORTS = (
    ("NONE", "Free Standing", "Nothing underneath"),
    ("PILLARS", "Pillars", "Round pillars along the outer edges"),
    ("POSTS", "Posts", "Square posts along the outer edges"),
    ("BRACKETS", "Brackets Under", "Slanted braces on the wall below"),
    ("CORBELS", "Corbels", "Curved blocks on the wall below"),
    ("BEAMS", "Beams", "Beams that stick out of the wall below"),
)
WINDOW_DESIGNS = tuple(d[:3] for d in DESIGNS["WINDOW"])
DORMER_ROOFS = (
    ("GABLE", "Pointed", "Two slopes that meet above the middle"),
    ("SHED", "Sloped", "One slope, flatter than the main roof. Good for wide dormers"),
)
VENTS = (
    ("BOX", "Box", "A low box with a hood"),
    ("TURBINE", "Turbine", "A round vent that turns in the wind"),
    ("PIPE", "Pipe", "A plumbing pipe"),
    ("GOOSENECK", "Kitchen Hood", "A square duct that bends over"),
)
CHIMNEYS = (
    ("OUTSIDE", "Outside", "On the outside of the wall. Needs an outer wall"),
    ("INSIDE", "Inside", "Goes up through the house"),
    ("NONE", "None", "Only the fireplace"),
)
CAPS = (
    ("FLAT", "Flat", "A slab on top"),
    ("STEPPED", "Stepped", "A slab on rows of brick that stick out"),
)
MANTELS = (
    ("NONE", "None", "No shelf"),
    ("BEAM", "Beam", "A wooden shelf"),
    ("CLASSIC", "Classic", "A painted surround with a shelf"),
)


def _choice(default, label, description, items):
    return setting(default, label, description, unit="NONE", items=items)


def _switch(default, label, description):
    return setting(default, label, description, unit="NONE")


@dataclass(frozen=True)
class ExteriorParams:
    """What a whole building has on its outside. Lengths are metres."""

    foundation: str = _choice("SOLID", "Foundation", "What the house stands on", FOUNDATIONS)
    foundation_height: float = setting(
        0.45, "Height", "How high the ground floor is above the ground", 0.05, 4.0
    )
    foundation_material: str = material_setting(FOUNDATION, "Foundation")
    foundation_ledge: float = setting(
        0.04, "Ledge", "How far the foundation sticks out from the walls", 0.0, 0.5
    )
    pier_spacing: float = setting(2.0, "Spacing", "The most that piers are apart", 0.5, 6.0)
    door_steps: bool = _switch(
        True, "Steps at Doors", "Add steps to outside doors that have no porch"
    )
    trim_material: str = material_setting(TRIM, "Outside Trim")
    gutter_material: str = material_setting(METAL, "Gutters")
    siding: str = _choice("NONE", "Siding", "What covers the outside walls", SIDINGS)
    siding_size: float = setting(
        0.18, "Board Height", "Height of each board, or the space between upright strips",
        0.06, 1.2,
    )
    corner_boards: bool = _switch(True, "Corner Boards", "Upright trim on the corners")
    corner_width: float = setting(0.1, "Width", "Width of the corner boards", 0.03, 0.4)
    eaves: str = _choice("BOXED", "Eaves", "What is under the edge of the roof", EAVES)
    eaves_spacing: float = setting(0.6, "Spacing", "Space between rafters or brackets", 0.2, 3.0)
    gutters: bool = _switch(False, "Gutters", "Gutters along the lower edges of the roof")
    downspouts: bool = _switch(True, "Downspouts", "Pipes from the gutters to the ground")
    ridge_vent: bool = _switch(False, "Ridge Vent", "A vent along the top of the roof")
    gable_vent: bool = _switch(False, "Gable Vents", "A vent with slats in every gable")
    gable_strips: bool = _switch(
        True, "Metal Strips", "A narrow metal roof on the wall below every front gable"
    )
    strip_depth: float = setting(
        0.35, "Depth", "How far the metal strips stick out from the wall", 0.1, 1.0
    )
    strip_material: str = material_setting(STRIP, "Metal Strips")


@dataclass(frozen=True)
class PorchParams:
    """One porch, or a balcony on an upper floor."""

    deck_material: str = material_setting(DECK, "Floor")
    base: str = _choice("SOLID", "Base", "What is under the porch", BASES)
    base_material: str = material_setting(FOUNDATION, "Base")
    support: str = _choice("BRACKETS", "Support", "What carries the balcony", BALCONY_SUPPORTS)
    railing: str = _choice("BALUSTERS", "Railing", "The fence along the open sides", FENCES)
    railing_height: float = setting(0.95, "Height", "Height of the railing", 0.3, 1.8)
    roof: str = _choice("SHED", "Roof", "What is above the porch", PORCH_ROOFS)
    roof_height: float = setting(2.4, "Height", "From the porch floor to the roof", 1.8, 6.0)
    roof_pitch: float = setting(
        15.0, "Pitch",
        "Roof slope in degrees. It gets flatter where it would not fit under the main roof",
        2.0, 60.0, "NONE",
    )
    roof_overhang: float = setting(0.2, "Overhang", "How far the roof reaches out", 0.0, 1.0)
    posts: str = _choice("SQUARE", "Posts", "What carries the porch roof", POSTS)
    post_size: float = setting(0.16, "Size", "Width of the posts", 0.06, 0.8)
    post_spacing: float = setting(2.4, "Spacing", "The most that posts are apart", 0.6, 8.0)
    post_material: str = material_setting(PILLAR, "Posts")
    roof_material: str = material_setting(ROOF, "Roof")
    trim_material: str = material_setting(TRIM, "Railing and Trim")


@dataclass(frozen=True)
class StepParams:
    """Steps from the ground to a porch or a door."""

    width: float = setting(1.4, "Width", "Width of the steps", 0.5, 12.0)
    tread: float = setting(0.3, "Step Depth", "How deep each step is", 0.2, 0.8)
    riser: float = setting(0.18, "Step Height", "The highest that a step may be", 0.08, 0.3)
    landing: float = setting(0.0, "Landing", "Flat part in front of the door", 0.0, 4.0)
    material: str = material_setting(STEPS, "Material")
    railing: str = _choice("NONE", "Railing", "What is on the sides", RAILINGS)
    railing_height: float = setting(0.9, "Height", "Height of the handrail", 0.4, 1.5)


@dataclass(frozen=True)
class VentParams:
    """A vent on the roof."""

    shape: str = _choice("BOX", "Type", "Kind of vent", VENTS)
    size: float = setting(0.35, "Size", "Width of the vent", 0.05, 1.5)
    height: float = setting(0.3, "Height", "How far it sticks out of the roof", 0.05, 2.0)
    material: str = material_setting(METAL, "Material")


@dataclass(frozen=True)
class DormerParams:
    """Walls with windows that stand up out of the roof."""

    roof: str = _choice("GABLE", "Roof", "Shape of its own roof", DORMER_ROOFS)
    roof_pitch: float = setting(40.0, "Pitch", "Slope of its roof in degrees", 5.0, 65.0, "NONE")
    shed_pitch: float = setting(
        12.0, "Pitch", "Slope of its roof in degrees. Always less than the main roof",
        0.0, 45.0, "NONE")
    width: float = setting(1.6, "Width", "Width of the front", 0.5, 12.0)
    height: float = setting(
        1.3, "Height", "From the roof up to the edge of its own roof. Less where the main roof ends "
        "too soon", 0.4, 4.0)
    overhang: float = setting(0.2, "Overhang", "How far its roof sticks out", 0.0, 1.0)
    windows: int = setting(1, "Windows", "Windows next to each other", 0, 8, "NONE")
    design: str = _choice("COLONIAL", "Design", "Look of the windows", WINDOW_DESIGNS)
    window_width: float = setting(
        0.8, "Window Width", "Width of each window. It gets smaller if it doesn't fit", 0.2, 4.0)
    window_height: float = setting(
        1.0, "Window Height", "Height of the windows. They get smaller if they don't fit",
        0.2, 4.0)
    window_material: str = material_setting(WINDOW, "Frame")
    glass_material: str = material_setting(GLASS, "Glass")


@dataclass(frozen=True)
class FireplaceParams:
    """A fireplace on the inside of a wall, with its chimney."""

    width: float = setting(1.6, "Width", "Width of the chimney breast", 0.6, 5.0)
    depth: float = setting(0.45, "Depth", "How far it stands into the room", 0.2, 1.5)
    material: str = material_setting(FIREPLACE, "Fireplace")
    opening_width: float = setting(0.9, "Opening Width", "Width of the fire opening", 0.3, 3.0)
    opening_height: float = setting(0.75, "Opening Height", "Height of the fire opening", 0.3, 2.0)
    hearth: float = setting(0.45, "Hearth", "Stone slab on the floor in front", 0.0, 1.5)
    mantel: str = _choice("BEAM", "Mantel", "The shelf above the fire", MANTELS)
    mantel_height: float = setting(1.25, "Mantel Height", "Height of the shelf", 0.6, 2.2)
    full_height: bool = _switch(
        True, "Up to Ceiling", "The breast goes up to the ceiling instead of ending at the shelf"
    )
    chimney: str = _choice("OUTSIDE", "Chimney", "Where the chimney is", CHIMNEYS)
    chimney_material: str = material_setting(CHIMNEY, "Chimney")
    chimney_width: float = setting(0.9, "Width", "Width of the chimney at the top", 0.3, 3.0)
    chimney_depth: float = setting(0.6, "Depth", "Depth of the chimney", 0.3, 2.0)
    chimney_extra: float = setting(
        0.6, "Above Roof", "How far it rises above the roof around it", 0.1, 4.0
    )
    cap: str = _choice("STEPPED", "Top", "How the chimney ends", CAPS)
    pots: int = setting(2, "Pots", "Clay pipes on top", 0, 6, "NONE")
