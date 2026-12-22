"""Render the preview image in docs/. Needs a Blender build with Cycles.

    blender --background --python scripts/render_preview.py
"""

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

from house_builder.builder import build_house, house_objects  # noqa: E402
from house_builder.params import HouseParams  # noqa: E402


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    houses = [
        HouseParams(),
        HouseParams(width=11, depth=7, floors=2, window_spacing=2.2),
        HouseParams(width=6, depth=6, floors=3, roof_pitch=45, roof_overhang=0.3),
    ]
    x = 0.0
    for params in houses:
        build_house(params, location=(x + params.width / 2, params.depth / 2, 0))
        x += params.width + 3
    centre = (x - 3) / 2
    # The same house at each LOD, in front.
    x = centre - 12
    for lod in range(3):
        house = build_house(houses[0], f"Lod{lod}", location=(x, -15, 0))
        for i, obj in enumerate(house_objects(house, "LOD")):
            obj.hide_render = i != lod
        x += 12

    bpy.ops.mesh.primitive_plane_add(size=300)
    ground = bpy.data.materials.new("Ground")
    if not ground.node_tree:
        ground.use_nodes = True
    shader = next(n for n in ground.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (0.16, 0.22, 0.09, 1)
    shader.inputs["Roughness"].default_value = 1
    bpy.context.object.data.materials.append(ground)

    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy, sun.data.angle = 3.5, 0.03
    sun.rotation_euler = (math.radians(48), 0, math.radians(35))
    scene.collection.objects.link(sun)
    scene.world = bpy.data.worlds.new("Sky")
    if not scene.world.node_tree:
        scene.world.use_nodes = True
    sky = next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND")
    sky.inputs["Color"].default_value = (0.5, 0.65, 0.85, 1)
    sky.inputs["Strength"].default_value = 0.7

    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    camera.location = (centre + 10, -62, 21)
    look = Vector((centre, -5, 3.4)) - camera.location
    camera.rotation_euler = look.to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = 50
    scene.collection.objects.link(camera)
    scene.camera = camera

    scene.render.engine = "CYCLES"
    scene.cycles.samples = 48
    scene.cycles.use_denoising = True
    scene.render.resolution_x, scene.render.resolution_y = 1600, 900
    scene.view_settings.view_transform = "Standard"
    scene.render.filepath = str(ROOT / "docs" / "preview.png")
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
