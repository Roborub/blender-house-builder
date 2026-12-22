"""House parameters. This is the only place a setting is defined.

The Blender panel and the command line both build their options from
``HouseParams``, so a new field here shows up in both. No ``bpy`` in this file.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field, fields

# Clear wall kept on each side of a door or window.
OPENING_MARGIN = 0.25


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


@dataclass(frozen=True)
class HouseParams:
    """Everything that defines one house. Lengths are metres."""

    width: float = setting(8.0, "Width", "Length of the front wall", 3.0, 30.0)
    depth: float = setting(6.0, "Depth", "Length of the gable walls", 3.0, 20.0)
    floors: int = setting(1, "Floors", "Number of storeys", 1, 5, "NONE")
    storey_height: float = setting(2.8, "Storey Height", "Height of one storey", 2.3, 5.0)
    foundation_height: float = setting(
        0.4, "Foundation", "Height of the ground floor above the ground", 0.1, 1.5
    )
    roof_pitch: float = setting(35.0, "Roof Pitch", "Roof slope in degrees", 10.0, 55.0, "NONE")
    roof_overhang: float = setting(
        0.4, "Roof Overhang", "How far the roof extends past the walls", 0.05, 0.8
    )
    roof_thickness: float = setting(0.2, "Roof Thickness", "Vertical roof thickness", 0.05, 0.5)
    window_width: float = setting(1.1, "Window Width", "Width of a window opening", 0.4, 3.0)
    window_height: float = setting(1.2, "Window Height", "Height of a window opening", 0.4, 2.5)
    window_spacing: float = setting(
        2.4, "Window Spacing", "Target distance between window centres", 1.0, 10.0
    )
    door_width: float = setting(1.0, "Door Width", "Width of the door opening", 0.7, 2.0)
    door_height: float = setting(
        2.1, "Door Height", "Height of the door. Window tops line up with it", 1.8, 3.0
    )
    chimney: bool = setting(True, "Chimney", "Add a chimney", unit="NONE")
    texture_size: float = setting(
        2.0, "Texture Size", "Metres covered by one repeat of a tiling texture", 0.25, 10.0
    )

    @property
    def roof_slope(self) -> float:
        return math.tan(math.radians(self.roof_pitch))

    @property
    def wall_top(self) -> float:
        """Height of the eaves above the ground."""
        return self.foundation_height + self.floors * self.storey_height

    def validate(self) -> None:
        """Raise ``ValueError`` with a readable message if the house can't be built."""
        for f in fields(self):
            low, high = f.metadata["min"], f.metadata["max"]
            value = getattr(self, f.name)
            # Blender stores floats in single precision, so allow a tiny overshoot.
            if low is not None and not low - 1e-5 <= value <= high + 1e-5:
                raise ValueError(f"{f.metadata['label']} must be between {low} and {high}")
        if self.door_height > self.storey_height - 0.1:
            raise ValueError("Door Height must be at least 0.1 m less than Storey Height")
        if self.window_height > self.door_height - 0.2:
            raise ValueError("Window Height must be at least 0.2 m less than Door Height")
        if self.roof_overhang * self.roof_slope > self.storey_height - self.door_height:
            raise ValueError(
                "The roof would hang over the windows: lower Roof Pitch or Roof Overhang, "
                "or raise Storey Height"
            )

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "HouseParams":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in json.loads(text).items() if k in known})

    @classmethod
    def random(cls, seed: int) -> "HouseParams":
        """A plausible house. The same seed always gives the same house."""
        rng = random.Random(seed)

        def pick(low, high, step):
            return round(low + step * rng.randint(0, round((high - low) / step)), 3)

        return cls(
            width=pick(6.0, 14.0, 0.5),
            depth=pick(5.0, 8.0, 0.5),
            floors=rng.choice((1, 1, 2, 2, 3)),
            storey_height=pick(2.7, 3.1, 0.1),
            foundation_height=pick(0.2, 0.6, 0.1),
            roof_pitch=pick(25.0, 45.0, 5.0),
            roof_overhang=pick(0.2, 0.5, 0.1),
            window_width=pick(0.8, 1.4, 0.1),
            window_height=pick(1.0, 1.4, 0.1),
            window_spacing=pick(2.0, 3.0, 0.2),
            chimney=rng.random() < 0.7,
        )
