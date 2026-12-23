"""The tools that change walls after they are drawn: move, split, remove and resize."""

# Blender reads the operator's annotations, so no ``from __future__`` here.

import math

import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

from . import exterior_objects as fixtures
from . import opening_objects as objects
from .dimensions import format_length
from .drawn import (
    ROOF_FAILED, all_plans, clear_away, find_building, keep_open, plan_object, read_plan, rebuild,
    roof_above,
)
from .openings import place
from .guides import wall_span
from .overlay import draw_guides, draw_lines, is_imperial
from .plan import Layout, Plan, segment_position
from .viewport_tool import (
    DIGITS, DRAG_PIXELS, NAVIGATION, REACH_PIXELS, ViewportTool, box_lines, is_tool_running,
)
from .wall_edit import (
    Edit,
    largest_radius, move_point, move_wall, normal_of, radius_at, round_corner, snap_corner,
    snap_offset, snap_split, straight_run,
)

GOOD = (0.45, 0.8, 1.0, 1.0)
PICKED = (1.0, 0.85, 0.3, 1.0)
BAD = (1.0, 0.3, 0.25, 1.0)
CORNER_PIXELS = 24
EAVE_PIXELS = 30
DEGREES_PER_PIXEL = 0.25
FLATTEST, STEEPEST, GABLE = 5.0, 80.0, 90.0  # Roof slopes in degrees.

# Name, label, description, icon and what to do with the mouse.
MODES = (
    ("MOVE", "Move Wall", "Click or drag a wall to move it sideways. Connected walls, doors and "
     "windows come along", "ARROW_LEFTRIGHT", "Click or drag a wall"),
    ("CORNER", "Move Corner", "Click or drag a corner or the end of a wall to move it",
     "VERTEXSEL", "Click or drag a corner"),
    ("SPLIT", "Add Corner", "Click a wall to add a corner there. Then parts of the wall can move "
     "on their own", "MOD_EDGESPLIT", "Click where the corner should go"),
    ("ROUND", "Round Corner", "Click or drag a corner to turn it into a curve. Drag it back to make "
     "it sharp again", "SPHERECURVE", "Drag a corner inwards to round it"),
    ("REMOVE", "Remove Wall", "Click walls to remove them, with their doors and windows",
     "TRASH", "Click a wall to remove it"),
    ("SIZE", "Set Wall Size", "Click walls to give them the height and width in this panel",
     "MOD_SOLIDIFY", "Click a wall to give it the panel's height and width"),
    ("SLOPE", "Slope Roof", "Drag the edge of the roof above a wall up or down. Slopes meet on "
     "their own, and all the way up is a gable", "IPO_LINEAR", "Drag the roof edge above a wall"),
)


class HOUSE_OT_edit_walls(ViewportTool, bpy.types.Operator):
    bl_idname = "house_builder.edit_walls"
    bl_label = "Edit Walls"
    bl_options = {"UNDO"}

    mode: bpy.props.EnumProperty(items=[m[:3] for m in MODES], options={"SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        return next(m[2] for m in MODES if m[0] == properties.mode)

    def invoke(self, context, event):
        running = ViewportTool.active
        if is_tool_running(context) and isinstance(running, HOUSE_OT_edit_walls):
            running.switch(context, self.mode)  # Pressed again in the panel.
            return {"CANCELLED"}
        self.make_way(context)
        plans = self.visible_plans(context)
        if not plans:
            return {"CANCELLED"}
        # Names, because undo can replace every Blender object behind our back.
        self.building = None  # Under the mouse, or being changed.
        self.last = None  # The one to select in the end.
        self.plan = Plan()  # Without the change that is going on.
        self.wall = self.corner = self.spot = None
        self.guided = False
        self.held = None  # What is being moved.
        self.pressed = None
        self.typed = ""
        self.message = ""
        self.history = []  # Building names with plans, openings and what is outside.
        self.show_inside()
        self.begin(context)
        if self.region_under(event):
            self.aim(context, event)
        return self.keep_going(context)

    def switch(self, context, mode):
        self.put_back()
        self.mode = mode
        self.wall = self.corner = self.spot = None
        self.show_inside()
        self.keep_going(context)

    def show_inside(self):
        """Take the roofs off, unless they are what is being changed."""
        keep_open([] if self.mode == "SLOPE" else [
            find_building(o).name for o in all_plans() if o.visible_get() and o.data.edges])

    # Events

    def handle_event(self, context, event):
        if event.type == "Z" and (event.ctrl or event.oskey):
            if event.value == "PRESS":
                self.undo()
            return self.keep_going(context)
        if self.region_under(event) is None and self.pressed is None:
            return {"PASS_THROUGH"}  # Over a panel.
        typing = self.held and self.mode in {"MOVE", "ROUND", "SLOPE"} and event.type in DIGITS
        if event.type in NAVIGATION and not typing:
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
                if pressed and self.held:  # Dragging works too.
                    if math.dist(pressed, (event.mouse_x, event.mouse_y)) > DRAG_PIXELS:
                        self.put_down()
                        if self.mode == "SLOPE" and not self.held:
                            self.aim(context, event)  # G and A work on it right away.
        elif not press:
            pass
        elif typing:
            self.typed += DIGITS[event.type]
            self.aim(context, event)
        elif event.type == "BACK_SPACE":
            if self.typed:
                self.typed = self.typed[:-1]
                self.aim(context, event)
            else:
                self.undo()
        elif event.type in {"ESC", "RIGHTMOUSE"} and self.held:
            self.put_back()
        elif event.type in {"RET", "NUMPAD_ENTER"} and self.held:
            self.put_down()
        elif event.type in {"ESC", "RIGHTMOUSE", "RET", "NUMPAD_ENTER"}:
            return self.finish(context)
        elif self.mode == "SLOPE" and event.type in {"G", "A"}:
            self.set_slope(event.type)
            self.aim(context, event)
        elif event.type == "M":
            settings = context.scene.house_builder_wall
            settings.show_measurements = not settings.show_measurements
        return self.keep_going(context)

    def aim(self, context, event):
        """Find what is under the mouse, or move what is held."""
        if self.held:
            self.drag(context, event)
            return
        self.wall = self.corner = self.spot = None
        self.message = ""
        if self.mode == "SLOPE":
            self.find_eave(event)
            return
        if self.mode in {"CORNER", "ROUND"}:
            self.find_corner(event)
        if self.corner is not None:
            if self.mode == "ROUND" and self.plan.bend(self.corner) is None:
                self.message = "Only a corner where two walls meet can be round"
            return
        found = self.find_wall(event)
        if found is None:
            return
        building, layout, wall, along, z, _side = found
        self.building, self.plan = building.name, layout.source
        if wall >= layout.straight:
            self.corner = next(i for i, pieces in layout.curves.items() if wall in pieces)
            top = self.plan.walls[self.plan.bend(self.corner)[0]].height
            self.grab = (0, top if z is None else z)
            if self.mode not in {"CORNER", "ROUND"}:
                self.message = "This is a rounded corner. Make it sharp with Round Corner first"
            return
        if self.mode in {"CORNER", "ROUND"}:
            return
        self.wall = wall
        along = layout.along_source(wall, along)
        self.grab = (along, z)
        if self.mode == "SPLIT":
            settings = context.scene.house_builder_wall
            grid = 0.0 if event.shift else settings.grid
            self.guided = not (event.shift or event.ctrl)
            reach = self.pull(event, building, layout, wall, self.grab[0], z) if self.guided else 0.0
            self.spot = snap_split(self.plan, self.wall, along, reach, grid)
            if self.spot is None:
                self.message = "This wall is too short for a corner"
            elif self.is_taken(building, layout):
                self.message = "There is a door or window here"

    def is_taken(self, building, layout):
        """Whether the new corner would run through a door or window."""
        wall = layout.plan.walls[self.wall]
        along = segment_position(self.spot, *layout.plan.ends(wall))[0]
        placed = place(layout, [objects.read(o) for o in objects.objects_of(building)])
        for p in placed:
            if p and p.wall == self.wall and not p.problem:
                u0, u1 = p.extent(0, 0)
                side = p.cover()[0]
                if u0 - side < along < u1 + side:
                    return True
        return False

    def find_corner(self, event):
        """The corner closest to the mouse on screen, anywhere up its height."""
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        view = self.area.spaces.active.region_3d
        mouse = (event.mouse_x - region.x, event.mouse_y - region.y)
        best = CORNER_PIXELS
        for source in all_plans():
            if not source.visible_get():
                continue
            plan = read_plan(source)
            for i, p in enumerate(plan.points):
                height = max(w.height for w in plan.walls if i in (w.a, w.b))
                foot, top = (
                    view3d_utils.location_3d_to_region_2d(
                        region, view, source.matrix_world @ Vector((*p, z)))
                    for z in (0, height)
                )
                if foot is None or top is None:
                    continue
                if (top - foot).length < 1:
                    distance = math.dist(foot, mouse)
                else:
                    along, away = segment_position(mouse, tuple(foot), tuple(top))
                    beyond = max(-along, along - (top - foot).length, 0)
                    distance = math.hypot(away, beyond)
                if distance < best:
                    best = distance
                    self.building, self.plan = find_building(source).name, plan
                    self.corner = i
                    # Near the top of the wall, drag along its top, so it stays at the mouse.
                    self.grab = (0, height if math.dist(top, mouse) < math.dist(foot, mouse) else 0)

    def find_eave(self, event):
        """The outside wall whose top is closest to the mouse on screen, or that is under it."""
        region = next(r for r in self.area.regions if r.type == "WINDOW")
        view = self.area.spaces.active.region_3d
        mouse = (event.mouse_x - region.x, event.mouse_y - region.y)
        eye = view.view_matrix.inverted().translation
        found = []
        for source in all_plans():
            if not source.visible_get():
                continue
            try:
                layout = Layout(read_plan(source))
            except ValueError:
                continue
            for i, w in enumerate(layout.source.walls):
                if layout.is_inside((i, 0)) == layout.is_inside((i, 1)):
                    continue
                ends = [source.matrix_world @ Vector((*p, w.height))
                        for p in layout.source.ends(w)]
                a, b = (view3d_utils.location_3d_to_region_2d(region, view, p) for p in ends)
                if a is None or b is None or (a - b).length < 1:
                    continue
                along, away = segment_position(mouse, tuple(a), tuple(b))
                beyond = max(-along, along - (a - b).length, 0)
                if math.hypot(away, beyond) < EAVE_PIXELS:
                    middle = ends[0].lerp(ends[1], min(max(along / (a - b).length, 0), 1))
                    found.append(((middle - eye).length, source, layout.source, i))
        if found:  # The nearest to the eye, because the others are behind the house.
            _, source, self.plan, self.wall = min(found, key=lambda f: f[0])
            self.building = find_building(source).name
        else:
            hit = self.find_wall(event)
            if hit is None:
                return
            building, layout, wall = hit[:3]
            self.building, self.plan = building.name, layout.source
            if wall >= layout.straight:
                self.message = "The roof above a rounded corner follows the walls beside it"
                return
            self.wall = wall
        self.pitch, self.roof = roof_above(bpy.data.collections[self.building], self.wall)
        if self.pitch is None:
            self.message = ("Choose a roof for this room first" if self.roof == "NONE"
                            else "There is no roof edge above this wall")

    def slope(self, degrees):
        """The change that gives the held wall, and those in line with it, a roof slope."""
        plan = self.plan.sloped(straight_run(self.plan, self.wall), degrees)
        return Edit(plan, [plan.ends(w) for w in plan.walls], [])

    def set_slope(self, key):
        """Switch between a gable and a slope, or go back to what the roof does on its own."""
        if self.wall is None or self.pitch is None:
            return
        building, wall = bpy.data.collections[self.building], self.wall
        if self.held:
            self.put_back()
            self.wall = wall
        upright = self.pitch >= GABLE or self.roof == "FLAT" and self.pitch == 0
        self.change(building, self.slope(
            0.0 if key == "A" else 45.0 if upright else GABLE).result())

    def click(self, context, event):
        building = bpy.data.collections.get(self.building) if self.building else None
        if self.held:
            self.put_down()
        elif building is None or self.message:
            return
        elif self.mode in {"MOVE", "CORNER", "ROUND", "SLOPE"}:
            if (self.wall if self.mode in {"MOVE", "SLOPE"} else self.corner) is not None:
                self.pick_up(building, event)
        elif self.wall is None:
            return
        elif self.mode == "SPLIT":
            plan = self.plan.copy()
            plan.add_point(self.spot)
            self.change(building, plan)
        elif self.mode == "REMOVE":
            plan = self.plan.copy()
            plan.remove_wall(self.wall)
            self.change(building, plan)
        else:
            size = context.scene.house_builder_wall
            self.change(building, self.plan.resized(self.wall, size.wall_height,
                                                    size.wall_thickness))

    def change(self, building, plan):
        """Show a finished change, and remember what was there before."""
        before = (building.name, self.plan, objects.snapshot(building),
                  fixtures.snapshot(building))
        try:
            rebuild(building, plan)
        except ValueError as error:
            self.message = str(error)
            return
        self.history.append(before)
        self.last = building.name
        self.wall = self.corner = self.spot = None

    # Moving

    def pick_up(self, building, event):
        openings = objects.snapshot(building)
        placed = place(Layout(self.plan), [o for o, _ in openings])
        self.held = {
            "openings": openings,
            "fixtures": fixtures.snapshot(building),
            "walls": [p.wall if p and p.wall < len(self.plan.walls) else None for p in placed],
            "edit": None,
        }
        self.pressed = (event.mouse_x, event.mouse_y)
        self.lift = event.mouse_y
        self.typed = ""
        self.offset = 0.0

    def drag(self, context, event):
        building = bpy.data.collections.get(self.building)
        if building is None:
            self.held = None
            return
        if self.mode == "SLOPE":
            self.drag_slope(building, event)
            return
        settings = context.scene.house_builder_wall
        frame = plan_object(building).matrix_world
        grid = 0.0 if event.shift else settings.grid
        reach = 0.0 if event.shift else self.reach(event, frame)
        if self.mode == "MOVE":
            offset = self.sideways(event, frame)
            if offset is None:
                return
            if self.typed:
                try:
                    unit = 0.3048 if is_imperial(context) else 1.0
                    offset = math.copysign(float(self.typed) * unit, offset)
                except ValueError:
                    return
            else:
                offset = snap_offset(self.plan, self.wall, offset, reach, grid)
            self.offset = offset
            edit = move_wall(self.plan, self.wall, offset, alone=event.ctrl)
        elif self.mode == "ROUND":
            cursor = self.on_floor(event, frame, z=self.grab[1])
            if self.typed:
                try:
                    radius = float(self.typed) * (0.3048 if is_imperial(context) else 1.0)
                except ValueError:
                    return
            elif cursor is None:
                return
            else:
                radius = radius_at(self.plan, self.corner, cursor)
                radius = round(radius / grid) * grid if grid else radius
            radius = min(radius, largest_radius(self.plan, self.corner))
            edit = round_corner(self.plan, self.corner, radius)
            self.offset = edit.curves.get(self.corner, 0.0)
        else:
            cursor = self.on_floor(event, frame, z=self.grab[1])
            if cursor is None:
                return
            edit = move_point(self.plan, self.corner,
                              snap_corner(self.plan, self.corner, cursor, reach, grid))
        last = self.held["edit"]
        if last and (last.ends, last.extra, last.curves) == (
                edit.ends, edit.extra, edit.curves):
            return
        self.held["edit"] = edit
        self.show(building, edit)

    def drag_slope(self, building, event):
        up = (event.mouse_y - self.lift) * DEGREES_PER_PIXEL
        # From a gable, up starts a new slope and down leans it back.
        angle = up if self.pitch >= GABLE and up > 0 else self.pitch + up
        if self.typed:
            try:
                angle = float(self.typed)
            except ValueError:
                return
        elif abs(event.mouse_y - self.lift) < 3:
            angle = self.pitch
        else:
            step = 1.0 if event.shift else 5.0
            angle = round(angle / step) * step
        if angle > STEEPEST:
            angle = GABLE
        elif angle < FLATTEST:
            angle = 0.0 if self.roof == "FLAT" else FLATTEST
        self.offset = angle
        # On its own, a flat roof has no slopes.
        edit = self.slope(angle) if angle != self.pitch else None
        last = self.held["edit"]
        if (last and last.plan) == (edit and edit.plan):
            return
        self.held["edit"] = edit
        self.message = ""
        rebuild(building, edit.result() if edit else self.plan, draft=True, roof=True)
        if plan_object(building)[ROOF_FAILED]:
            self.message = "These slopes don't meet. Try another angle"

    def reach(self, event, frame):
        here = self.on_floor(event, frame)
        beside = self.on_floor(event, frame, REACH_PIXELS)
        return min(math.dist(here, beside), 0.3) if here and beside else 0.1

    def sideways(self, event, frame):
        """How far the mouse is along the line that the held wall moves on."""
        n = normal_of(self.plan, self.wall)
        a, b = self.plan.ends(self.plan.walls[self.wall])
        along, z = self.grab
        share = along / math.dist(a, b)
        wall = self.plan.walls[self.wall]
        start = Vector((a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share,
                        wall.height if z is None else z))
        origin, ray = self.ray(event, frame)
        ray.normalize()
        axis = Vector((*n, 0))
        slant = axis.dot(ray)
        if 1 - slant * slant < 0.01:
            return None  # Looking straight along the line.
        gap = origin - start
        return (axis.dot(gap) - slant * ray.dot(gap)) / (1 - slant * slant)

    def show(self, building, edit):
        """Rebuild with a change that isn't finished yet."""
        openings = [o for o, _ in self.held["openings"]]
        moved = edit.carry(openings, self.held["walls"])
        self.message = ""
        source = plan_object(building)
        present = objects.objects_of(building)
        if len(present) != len(moved):  # Some went away with a wall that had no length.
            objects.restore(building, source, self.held["openings"])
            present = objects.objects_of(building)
        for obj, opening in zip(present, moved):
            objects.relocate(obj, opening)
        fixtures.move_to(building, fixtures.carried(edit, self.held["fixtures"]))
        try:
            rebuild(building, edit.result(), draft=True)
        except ValueError as error:
            self.message = str(error)
            return
        left = objects.objects_of(building)
        blocked = len(moved) - len(left) + sum(bool(o[objects.PROBLEM_KEY]) for o in left)
        if blocked:
            self.note = f"{blocked} doors or windows don't fit" if blocked > 1 else (
                "1 door or window doesn't fit")
        else:
            self.note = ""

    def put_down(self):
        building = bpy.data.collections.get(self.building)
        edit = self.held["edit"]
        if self.message or building is None or edit is None:
            if self.message:
                return  # Can't stay here.
            self.held = None
            return
        self.history.append((building.name, self.plan, self.held["openings"], self.held["fixtures"]))
        self.last = building.name
        self.held = self.pressed = None
        self.typed = self.note = ""
        self.wall = self.corner = None
        self.plan = edit.result()
        rebuild(building, self.plan)

    def put_back(self):
        if not self.held:
            return
        held, self.held = self.held, None
        self.pressed = None
        self.typed = self.message = self.note = ""
        self.wall = self.corner = None
        if held["edit"]:
            self.restore(self.building, self.plan, held["openings"], held["fixtures"])

    note = ""

    def undo(self):
        if self.held:
            self.put_back()
        elif self.history:
            self.restore(*self.history.pop())
            self.wall = self.corner = self.spot = None

    @staticmethod
    def restore(name, plan, openings, outside):
        building = bpy.data.collections.get(name)
        if building:
            objects.restore(building, plan_object(building), openings)
            fixtures.restore(building, plan_object(building), outside)
            rebuild(building, plan)

    # Ending

    def finish(self, context):
        self.put_back()
        self.end(context)
        keep_open([])
        for name in [find_building(o).name for o in all_plans() if not o.data.edges]:
            if name in bpy.data.collections:
                clear_away(bpy.data.collections[name])
        building = bpy.data.collections.get(self.last) if self.last else None
        if building:
            for other in context.selected_objects:
                other.select_set(False)
            source = plan_object(building)
            source.select_set(True)
            context.view_layer.objects.active = source
        return {"FINISHED"} if self.history else {"CANCELLED"}

    def cancel(self, context):
        """Blender is closing the window or loading another file."""
        self.put_back()
        keep_open([])
        self.end(context)

    # Feedback

    def show_status(self, context):
        _, label, _, _, hint = next(m for m in MODES if m[0] == self.mode)
        keys = [("MOUSE_LMB", "Drop" if self.held else hint)]
        if self.held and self.mode == "MOVE":
            keys += [("EVENT_RETURN", "Type a distance, then Enter"),
                     ("EVENT_CTRL", "Only this piece")]
        if self.held and self.mode == "ROUND":
            keys.append(("EVENT_RETURN", "Type a radius, then Enter"))
        if self.held and self.mode == "SLOPE":
            keys.append(("EVENT_RETURN", "Type degrees, then Enter"))
        if self.mode == "SLOPE":
            keys += [("EVENT_G", "Gable or slope"), ("EVENT_A", "Automatic"),
                     ("EVENT_SHIFT", "Steps of 1 degree")]
        if self.mode == "SPLIT":
            keys.append(("EVENT_CTRL", "Ignore guides"))
        if self.mode in {"MOVE", "CORNER", "SPLIT", "ROUND"}:
            keys.append(("EVENT_SHIFT", "No snapping"))
        keys += [("EVENT_M", "Measurements"),
                 ("EVENT_ESC", "Put back" if self.held else "Finish")]
        self.set_keys(context, keys)
        parts = [label]
        if self.typed:
            what = {"ROUND": "Radius", "SLOPE": "Degrees"}.get(self.mode, "Distance")
            parts.append(f"{what}: {self.typed}_")
        elif self.mode == "SLOPE" and self.wall is not None and self.pitch is not None:
            angle = self.offset if self.held else self.pitch
            parts.append("Gable" if angle >= GABLE else f"{angle:.0f}\N{DEGREE SIGN}")
        elif self.held and self.mode == "ROUND":
            parts.append(f"Radius {format_length(self.offset, is_imperial(context))}"
                         if self.offset else "Sharp corner")
        elif self.held and self.mode == "MOVE":
            parts.append(format_length(abs(self.offset), is_imperial(context)))
        elif not self.held:
            parts.append(hint)
        parts += [text for text in (self.message, self.note) if text]
        self.area.header_text_set("   |   ".join(parts))

    def draw_preview(self):
        context = bpy.context
        building = bpy.data.collections.get(self.building) if self.building else None
        if context.area != self.area or building is None:
            return
        matrix = plan_object(building).matrix_world

        def draw(points, color):
            draw_lines([matrix @ Vector((*p, z)) for p, z in points], color, 2.5, through=0.7)

        def outline(index, ends, color, size=None):
            wall = self.plan.walls[index]
            if index < len(self.plan.walls) and math.dist(*ends) > 1e-4:
                height, thickness = size or (wall.height, wall.thickness)
                draw(box_lines(*ends, thickness + 0.01, height), color)

        edit = self.held["edit"] if self.held else None
        ends = edit.ends if edit else [self.plan.ends(w) for w in self.plan.walls]
        color = BAD if self.message else GOOD if self.held else PICKED
        if self.wall is not None:
            size = None
            walls = [self.wall]
            if self.mode == "SLOPE":
                self.draw_eaves(matrix, color)
                return
            if self.mode == "MOVE":
                walls = edit.moved if edit else straight_run(self.plan, self.wall)
            elif self.mode == "REMOVE":
                color = BAD
            elif self.mode == "SIZE":
                settings = context.scene.house_builder_wall
                size, color = (settings.wall_height, settings.wall_thickness), GOOD
            if self.mode == "SPLIT":
                if self.spot:
                    if self.guided:
                        draw_guides(context, matrix, wall_span(self.plan, self.wall), self.spot)
                    self.draw_corner(draw, self.spot, self.plan.walls[self.wall], color)
            else:
                for index in walls:
                    outline(index, ends[index], color, size)
        if self.corner is not None and self.held and self.mode == "ROUND":
            return  # The curve itself shows the result.
        if self.corner is not None and self.corner in self.plan.curves and not self.held:
            flat, curves = self.plan.flattened()
            for index in curves.get(self.corner, ()):
                w = flat.walls[index]
                draw(box_lines(*flat.ends(w), w.thickness + 0.04, w.height + 0.02), color)
        elif self.corner is not None:
            walls = [i for i, w in enumerate(self.plan.walls) if self.corner in (w.a, w.b)]
            wall = self.plan.walls[walls[0]]
            point = ends[walls[0]][0 if wall.a == self.corner else 1]
            tallest = max((self.plan.walls[i] for i in walls), key=lambda w: w.height)
            self.draw_corner(draw, point, tallest, color)

    def draw_eaves(self, matrix, color):
        """The top of the wall, where the roof starts."""
        lines = []
        for index in straight_run(self.plan, self.wall):
            wall = self.plan.walls[index]
            lines += [matrix @ Vector((*p, wall.height)) for p in self.plan.ends(wall)]
        draw_lines(lines, color, 5, through=0.8)

    @staticmethod
    def draw_corner(draw, point, wall, color):
        """A post around a corner."""
        half = wall.thickness / 2 + 0.05
        draw(box_lines((point[0] - half, point[1]), (point[0] + half, point[1]), 2 * half,
                       wall.height + 0.02), color)
