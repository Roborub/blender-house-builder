"""Measurement lines, drawn flat like on a paper floor plan. No ``bpy``.

|-------- 5.0m --------|
"""

from __future__ import annotations

import math

from .plan import Layout, Point

GAP = 0.35  # From the wall's face to the line.
METRES_PER_INCH = 0.0254

# Strokes on a grid 4 wide and 6 high.
GLYPHS = {
    "0": [[(0, 1), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "1": [[(0.8, 4.8), (2, 6), (2, 0)], [(0.8, 0), (3.2, 0)]],
    "2": [[(0, 5), (1, 6), (3, 6), (4, 5), (4, 3.8), (0, 0), (4, 0)]],
    "3": [[(0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3.2), (1.5, 3.2)],
          [(3, 3.2), (4, 2.2), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "4": [[(3, 0), (3, 6), (0, 2), (4, 2)]],
    "5": [[(4, 6), (0.4, 6), (0, 3.2), (1, 3.7), (3, 3.7), (4, 2.7), (4, 1), (3, 0), (1, 0),
           (0, 1)]],
    "6": [[(3.6, 5.6), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2.5),
           (3, 3.5), (1, 3.5), (0, 2.5)]],
    "7": [[(0, 6), (4, 6), (1.4, 0)]],
    "8": [[(1, 3.2), (0, 4.1), (0, 5), (1, 6), (3, 6), (4, 5), (4, 4.1), (3, 3.2), (1, 3.2),
           (0, 2.2), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2.2), (3, 3.2)]],
    "9": [[(0.4, 0.4), (1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 3.5),
           (1, 2.5), (3, 2.5), (4, 3.5)]],
    "R": [[(0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)], [(2, 3), (4, 0)]],
    "m": [[(0, 0), (0, 4)], [(0, 3), (1, 4), (2, 3), (2, 0)], [(2, 3), (3, 4), (4, 3), (4, 0)]],
    "/": [[(0, 0), (3, 6)]],
    ".": [[(0, 0), (0.5, 0), (0.5, 0.5), (0, 0.5), (0, 0)]],
    "'": [[(0, 6), (0, 4.4)]],
    '"': [[(0, 6), (0, 4.4)], [(1.2, 6), (1.2, 4.4)]],
    " ": [],
}
WIDTHS = {".": 0.5, "/": 3, "'": 0.3, '"': 1.2, " ": 1.5}
SPACING = 1.4


def format_length(metres: float, imperial: bool = False) -> str:
    if imperial:
        inches = round(metres / METRES_PER_INCH)
        return f"{inches // 12}' {inches % 12}\""
    text = f"{metres:.2f}"
    return (text[:-1] if text.endswith("0") else text) + "m"


def text_width(text: str, size: float) -> float:
    units = sum(WIDTHS.get(c, 4) for c in text) + SPACING * (len(text) - 1)
    return units * size / 6


def text_lines(text: str, centre: Point, right: Point, size: float):
    """Line segments that spell ``text`` around ``centre``, reading along ``right``."""
    scale = size / 6
    x = -text_width(text, size) / 2
    lines = []
    for c in text:
        for stroke in GLYPHS[c]:
            points = []
            for u, v in stroke:
                along, up = x + u * scale, (v - 3) * scale
                points.append((centre[0] + right[0] * along - right[1] * up,
                               centre[1] + right[1] * along + right[0] * up))
            lines += zip(points, points[1:])
        x += (WIDTHS.get(c, 4) + SPACING) * scale
    return lines


def measure_lines(a: Point, b: Point, text: str, offset: float, size: float, view_right=(1, 0)):
    """The measurement of a-b, ``offset`` metres to the left of it.

    ``view_right`` is the direction that points right on screen, so the text is
    never upside down.
    """
    length = math.dist(a, b)
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    n = (-d[1], d[0])

    def at(along, out):
        return (a[0] + d[0] * along + n[0] * out, a[1] + d[1] * along + n[1] * out)

    tick = size * 0.5
    lines = [(at(x, offset - tick), at(x, offset + tick)) for x in (0, length)]
    facing = d[0] * view_right[0] + d[1] * view_right[1]
    if abs(facing) < 0.05:  # Side on: read from the right, as on paper.
        facing = view_right[0] * d[1] - view_right[1] * d[0]
    right = d if facing > 0 else (-d[0], -d[1])
    gap = text_width(text, size) / 2 + size * 0.5
    middle = length / 2
    if gap + size * 0.5 < middle:
        lines += [(at(0, offset), at(middle - gap, offset)),
                  (at(middle + gap, offset), at(length, offset))]
        lines += text_lines(text, at(middle, offset), right, size)
    else:  # Too short to hold the text, so put it past the line.
        lines.append((at(0, offset), at(length, offset)))
        away = math.copysign(size * 1.2, offset or 1)
        lines += text_lines(text, at(middle, offset + away), right, size)
    return lines


def plan_lines(layout: Layout, size: float, imperial: bool = False, view_right=(1, 0)):
    """Measurements for every wall, outside the building where there is an outside.

    Walls next to a curve are measured up to the corner that was rounded.
    """
    lines = []
    for i, wall in enumerate(layout.source.walls):
        side = (i, 0)
        if layout.is_inside((i, 0)) and not layout.is_inside((i, 1)):
            side = (i, 1)
        a, b = layout.source.ends(wall)
        if side[1]:
            a, b = b, a
        text = format_length(math.dist(a, b), imperial)
        lines += measure_lines(a, b, text, wall.thickness / 2 + GAP, size, view_right)
    for point, radius in layout.source.fitting_curves().items():
        text = "R" + format_length(radius, imperial)
        pieces = [layout.plan.ends(layout.plan.walls[i]) for i in layout.curves[point]]
        middle = pieces[len(pieces) // 2][0]
        corner = layout.source.points[point]
        away = math.dist(corner, middle)
        # On the inside of the curve, clear of the wall.
        d = ((middle[0] - corner[0]) / away, (middle[1] - corner[1]) / away)
        reach = GAP + text_width(text, size) / 2
        lines += text_lines(text, (middle[0] + d[0] * reach, middle[1] + d[1] * reach),
                            view_right, size)
    return lines
