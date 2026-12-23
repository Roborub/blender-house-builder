"""The storeys of a building.

Each storey is a collection with a plan object of its own. Those above the ground floor
are inside the ground floor's collection, and their plans hang from the ground floor's
plan, so everything moves together.
"""

from __future__ import annotations

import bpy

from .meshes import ROLE_KEY

STOREY_KEY = "house_builder_storey"  # 1 for the first floor above the ground.


def plan_object(collection) -> bpy.types.Object | None:
    return next((o for o in collection.objects if o.get(ROLE_KEY) == "PLAN"), None)


def find_storey(obj) -> bpy.types.Collection | None:
    """The storey that an object belongs to."""
    if obj is None:
        return None
    return next((c for c in obj.users_collection if plan_object(c)), None)


def number(storey) -> int:
    return plan_object(storey).get(STOREY_KEY, 0)


def ground(storey) -> bpy.types.Collection:
    """The ground floor of the building that a storey is part of."""
    if not number(storey):
        return storey
    parent = plan_object(storey).parent
    return (find_storey(parent) if parent else None) or storey


def storeys(building) -> list[bpy.types.Collection]:
    """All storeys of a building, from the ground up."""
    first = ground(building)
    upper = [c for c in first.children if plan_object(c)]
    return [first, *sorted(upper, key=number)]


def level_of(storey) -> float:
    """How high a storey's floor is above the ground floor."""
    return plan_object(storey).location.z if number(storey) else 0.0


def neighbours(storey):
    """The storeys below and above, or None."""
    stack = storeys(storey)
    i = stack.index(storey)
    return stack[i - 1] if i else None, stack[i + 1] if i + 1 < len(stack) else None


def is_cut_open(storey) -> bool:
    """Whether the storeys above are hidden, to look into this one."""
    above = neighbours(storey)[1]
    return above is not None and above.hide_viewport


def show_up_to(storey, everything: bool) -> None:
    """Hide the storeys above this one, unless ``everything`` should show."""
    stack = storeys(storey)
    for i, other in enumerate(stack):
        if i:
            other.hide_viewport = not everything and i > stack.index(storey)
