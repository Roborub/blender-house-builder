# Blender House Builder

A Blender add-on that generates game-ready houses. Set the size, floors, roof and
windows, or roll a random house from a seed, then export it to your game engine.

![Three generated houses, and one house at each level of detail](docs/preview.png)

Each house has:

- **Three levels of detail.** The default house has 714, 200 and 40 triangles.
- **Two UV maps.** `UVMap` has the same texel density everywhere, for tiling textures.
  `Lightmap` has no overlaps, for baked lighting.
- **Convex collision**: the body of the house, and a ramp in place of the steps.
- **Six materials at most**: wall, roof, trim, glass, door and stone. Houses share them.
- **Real-world scale in metres**, with the origin on the ground at the centre.

Houses are exterior only. There are no rooms behind the windows yet.

## Install

Needs Blender 4.2 or newer.

1. Run `python scripts/package.py` (Python 3.11 or newer). It writes a zip to `dist/`.
2. In Blender, open **Edit > Preferences > Add-ons**, choose **Install from Disk** in the
   arrow menu, and pick the zip.
3. In the 3D viewport, press **N** and open the **House** tab.

## Use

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
| `house_builder/ui.py` | Sidebar panel and buttons |

The tests use Blender as a Python module, so Blender itself isn't needed:

```
pip install bpy pytest
pytest
```

`bpy` needs the Python version its Blender release uses: 3.13 for Blender 5.2 and 5.3,
3.11 for 4.2 to 4.5.
