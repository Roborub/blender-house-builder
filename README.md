# Blender House Builder

A Blender add-on for drawing game-ready buildings. Draw walls in the viewport, and closed
rooms get a floor, ceiling, roof and trim. Then pick doors and windows from a menu and click
them into the walls. Add porches, siding, chimneys and more on the outside.

![Placing a window, the window designs, a building and one of its rooms](docs/openings.png)

## Install

Needs Blender 4.2 or newer.

1. Run `python scripts/package.py` (Python 3.11 or newer). It writes a zip to `dist/`.
2. In Blender, open **Edit > Preferences > Add-ons**, choose **Install from Disk** in the
   arrow menu, and pick the zip.
3. In the 3D viewport, press **N** and open the **House** tab.

## Draw a floor plan

![Drawing a floor plan with measurements, the rooms, the roof and the trim](docs/drawing.png)

Press **Draw Walls**, or **Draw Room** for four walls at once, then click in the viewport.
Top view (numpad 7) works best.

| Input | Does |
| --- | --- |
| Click, or drag | Place a wall. The next one starts where it ended |
| Type a length, then Enter | Exact size: `4.25`, or `5x4` for a room |
| Ctrl + Z or Backspace | Undo the last wall |
| Hold Ctrl | Ignore the guides |
| Hold Shift | Turn off all snapping |
| R / M | Switch between walls and rooms / show or hide measurements |
| Esc or right-click | Stop the current wall, then finish |

Walls snap to the grid, to 45 degree steps, and to other walls. They also snap to guides: in
line with other corners, and at the halves, thirds and quarters of a wall. Walls that touch or cross
are joined, so a wall across a room makes two rooms. The panel stays usable while you draw,
so **Height** and **Width** can change from wall to wall.

### Change walls

These buttons work on every visible building. Move the mouse over a wall to see what a click
will do.

| Button | Does |
| --- | --- |
| Move Wall | Click or drag a wall to move it sideways. Everything connected to it stretches along, doors and windows included. Type a distance for an exact move, or hold Ctrl to move only the piece under the mouse |
| Move Corner | Click or drag a corner or the end of a wall. Drop it on another one to join them |
| Add Corner | Click a wall to split it, so that its parts can move on their own |
| Round Corner | Drag a corner inwards to turn it into a curve, or type a radius. Drag it back to make it sharp again |
| Remove Wall | Click walls to remove them, with their doors and windows |
| Set Wall Size | Click walls to give them the panel's height and width |
| Slope Roof | Cut the roof like a mesh, and drag walls and cuts up or down. See [Shape the roof](#shape-the-roof) |
| Front Gable | Put a gable in front of the roof. See [Front gables](#front-gables) |
| Roof Section | Draw parts of the roof with their own shape, pitch and height. See [Roof sections](#roof-sections) |

While moving, Esc puts everything back. Otherwise it finishes, and Ctrl + Z undoes the last
change.

Only corners where two walls meet can be round, and doors and windows need a straight wall.
**Curve Steps** under **Rooms and Roof** sets how many pieces a curve has. Fewer is lighter for
a game. Moving or removing walls keeps the curves.

![Rounded corners, with the roof and without](docs/curves.png)

**Measurements** go from the middle of one wall to the middle of the next. They follow the
scene's units, metric or imperial, and are never exported.

While you drag a wall, a corner or a roof, blue lines show where it goes. The house itself changes
when you let go.

### Rooms

![The rooms list with one room highlighted, and a building with a different roof on every room](docs/rooms.png)

Every closed loop of walls becomes a room in the list under **Rooms and Roof**. Click a room
there, or use **Pick Room** and click it in the viewport, to highlight it. Double-click its
name to rename it.

**Remove Room** takes away the highlighted room with its walls, doors, windows, stairs and
fireplaces. Walls that it shares with another room stay, so that one remains closed.

The settings below the list are the floor, ceiling, roof (flat, hip or gable) and the trim at
the floor, the middle of the wall and the ceiling. They change only the highlighted room, or
every room with **All Rooms**. Neighbouring rooms with the same roof settings share one roof.
Set the roof to None for a terrace or a courtyard.

### Roof sections

![Three sections drawn over a ground floor, and the finished house with one of them turned into a gable](docs/roof-sections.png)

**Roof Section** divides the roof the way walls divide the floor. Drag a rectangle over the plan, and
that part gets a roof of its own. Sections can overlap each other and reach past the walls. Where they
overlap the higher roof shows, and the valleys come by themselves.

| Mouse or key | What it does |
| --- | --- |
| Drag | Draws a rectangle. It snaps to walls, other sections and the floor above |
| L | Draws lines instead. Click the corners, then the first one again or Enter |
| Click a roof | Chooses its section |
| Drag a corner, a side or the middle | Resizes or moves the chosen section. With Ctrl only that corner moves |
| Ctrl + drag | Draws a new section, even from a corner of the chosen one |
| R | Turns the ridge, or the way a shed roof slopes |
| Up, Down | Raises or lowers the section |
| X | Removes it |

The **Roof Sections** panel lists them, with shape, pitch, overhang, edge and **Raise** for the chosen
one. A raised section stands on walls, which makes tiers. A lower section beside it leans on those
walls. All of them leave out the floor above and lean on it.

Rooms without a section keep the roof from **Rooms and Roof**, and so does a room that sections cover
for less than half.

**Slope Roof** and **Front Gable** work on sections too. Point at the edge of a section or at its roof,
and cut it, drag its sides up or down, or put a gable in front of it. The cuts and gables belong to that
section and follow when it moves, grows or is raised. Used on the roof of rooms without a section, they
turn that roof into one. A roof that was shaped before the first section is drawn stays, as sections
of its own, unless the new one covers most of it. Where a section comes down below the top of the walls,
the walls end at it and the ceiling follows its slope. Doors and windows that no longer fit there lose
their hole, and the tool tells how many do. **Automatic Roof** in the panel, or A in those tools,
gives a section the roof from its settings again.

A section that covers most of a porch takes the place of the porch's own roof, and the posts reach up
to it. The porch gets its roof back when the section goes away.

### Shape the roof

**Slope Roof** shapes the roof like a mesh. It starts from the roof that is there, with its hips
and ridges as cuts. Click a wall to cut across the house, like a loop cut. Drag the walls beside the
cuts down, and the roof slopes from the cuts to them:

![A cut across the house, both side walls pulled down, one cut pulled up, and the room inside](docs/slopes.png)

| Input | Does |
| --- | --- |
| Click a wall | Cut straight across the house from there. Halves, thirds and quarters pull |
| Drag a wall up or down | Raise or lower that side of the house |
| Drag a cut, or a point on it | Raise or lower the whole cut. Where cuts meet, only that point |
| S | New cuts stop at the next cut, instead of going on to the other wall |
| D | Draw a cut from one place to another, in any direction. It can stop anywhere |
| G | Move the cut or point under the mouse sideways. Click to drop it |
| F | A front gable on the wall under the mouse. Change it with [Front Gable](#front-gables) |
| Hold Ctrl | The whole roof while dragging a wall, only one point while dragging a cut, no guides while cutting |
| Hold Shift | No snapping. Otherwise heights go in steps of 5 cm, or level with another point |
| Type a number, then Enter | An exact height |
| X | Remove the cut under the mouse |
| T | A flat top without cuts, to start from nothing |
| A | Back to the roof from the settings: flat, hip or gable |

The rooms change along: walls, ceilings and collision reach up to the roof. One cut that goes up is a gable roof, a
house without cuts and one high wall gets a shed roof, and cuts that cross make ridges that meet.
Doors and windows that no longer fit are pointed out. A roof that leans on the floor above it starts
as a flat top, and so does a gable roof around a courtyard.

![A front gable, a garage with a lower roof, a room with a flat ceiling, and a roof around a courtyard](docs/roofs.png)

### Front gables

**Front Gable** puts gables in front of a roof that slopes up from a wall. Drag along the wall from
one side of the gable to the other. A click makes one as wide and steep as the last.

| Mouse or key | What it does |
| --- | --- |
| Drag a lower corner | Makes it wider or narrower. The other corner stays |
| Drag the top | Makes it steeper or flatter. Whole degrees, or like the other slopes |
| Drag its wall or an edge | Moves it along the wall |
| A number, then Enter | An exact width, or degrees while you drag the top |
| X | Removes the gable under the mouse |
| A | Back to the automatic roof |

A gable ends at the ridge of the roof behind it at the latest, and stays clear of other gables. It
follows when that roof changes or its wall moves. A roof that leans on the floor above needs a
slope from **Slope Roof** first.

![Two front gables with a shed dormer between them](docs/front-gables.png)

Two settings under **Rooms and Roof** go with it:

- **Separate Roof**, with one room selected, gives it a roof of its own. Hold Ctrl and drag one of its
  walls to lower or raise all of it, like on a garage. The wall between goes on up to the higher roof,
  and windows fit in there too.
- **Flat Ceiling** keeps a room's ceiling level at **Ceiling Height**, with an attic above. It is there
  once the roof has been shaped, and follows the roof where that is lower.

![A window in a gable, and the room behind it with a ceiling that follows the roof](docs/attic.png)

Under an automatic roof, **Follow Roof** below **Ceiling** opens a room up to the slopes. It can
be on for one room and off for the next.

Windows also go in gables. Move the window tool up there, and the window follows the mouse in
height as well. With a flat ceiling it has to be above that ceiling, and its back is closed with a
panel. With **Follow Roof** it can be anywhere, and shows inside the room too.

**Dormer**, under **Exterior**, adds small walls with windows to a slope. Point at the roof and
click where its front should stand.

![A wide dormer with a sloped roof, a small pointed one, and a dormer seen from the room below](docs/dormers.png)

- It lines up with the doors and windows below, with other dormers, and with halves, thirds and
  quarters of the wall. Ctrl ignores those guides, and Shift turns off all snapping.
- **Roof** makes it pointed or sloped. Set its size, how many windows it has and their design
  in the panel, before or after placing it.
- It has to end below the ridge, so it gets lower where there is less roof above it.
- In a room with **Follow Roof**, the ceiling opens up into the dormer.
- **Move** and **Remove** work on its windows, and so does selecting it.

Rooms keep their name and settings when walls move. A wall across a room cuts it in two, and
the new room starts with the same settings. The list is that of the
selected building, or of the one you are drawing. With none selected, the settings are those of
new buildings.

**Edit Points** opens the plan in Edit Mode, where walls are plain edges you can move,
extrude or delete. Press **Finish Editing** to rebuild. **Apply to Walls** gives the panel's
height and width to the whole building, or only to the selected edges while editing.

A building is one plan object with its walls, floor, ceiling, roof and trim as separate
meshes, so a game can hide the roof. Rebuilding replaces those meshes, so change the settings
and materials instead of the meshes.

There are no LODs yet.

## Add floors

![A two-storey house whose upper floor stands on pillars, and a look into it with the stairs](docs/floors.png)

**Add Floor** at the top of the **House** tab puts another floor on the building. It starts
with the outside walls of the floor below, and the roof moves up. Click a floor in the list to
work on it. The floors above are hidden then, unless **Show Floors Above** is on.

Every tool works on every floor. The wall tool shows the walls below as grey lines and snaps to
them. Where a floor is smaller than the one below, the lower roof leans against it. Higher
walls lift everything above. Each floor has its own rooms list.

### Overhangs

A room can reach out past the floor below. Draw it there, or use **Move Wall**. **Support**
in its room settings is what carries it:

![Pillars, posts, arches, a solid base, brackets, corbels, beams and free standing](docs/supports.png)

- **Free Standing**: nothing underneath.
- **Pillars**, **Posts** and **Arches** stand along the outer edges, on the ground or on a
  lower roof.
- **Brackets Under**, **Corbels** and **Beams** stick out of the wall below.
- **Solid Base** closes it down to the ground.

## Add stairs

Press **Place Stairs** in the **Stairs** panel, click where they should start and drag to where
they should go. They reach the next floor on their own and cut an opening in it.

| Input | Does |
| --- | --- |
| Click, or drag | Place stairs, or turn them while placing |
| R / F | Quarter turn / turn left or right |
| Hold Shift | Turn off snapping to walls and the grid |
| Ctrl + Z or Backspace | Undo |
| Esc or right-click | Finish |

Stairs can be straight, L-shaped, U-shaped or spiral, and closed, open or floating. Railings
have balusters, glass or a solid wall, and leave out sides that stand against a wall. **Step
Height** is the highest a step may be, and the number of steps follows from it. The preview is
red when the stairs run into a wall. Select stairs to change them later.

## Add doors and windows

In **Doors and Windows**, click the picture and pick one of the 12 windows or 13 doors.
Then move the mouse over a wall. The window shows up there with its hole, and a click
keeps it.

| Input | Does |
| --- | --- |
| Click a wall | Place it |
| Click a door or window | Pick it up. Click again to put it down |
| F | Turn it around, front to back |
| Hold Ctrl | Ignore the guides |
| Hold Shift | Turn off all snapping |
| Ctrl + Z or Backspace | Undo the last one |
| Esc or right-click | Finish |

![A window at three quarters of the house front, and a door at a third of a room](docs/guides.png)

The middle of a door or window snaps to guides at the halves, thirds and quarters of the wall.
From inside, that is the wall of the room. From outside, it is the whole front of the house.
Fireplaces and **Add Corner** use the same guides.

![A window that snapped over the one on the ground floor, and one with equal gaps](docs/alignment.png)

Pink lines show what a door or window lines up with:

- the middle or an edge of a door or window on another floor, on the same side of the house
- halfway between its neighbours, or between a neighbour and the end of the wall
- the same gap as the one between the two next to it

Guides catch when the mouse is about 12 pixels away, so they also pull when you are zoomed out.

The panel stays usable while you place, and the preview follows every change. The hole is cut when
you click, so the preview stays quick on large houses. A red outline means there is no room for a
hole, and the header says why.

**Move** and **Remove** do the same with a plain click, on doors and windows only.

Select a door or window to change it later. A design only sets starting values:

- **Size**: width, height, height above the floor and position along the wall, with a
  square, arched or round outline.
- **Window panels**: how it opens, the panels in X and Y, and a grid, border, diamond or
  sunburst pattern.
- **Door panels**: the panels in X and Y, the height of the lowest panels, rows with glass,
  one or two doors, planks, braces and handles, and how far the door stands open.
- **Surround and sill**: width and depth of the matte trim, and the sill's size.

Holes are not booleans. The walls are generated around them, mostly with four-sided faces,
so nothing needs baking. Move or delete a window and the wall closes again. Doors and
windows also follow walls that you move with **Edit Points**. Trim stops at each opening.

## Add the exterior

![Houses with porches, siding, chimneys, shutters, a balcony and roof vents](docs/exterior.png)

The buttons in the **Exterior** panel add things one at a time:

| Button | Does |
| --- | --- |
| Draw Porch | Click two corners. The floor is level with the house, and what is inside the house is left out. Porches that touch grow together, so two rectangles make an L. The first steps come along. On an upper floor it is a balcony |
| Add Steps | Click the edge of a porch or an outside wall. They reach the ground, and the railing leaves a gap |
| Fireplace | Click the inside of a wall. The chimney stands outside or goes up through the house, past the roof |
| Roof Vent | Click the roof: a box, turbine, pipe or kitchen hood |
| Dormer | Click the roof. See [Shape the roof](#shape-the-roof) |
| Move | Drag steps, vents, dormers and fireplaces, or the edge of a porch |
| Remove | Click what should go |

Select a porch, steps, vent or fireplace to change its settings. A porch can have a shed, hip,
gable or flat roof or a pergola, four kinds of posts and six kinds of railing. All of it follows
walls that you move with **Move Wall**.

Below the buttons are the settings of the whole house:

- **Foundation**: solid, piers or none, and its height. The floor stays where you drew it, and
  the ground is below it.
- **Steps at Doors**: outside doors without a porch get steps on their own.
- **Siding**: lap, shiplap, board and batten or logs, built around the openings, with corner
  boards.
- **Eaves**: plain, rafter tails, brackets, cornice or dentils, and gutters with downspouts.
- **Metal Strips**: a narrow dark metal roof on the wall below every front gable.
- **Ridge Vent** and **Gable Vents**.

Windows can have **Shutters**, in **Doors and Windows**.

## Materials

![The House Materials tab with a room, the materials of a porch, and the list of materials](docs/materials.png)

Everything of one kind shares one material: `Wall_1`, `Floor_1`, `Ceiling_1`, `ExteriorWall_1`,
`Roof_1`, `Trim_1`, `Pillar_1` and so on. In the game engine each needs to be set up only once.

In Blender's own lists and in exported files their names begin with `homebuilder_`, such as
`homebuilder_Wall_1`, to tell them apart from your other materials. It stays when you rename them.

All of this is in a sidebar tab of its own, **House Materials**:

- **Rooms**: the materials of one room, or of all.
- **Outside**: the outside walls, trim, gutters, metal strips and foundation.
- **Doors, Stairs, Porches…**: those of the selected one, or of the next ones you place.
- **All Materials**: rename and recolour them.

Press **+** beside a material to add `Wall_2` and use it there. Your own Blender materials can be
picked too.

Walls, floors, ceilings, roofs and the other parts of a building have one material per object
until you add more. Doors, windows, stairs and fireplaces have one for each thing they are
made of, such as glass and frame.

## Export

**Export Building** writes one file with all floors, centred on the plan's first point, with the
ground at zero:

| Engine | File | Collision |
| --- | --- | --- |
| Unity | FBX | One mesh, `Building_Collision`: add a Mesh Collider, leave Convex off, and turn off its renderer |
| Unreal | FBX | `UCX_` meshes, picked up on import |
| glTF | GLB, for Godot and others | `_Collision_` meshes |

In Unity, all doors and windows are in the group `Building_DoorsAndWindows`. With **Separate
Rooms**, every room is a group too, so one switch hides it.

**Add Unity Import Script** does the rest of the setup. Export into your Unity project's Assets
folder and press it once. From then on, every house that Unity imports from the add-on gets:

- the Mesh Collider, without a visible collision mesh
- static flags on everything except door leaves
- your own materials, wherever they have the same names. After the first house, press **Extract
  Materials** in Unity's import settings to get them as files. The next houses then use those

Delete `Editor/HouseBuilderImporter.cs` to go back. A house that has to move as a whole can't be
static, so untick Static on it.

**Separate Rooms** gives the walls, floor, ceiling and trim of every room objects of their own,
named after the room, such as `Building_Kitchen_Walls`. A game can then hide rooms that are out
of sight. It is still one file. The outside walls and the roof stay whole. A wall between two
rooms is split into its two sides.

Walls, floors, ceilings and roofs have convex collision with gaps for the doors and stairs. Windows stay solid.
Stairs and steps have a ramp for each flight, railings are closed, and pillars are blocks. The foundation, porches,
fireplaces and chimneys have collision too. The doors and roof vents have none. Each door is its own mesh with its origin on the
hinge, so a game can swing it open.

Meshes are unwrapped on their own, with two UV maps. `UVMap` is a box projection for tiling
textures: every face is projected straight on, at the same scale, so slopes and curves don't
stretch. **Texture Size** is the size of one repeat. `Lightmap` has no overlaps. Unity uses it for
baked light, so **Generate Lightmap UVs** can stay off.

## Development

| File | Job |
| --- | --- |
| `house_builder/plan.py` | Floor plan: joins walls, finds corners and rooms |
| `house_builder/building.py` | Turns a plan into geometry |
| `house_builder/openings.py` | Puts doors and windows on walls and cuts the holes |
| `house_builder/opening_params.py` | Every door and window setting, and the designs |
| `house_builder/opening_mesh.py` | Door and window geometry |
| `house_builder/building_params.py`, `params.py` | Every setting of a building, and its limits |
| `house_builder/regions.py`, `rooms.py` | What covers what, and which room is which after a change |
| `house_builder/stairs.py`, `stair_params.py` | Stairs with their railings and openings |
| `house_builder/supports.py` | What carries overhangs |
| `house_builder/exterior_params.py` | Every setting of the outside |
| `house_builder/foundation.py`, `siding.py`, `eaves.py` | Foundation and steps, boards on the walls, and what hangs from the roof |
| `house_builder/shape.py`, `shaped_roof.py`, `slope_mode.py`, `front_mode.py` | Roofs with cuts and front gables: their shape, their faces, and the tools |
| `house_builder/attic.py`, `dormers.py` | Windows in gables, rooms under the slopes, and dormers |
| `house_builder/porch.py`, `fixtures.py` | Porches and balconies, and vents, fireplaces and chimneys |
| `house_builder/parts.py`, `solids.py` | Which faces go into which object, and simple closed shapes |
| `house_builder/polygons.py`, `meshdata.py` | Outlines and roof slopes, mesh container and UVs |
| `house_builder/materials.py` | Kinds and colours of the materials |
| `house_builder/wall_edit.py` | Moves walls and corners, with the doors and windows on them |
| `house_builder/dimensions.py`, `snapping.py`, `guides.py`, `alignment.py` | Measurement lines, where the wall tool snaps, the parts of a wall, and lining up doors and windows |
| `house_builder/drawn.py`, `opening_objects.py` | Keep the Blender objects in step with the plan |
| `house_builder/storeys.py`, `stair_objects.py` | The floors of a building, and the stairs between them |
| `house_builder/room_records.py` | The list of rooms with their settings |
| `house_builder/exterior_objects.py`, `exterior_tool.py` | The objects outside the house, and the tool that places them |
| `house_builder/meshes.py`, `looks.py` | Creates Blender meshes and materials |
| `house_builder/viewport_tool.py` | What the interactive tools share |
| `house_builder/draw_tool.py`, `edit_tool.py` | The tools that draw and change walls |
| `house_builder/place_tool.py`, `room_tool.py`, `stair_tool.py` | The door and window tool, picking a room, and placing stairs |
| `house_builder/icons.py` | Draws the pictures in the design menu |
| `house_builder/building_ui.py`, `opening_ui.py`, `storey_ui.py`, `stair_ui.py`, `exterior_ui.py`, `material_ui.py` | Panels and buttons |
| `house_builder/overlay.py` | Draws the measurements in the viewport |
| `house_builder/export.py`, `room_split.py` | Engine export presets, and a file with separate rooms |

The files up to `snapping.py` in this table work without Blender. The tests use Blender as
a Python module, so Blender itself isn't needed:

```
pip install bpy pytest
pytest
```

`bpy` needs the Python version its Blender release uses: 3.13 for Blender 5.2 and 5.3,
3.11 for 4.2 to 4.5.
