# Blender House Builder

A Blender add-on that makes game-ready buildings in two ways:

- **[Floor Plan](#draw-a-floor-plan)**: draw walls in the viewport. Closed rooms get a
  floor, ceiling, roof and trim.
- **[House Generator](#generate-a-house)**: set the size, floors, roof and windows, or roll
  a random exterior from a seed.

![Drawing a floor plan with measurements, the rooms, the roof and the trim](docs/drawing.png)

## Install

Needs Blender 4.2 or newer.

1. Run `python scripts/package.py` (Python 3.11 or newer). It writes a zip to `dist/`.
2. In Blender, open **Edit > Preferences > Add-ons**, choose **Install from Disk** in the
   arrow menu, and pick the zip.
3. In the 3D viewport, press **N** and open the **House** tab.

## Draw a floor plan

Press **Draw Walls**, or **Draw Room** for four walls at once, then click in the viewport.
Top view (numpad 7) works best.

| Input | Does |
| --- | --- |
| Click, or drag | Place a wall. The next one starts where it ended |
| Type a length, then Enter | Exact size: `4.25`, or `5x4` for a room |
| Ctrl + click | Remove a wall |
| Ctrl + Z or Backspace | Undo the last wall |
| Hold Shift | Turn off snapping |
| R / M | Switch between walls and rooms / show or hide measurements |
| Esc or right-click | Stop the current wall, then finish |

Walls snap to the grid, to 45 degree steps, and to other walls. Walls that touch or cross
are joined, so a wall across a room makes two rooms. The panel stays usable while you draw,
so **Height** and **Width** can change from wall to wall.

**Measurements** go from the middle of one wall to the middle of the next. They follow the
scene's units, metric or imperial, and are never exported.

**Rooms and Roof** sets the floor, ceiling, roof (flat, hip or gable) and the trim at the
floor, the middle of the wall and the ceiling. Changes show at once on the selected
building. With nothing selected, they apply to new buildings.

**Edit Points** opens the plan in Edit Mode, where walls are plain edges you can move,
extrude or delete. Press **Finish Editing** to rebuild. **Apply to Walls** gives the panel's
height and width to the whole building, or only to the selected edges while editing.

A building is one plan object with its walls, floor, ceiling, roof and trim as separate
meshes, so a game can hide the roof. Rebuilding replaces those meshes. Restyle the shared
`M_House_` materials instead of the meshes. **Export Building** writes one file, with a
convex collision piece for each wall and floor. The roof and ceiling have no collision.

There are no doors, windows, curved walls, upper storeys or LODs for drawn buildings yet.

## Generate a house

![Three generated houses, and one house at each level of detail](docs/preview.png)

Each house has:

- **Three levels of detail.** The default house has 714, 200 and 40 triangles.
- **Two UV maps.** `UVMap` has the same texel density everywhere, for tiling textures.
  `Lightmap` has no overlaps, for baked lighting.
- **Convex collision**: the body of the house, and a ramp in place of the steps.
- **Six materials at most**: wall, roof, trim, glass, door and stone. Houses share them.
- **Real-world scale in metres**, with the origin on the ground at the centre.

Houses are exterior only, with no rooms behind the windows.

**Create House** adds a house at the 3D cursor. Only LOD0 is visible. The other LODs and
the collision meshes are in the same collection, hidden.

**Update Selected** rebuilds the selected house with the current settings. It replaces
the generated meshes, so manual edits to them are lost.

**Export Selected** writes the house for the engine you choose:

| Engine | Files | Collision |
| --- | --- | --- |
| Unity | One FBX. Unity makes an LOD Group from the `_LOD0` names | `_Collision_` meshes: add a convex Mesh Collider to each and turn off its renderer |
| Unreal | One FBX per LOD. Add LOD1 and LOD2 in the Static Mesh editor | `UCX_` meshes in the LOD0 file, picked up on import |
| glTF | One GLB, for Godot and others | `_Collision_` meshes |

## Command line

```
blender --background --python scripts/generate.py -- --width 10 --floors 2
blender --background --python scripts/generate.py -- --seed 1 --count 20 --engine unreal
```

Files go to `exports/` unless you pass `--out`. Add `--help` after `--` for every option.

## Development

| File | Job |
| --- | --- |
| `house_builder/params.py` | Every setting, its limits and random houses |
| `house_builder/geometry.py` | Turns settings into geometry, without Blender |
| `house_builder/meshdata.py` | Mesh container and UV layout |
| `house_builder/builder.py` | Creates the Blender objects and materials |
| `house_builder/export.py` | Engine export presets |
| `house_builder/ui.py` | House Generator panel and buttons |
| `house_builder/plan.py` | Floor plan: joins walls, finds corners and rooms, without Blender |
| `house_builder/polygons.py` | Outlines, roof slopes and convex pieces |
| `house_builder/building_params.py` | Every setting of a drawn building |
| `house_builder/building.py` | Turns a plan into geometry, without Blender |
| `house_builder/dimensions.py` | Measurement lines and their lettering |
| `house_builder/snapping.py` | Where the wall tool puts the next point |
| `house_builder/draw_tool.py` | The interactive wall tool |
| `house_builder/drawn.py` | Keeps the Blender objects in step with the plan |
| `house_builder/overlay.py` | Draws the measurements in the viewport |
| `house_builder/building_ui.py` | Floor Plan panels and buttons |

The tests use Blender as a Python module, so Blender itself isn't needed:

```
pip install bpy pytest
pytest
```

`bpy` needs the Python version its Blender release uses: 3.13 for Blender 5.2 and 5.3,
3.11 for 4.2 to 4.5.
