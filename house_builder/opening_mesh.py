"""Turns door and window settings into meshes. No ``bpy``.

A door or window is seen from its front: x runs right, z runs up from the middle of
the hole's bottom edge, and y runs through the wall, away from the viewer.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .materials import DOOR as DOOR_LOOK
from .materials import GLASS, METAL, SHUTTER, TRIM
from .materials import WINDOW as WINDOW_LOOK
from .meshdata import MeshData
from .opening_params import DOOR, OpeningParams
from .plan import Point
from .polygons import clip, mitres

ARC_STEPS = 12  # Even, so that one corner is exactly at the top.
GLASS_THICKNESS = 0.006
DOOR_THICKNESS = 0.04
SASH_DEPTH = 0.035
CLEARANCE = 0.0015  # Beside two parts that meet.
HANDLE_HEIGHT = 1.0


@dataclass(frozen=True)
class Region:
    """A box whose top and bottom may bulge outwards along a circle around x = 0."""

    x0: float
    x1: float
    z0: float
    z1: float
    top: tuple[float, float] | None = None  # Height of the circle's centre, and radius.
    bottom: tuple[float, float] | None = None

    @classmethod
    def of(cls, p: OpeningParams) -> "Region":
        half = p.width / 2
        if p.shape == "SQUARE":
            return cls(-half, half, 0.0, p.height)
        rise = half if p.shape == "ROUND" else min(p.arch_height, half, p.height * 0.6)
        radius = (half**2 + rise**2) / (2 * rise)
        bottom = (radius, radius) if p.shape == "ROUND" else None
        return cls(-half, half, 0.0, p.height, (p.height - radius, radius), bottom)

    def inset(self, d: float) -> "Region":
        def shrink(circle):
            return circle and (circle[0], circle[1] - d)

        return Region(self.x0 + d, self.x1 - d, self.z0 + d, self.z1 - d,
                      shrink(self.top), shrink(self.bottom))

    def part(self, x0: float, x1: float, z0: float, z1: float) -> "Region":
        cut = replace(self, x0=max(x0, self.x0), x1=min(x1, self.x1),
                      z0=max(z0, self.z0), z1=min(z1, self.z1))
        if cut.top and cut.z1 <= min(cut._top(cut.x0), cut._top(cut.x1)):
            cut = replace(cut, top=None)
        if cut.bottom and cut.z0 >= max(cut._bottom(cut.x0), cut._bottom(cut.x1)):
            cut = replace(cut, bottom=None)
        return cut

    def _top(self, x: float) -> float:
        z, radius = self.top
        return z + math.sqrt(max(0.0, radius**2 - x**2))

    def _bottom(self, x: float) -> float:
        z, radius = self.bottom
        return z - math.sqrt(max(0.0, radius**2 - x**2))

    @property
    def spring(self) -> float:
        """Where a curved top begins, or the top itself."""
        return self._top(self.x1) if self.top else self.z1

    @property
    def foot(self) -> float:
        """Where a curved bottom ends, or the bottom itself."""
        return self._bottom(self.x1) if self.bottom else self.z0

    def outline(self, merge: bool = True) -> list[Point]:
        """Counter-clockwise from the bottom right.

        Without ``merge``, corners on the same spot stay, so that insets match up.
        """
        def arc(circle, height, limit):
            radius = circle[1]
            a, b = (math.acos(max(-1.0, min(1.0, x / radius))) for x in (self.x1, self.x0))
            xs = [radius * math.cos(a + (b - a) * i / ARC_STEPS) for i in range(ARC_STEPS + 1)]
            xs[0], xs[-1] = self.x1, self.x0
            xs[ARC_STEPS // 2] = 0.0 if abs(self.x0 + self.x1) < 1e-9 else xs[ARC_STEPS // 2]
            return [(x, limit(height(x))) for x in xs]

        if self.top:
            upper = arc(self.top, self._top, lambda z: min(z, self.z1))
        else:
            upper = [(self.x1, self.z1), (self.x0, self.z1)]
        if self.bottom:
            lower = arc(self.bottom, self._bottom, lambda z: max(z, self.z0))[::-1]
        else:
            lower = [(self.x0, self.z0), (self.x1, self.z0)]
        points = [lower[-1], *upper, *lower[:-1]]
        if not merge:
            return points
        return [p for i, p in enumerate(points) if math.dist(p, points[i - 1]) > 1e-6]


# Flat shapes


def clip_box(polygon, x0, x1, z0, z1):
    for p, normal in (((x0, z0), (1, 0)), ((x1, z1), (-1, 0)), ((x0, z0), (0, 1)),
                      ((x1, z1), (0, -1))):
        polygon = polygon and clip(polygon, p, normal)
    return polygon


def clip_strip(polygon, p, direction, width):
    """The part of a polygon within half of ``width`` of a line."""
    n = (-direction[1], direction[0])
    h = width / 2
    polygon = polygon and clip(polygon, (p[0] - n[0] * h, p[1] - n[1] * h), n)
    return polygon and clip(polygon, (p[0] + n[0] * h, p[1] + n[1] * h), (-n[0], -n[1]))


def shrink(polygon, d):
    """Move every edge of a convex polygon inwards. None if that is too much."""
    moved = [(p[0] + m[0] * d, p[1] + m[1] * d) for p, m in zip(polygon, mitres(polygon))]
    for i in range(len(polygon)):
        a, b, c, e = polygon[i - 1], polygon[i], moved[i - 1], moved[i]
        if (b[0] - a[0]) * (e[0] - c[0]) + (b[1] - a[1]) * (e[1] - c[1]) <= 1e-9:
            return None
    return moved


# Solid shapes


def _at(p: Point, y: float):
    return (p[0], y, p[1])


def _flat(mesh, polygon, y, facing, material):
    mesh.face([_at(p, y) for p in polygon], (0, facing, 0), material)


def ring(mesh: MeshData, region: Region, profile, material, open_bottom=False, hidden=()):
    """Run a closed profile of (inset, y) points around a region.

    ``hidden`` lists the profile's sides that nobody can see. With ``open_bottom`` the
    ring stands on its bottom edge like a door frame.
    """
    loops = []
    for inset, y in profile:
        points = region.inset(inset).outline(merge=False)
        if open_bottom:
            points[0] = (points[0][0], region.z0)
            points[-1] = (points[-1][0], region.z0)
        loops.append([_at(p, y) for p in points])
    middle = [sum(c) / len(profile) for c in zip(*profile)]
    count = len(loops[0])
    for i in range(count - 1 if open_bottom else count):
        j = (i + 1) % count
        a, b = max(((loop[i], loop[j]) for loop in loops), key=lambda e: math.dist(*e))
        length = math.dist(a, b)
        if length < 1e-6:
            continue
        inwards = (-(b[2] - a[2]) / length, (b[0] - a[0]) / length)
        for k, (p, q) in enumerate(zip(profile, profile[1:] + profile[:1])):
            if k in hidden:
                continue
            m = (k + 1) % len(profile)
            out = (q[1] - p[1], p[0] - q[0])
            if out[0] * (p[0] - middle[0]) + out[1] * (p[1] - middle[1]) < 0:
                out = (-out[0], -out[1])
            corners = [loops[k][i], loops[k][j], loops[m][j], loops[m][i]]
            corners = [c for n, c in enumerate(corners) if math.dist(c, corners[n - 1]) > 1e-6]
            if len(corners) > 2:
                mesh.face(corners, (inwards[0] * out[0], out[1], inwards[1] * out[0]), material)


def slab(mesh, polygon, y0, y1, material, along=None, back=True):
    """Give a polygon thickness. ``along`` keeps only the sides in that direction."""
    _flat(mesh, polygon, y0, -1, material)
    if back:
        _flat(mesh, polygon, y1, 1, material)
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        if along and abs(d[0] * along[1] - d[1] * along[0]) > 1e-4:
            continue
        mesh.face([_at(a, y0), _at(b, y0), _at(b, y1), _at(a, y1)], (d[1], 0, -d[0]), material)


# Parts of a door or window


def _surround(mesh, p: OpeningParams, hole: Region, thickness: float):
    """The matte trim around the hole and the sill, on both sides of the wall."""
    w, d = p.casing_width, p.casing_depth
    for s in (-1, 1):
        wall = s * thickness / 2
        if w > 1e-4:
            profile = [(-w, wall), (-w, wall + s * d), (-w * 0.15, wall + s * d),
                       (0, wall + s * d * 0.6), (0, wall)]
            standing = p.kind == DOOR or p.has_sill
            ring(mesh, hole, profile, TRIM, open_bottom=standing, hidden=(4,))
        if p.has_sill:
            half = p.width / 2 + sill_overhang(p)
            low, high = sorted((wall, wall + s * p.sill_depth))
            mesh.box((-half, low, -p.sill_height), (half, high, 0), TRIM,
                     skip=("+y" if s < 0 else "-y",))


def sill_overhang(p: OpeningParams) -> float:
    return p.casing_width + 0.025


def _steps(low, high, count, bar, first=0.0):
    """Centres of the bars that split a length into ``count`` parts."""
    if count < 2:
        return []
    free = high - low
    if first > 0 and count > 1:
        first = min(first, free - (count - 1) * bar * 1.5)
        start = low + first + bar / 2
        rest = (high - start + bar / 2) / (count - 1)
        return [start + rest * i for i in range(count - 1)]
    part = (free + bar) / count
    return [low - bar / 2 + part * i for i in range(1, count)]


def _bar_limit(width, free, count):
    """Keep room for the panels between the bars."""
    return min(width, free / count * 0.6)


def _grid(mesh, region, columns, rows, bar, first, y0, y1, material):
    """Bars across a region. Returns the cells between them as (row, polygon)."""
    outline = region.outline()
    bar_x = _bar_limit(bar, region.x1 - region.x0, columns)
    bar_z = _bar_limit(bar, region.z1 - region.z0, rows)
    xs = _steps(region.x0, region.x1, columns, bar_x)
    zs = _steps(region.z0, region.z1, rows, bar_z, first)
    for x in xs:
        piece = clip_strip(outline, (x, 0), (0, 1), bar_x)
        if piece:
            slab(mesh, piece, y0, y1, material, along=(0, 1))
    cells = []
    sides = [region.x0 - 1, *(x + s * bar_x / 2 for x in xs for s in (-1, 1)), region.x1 + 1]
    levels = [region.z0 - 1, *(z + s * bar_z / 2 for z in zs for s in (-1, 1)), region.z1 + 1]
    for x0, x1 in zip(sides[::2], sides[1::2]):
        column = clip_box(outline, x0, x1, region.z0 - 1, region.z1 + 1)
        for z in zs:
            piece = column and clip_strip(column, (0, z), (1, 0), bar_z)
            if piece:
                slab(mesh, piece, y0, y1, material, along=(1, 0))
        for row, (z0, z1) in enumerate(zip(levels[::2], levels[1::2])):
            cell = column and clip_box(column, x0, x1, z0, z1)
            if cell:
                cells.append((row, cell))
    return cells


def _glass(mesh, polygon, y):
    for s in (-1, 1):
        _flat(mesh, polygon, y + s * GLASS_THICKNESS / 2, s, GLASS)


def _line(mesh, outline, p, direction, width, y, depth):
    piece = clip_strip(outline, p, direction, width)
    if piece:
        slab(mesh, piece, y - depth / 2, y + depth / 2, WINDOW_LOOK, along=direction)


def _panes(mesh, p: OpeningParams, region: Region, y: float, depth: float):
    """Glass with bars in the chosen pattern."""
    outline = region.outline()
    _glass(mesh, outline, y)
    width, height = region.x1 - region.x0, region.z1 - region.z0
    bar = min(p.bar_width, width / 6, height / 6)
    if p.pattern == "PRAIRIE":
        margin = 0.2 * min(width, height)
        for x in (region.x0 + margin, region.x1 - margin):
            _line(mesh, outline, (x, 0), (0, 1), bar, y, depth)
        for z in (region.z0 + margin, region.z1 - margin):  # Thinner, so no faces overlap.
            _line(mesh, outline, (0, z), (1, 0), bar, y, depth * 0.9)
    elif p.pattern == "DIAMOND":
        dx, dz = width / p.columns, height / p.rows
        length = math.hypot(dx, dz)
        for s in (-1, 1):
            direction = (s * dx / length, dz / length)
            for i in range(-p.rows - 1, p.columns + p.rows + 2):
                start = (region.x0 + (i + 0.5) * dx, region.z0)
                _line(mesh, outline, start, direction, bar, y, depth * (1 if s > 0 else 0.9))
    elif p.pattern == "SUNBURST" and region.top:
        spring = max(region.spring, region.z0 + bar)
        _line(mesh, outline, (0, spring), (1, 0), bar, y, depth)
        fan = clip(outline, (0, spring + bar / 2), (0, 1))
        rays = max(2, p.columns)
        for i in range(1, rays):
            angle = math.pi * i / rays
            direction = (math.cos(angle), math.sin(angle))
            _line(mesh, fan, (0, spring), direction, bar, y, depth * (0.9 - 0.02 * i))
        below = replace(region, z1=spring - bar / 2, top=None)
        if below.z1 > below.z0 + bar:
            rows, columns = max(1, p.rows - 1), max(1, p.columns // 2)
            _grid(mesh, below, columns, rows, bar, 0, y - depth / 2, y + depth / 2, WINDOW_LOOK)
    else:
        _grid(mesh, region, p.columns, p.rows, bar, 0, y - depth / 2, y + depth / 2, WINDOW_LOOK)


def _frame_width(p: OpeningParams) -> float:
    return min(p.frame_width, p.width * 0.15, p.height * 0.15)


def shutter_mesh(p: OpeningParams, thickness: float, behind: bool = False) -> MeshData:
    """Open shutters beside a window, on its front or ``behind`` it."""
    mesh = MeshData()
    side = 1 if behind else -1
    hole = Region.of(p)
    gap = p.casing_width + 0.01
    width, top = p.width / 2, hole.spring if p.shape == "ARCH" else hole.z1
    frame = min(0.06, width * 0.2, top * 0.2)

    def board(x0, x1, z0, z1, deep, first=0.0):
        y0, y1 = sorted((side * (thickness / 2 + first), side * (thickness / 2 + deep)))
        slab(mesh, [(x0, z0), (x1, z0), (x1, z1), (x0, z1)], y0, y1, SHUTTER, back=True)

    for x0 in (hole.x0 - gap - width, hole.x1 + gap):
        x1 = x0 + width
        if p.shutters == "BOARDS":
            count = max(2, round(width / 0.14))
            for k in range(count):
                u0, u1 = (x0 + width * (k + c) / count for c in (0, 1))
                board(u0 + 0.002, u1 - 0.002, 0.0, top, 0.05)
            for z in (top * 0.2, top * 0.8):
                board(x0 + 0.02, x1 - 0.02, z - 0.04, z + 0.04, 0.07, 0.05)
            continue
        board(x0, x0 + frame, 0.0, top, 0.065)
        board(x1 - frame, x1, 0.0, top, 0.065)
        rails = [0.0, (top - frame) / 2, top - frame]
        for z in rails:
            board(x0 + frame, x1 - frame, z, z + frame, 0.065)
        for low, high in zip(rails, rails[1:]):
            low += frame
            board(x0 + frame, x1 - frame, low, high, 0.045)
            if p.shutters == "PANELS":
                edge = min(0.04, (high - low) * 0.2, width * 0.15)
                board(x0 + frame + edge, x1 - frame - edge, low + edge, high - edge, 0.055, 0.045)
                continue
            count = max(2, round((high - low) / 0.05))
            for k in range(count):  # Each slat stands out at its lower edge.
                z0, z1 = (low + (high - low) * (k + c) / count for c in (0.0, 0.95))
                y0, y1 = (side * (thickness / 2 + d) for d in (0.046, 0.064))
                a, b = x0 + frame, x1 - frame
                mesh.face([(a, y1, z0), (b, y1, z0), (b, y0, z1), (a, y0, z1)],
                          (0.0, side, 0.3), SHUTTER)
                mesh.face([(a, y1, z0), (b, y1, z0), (b, y0, z0), (a, y0, z0)],
                          (0.0, 0.0, -1.0), SHUTTER)
    return mesh


def window_mesh(p: OpeningParams, thickness: float) -> MeshData:
    mesh = MeshData()
    hole = Region.of(p)
    _surround(mesh, p, hole, thickness)
    depth = min(SASH_DEPTH, thickness * 0.4)
    frame = _frame_width(p)
    deep = depth * (1.1 if p.sashes in {"HUNG", "SLIDING"} else 0.8)
    ring(mesh, hole, [(0, -deep), (0, deep), (frame, deep), (frame, -deep)], WINDOW_LOOK,
         hidden=(0,))
    inner = hole.inset(frame)
    width, height = inner.x1 - inner.x0, inner.z1 - inner.z0
    count = p.sash_count if p.sashes in {"CASEMENT", "SLIDING"} else 1
    parts = 2 if p.sashes == "HUNG" else 1
    border = min(p.border, width / count * 0.3, height / parts * 0.3)
    if p.sashes == "FIXED":
        sashes = [(inner, 0.0)]
        border = 0.0
    elif p.sashes == "HUNG":
        middle = min(inner.z0 + height / 2, inner.spring - border / 2)
        middle = max(middle, inner.foot + border / 2)
        sashes = [
            (inner.part(inner.x0, inner.x1, middle - border / 2, inner.z1), -depth / 2),
            (inner.part(inner.x0, inner.x1, inner.z0, middle + border / 2), depth / 2),
        ]
    else:
        overlap = border / 2 if p.sashes == "SLIDING" else 0.0
        sashes = []
        for i in range(count):
            x0, x1 = (inner.x0 + width * k / count for k in (i, i + 1))
            y = (depth / 2 if i % 2 else -depth / 2) if p.sashes == "SLIDING" else 0.0
            overlap = overlap or -CLEARANCE
            sashes.append((inner.part(x0 - overlap, x1 + overlap, inner.z0, inner.z1), y))
    for region, y in sashes:
        if border > 1e-4:
            a, b = y - depth / 2, y + depth / 2
            ring(mesh, region, [(0, a), (0, b), (border, b), (border, a)], WINDOW_LOOK)
            region = region.inset(border)
        _panes(mesh, p, region, y, depth * 0.7)
    return mesh


def door_frame_mesh(p: OpeningParams, thickness: float) -> MeshData:
    mesh = MeshData()
    hole = Region.of(p)
    _surround(mesh, p, hole, thickness)
    deep, frame = thickness * 0.49, _frame_width(p)
    ring(mesh, hole, [(0, -deep), (0, deep), (frame, deep), (frame, -deep)], TRIM,
         open_bottom=True, hidden=(0,))
    return mesh


@dataclass(frozen=True)
class Leaf:
    """A door that turns around ``hinge``, which is the mesh's own origin."""

    mesh: MeshData
    hinge: float
    turn: float  # Radians around z.


def door_leaves(p: OpeningParams, thickness: float) -> list[Leaf]:
    if p.face == "NONE":
        return []
    region = replace(Region.of(p).inset(_frame_width(p)), z0=0.005)
    if p.leaves == 2:
        sides = [(region.part(region.x0, -CLEARANCE, 0, 99), False), (region.part(CLEARANCE, region.x1, 0, 99), True)]
    else:
        sides = [(region, p.hinge_right)]
    leaves = []
    for part, right in sides:
        mesh = MeshData()
        _leaf(mesh, p, part, min(DOOR_THICKNESS, thickness * 0.8), right)
        hinge = part.x1 if right else part.x0
        mesh.move((-hinge, 0.0, 0.0))
        turn = math.radians(p.open_angle) * (-1 if right else 1)
        leaves.append(Leaf(mesh, hinge, turn))
    return leaves


def _leaf(mesh, p: OpeningParams, region: Region, thickness: float, hinge_right: bool):
    half = thickness / 2
    width, height = region.x1 - region.x0, region.z1 - region.z0
    if p.face == "FLUSH":
        slab(mesh, region.outline(), -half, half, DOOR_LOOK)
    elif p.face == "PLANKS":
        _planks(mesh, p, region, half)
    else:
        border = min(p.border, width * 0.3, height * 0.2)
        inner = region
        if border > 1e-4:
            ring(mesh, region, [(0, -half), (0, half), (border, half), (border, -half)], DOOR_LOOK)
            inner = region.inset(border)
        cells = _grid(mesh, inner, p.columns, p.rows, p.bar_width, p.panel_height, -half, half,
                      DOOR_LOOK)
        for row, cell in cells:
            if row >= p.rows - p.glass_rows:
                _glass(mesh, cell, 0)
            else:
                _panel(mesh, cell, half, p.panel_style)
    _handle(mesh, p, region, half, hinge_right)


def _panel(mesh, cell, half, style):
    low, high = half * 0.45, half * 0.85
    outer = shrink(cell, 0.018) if style == "RAISED" else None
    inner = outer and shrink(outer, 0.03)
    for s in (-1, 1):
        if not inner:
            _flat(mesh, cell, s * low, s, DOOR_LOOK)
            continue
        for a, b, ya, yb in ((cell, outer, low, low), (outer, inner, low, high)):
            for i in range(len(cell)):
                points = [_at(a[i - 1], s * ya), _at(a[i], s * ya),
                          _at(b[i], s * yb), _at(b[i - 1], s * yb)]
                mesh.face(points, (0, s, 0), DOOR_LOOK)
        _flat(mesh, inner, s * high, s, DOOR_LOOK)


def _planks(mesh, p: OpeningParams, region: Region, half: float):
    outline = region.outline()
    groove = min(0.006, half * 0.4)
    slab(mesh, outline, -half + groove, half - groove, DOOR_LOOK)
    width = (region.x1 - region.x0) / p.columns
    for i in range(p.columns):
        x = region.x0 + width * i
        board = clip_box(outline, x, x + width, region.z0 - 1, region.z1 + 1)
        top = board and shrink(board, groove)
        if not top:
            continue
        for s in (-1, 1):
            for k in range(len(board)):
                points = [_at(board[k - 1], s * (half - groove)), _at(board[k], s * (half - groove)),
                          _at(top[k], s * half), _at(top[k - 1], s * half)]
                mesh.face(points, (0, s, 0), DOOR_LOOK)
            _flat(mesh, top, s * half, s, DOOR_LOOK)
    if p.braces:
        _braces(mesh, p, region, half)


def _braces(mesh, p, region, half):
    """Level boards with a slanted one between each pair, on the back."""
    height = region.spring - region.z0
    board = min(0.12, height / 6)
    count = max(2, min(p.rows + 1, int(height / board / 2)))
    x0, x1 = region.x0 + 0.02, region.x1 - 0.02
    low, high = region.z0 + 0.15, region.z0 + height - 0.15
    levels = [low + (high - low) * i / (count - 1) for i in range(count)]
    for z in levels:
        box = [(x0, z - board / 2), (x1, z - board / 2), (x1, z + board / 2), (x0, z + board / 2)]
        slab(mesh, box, half, half + 0.02, DOOR_LOOK)
    for a, b in zip(levels, levels[1:]):
        a, b = a + board / 2, b - board / 2
        box = [(x0, a), (x1, a), (x1, b), (x0, b)]
        length = math.dist((x0, a), (x1, b))
        direction = ((x1 - x0) / length, (b - a) / length)
        piece = clip_strip(box, (x0, a), direction, board)
        if piece:
            slab(mesh, piece, half, half + 0.02, DOOR_LOOK)


def _handle(mesh, p: OpeningParams, region: Region, half: float, hinge_right: bool):
    if p.handle == "NONE":
        return
    side = -1 if hinge_right else 1  # Towards the edge that opens.
    edge = region.x0 if hinge_right else region.x1
    x = edge - side * min(0.06, (region.x1 - region.x0) / 4)
    z = region.z0 + min(HANDLE_HEIGHT, (region.z1 - region.z0) * 0.55)
    for s in (-1, 1):
        if p.handle == "PULL":
            long = min(0.25, (region.z1 - region.z0) * 0.2)
            y0, y1 = sorted((s * (half + 0.035), s * (half + 0.055)))
            mesh.box((x - 0.01, y0, z - long), (x + 0.01, y1, z + long), METAL)
            for end in (z - long * 0.8, z + long * 0.8):
                y0, y1 = sorted((s * half, s * (half + 0.035)))
                mesh.box((x - 0.008, y0, end - 0.01), (x + 0.008, y1, end + 0.01), METAL,
                         skip=("-y", "+y"))
            continue
        _lathe(mesh, (x, z), s, half, [(0.03, 0.0), (0.03, 0.008), (0.012, 0.012)])
        if p.handle == "KNOB":
            _lathe(mesh, (x, z), s, half,
                   [(0.012, 0.012), (0.012, 0.03), (0.027, 0.042), (0.027, 0.055), (0.014, 0.064),
                    (0.0, 0.064)])
        else:
            y0, y1 = sorted((s * (half + 0.012), s * (half + 0.05)))
            mesh.box((x - 0.009, y0, z - 0.009), (x + 0.009, y1, z + 0.009), METAL,
                     skip=("-y" if s > 0 else "+y",))
            tip = x - side * 0.11
            y0, y1 = sorted((s * (half + 0.032), s * (half + 0.05)))
            root = x - side * 0.009
            mesh.box((min(tip, root), y0, z - 0.009), (max(tip, root), y1, z + 0.009), METAL,
                     skip=("+x" if root > tip else "-x",))


def _lathe(mesh, centre, side, half, profile, count=10):
    """Turn (radius, distance from the door) points around an axis through the door."""
    def at(i, radius, out):
        angle = math.tau * i / count
        return (centre[0] + radius * math.cos(angle), side * (half + out),
                centre[1] + radius * math.sin(angle))

    for (r0, d0), (r1, d1) in zip(profile, profile[1:]):
        if r1 == 0:
            mesh.face([at(i, r0, d0) for i in range(count)], (0, side, 0), METAL)
            continue
        for i in range(count):
            angle = math.tau * (i + 0.5) / count
            out, up = d1 - d0, r0 - r1
            points = [at(i, r0, d0), at(i + 1, r0, d0), at(i + 1, r1, d1), at(i, r1, d1)]
            mesh.face(points, (math.cos(angle) * out, side * up, math.sin(angle) * out), METAL)
