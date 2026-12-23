"""Settings and designs of doors and windows. No ``bpy``.

A design is only a set of starting values. Every value can be changed afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

from .materials import DOOR as DOOR_LOOK
from .materials import GLASS, METAL, SHUTTER, TRIM
from .materials import WINDOW as WINDOW_LOOK
from .params import setting

DOOR, WINDOW = "DOOR", "WINDOW"

SHAPES = (
    ("SQUARE", "Square", "Straight top"),
    ("ARCH", "Arched", "Curved top"),
    ("ROUND", "Round", "Curved top and bottom"),
)
DOOR_SHAPES = SHAPES[:2]
FACES = (
    ("PANELS", "Panels", "A frame with panels or glass in it"),
    ("PLANKS", "Planks", "Upright boards"),
    ("FLUSH", "Flush", "A smooth slab"),
    ("NONE", "No Door", "An open doorway"),
)
PANEL_STYLES = (
    ("RAISED", "Raised", "Panels with a slanted edge"),
    ("FLAT", "Flat", "Plain sunken panels"),
)
HANDLES = (
    ("NONE", "None", "No handle"),
    ("KNOB", "Knob", "A round knob"),
    ("LEVER", "Lever", "A lever handle"),
    ("PULL", "Pull Bar", "A long upright bar"),
)
SASHES = (
    ("FIXED", "Fixed", "Glass straight in the frame"),
    ("CASEMENT", "Side by Side", "Framed parts next to each other"),
    ("HUNG", "Up and Down", "Two framed parts that slide past each other upwards"),
    ("SLIDING", "Sliding", "Framed parts that slide past each other sideways"),
)
PATTERNS = (
    ("GRID", "Grid", "Even rows and columns"),
    ("PRAIRIE", "Border", "Narrow panes around a large one"),
    ("DIAMOND", "Diamond", "Crossing diagonal bars"),
    ("SUNBURST", "Sunburst", "A grid with rays in the arch"),
)
SHUTTERS = (
    ("NONE", "None", "No shutters"),
    ("LOUVERED", "Louvered", "Slanted slats in a frame"),
    ("PANELS", "Panels", "Two sunken panels"),
    ("BOARDS", "Boards", "Upright boards with two battens"),
)

BOTH, D, W = (DOOR, WINDOW), (DOOR,), (WINDOW,)


def _setting(kinds, *args, **options):
    made = setting(*args, **options)
    made.metadata = {**made.metadata, "kinds": kinds}
    return made


def _choice(kinds, default, label, description, items):
    return _setting(kinds, default, label, description, unit="NONE", items=items)


def _count(kinds, default, label, description, high=12, low=1):
    return _setting(kinds, default, label, description, low, high, "NONE")


def _material(kinds, kind, label):
    return _setting(kinds, "", label, "Material. Press + to add another one", unit="NONE",
                    material=kind)


@dataclass(frozen=True)
class OpeningParams:
    """One door or window. Lengths are metres."""

    kind: str = WINDOW
    width: float = _setting(BOTH, 1.2, "Width", "Width of the hole in the wall", 0.2, 8.0)
    height: float = _setting(BOTH, 1.2, "Height", "Height of the hole in the wall", 0.2, 6.0)
    bottom: float = _setting(W, 0.9, "From Floor", "Height of the window above the floor", 0.0, 8.0)
    shape: str = _choice(BOTH, "SQUARE", "Shape", "Outline of the hole", SHAPES)
    arch_height: float = _setting(
        BOTH, 0.4, "Arch Height", "How high the curve rises. At most half the width", 0.02, 4.0
    )

    sashes: str = _choice(W, "FIXED", "Opens", "How the window is divided", SASHES)
    sash_count: int = _count(W, 2, "Parts", "Number of parts next to each other", 6)
    pattern: str = _choice(W, "GRID", "Pattern", "How the bars run", PATTERNS)
    leaves: int = _count(D, 1, "Doors", "One door, or two that meet in the middle", 2)
    face: str = _choice(D, "PANELS", "Surface", "What the door is made of", FACES)
    columns: int = _count(BOTH, 1, "Panels X", "Panels side by side, in each part")
    rows: int = _count(BOTH, 1, "Panels Y", "Panels on top of each other, in each part")
    panel_height: float = _setting(
        D, 0.0, "Panel Height",
        "Height of the lowest panels. The others share the rest. 0 makes all equal", 0.0, 4.0,
    )
    glass_rows: int = _count(D, 0, "Glass Rows", "Rows with glass, counted from the top", 12, 0)
    panel_style: str = _choice(D, "RAISED", "Panel Style", "Shape of the panels", PANEL_STYLES)
    braces: bool = _setting(D, False, "Braces", "Boards across the inside", unit="NONE")
    border: float = _setting(
        BOTH, 0.045, "Border Width", "Frame around the panels or glass of each part", 0.0, 0.4
    )
    bar_width: float = _setting(BOTH, 0.02, "Bar Width", "Bars between panels", 0.005, 0.4)
    handle: str = _choice(D, "KNOB", "Handle", "Kind of handle", HANDLES)
    hinge_right: bool = _setting(
        D, False, "Hinge on Right", "Side that a single door turns on", unit="NONE"
    )
    open_angle: float = _setting(
        D, 0.0, "Open", "Degrees that the door stands open", 0.0, 170.0, "NONE"
    )

    frame_width: float = _setting(BOTH, 0.04, "Frame Width", "Frame inside the hole", 0.005, 0.3)
    casing_width: float = _setting(
        BOTH, 0.08, "Surround Width", "Matte trim on the wall around the hole. 0 for none", 0.0, 0.5
    )
    casing_depth: float = _setting(
        BOTH, 0.02, "Surround Depth", "How far the surround stands out", 0.002, 0.2
    )
    sill: bool = _setting(W, True, "Sill", "Add a sill on both sides", unit="NONE")
    sill_depth: float = _setting(W, 0.08, "Sill Depth", "How far the sill stands out", 0.01, 0.6)
    sill_height: float = _setting(W, 0.035, "Sill Height", "Thickness of the sill", 0.005, 0.3)
    shutters: str = _choice(W, "NONE", "Shutters", "Shutters on the outside wall", SHUTTERS)

    door_material: str = _material(D, DOOR_LOOK, "Door")
    window_material: str = _material(W, WINDOW_LOOK, "Frame")
    shutter_material: str = _material(W, SHUTTER, "Shutters")
    glass_material: str = _material(BOTH, GLASS, "Glass")
    trim_material: str = _material(BOTH, TRIM, "Surround")
    metal_material: str = _material(D, METAL, "Handle")

    def __post_init__(self):
        if self.shape == "ROUND":  # Taller is fine, wider can't be round.
            object.__setattr__(self, "width", min(self.width, self.height))

    @property
    def has_sill(self) -> bool:
        return self.kind == WINDOW and self.sill and self.shape != "ROUND"


def settings_of(kind: str):
    """The settings that a door or a window has."""
    return [f for f in fields(OpeningParams) if kind in f.metadata.get("kinds", ())]


# Name, label, description, and what differs from the plain door or window.
_PLAIN = {
    DOOR: OpeningParams(DOOR, width=0.9, height=2.05, bottom=0.0, border=0.11, bar_width=0.1),
    WINDOW: OpeningParams(WINDOW),
}
_DESIGNS = {
    WINDOW: (
        ("PICTURE", "Picture", "One large pane", {"width": 1.6}),
        ("CASEMENT", "Casement", "Two parts side by side", {"sashes": "CASEMENT"}),
        ("COTTAGE", "Cottage", "Two parts with small panes",
         {"sashes": "CASEMENT", "columns": 2, "rows": 3}),
        ("HUNG", "Sash", "Two parts that slide up and down",
         {"sashes": "HUNG", "width": 0.9, "height": 1.4, "bottom": 0.7}),
        ("COLONIAL", "Colonial", "A sash window with small panes",
         {"sashes": "HUNG", "width": 1.0, "height": 1.5, "bottom": 0.6, "columns": 3, "rows": 2}),
        ("SLIDING", "Sliding", "Two parts that slide sideways",
         {"sashes": "SLIDING", "width": 1.8}),
        ("PRAIRIE", "Prairie", "Narrow panes around a large one", {"pattern": "PRAIRIE"}),
        ("LATTICE", "Lattice", "Diamond panes",
         {"sashes": "CASEMENT", "pattern": "DIAMOND", "columns": 3, "rows": 5, "bar_width": 0.012}),
        ("ARCHED", "Arched", "A round top with rays",
         {"shape": "ARCH", "arch_height": 0.5, "width": 1.0, "height": 1.6, "bottom": 0.6,
          "pattern": "SUNBURST", "columns": 4, "rows": 3}),
        ("ROUND", "Round", "A round window with a cross",
         {"shape": "ROUND", "width": 0.8, "height": 0.8, "bottom": 1.3, "columns": 2, "rows": 2}),
        ("RIBBON", "Ribbon", "Low and wide, high on the wall",
         {"width": 2.4, "height": 0.5, "bottom": 1.7, "columns": 4}),
        ("FRENCH", "French", "Tall, almost down to the floor",
         {"sashes": "CASEMENT", "width": 1.4, "height": 2.0, "bottom": 0.1, "rows": 4}),
    ),
    DOOR: (
        ("SIX_PANEL", "Six Panel", "The classic panel door",
         {"columns": 2, "rows": 3, "panel_height": 0.6}),
        ("FLUSH", "Flush", "A smooth slab", {"face": "FLUSH", "handle": "LEVER"}),
        ("SHAKER", "Shaker", "One flat panel", {"panel_style": "FLAT"}),
        ("TWO_PANEL", "Two Panel", "A tall panel over a short one",
         {"rows": 2, "panel_height": 0.65}),
        ("FOUR_PANEL", "Four Panel", "Two tall panels over two short ones",
         {"columns": 2, "rows": 2, "panel_height": 0.65}),
        ("CRAFTSMAN", "Craftsman", "Three small panes over three panels",
         {"columns": 3, "rows": 2, "panel_height": 1.25, "glass_rows": 1, "panel_style": "FLAT",
          "bar_width": 0.06}),
        ("HALF_GLASS", "Half Glass", "Glass over a panel",
         {"rows": 2, "panel_height": 0.7, "glass_rows": 1}),
        ("FRENCH", "French", "Two doors with small panes",
         {"width": 1.6, "leaves": 2, "columns": 2, "rows": 5, "glass_rows": 5, "bar_width": 0.025,
          "handle": "LEVER"}),
        ("MODERN", "Modern", "Wide panes stacked up",
         {"rows": 4, "glass_rows": 4, "bar_width": 0.05, "handle": "PULL"}),
        ("BARN", "Barn", "Boards with braces on the inside",
         {"face": "PLANKS", "columns": 6, "rows": 2, "braces": True, "handle": "PULL"}),
        ("ARCHED", "Arched", "Boards with a round top",
         {"face": "PLANKS", "columns": 6, "shape": "ARCH", "arch_height": 0.45, "height": 2.2}),
        ("DOUBLE", "Double", "Two panel doors",
         {"width": 1.6, "leaves": 2, "rows": 2, "panel_height": 0.65}),
        ("DOORWAY", "Doorway", "An open passage without a door",
         {"face": "NONE", "handle": "NONE", "width": 1.2}),
    ),
}
DESIGNS = {
    kind: tuple(
        (name, label, text, replace(_PLAIN[kind], **changes))
        for name, label, text, changes in designs
    )
    for kind, designs in _DESIGNS.items()
}
SIZES = ("width", "height", "bottom")  # What a design doesn't change on a placed opening.


def design(kind: str, name: str) -> OpeningParams:
    return next(params for n, _, _, params in DESIGNS[kind] if n == name)
