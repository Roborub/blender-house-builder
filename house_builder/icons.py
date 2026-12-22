"""Pictures of the door and window designs, drawn from their own meshes."""

from __future__ import annotations

import math

import bpy
import bpy.utils.previews
import numpy as np

from .materials import GLASS, LOOKS, WALL
from .opening_mesh import door_frame_mesh, door_leaves, window_mesh
from .opening_params import DESIGNS, DOOR, OpeningParams

SIZE = 128
FINE = 2  # Drawn this much larger, then averaged, for smooth edges.
MARGIN = 0.08
EDGE = 0.004  # Metres of depth between two pixels that get a line.
LIGHT = (-0.45, -0.75, 0.5)  # Towards the light. The front of an opening faces -Y.

_previews = None
_items: dict = {}


def picture(params: OpeningParams, size: int = SIZE) -> np.ndarray:
    """The front of a door or window as RGBA rows, from the bottom up."""
    thickness = 0.1
    meshes = [(window_mesh(params, thickness), 0.0)]
    if params.kind == DOOR:
        meshes = [(door_frame_mesh(params, thickness), 0.0)]
        meshes += [(leaf.mesh, leaf.hinge) for leaf in door_leaves(params, thickness)]
    faces = [
        ([(x + shift, y, z) for x, y, z in mesh.points(i)], mesh.normal(i), mesh.materials[i])
        for mesh, shift in meshes for i in range(len(mesh.faces))
    ]
    xs = [p[0] for points, _, _ in faces for p in points]
    zs = [p[2] for points, _, _ in faces for p in points]
    span = max(max(xs) - min(xs), max(zs) - min(zs)) * (1 + 2 * MARGIN)
    x0 = (min(xs) + max(xs) - span) / 2
    z0 = (min(zs) + max(zs) - span) / 2

    n = size * FINE
    scale = n / span
    centres = (np.arange(n) + 0.5) / scale
    color = np.empty((n, n, 3))
    color[:] = np.array(LOOKS[WALL][0]) * 0.55
    depth = np.full((n, n), np.inf)
    brightness = math.dist(LIGHT, (0, 0, 0))
    for points, normal, material in faces:
        if normal[1] > -1e-3:
            continue  # Faces away.
        px, pz = [p[0] for p in points], [p[2] for p in points]
        i0, i1 = (np.searchsorted(centres, v - x0) for v in (min(px), max(px)))
        j0, j1 = (np.searchsorted(centres, v - z0) for v in (min(pz), max(pz)))
        if i0 == i1 or j0 == j1:
            continue
        x, z = np.meshgrid(centres[i0:i1] + x0, centres[j0:j1] + z0)
        inside = np.zeros(x.shape, bool)
        for (ax, _, az), (bx, _, bz) in zip(points, points[1:] + points[:1]):
            if az != bz:
                inside ^= ((az > z) != (bz > z)) & (x < ax + (z - az) * (bx - ax) / (bz - az))
        a = points[0]
        y = a[1] - ((x - a[0]) * normal[0] + (z - a[2]) * normal[2]) / normal[1]
        window = (slice(j0, j1), slice(i0, i1))
        inside &= y < depth[window]
        shade = sum(a * b for a, b in zip(normal, LIGHT)) / brightness
        tint = np.array(LOOKS[material][0]) * (0.35 + 0.8 * max(shade, 0.0))
        if material == GLASS:  # A slanted reflection.
            tint = np.where(((x + z) % 0.7 < 0.18)[..., None], tint * 1.25, tint)
        depth[window] = np.where(inside, y, depth[window])
        color[window] = np.where(inside[..., None], tint, color[window])
    # Lines where the depth jumps make panels of one colour readable.
    known = np.where(np.isfinite(depth), depth, 1.0)
    edges = np.zeros((n, n), bool)
    edges[1:] |= np.abs(np.diff(known, axis=0)) > EDGE
    edges[:, 1:] |= np.abs(np.diff(known, axis=1)) > EDGE
    color[edges] *= 0.55
    color = color.reshape(size, FINE, size, FINE, 3).mean((1, 3))
    result = np.ones((size, size, 4), np.float32)
    result[..., :3] = np.clip(color, 0, 1) ** (1 / 2.2)
    return result


def design_items(kind: str):
    """The items of a design menu. Blender needs them to stay in memory."""
    global _previews
    if kind not in _items:
        if _previews is None and not bpy.app.background:
            _previews = bpy.utils.previews.new()
        items = []
        for i, (name, label, text, params) in enumerate(DESIGNS[kind]):
            icon = 0
            if _previews is not None:
                preview = _previews.new(f"{kind}_{name}")
                preview.image_size = (SIZE, SIZE)
                preview.image_pixels_float.foreach_set(picture(params).ravel())
                icon = preview.icon_id
            items.append((name, label, text, icon, i))
        _items[kind] = items
    return _items[kind]


def unregister():
    global _previews
    _items.clear()
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None
