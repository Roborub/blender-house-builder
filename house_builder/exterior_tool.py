"""The tool for porches, steps, fireplaces, dormers and roof vents.

It shows what a click would add, move or remove.
"""

# Blender reads the operator's annotations, so no ``from __future__`` here.

import math

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import exterior_objects as objects
from .building import PLAIN
from .drawn import (
    PART_KEY, all_plans, find_building, keep_open, layout_of, plan_object, read_plan, rebuild,
    site_of, slopes_above,
)
from .dormers import Dormer, dormer_meshes, hit_slope, settle, snap_dormer, windows_mesh
from .exterior_params import PorchParams
from .fixtures import chimney_boxes, fireplace_boxes, vent_mesh
from .foundation import steps_mesh
from .guides import face_length, face_span, nearest
from .meshes import with_role
from .opening_objects import objects_of as openings_of
from .opening_objects import read as read_opening
from .openings import place
from .overlay import ALIGNED, draw_guides, draw_lines
from .plan import segment_position
from .porch import decks, entry_of, moved_edge, nearest_edge
from .snapping import snap
from .solids import prism
from .stair_objects import place_of, turned
from .storeys import ground, level_of, number, storeys
from .viewport_tool import (
    DRAG_PIXELS, LEAST_PULL, NAVIGATION, PULL_PIXELS, REACH_PIXELS, ViewportTool, is_tool_running,
)

GOOD = (0.45, 0.8, 1.0, 1.0)
PICKED = (1.0, 0.85, 0.3, 1.0)
BAD = (1.0, 0.3, 0.25, 1.0)
SMALLEST = 0.4  # Metres. A porch is at least this wide.

# Kind, label, icon and what a click does.
TOOLS = (
    ("PORCH", "Draw Porch", "MESH_PLANE",
     "Click two corners, or drag from one to the other, to add a porch at floor level. On an "
     "upper floor it becomes a balcony. Porches that touch grow together"),
    ("STEPS", "Add Steps", "IPO_CONSTANT",
     "Click the edge of a porch or an outside wall to add steps down to the ground"),
    ("FIREPLACE", "Fireplace", "OUTLINER_OB_LIGHT",
     "Click the inside of a wall to add a fireplace with a chimney"),
    ("DORMER", "Dormer", "HOME",
     "Click the roof to add a dormer with windows. It lines up with the windows below"),
    ("VENT", "Roof Vent", "MOD_FLUIDSIM", "Click the roof to add a vent"),
)
USES = (("NEW", "New", "Add"), ("MOVE", "Move", "Move"), ("REMOVE", "Remove", "Remove"))


class HOUSE_OT_exterior(ViewportTool, bpy.types.Operator):
    bl_idname = "house_builder.exterior"
    bl_label = "Exterior"
    bl_options = {"UNDO"}

    kind: bpy.props.EnumProperty(items=[t[:3] for t in TOOLS], options={"SKIP_SAVE"})
    use: bpy.props.EnumProperty(items=USES, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        return {
            "NEW": next(t[3] for t in TOOLS if t[0] == properties.kind),
            "MOVE": "Drag steps, vents, dormers and fireplaces to move them, or the edge of a porch to "
                    "make it larger or smaller",
            "REMOVE": "Click a porch, steps, a vent, a dormer or a fireplace to remove it",
        }[properties.use]

    def invoke(self, context, event):
        running = ViewportTool.active
        if is_tool_running(context) and isinstance(running, HOUSE_OT_exterior):
            running.put_back()  # Pressed again in the panel.
            running.kind, running.use = self.kind, self.use
            running.forget()
            running.open_up()
            running.keep_going(context)
            return {"CANCELLED"}
        self.make_way(context)
        plans = self.visible_plans(context)
        if not plans:
            return {"CANCELLED"}
        # Names, because undo can replace every Blender object behind our back.
        here = find_building(context.active_object)
        self.home = here.name if here and plan_object(here) in plans else None
        self.last = None
        self.history = []
        self.forget()
        self.open_up()
        self.begin(context)
        if self.region_under(event):
            self.aim(context, event)
        return self.keep_going(context)

    def forget(self):
        self.building = None
        self.message = ""
        self.pressed = None
        self.start = None  # The first corner of a new porch.
        self.cursor = None
        self.spot = None  # Where it would go: point and angle, and height for vents.
        self.lines = ()  # What a dormer lines up with.
        self.span = self.mark = None  # A wall with guides, and the point on it.
        self.hovered = None  # The object under the mouse.
        self.edge = None  # The number of the porch edge under the mouse.
        self.held = None  # What was there before something was picked up.

    def open_up(self):
        """Take the roof off where the inside matters."""
        inside = self.use != "NEW" or self.kind in {"PORCH", "FIREPLACE"}
        plans = [o for o in all_plans() if o.visible_get()] if inside else []
        keep_open([find_building(o).name for o in plans])
        for source in plans:
            for kind in objects.ON_ROOF:
                for obj in objects.objects_of(find_building(source), kind):
                    obj.hide_viewport = self.use == "NEW"

    # Events

    def handle_event(self, context, event):
        if event.type == "Z" and (event.ctrl or event.oskey):
            if event.value == "PRESS":
                self.undo()
            return self.keep_going(context)
        if self.region_under(event) is None and self.pressed is None:
            return {"PASS_THROUGH"}
        if event.type in NAVIGATION:
            return {"PASS_THROUGH"}
        press = event.value == "PRESS"
        if event.type in {"MOUSEMOVE", "LEFT_CTRL", "RIGHT_CTRL", "LEFT_SHIFT", "RIGHT_SHIFT"}:
            self.aim(context, event)
        elif event.type == "LEFTMOUSE":
            self.aim(context, event)
            if press:
                self.click(context, event)
            elif event.value == "RELEASE":
                pressed, self.pressed = self.pressed, None
                if pressed and self.far_from(pressed, event):  # Dragging works too.
                    if self.held:
                        self.put_down()
                    elif self.start:
                        self.finish_porch(context)
        elif not press:
            pass
        elif event.type == "BACK_SPACE":
            self.undo()
        elif event.type in {"ESC", "RIGHTMOUSE"} and (self.held or self.start):
            self.put_back()
        elif event.type in {"ESC", "RIGHTMOUSE", "RET", "NUMPAD_ENTER"}:
            self.finish(context)
            return {"FINISHED"} if self.history else {"CANCELLED"}
        else:
            return {"PASS_THROUGH"}
        return self.keep_going(context)

    @staticmethod
    def far_from(pressed, event):
        return math.dist(pressed, (event.mouse_x, event.mouse_y)) > DRAG_PIXELS

    @staticmethod
    def object_of(name):
        return bpy.data.objects.get(name) if name else None

    def storey(self):
        return bpy.data.collections.get(self.building) if self.building else None

    # Aiming

    def aim(self, context, event):
        self.span, self.lines = None, ()
        if self.held:
            self.drag(context, event)
            return
        self.message = ""
        if self.use != "NEW":
            self.hovered, self.edge = self.find_fixture(event)
            return
        self.spot = None
        getattr(self, f"aim_{self.kind.lower()}")(context, event)

    def pick_storey(self, event):
        """The storey that is worked on, or the closest one to the mouse."""
        if self.home and self.home in bpy.data.collections:
            return bpy.data.collections[self.home]
        best = None
        for source in all_plans():
            point = source.visible_get() and self.on_floor(event, source.matrix_world)
            if point:
                away = min((segment_position(point, *ends)[1] for ends in self.walls(source)),
                           default=math.inf)
                if best is None or away < best[0]:
                    best = (away, source)
        return find_building(best[1]) if best else None

    @staticmethod
    def walls(source):
        plan = read_plan(source)
        return [plan.ends(w) for w in plan.walls]

    def on_grid(self, context, event, source):
        """The point under the mouse on the floor, snapped to walls and the grid."""
        cursor = self.on_floor(event, source.matrix_world)
        if cursor is None:
            return None
        beside = self.on_floor(event, source.matrix_world, REACH_PIXELS)
        reach = min(math.dist(cursor, beside), 0.4) if beside else 0.1
        grid = 0.0 if event.shift else context.scene.house_builder_wall.grid
        found = snap(read_plan(source), cursor, None, 0.0 if event.shift else reach, grid,
                     False, guides=not (event.shift or event.ctrl))
        self.span, self.mark = found.span, found.point
        return found.point

    def aim_porch(self, context, event):
        building = self.storey() if self.start else self.pick_storey(event)
        if building is None:
            return
        self.building = building.name
        self.cursor = self.on_grid(context, event, plan_object(building))
        if not self.start or self.cursor is None:
            return
        size = [abs(a - b) for a, b in zip(self.start, self.cursor)]
        if min(size) < SMALLEST:
            self.message = "Drag further to make it wider"
        elif not decks(self.porch_outline(), site_of(building)):
            self.message = "A porch goes outside the walls"

    def porch_outline(self):
        (x0, y0), (x1, y1) = self.start, self.cursor
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

    def aim_steps(self, context, event):
        building = self.pick_storey(event)
        if building is None:
            return
        building = ground(building)
        self.building = building.name
        source = plan_object(building)
        self.aim_at_edge(context, event, building, source, context.scene.house_builder_steps)

    def aim_at_edge(self, context, event, building, source, settings):
        cursor = self.on_grid(context, event, source)
        if cursor is None:
            return
        site = site_of(building)
        found = [d for outline in objects.outlines(building) for d in decks(outline, site)]
        exact = self.on_floor(event, source.matrix_world)
        reach = max(1.0, math.dist(exact, self.on_floor(event, source.matrix_world,
                                                        3 * REACH_PIXELS) or exact))
        self.spot = objects.against(found, site.house, cursor, settings.width, reach)
        if self.spot is None:
            self.message = "Point at the edge of a porch or an outside wall"
        elif -site.ground < 0.05:
            self.message = "The floor is level with the ground. Give the house a foundation first"

    def aim_fireplace(self, context, event):
        self.aim_at_wall(event, context.scene.house_builder_fireplace.read())

    def aim_at_wall(self, event, params):
        found = self.find_wall(event)
        if found is None:
            self.spot = None
            self.message = "Point at the inside of a wall"
            return
        building, layout, wall, along, z, side = found
        if not layout.is_inside((wall, side)):
            side = 1 - side
        if not layout.is_inside((wall, side)):
            self.message = "A fireplace needs a room"
            return
        self.building = building.name
        half = params.width / 2
        length = layout.plan.length(layout.plan.walls[wall])
        if not (event.shift or event.ctrl):
            guide = nearest(*face_length(layout, wall, side), along,
                            self.pull(event, building, layout, wall, along, z))
            along = along if guide is None else guide
        if length > params.width:
            along = min(max(along, half), length - half)
        a = layout.plan.ends(layout.plan.walls[wall])[0]
        d = layout.direction((wall, 0))
        n = (-d[1], d[0]) if side == 0 else (d[1], -d[0])
        if not (event.shift or event.ctrl):
            self.span = face_span(layout, wall, side)
            self.mark = (a[0] + d[0] * along, a[1] + d[1] * along)
        out = layout.plan.walls[wall].thickness / 2
        self.spot = ((a[0] + d[0] * along + n[0] * out, a[1] + d[1] * along + n[1] * out),
                     objects.turn_to(n))
        self.outside = not layout.is_inside((wall, 1 - side))
        self.thickness = 2 * out
        placed = place(layout, [read_opening(o) for o in openings_of(building)])
        self.message = objects.wall_problem(layout, placed, params, wall, along)

    def aim_vent(self, _context, event):
        self.aim_at_roof(event, None)

    def aim_dormer(self, context, event):
        self.aim_at_slope(context, event, context.scene.house_builder_dormer.read())

    def aim_at_slope(self, context, event, params, moved=None):
        """The slope under the mouse, also where a dormer is in front of it."""
        best = None
        for source in all_plans():
            building = find_building(source)
            if moved and building != find_building(moved) or not source.visible_get():
                continue
            if not plan_object(ground(building)).house_builder.show_roof:
                self.message = "Turn on Show Roof first"
                continue
            edges, rooms = slopes_above(building)
            found = hit_slope(edges, *self.ray(event, source.matrix_world))
            if found and (best is None or found[0] < best[0]):
                best = (*found, building, edges, rooms, self.ray(event, source.matrix_world,
                                                                 PULL_PIXELS))
        self.spot = None
        if best is None:
            self.message = self.message or "Point at a slope of the roof"
            return
        self.message = ""
        far, slope, point, building, edges, rooms, beside = best
        self.building = building.name
        dormers = objects.dormers_of(building)
        if moved:
            del dormers[objects.objects_of(building, "DORMER").index(moved)]
        settle(dormers, edges, rooms)
        there = [o + r * far for o, r in zip(*beside)]
        reach = 0.0 if event.shift or event.ctrl else max(LEAST_PULL, math.dist(point, there))
        grid = 0.0 if event.shift else context.scene.house_builder_wall.grid
        spot = snap_dormer(params.width, point[:2], slope, dormers, _fronts(building), grid, reach)
        self.dormer = Dormer(params, spot.point)
        settle([*dormers, self.dormer], edges, rooms)
        self.message = self.dormer.problem
        self.spot = (spot.point, objects.turn_to(self.dormer.uphill), self.dormer.z)
        self.lines = spot.lines
        if reach:
            self.span = spot.span
            a, b = spot.span.a, spot.span.b
            along = segment_position(spot.point, a, b)[0] / max(spot.span.length, 1e-6)
            self.mark = tuple(p + (q - p) * along for p, q in zip(a, b))

    def aim_at_roof(self, event, only):
        """The roof under the mouse, of any storey or ``only`` one."""
        best = None
        hidden = False
        for source in all_plans():
            building = find_building(source)
            if only and building != only or not source.visible_get():
                continue
            origin, ray = self.ray(event, source.matrix_world)
            for obj in with_role(building, "PART"):
                if obj[PART_KEY] != "Roof":
                    continue
                if obj.hide_viewport and not only:
                    hidden = True
                    continue
                point, normal, _, away = _tree(obj.data).ray_cast(origin, ray)
                if point and normal.z > 0.05 and (best is None or away < best[0]):
                    best = (away, building.name, point, normal)
        if best is None:
            self.spot = None
            self.message = "Turn on Show Roof first" if hidden else "Point at the roof"
            return
        _, self.building, point, normal = best
        flat = math.hypot(normal.x, normal.y)
        angle = objects.turn_to((-normal.x / flat, -normal.y / flat)) if flat > 1e-3 else 0.0
        self.spot = (tuple(point.xy), angle, point.z, flat / normal.z)

    def find_fixture(self, event):
        """The object under the mouse. For a porch, also the edge that is closest."""
        best = None
        for source in all_plans():
            if not source.visible_get():
                continue
            building = find_building(source)
            for obj in objects.objects_of(building):
                if not obj.visible_get() or not obj.data.polygons:
                    continue
                origin, ray = self.ray(event, source.matrix_world @ obj.matrix_basis)
                point, _, _, away = _tree(obj.data).ray_cast(origin, ray)
                if point and (best is None or away < best[0]):
                    best = (away, obj, point)
        if best is None:
            return None, None
        _, obj, point = best
        if obj[objects.KIND_KEY] != "PORCH":
            return obj.name, None
        outline = objects.outline_of(obj)
        found = decks(outline, site_of(find_building(obj)))
        open_edges = nearest_edge(found, point.xy[:], math.inf)
        middle = open_edges and [(a + b) / 2 for a, b in zip(*open_edges[:2])]
        n = len(outline)
        edge = min(range(n), key=lambda i: segment_position(
            middle or point.xy[:], outline[i], outline[(i + 1) % n])[1])
        return obj.name, edge

    # Clicking

    def click(self, context, event):
        if self.held:
            self.put_down()
        elif self.use != "NEW":
            obj = self.object_of(self.hovered)
            if obj is None:
                return
            building = find_building(obj)
            self.building = building.name
            if self.use == "REMOVE":
                self.remove(building, obj)
            else:
                self.held = objects.snapshot(building)
                if obj[objects.KIND_KEY] == "DORMER":
                    keep_open([])  # It moves over the roof.
                self.pressed = (event.mouse_x, event.mouse_y)
                source = plan_object(building)
                self.grab = self.on_floor(event, source.matrix_world)
        elif self.kind == "PORCH":
            if self.start:
                self.finish_porch(context)
            elif self.cursor and self.storey():
                self.start = self.cursor
                self.pressed = (event.mouse_x, event.mouse_y)
        elif self.spot and not self.message:
            building = self.storey()
            self.remember(building)
            settings = objects.group_of(context.scene, self.kind)
            obj = objects.create(building, plan_object(building), self.kind, settings.read(),
                                 *self.spot[:2])
            self.last = obj.name
            self.rebuild(building)

    def finish_porch(self, context):
        building = self.storey()
        if building is None or self.message or self.cursor is None:
            return
        self.remember(building)
        source = plan_object(building)
        outline = self.porch_outline()
        params = context.scene.house_builder_porch.read()
        obj = objects.add_porch(building, source, params, outline)
        self.start = None
        self.last = obj.name
        if number(building) == 0:
            self.add_steps(context, building, source, objects.outline_of(obj))
        self.rebuild(building)

    @staticmethod
    def add_steps(context, building, source, outline):
        """A porch without steps gets some, across from the door if there is one."""
        site = site_of(building)
        found = decks(outline, site)
        settings = context.scene.house_builder_steps.read()
        if -site.ground < 0.1:
            return
        for obj in objects.objects_of(building, "STEPS"):
            if nearest_edge(found, place_of(obj)[0], 0.1):
                return
        spot = entry_of(found, _doors(building), settings.width)
        if spot:
            objects.create(building, source, "STEPS", settings, *spot)

    def remove(self, building, obj):
        self.remember(building)
        if obj[objects.KIND_KEY] == "PORCH":
            found = decks(objects.outline_of(obj), site_of(building))
            for steps in objects.objects_of(building, "STEPS"):
                if nearest_edge(found, place_of(steps)[0], 0.05):
                    bpy.data.objects.remove(steps)
        bpy.data.objects.remove(obj)
        self.hovered = None
        self.rebuild(building)

    # Moving

    def drag(self, context, event):
        building, obj = self.storey(), self.object_of(self.hovered)
        if building is None or obj is None:
            self.held = None
            return
        source = plan_object(building)
        kind = obj[objects.KIND_KEY]
        self.message = ""
        if kind == "STEPS":
            self.aim_at_edge(context, event, building, source, obj.house_builder_steps)
        elif kind == "FIREPLACE":
            self.aim_at_wall(event, objects.read(obj))
            if self.building != building.name:
                self.building = building.name
                self.message = "It stays on its own floor"
        elif kind == "VENT":
            self.aim_at_roof(event, building)
        elif kind == "DORMER":
            self.aim_at_slope(context, event, objects.read(obj), obj)
        else:
            self.drag_edge(context, event, source)

    def drag_edge(self, context, event, source):
        point = self.on_floor(event, source.matrix_world)
        if point is None or self.grab is None:
            return
        before = next(e[4] for e, o in zip(self.held, objects.objects_of(self.storey()))
                      if o.name == self.hovered)
        i, n = self.edge, len(before)
        a, b = before[i], before[(i + 1) % n]
        length = math.dist(a, b)
        out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
        by = (point[0] - self.grab[0]) * out[0] + (point[1] - self.grab[1]) * out[1]
        grid = 0.0 if event.shift else context.scene.house_builder_wall.grid
        by = round(by / grid) * grid if grid else by
        self.outline = moved_edge(before, i, by)
        self.shift = (out[0] * by, out[1] * by)
        if self.outline is None or not decks(self.outline, site_of(self.storey())):
            self.message = "The porch would be gone"

    def put_down(self):
        building, obj = self.storey(), self.object_of(self.hovered)
        if self.message or building is None or obj is None:
            return
        self.history.append((building.name, self.held))
        self.last = obj.name
        if obj[objects.KIND_KEY] == "PORCH":
            outline = getattr(self, "outline", None)
            if outline:
                old = objects.outline_of(obj)
                a, b = old[self.edge], old[(self.edge + 1) % len(old)]
                for steps in objects.objects_of(building, "STEPS"):
                    point, angle = place_of(steps)
                    along, away = segment_position(point, a, b)
                    if away < 0.2 and 0 <= along <= math.dist(a, b):
                        moved = tuple(c + s for c, s in zip(point, self.shift))
                        objects.put(steps, moved, angle)
                params = objects.read(obj)
                bpy.data.objects.remove(obj)
                obj = objects.add_porch(building, plan_object(building), params, outline)
                self.last = obj.name
        elif self.spot:
            objects.put(obj, *self.spot[:2])
        self.held = self.pressed = self.hovered = self.spot = self.outline = None
        self.rebuild(building)

    def put_back(self):
        if self.held:
            self.open_up()
        self.held = self.start = self.pressed = self.outline = self.spot = self.span = None
        self.message = ""

    outline = None

    def rebuild(self, building):
        try:
            rebuild(building)
        except ValueError as error:
            self.message = str(error)
        self.open_up()  # What was rebuilt may be hidden.

    def remember(self, building):
        self.history.append((building.name, objects.snapshot(building)))

    def undo(self):
        if self.held or self.start:
            self.put_back()
        elif self.history:
            name, saved = self.history.pop()
            building = bpy.data.collections.get(name)
            self.hovered = None
            if building:
                objects.restore(building, plan_object(building), saved)
                self.rebuild(building)

    # Ending

    def finish(self, context):
        self.put_back()
        self.end(context)
        keep_open([])
        obj = self.object_of(self.last)
        if obj and obj.visible_get():
            for other in context.selected_objects:
                other.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj

    def cancel(self, context):
        """Blender is closing the window or loading another file."""
        self.put_back()
        keep_open([])
        self.end(context)

    # Feedback

    def show_status(self, context):
        label = next(t[1] for t in TOOLS if t[0] == self.kind)
        if self.use == "NEW":
            hint = {"PORCH": "Click the opposite corner" if self.start else "Click the first corner",
                    "STEPS": "Click where the steps go", "FIREPLACE": "Click a wall",
                    "VENT": "Click the roof", "DORMER": "Click the roof"}[self.kind]
        else:
            label = "Move" if self.use == "MOVE" else "Remove"
            hint = ("Drag steps, vents, dormers, fireplaces or the edge of a porch" if self.use == "MOVE"
                    else "Click what should go")
        stop = "Put back" if self.held or self.start else "Finish"
        self.set_keys(context, [("MOUSE_LMB", "Drop" if self.held else hint),
                                ("EVENT_CTRL", "Ignore guides"),
                                ("EVENT_SHIFT", "No snapping"), ("EVENT_ESC", stop)])
        if self.start and self.cursor:
            size = [abs(a - b) for a, b in zip(self.start, self.cursor)]
            hint = f"{size[0]:.2f} x {size[1]:.2f} m"
        self.area.header_text_set("   |   ".join([label, self.message or hint]))

    def draw_preview(self):
        if bpy.context.area != self.area:
            return
        building = self.storey()
        color = BAD if self.message or self.use == "REMOVE" else GOOD
        if self.held or self.use == "NEW":
            if building is None:
                return
            matrix = plan_object(building).matrix_world
            if self.span:
                draw_guides(bpy.context, matrix, self.span, self.mark)
            draw_lines([matrix @ Vector(p) for pair in self.lines for p in pair], ALIGNED, 2.5, 0.6)
            if self.held:
                obj = self.object_of(self.hovered)
                kind, settings = obj[objects.KIND_KEY], objects.group_of(obj, obj[objects.KIND_KEY])
            else:
                kind, settings = self.kind, objects.group_of(bpy.context.scene, self.kind)
            if kind == "PORCH":
                self.draw_porch(matrix, settings.read(), color)
            elif self.spot:
                self.draw_spot(building, matrix, kind, settings.read(), color)
            return
        obj = self.object_of(self.hovered)
        if obj is None:
            return
        matrix = plan_object(find_building(obj)).matrix_world
        color = BAD if self.use == "REMOVE" else PICKED
        if obj[objects.KIND_KEY] == "PORCH":
            outline = objects.outline_of(obj)
            _loop(matrix, outline, 0.02, color)
            if self.use == "MOVE" and self.edge is not None:
                ends = outline[self.edge], outline[(self.edge + 1) % len(outline)]
                draw_lines([matrix @ Vector((*p, 0.03)) for p in ends], color, 6, 1.0)
        else:
            low, high = ([f(c[i] for c in obj.bound_box) for i in range(3)] for f in (min, max))
            corners = [(low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1])]
            box = matrix @ obj.matrix_basis
            _box(box, corners, low[2], high[2], color)

    def draw_porch(self, matrix, params: PorchParams, color):
        if self.held:
            if self.outline:
                _loop(matrix, self.outline, 0.02, color)
        elif self.start and self.cursor:
            outline = self.porch_outline()
            high = params.roof_height if params.roof != "NONE" else (
                params.railing_height if params.railing != "NONE" else 0.1)
            _box(matrix, outline, 0.02, high, color)
        elif self.cursor:
            x, y = self.cursor
            _box(matrix, [(x - 0.1, y - 0.1), (x + 0.1, y - 0.1), (x + 0.1, y + 0.1),
                          (x - 0.1, y + 0.1)], 0.02, 0.04, color)

    def draw_spot(self, building, matrix, kind, params, color):
        point, angle = self.spot[:2]
        if kind == "STEPS":
            data = [steps_mesh(params, -site_of(building).ground)]
        elif kind == "VENT":
            data = [vent_mesh(params, self.spot[3])]
        elif kind == "DORMER":
            data = [dormer_meshes(self.dormer, PLAIN)[0], windows_mesh(self.dormer)]
        else:
            high = max((w.height for w in read_plan(plan_object(building)).walls), default=2.7)
            boxes = fireplace_boxes(params, high)
            if params.chimney != "NONE":
                boxes += chimney_boxes(params, self.thickness, high, 0.0, high + 2.0,
                                       params.chimney == "OUTSIDE" and self.outside)
            data = [prism(*box) for box in boxes]
        z = self.spot[2] if kind in objects.ON_ROOF else 0.0
        lines = []
        for mesh in data:
            for i in range(len(mesh.faces)):
                corners = mesh.points(i)
                flat = turned([c[:2] for c in corners], point, angle)
                around = [matrix @ Vector((*p, c[2] + z)) for p, c in zip(flat, corners)]
                lines += [q for pair in zip(around, around[1:] + around[:1]) for q in pair]
        draw_lines(lines, color, 2, 0.5)


def _tree(mesh) -> BVHTree:
    return BVHTree.FromPolygons([v.co for v in mesh.vertices],
                                [p.vertices[:] for p in mesh.polygons])


def _loop(matrix, outline, z, color):
    line = [matrix @ Vector((*p, z)) for p in outline]
    draw_lines([q for pair in zip(line, line[1:] + line[:1]) for q in pair], color, 3, 0.7)


def _box(matrix, outline, low, high, color):
    _loop(matrix, outline, low, color)
    _loop(matrix, outline, high, color)
    draw_lines([matrix @ Vector((*p, z)) for p in outline for z in (low, high)], color, 2, 0.6)


def _fronts(building):
    """The doors and windows of all storeys, for dormers to line up with."""
    result = []
    level = level_of(building)
    for storey in storeys(ground(building)):
        layout = layout_of(storey)
        lift = level_of(storey) - level
        for p in place(layout, [read_opening(o) for o in openings_of(storey)]):
            if p and not p.problem:
                result.append((p.point(layout.plan), p.front(layout), p.params.width,
                               p.z0 + lift, p.z1 + lift))
    return result


def _doors(building):
    """Where the doors of a storey are."""
    layout = layout_of(building)
    placed = place(layout, [read_opening(o) for o in openings_of(building)])
    return [p.point(layout.plan) for p in placed if p and p.params.kind == "DOOR" and not p.problem]
