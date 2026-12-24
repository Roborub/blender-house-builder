"""A small mesh container that tracks UVs while geometry is built. No ``bpy``."""

from __future__ import annotations

import math

Vec = tuple[float, float, float]

# Gap between lightmap islands, as a fraction of the lightmap (4 px at 1024).
LIGHTMAP_PADDING = 4 / 1024


def add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a: Vec, s: float) -> Vec:
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec, b: Vec) -> Vec:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def normalize(a: Vec) -> Vec:
    return scale(a, 1 / math.sqrt(dot(a, a)))


def face_normal(points: list[Vec]) -> Vec:
    """Normal of a flat face with any number of corners, inward ones included."""
    # Written out, because every face goes through here several times.
    x0, y0, z0 = points[0]
    nx = ny = nz = 0.0
    ax, ay, az = points[1][0] - x0, points[1][1] - y0, points[1][2] - z0
    for x, y, z in points[2:]:
        bx, by, bz = x - x0, y - y0, z - z0
        nx += ay * bz - az * by
        ny += az * bx - ax * bz
        nz += ax * by - ay * bx
        ax, ay, az = bx, by, bz
    size = 1 / math.sqrt(nx * nx + ny * ny + nz * nz)
    return nx * size, ny * size, nz * size


class MeshData:
    """Welded vertices plus faces with a material and an island each.

    Faces in one island are coplanar, or unrolled from a curve, and stay joined in the
    lightmap. Faces added without an island get their own.
    """

    def __init__(self) -> None:
        self.vertices: list[Vec] = []
        self.faces: list[tuple[int, ...]] = []
        self.materials: list[str] = []
        self.islands: list[int] = []
        self.rooms: list[int] = []  # The number of the room that each face is in, or -1.
        self._lookup: dict[tuple[int, int, int], int] = {}
        self._island_count = 0
        self._shifts: dict[int, float] = {}  # Sideways, for faces unrolled from a curve.

    def copy(self) -> "MeshData":
        made = MeshData()
        for name, value in vars(self).items():
            setattr(made, name, value if isinstance(value, int) else value.copy())
        return made

    def new_island(self) -> int:
        self._island_count += 1
        return self._island_count - 1

    def _vertex(self, p: Vec) -> int:
        key = (round(p[0] * 1e5), round(p[1] * 1e5), round(p[2] * 1e5))
        found = self._lookup.get(key)
        if found is None:
            found = self._lookup[key] = len(self.vertices)
            self.vertices.append(p)
        return found

    def face(self, points: list[Vec], outward: Vec, material: str, island: int | None = None,
             start: float | None = None, shift: float | None = None):
        """Add a flat face, winding it so its normal points along ``outward``.

        ``start`` is where the texture is, in metres, at the first point. A part of a face from
        another mesh has the ``shift`` that shift_of gives there.
        """
        if shift is not None:
            self._shifts[len(self.faces)] = shift
        if start is not None:
            u = normalize(cross((0.0, 0.0, 1.0), outward))
            self._shifts[len(self.faces)] = start - dot(points[0], u)
        if dot(face_normal(points), outward) < 0:
            points = points[::-1]
        self.faces.append(tuple([self._vertex(p) for p in points]))
        material, _, room = material.partition("\n")  # See in_room.
        self.materials.append(material)
        self.rooms.append(int(room or -1))
        self.islands.append(self.new_island() if island is None else island)

    def shift_of(self, face: int) -> float | None:
        return self._shifts.get(face)

    def box(self, low: Vec, high: Vec, material: str, skip: tuple[str, ...] = ()):
        """Axis-aligned box. ``skip`` names hidden sides such as ``-z``."""
        for axis, name in enumerate("xyz"):
            a, b = [i for i in range(3) if i != axis]
            for sign, plane in ((-1, low[axis]), (1, high[axis])):
                if ("-" if sign < 0 else "+") + name in skip:
                    continue
                points = []
                for pa, pb in ((low, low), (high, low), (high, high), (low, high)):
                    p = [0.0, 0.0, 0.0]
                    p[axis], p[a], p[b] = plane, pa[a], pb[b]
                    points.append(tuple(p))
                outward = [0.0, 0.0, 0.0]
                outward[axis] = sign
                self.face(points, tuple(outward), material)

    def move(self, offset: Vec) -> None:
        """Move everything. Faces keep their vertices, so this comes last."""
        self.vertices = [add(v, offset) for v in self.vertices]
        self._lookup.clear()

    def paint(self, choices: dict[str, str]) -> None:
        """Swap the kinds of materials for chosen ones."""
        self.materials = [choices.get(m, m) for m in self.materials]

    def take(self, other: "MeshData", chosen) -> None:
        """Add those faces of another mesh for which ``chosen`` is true."""
        islands: dict[int, int] = {}
        place: dict[int, int] = {}  # Of each vertex in this mesh.
        for i, use in enumerate(chosen):
            if not use:
                continue
            if i in other._shifts:
                self._shifts[len(self.faces)] = other._shifts[i]
            for v in other.faces[i]:
                if v not in place:
                    place[v] = self._vertex(other.vertices[v])
            self.faces.append(tuple([place[v] for v in other.faces[i]]))
            self.materials.append(other.materials[i])
            self.rooms.append(other.rooms[i])
            island = other.islands[i]
            if island not in islands:
                islands[island] = self.new_island()
            self.islands.append(islands[island])

    def points(self, index: int) -> list[Vec]:
        return [self.vertices[v] for v in self.faces[index]]

    def normal(self, index: int) -> Vec:
        return face_normal(self.points(index))

    @property
    def triangle_count(self) -> int:
        return sum(len(f) - 2 for f in self.faces)

    def _flat(self, index: int) -> list[tuple[float, float]]:
        """Face corners in metres on the face's own plane, with V pointing uphill."""
        points = self.points(index)
        n = face_normal(points)
        shift = self._shifts.get(index, 0.0)
        if abs(n[2]) > 0.999:
            up = math.copysign(1.0, n[2])
            return [(p[0] + shift, p[1] * up) for p in points]
        (ux, uy, _), (vx, vy, vz) = _axes(n)
        return [(x * ux + y * uy + shift, x * vx + y * vy + z * vz) for x, y, z in points]

    def flats(self) -> list[list[tuple[float, float]]]:
        """All faces in metres on their own planes, which both kinds of UVs start from."""
        return [self._flat(i) for i in range(len(self.faces))]

    def tiling_uvs(self, texture_size: float, flats=None) -> list[list[tuple[float, float]]]:
        """UVs at one constant texel density, for tiling textures."""
        return [[(u / texture_size, v / texture_size) for u, v in flat]
                for flat in flats or self.flats()]

    def lightmap_uvs(self, flats=None) -> list[list[tuple[float, float]]]:
        """UVs inside 0..1 where no two islands overlap, for baked lighting."""
        flats = flats or self.flats()
        bounds: dict[int, list[float]] = {}
        for island, flat in zip(self.islands, flats):
            box = bounds.setdefault(island, [math.inf, math.inf, -math.inf, -math.inf])
            for u, v in flat:
                box[0], box[1] = min(box[0], u), min(box[1], v)
                box[2], box[3] = max(box[2], u), max(box[3], v)

        # Lay every island on its long side, then fill rows from the tallest down.
        sizes = {}
        for island, (u0, v0, u1, v1) in bounds.items():
            w, h = u1 - u0, v1 - v0
            sizes[island] = (h, w, True) if h > w else (w, h, False)
        order = sorted(sizes, key=lambda i: (-sizes[i][1], -sizes[i][0], i))
        side = max(
            math.sqrt(sum(w * h for w, h, _ in sizes.values())),
            max(w for w, _, _ in sizes.values()),
        )
        while (placed := _pack_rows(sizes, order, side)) is None:
            side *= 1.02

        result = []
        for island, flat in zip(self.islands, flats):
            u0, v0, _, _ = bounds[island]
            x, y = placed[island]
            turned = sizes[island][2]
            corners = []
            for u, v in flat:
                du, dv = u - u0, v - v0
                if turned:  # Rotate instead of swapping axes, so nothing is mirrored.
                    du, dv = sizes[island][0] - dv, du
                corners.append(((x + du) / side, (y + dv) / side))
            result.append(corners)
        return result


def _axes(n: Vec) -> tuple[Vec, Vec]:
    """Sideways and uphill on a plane that isn't level."""
    u = normalize(cross((0.0, 0.0, 1.0), n))
    return u, cross(n, u)


def _pack_rows(sizes, order, side):
    pad = side * LIGHTMAP_PADDING
    x = y = pad
    row_height = 0.0
    placed = {}
    for island in order:
        w, h, _ = sizes[island]
        if x + w + pad > side:
            x, y, row_height = pad, y + row_height + pad, 0.0
        if x + w + pad > side or y + h + pad > side:
            return None
        placed[island] = (x, y)
        x += w + pad
        row_height = max(row_height, h)
    return placed
