"""The list of rooms that a plan object keeps, with a name and settings for each."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace

from .building_params import ROOM_SETTINGS, BuildingParams
from .plan import Layout, area, contains
from .properties import assign, plain
from .rooms import match_rooms
from .state import paused


def outline(record) -> list[tuple[float, float]]:
    return [tuple(p) for p in json.loads(record.shape)] if record.shape else []


def read(record, params: BuildingParams) -> BuildingParams:
    """The building's settings with those of a room in their place."""
    return replace(params, **{name: plain(getattr(record, name)) for name in ROOM_SETTINGS})


def stored(settings) -> tuple:
    """All that styles depends on, to tell whether anything changed."""
    return tuple((r.shape, *(plain(getattr(r, name)) for name in ROOM_SETTINGS))
                 for r in settings.rooms)


def match(settings, layout: Layout):
    """For each of the layout's rooms, the record it had or came from. See match_rooms."""
    if not layout.rooms:
        return []
    return match_rooms([outline(r) for r in settings.rooms], [r.centre for r in layout.rooms])


def styles(settings, matches, params: BuildingParams) -> list[BuildingParams]:
    return [params if i is None else read(settings.rooms[i], params) for i, _ in matches]


def write(settings, layout: Layout, matches) -> None:
    """Bring the list up to date. Rooms keep their place, and new ones go last."""
    records = settings.rooms
    params = settings.read()
    count = len(records)
    shapes = {}
    with paused():
        for loop, (i, same) in zip(layout.rooms, matches):
            shape = json.dumps([[round(c, 5) for c in p] for p in loop.centre])
            if same:
                shapes[i] = shape
                continue
            values = params if i is None else read(records[i], params)
            record = records.add()
            record.name = _free_name(records)
            for name in ROOM_SETTINGS:
                assign(record, name, getattr(values, name))
            record.shape = shape
        for i in reversed(range(count)):
            if i not in shapes:
                records.remove(i)
                if i < settings.active_room:
                    settings.active_room -= 1
            elif records[i].shape != shapes[i]:
                records[i].shape = shapes[i]
        settings.active_room = max(0, min(settings.active_room, len(records) - 1))
        if not records:
            settings.room_scope = "ALL"
        for name in ROOM_SETTINGS if records else ():
            # What All Rooms shows. Otherwise the first click there could change nothing.
            common = _most_common(getattr(r, name) for r in records)
            if getattr(settings, name) != common:
                setattr(settings, name, common)


def _most_common(values):
    return Counter(values).most_common(1)[0][0]


def differs(settings, name: str) -> bool:
    """Whether rooms have different values for a setting."""
    return len({getattr(r, name) for r in settings.rooms}) > 1


def _free_name(records) -> str:
    names = {r.name for r in records}
    return next(n for n in (f"Room {i}" for i in range(1, len(names) + 2)) if n not in names)


def room_at(settings, point) -> int | None:
    """The number of the innermost room around a point on the plan."""
    found = [(abs(area(outline(r))), i) for i, r in enumerate(settings.rooms)
             if contains(outline(r), point)]
    return min(found)[1] if found else None


def active(settings):
    """The room whose settings the panel shows, or None for all rooms."""
    if settings.room_scope == "ONE" and 0 <= settings.active_room < len(settings.rooms):
        return settings.rooms[settings.active_room]
    return None
