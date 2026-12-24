"""Materials, porches, fireplaces and vents inside Blender's Python module."""

import pytest

bpy = pytest.importorskip("bpy")

from mathutils import Matrix  # noqa: E402

from house_builder import exterior_objects as fixtures  # noqa: E402
from house_builder import looks, opening_ui  # noqa: E402
from house_builder.drawn import (  # noqa: E402
    add_storey, keep_open, new_building, plan_object, read_plan, rebuild,
)
from house_builder.exterior_params import (  # noqa: E402
    DormerParams, FireplaceParams, PorchParams, StepParams, VentParams,
)
from house_builder.export import export_building  # noqa: E402
from house_builder.meshes import with_role  # noqa: E402
from house_builder.opening_params import DOOR, WINDOW  # noqa: E402
from house_builder.plan import Layout  # noqa: E402
from house_builder.storeys import show_up_to  # noqa: E402
from house_builder.wall_edit import move_wall  # noqa: E402
from test_drawn import add, addon, building, parts, world_box  # noqa: E402, F401
from test_plan import SQUARE, draw  # noqa: E402

FRONT = [(0, -2), (4, -2), (4, 0), (0, 0)]


def used(obj):
    return [m.name for m in obj.data.materials]


def two_rooms(building):  # noqa: F811
    plan = draw(SQUARE)
    plan.add_wall((0, 2), (4, 2), 2.7, 0.15)
    rebuild(building, plan)
    return plan_object(building)


def furnish(building):  # noqa: F811
    """One of everything."""
    source = plan_object(building)
    fixtures.add_porch(building, source, PorchParams(), FRONT)
    fixtures.create(building, source, "STEPS", StepParams(), (2, -2.1))
    fixtures.create(building, source, "FIREPLACE", FireplaceParams(), (0.2, 2.1))
    fixtures.create(building, source, "VENT", VentParams(), (3, 1.5))
    rebuild(building)
    bpy.context.view_layer.update()
    return source


def test_dormers_follow_the_roof(building, tmp_path):  # noqa: F811
    plan_object(building).house_builder.roof_pitch = 45
    source = plan_object(building)
    rebuild(building, draw([(0, 0), (8, 0), (8, 8), (0, 8)]))
    fixtures.create(building, source, "DORMER", DormerParams(), (4, 1))
    rebuild(building)
    dormer = one(building, "DORMER")
    assert not dormer[fixtures.PROBLEM_KEY] and dormer.data.polygons
    assert dormer.location.z == pytest.approx(2.7 + 0.2 + 1.3 + 0.075, abs=0.05)
    assert "Dormers" in parts(building)
    dormer.house_builder_dormer.roof = "SHED"
    assert parts(building)["Dormers"].data.polygons
    faces = len(parts(building)["Ceiling"].data.polygons)
    source.house_builder.vaulted = True
    assert len(parts(building)["Ceiling"].data.polygons) > faces
    path = export_building(building, tmp_path, "UNITY", separate_rooms=True)
    assert path.stat().st_size > 1000
    keep_open([building.name])
    assert one(building, "DORMER").hide_viewport and parts(building)["Dormers"].hide_viewport
    keep_open([])
    source.house_builder.roof = "FLAT"
    assert one(building, "DORMER")[fixtures.PROBLEM_KEY] == "There is no roof here"
    assert "Dormers" not in parts(building)


def one(building, kind):  # noqa: F811
    found, = fixtures.objects_of(building, kind)
    return found


# Materials


def test_everything_starts_with_the_first_material(building):  # noqa: F811
    names = {name: used(o) for name, o in parts(building).items()}
    assert names == {
        "Walls": ["homebuilder_Wall_1"], "ExteriorWalls": ["homebuilder_ExteriorWall_1"], "Floor": ["homebuilder_Floor_1"],
        "Ceiling": ["homebuilder_Ceiling_1"], "Roof": ["homebuilder_Roof_1"], "RoofTrim": ["homebuilder_Trim_1"], "Trim": ["homebuilder_Trim_1"],
        "Foundation": ["homebuilder_Foundation_1"],
    }
    second = new_building(Matrix())
    rebuild(second, draw(SQUARE))
    assert parts(second)["Walls"].data.materials[0] == parts(building)["Walls"].data.materials[0]


def test_a_second_wall_material(building):  # noqa: F811
    source = two_rooms(building)
    settings = source.house_builder
    room = settings.rooms[1]
    ops = bpy.ops.house_builder
    ops.add_material(kind="Wall", owner=source.name, path=room.path_from_id(),
                     setting="wall_material")
    assert room.wall_material.name == "homebuilder_Wall_2" and settings.rooms[0].wall_material is None
    assert used(parts(building)["Walls"]) == ["homebuilder_Wall_1", "homebuilder_Wall_2"]
    # The user can rename all of them.
    room.wall_material.house_builder_name = "Bathroom / Tiles"
    looks.first("Wall").name = "Plaster"  # Outside the panel, so the prefix comes back.
    rebuild(building)
    assert set(used(parts(building)["Walls"])) == {
        "homebuilder_Bathroom / Tiles", "homebuilder_Plaster"}
    assert room.wall_material.house_builder_name == "Bathroom / Tiles"
    assert "homebuilder_Wall_1" not in bpy.data.materials
    # For all rooms at once.
    settings.wall_material = room.wall_material
    assert used(parts(building)["Walls"]) == ["homebuilder_Bathroom / Tiles"]
    # Choosing the first one by hand is the same as choosing none.
    settings.wall_material = looks.first("Wall")
    assert used(parts(building)["Walls"]) == ["homebuilder_Plaster"]
    # The next number, also without a place to use it.
    ops.add_material(kind="Wall")
    assert "homebuilder_Wall_2" in bpy.data.materials


def test_a_deleted_material_falls_back(building):  # noqa: F811
    settings = plan_object(building).house_builder
    settings.outside_material = looks.add("ExteriorWall")
    assert used(parts(building)["ExteriorWalls"]) == ["homebuilder_ExteriorWall_2"]
    bpy.data.materials.remove(settings.outside_material)
    rebuild(building)
    assert used(parts(building)["ExteriorWalls"]) == ["homebuilder_ExteriorWall_1"]


def test_materials_from_older_files_get_the_new_names(addon):  # noqa: F811
    old = bpy.data.materials.new("M_House_Plaster")
    building = new_building(Matrix())  # noqa: F811
    rebuild(building, draw(SQUARE))
    assert old.name == "homebuilder_Wall_1" and parts(building)["Walls"].data.materials[0] == old


def test_materials_without_the_prefix_get_it(building, tmp_path):  # noqa: F811
    """Files from version 0.8.0 have Wall_1. The user's own materials stay as they are."""
    looks.first("Wall").name = "Wall_1"
    own = bpy.data.materials.new("Wall_1 of mine")
    own.use_fake_user = True
    path = str(tmp_path / "old.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert used(bpy.data.objects["Building_Walls"]) == ["homebuilder_Wall_1"]
    assert "Wall_1 of mine" in bpy.data.materials and "Wall_1" not in bpy.data.materials


def test_changing_the_design_keeps_the_materials(building):  # noqa: F811
    door = add(building, DOOR, "FLUSH", (2, 0), (0, -1))
    settings = door.house_builder_door
    settings.door_material = looks.add("Door")
    settings.design = "SHAKER"
    assert settings.door_material.name == "homebuilder_Door_2"
    assert "homebuilder_Door_2" in used(door.children[0])


# Outside


def test_one_of_everything(building):  # noqa: F811
    source = furnish(building)
    found = fixtures.objects_of(building)
    assert len(found) == 4 and not any(o.get(fixtures.PROBLEM_KEY) for o in found)
    assert "Chimney" in parts(building) and "Railings" in parts(building)
    # The steps snapped to the porch, and the fireplace to its wall.
    assert tuple(one(building, "STEPS").location) == pytest.approx((2, -2, 0))
    assert one(building, "FIREPLACE").location.x == pytest.approx(0.075)
    assert one(building, "VENT").location.z > 2.9
    roof = world_box(parts(building)["Roof"])[5]
    assert world_box(parts(building)["Chimney"])[5] > roof
    assert world_box(parts(building)["Chimney"])[2] == pytest.approx(-0.45)
    assert {o.name for o in found} - {one(building, "VENT").name} <= {
        o["house_builder_part"] for o in with_role(building, "COLLISION")}
    # Again changes nothing and leaves nothing behind.
    before = {(o.name, len(o.data.vertices)) for o in building.objects}
    rebuild(building)
    assert before == {(o.name, len(o.data.vertices)) for o in building.objects}
    assert len(bpy.data.meshes) == len(building.objects)

    source.house_builder.show_roof = False
    assert parts(building)["Chimney"].hide_viewport and one(building, "VENT").hide_viewport
    source.house_builder.roof = "NONE"
    assert one(building, "VENT")[fixtures.PROBLEM_KEY]
    source.house_builder.roof = "HIP"
    assert not one(building, "VENT")[fixtures.PROBLEM_KEY]


def test_settings_of_the_outside(building):  # noqa: F811
    source = furnish(building)
    source.house_builder_exterior.foundation_height = 1.0
    bpy.context.view_layer.update()
    for name in ("Foundation", "Chimney"):
        assert world_box(parts(building)[name])[2] == pytest.approx(-1.0)
    assert world_box(one(building, "STEPS"))[2] == pytest.approx(-1.0)
    source.house_builder_exterior.siding = "LAP"
    assert "Siding" in parts(building)
    one(building, "PORCH").house_builder_porch.railing = "NONE"
    one(building, "PORCH").house_builder_porch.roof = "NONE"
    assert "Railings" not in parts(building)
    one(building, "FIREPLACE").house_builder_fireplace.chimney = "NONE"
    assert "Chimney" not in parts(building)


def test_deleting_by_hand(building):  # noqa: F811
    furnish(building)
    bpy.data.objects.remove(one(building, "PORCH"))
    bpy.data.objects.remove(one(building, "FIREPLACE"))
    opening_ui.close_holes()
    assert "Railings" not in parts(building) and "Chimney" not in parts(building)
    assert not with_role(building, fixtures.HULL_ROLE)


def test_undo_in_the_tool(building):  # noqa: F811
    source = furnish(building)
    saved = fixtures.snapshot(building)
    bpy.data.objects.remove(one(building, "PORCH"))
    one(building, "VENT").house_builder_vent.shape = "PIPE"
    assert fixtures.snapshot(building) != saved
    fixtures.restore(building, source, saved)
    rebuild(building)
    assert fixtures.snapshot(building) == saved


def test_what_stands_at_a_wall_moves_with_it(building):  # noqa: F811
    furnish(building)
    plan = read_plan(plan_object(building))
    front = next(i for i, w in enumerate(plan.walls) if {p[1] for p in plan.ends(w)} == {0.0})
    left = next(i for i, w in enumerate(plan.walls) if {p[0] for p in plan.ends(w)} == {0.0})
    edit = move_wall(plan, front, 0.5)
    fixtures.move_to(building, fixtures.carried(edit, fixtures.snapshot(building)))
    rebuild(building, edit.result())
    assert max(p[1] for p in fixtures.outline_of(one(building, "PORCH"))) == pytest.approx(0.5)
    before = one(building, "FIREPLACE").location.x
    edit = move_wall(edit.result(), left, 0.5)
    fixtures.move_to(building, fixtures.carried(edit, fixtures.snapshot(building)))
    rebuild(building, edit.result())
    assert abs(one(building, "FIREPLACE").location.x - before) == pytest.approx(0.5)
    assert not one(building, "FIREPLACE")[fixtures.PROBLEM_KEY]


def test_upstairs(building):  # noqa: F811
    source = plan_object(building)
    fixtures.create(building, source, "FIREPLACE", FireplaceParams(chimney="INSIDE"), (0.2, 2))
    upper = add_storey(building)
    before = parts(building).get("Roof")
    assert before is None
    fixtures.add_porch(upper, plan_object(upper), PorchParams(roof="NONE"), FRONT)
    rebuild(upper)
    bpy.context.view_layer.update()
    assert {"Supports", "Railings"} <= set(parts(upper))  # Brackets on the wall below.
    # The chimney goes up through both.
    top = world_box(parts(building)["Chimney"])[5]
    assert top > world_box(parts(upper)["Roof"])[5] - 0.5 > 5.7


def test_a_fireplace_needs_free_wall(building):  # noqa: F811
    furnish(building)
    add(building, WINDOW, "PICTURE", (0, 2.2), (-1, 0))
    assert "window" in one(building, "FIREPLACE")[fixtures.PROBLEM_KEY]
    rebuild(building, draw([(20, 0), (24, 0), (24, 4), (20, 4)]))
    assert "gone" in one(building, "FIREPLACE")[fixtures.PROBLEM_KEY]


def test_shutters_are_outside(building):  # noqa: F811
    for front in ((0, -1), (0, 1)):
        window = add(building, WINDOW, "COLONIAL", (2, 0), front)
        window.house_builder_window.shutters = "LOUVERED"
        bpy.context.view_layer.update()
        assert "homebuilder_Shutter_1" in used(window)
        slot = used(window).index("homebuilder_Shutter_1")
        ys = [(window.matrix_world @ window.data.vertices[v].co).y - 3
              for p in window.data.polygons if p.material_index == slot for v in p.vertices]
        assert max(ys) < -0.07
        bpy.data.objects.remove(window)


# Export


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix == ".glb":
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        bpy.ops.import_scene.fbx(filepath=str(path))
    bpy.context.view_layer.update()
    return {o.name: o for o in bpy.data.objects if o.type == "MESH"}


@pytest.mark.parametrize("engine", ["UNITY", "UNREAL", "GLTF"])
def test_rooms_as_separate_objects(building, tmp_path, engine):  # noqa: F811
    source = two_rooms(building)
    furnish(building)
    rooms = source.house_builder.rooms
    rooms[0].name, rooms[1].name = "Kitchen", "Bathroom"
    rooms[1].wall_material = looks.add("Wall")
    before = [(o.name, o.data.name) for o in building.objects]
    meshes = len(bpy.data.meshes)
    triangles = {name: sum(len(p.vertices) - 2 for p in o.data.polygons)
                 for name, o in parts(building).items()}
    path = export_building(building, tmp_path, engine, separate_rooms=True)
    assert before == [(o.name, o.data.name) for o in building.objects]
    assert meshes == len(bpy.data.meshes)
    assert [p.name for p in tmp_path.iterdir()] == [path.name]  # A single file.

    found = load(path)
    for part in ("Walls", "Floor", "Ceiling", "Trim"):
        assert f"Building_{part}" not in found
        both = [found[f"Building_{room}_{part}"] for room in ("Kitchen", "Bathroom")]
        assert all(len(o.data.materials) == 1 for o in both)
        assert sum(len(p.vertices) - 2 for o in both for p in o.data.polygons) == triangles[part]
    assert used(found["Building_Kitchen_Walls"]) == ["homebuilder_Wall_1"]
    assert used(found["Building_Bathroom_Walls"]) == ["homebuilder_Wall_2"]
    kitchen, bathroom = (world_box(found[f"Building_{r}_Floor"]) for r in ("Kitchen", "Bathroom"))
    assert kitchen[4] < bathroom[1] or bathroom[4] < kitchen[1]
    assert {"Building_ExteriorWalls", "Building_Roof", "Building_Porch"} <= set(found)
    if engine == "UNREAL":
        assert any(n.startswith("UCX_Building_Kitchen_Floor") for n in found)
        for name in found:
            if name.startswith("UCX_"):
                assert name[4:].rsplit("_", 1)[0] in found, name


def test_unity_gets_groups_and_one_collision(building, tmp_path):  # noqa: F811
    source = two_rooms(building)
    furnish(building)
    door = add(building, DOOR, "SIX_PANEL", (4, 1), (1, 0))
    door.house_builder_door.open_angle = 30
    window = add(building, WINDOW, "PICTURE", (4, 3), (1, 0))
    upper = add_storey(building)
    high = add(upper, WINDOW, "PICTURE", (4, 3), (1, 0))
    rooms = source.house_builder.rooms
    rooms[0].name, rooms[1].name = "Kitchen", "Bathroom"
    bpy.context.view_layer.update()
    hulls = [o for s in (building, upper) for o in with_role(s, "COLLISION")]
    faces = sum(len(p.vertices) - 2 for o in hulls for p in o.data.polygons)
    # Hidden objects have no matrix_world to trust, but the plans that they hang from do.
    corners = [o.parent.matrix_world @ o.matrix_basis @ v.co for o in hulls for v in o.data.vertices]
    low, tall = ([pick(p[i] for p in corners) for i in range(3)] for pick in (min, max))
    shift = (*source.matrix_world.translation.xy, -0.45) * 2
    boxes = {o.name: [v - s for v, s in zip(world_box(o), shift)]
             for o in (door, window, high, *door.children)}
    before = sorted((o.name, o.parent and o.parent.name, tuple(map(tuple, o.matrix_basis)))
                    for o in bpy.data.objects)
    counts = len(bpy.data.objects), len(bpy.data.meshes)

    path = export_building(building, tmp_path, "UNITY", separate_rooms=True)
    assert before == sorted((o.name, o.parent and o.parent.name, tuple(map(tuple, o.matrix_basis)))
                            for o in bpy.data.objects)
    assert counts == (len(bpy.data.objects), len(bpy.data.meshes))

    found = load(path)
    collision, = [o for name, o in found.items() if "Collision" in name]
    assert collision.name == "Building_Collision" and collision.parent is None
    assert sum(len(p.vertices) - 2 for p in collision.data.polygons) == faces
    assert world_box(collision) == pytest.approx(
        [v - s for v, s in zip([*low, *tall], shift)], abs=1e-3)
    group = bpy.data.objects["Building_DoorsAndWindows"]
    assert group.type == "EMPTY" and {o.name for o in group.children} == set(boxes)
    for name, box in boxes.items():
        assert world_box(found[name]) == pytest.approx(box, abs=1e-3), name
    for room in ("Kitchen", "Bathroom"):
        assert {o.name for o in bpy.data.objects[f"Building_{room}"].children} == {
            f"Building_{room}_{part}" for part in ("Walls", "Floor", "Ceiling", "Trim")}
    for obj in bpy.data.objects:  # Nothing arrives turned or scaled, except what stands turned.
        assert tuple(obj.matrix_world.to_scale()) == pytest.approx((1, 1, 1), abs=1e-4), obj.name


@pytest.mark.parametrize("engine", ["UNITY", "UNREAL"])
@pytest.mark.parametrize("upper_shown", [True, False])
def test_collision_of_every_floor_is_at_its_height(  # noqa: F811
        building, tmp_path, engine, upper_shown):
    upper = add_storey(building)
    level = plan_object(upper).location.z
    assert level > 2
    show_up_to(building, upper_shown)
    bpy.context.view_layer.update()
    # Hidden objects have no matrix_world to trust, so the heights come from their meshes.
    tops = [max(v.co.z for o in with_role(s, "COLLISION") for v in o.data.vertices)
            for s in (building, upper)]
    raised = plan_object(building).house_builder_exterior.foundation_height

    found = load(export_building(building, tmp_path, engine))
    marks = ("_Collision", "UCX_")
    heights = [(o.matrix_world @ v.co).z for name, o in found.items()
               if any(m in name for m in marks) for v in o.data.vertices]
    assert min(heights) == pytest.approx(0, abs=1e-3)
    assert max(heights) == pytest.approx(raised + max(tops[0], level + tops[1]), abs=1e-3)
    assert max(heights) > level + 2


def test_houses_from_before_get_solid_roofs_on_export(building, tmp_path):  # noqa: F811
    upper = add_storey(building)
    for storey in (building, upper):
        for hull in with_role(storey, "COLLISION"):
            if hull["house_builder_part"] in {"Roof", "Ceiling"}:
                bpy.data.objects.remove(hull)
        del plan_object(storey)["house_builder_hulls"]
    found = load(export_building(building, tmp_path, "UNITY"))
    collision = next(o for name, o in found.items() if "Collision" in name)
    roof = next(o for name, o in found.items() if name.endswith("_Roof"))
    assert world_box(collision)[5] == pytest.approx(world_box(roof)[5], abs=1e-3)


def test_unity_import_script(building, tmp_path):  # noqa: F811
    bpy.context.scene.house_builder.directory = str(tmp_path)
    assert bpy.ops.house_builder.save_unity_importer() == {"FINISHED"}
    text = (tmp_path / "Editor" / "HouseBuilderImporter.cs").read_text()
    # The script finds things by the names that the export gives them.
    for name in (looks.PREFIX, "_Collision", "_DoorsAndWindows", "_Leaf"):
        assert f'"{name}"' in text


@pytest.mark.parametrize("engine", ["UNITY", "UNREAL", "GLTF"])
def test_exported_materials_are_shared(building, tmp_path, engine):  # noqa: F811
    two_rooms(building)
    furnish(building)
    add(building, WINDOW, "PICTURE", (4, 1), (1, 0))
    add(building, WINDOW, "PICTURE", (4, 3), (1, 0))
    path = export_building(building, tmp_path, engine)
    found = load(path)
    shown = {m.name for o in found.values() if "Collision" not in o.name and "UCX" not in o.name
             for m in o.data.materials}
    assert shown and all(name.startswith("homebuilder_") and name.endswith("_1") for name in shown)
    # The ground is at zero, and everything is where it was.
    assert min(world_box(o)[2] for o in found.values()) == pytest.approx(0, abs=1e-3)


def test_layout_rooms_match_the_list(building):  # noqa: F811
    source = two_rooms(building)
    layer = parts(building)["Floor"].data.attributes["room"]
    assert sorted(d.value for d in layer.data) == [1, 2]
    assert len(Layout(read_plan(source)).rooms) == len(source.house_builder.rooms) == 2


@pytest.mark.parametrize("tool,find", [
    ("exterior_tool.HOUSE_OT_exterior", "pick_storey"), ("stair_tool.HOUSE_OT_place_stairs", "storey")])
def test_tools_find_the_house_when_nothing_is_selected(building, tool, find):
    """Blender's collections raise an error when they are asked for None."""
    import importlib
    from types import SimpleNamespace

    module, name = tool.split(".")
    cls = getattr(importlib.import_module(f"house_builder.{module}"), name)
    stub = SimpleNamespace(home=None, moving=None, on_floor=lambda *_: (1.0, 1.0),
                           walls=lambda source: [((0.0, 0.0), (4.0, 0.0))])
    assert getattr(cls, find)(stub, None) == building
