"""The materials that buildings share. No ``bpy``."""

WALL, PLASTER, FLOOR, CEILING, ROOF = "Wall", "Plaster", "Floor", "Ceiling", "Roof"
TRIM, DOOR, WINDOW, GLASS, METAL = "Trim", "Door", "Window", "Glass", "Metal"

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
    GLASS: ((0.35, 0.55, 0.65), 0.05, 0.3),
    METAL: ((0.35, 0.3, 0.2), 0.3, 1.0),
}
