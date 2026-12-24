"""The roof sections that a plan object keeps, with a name and settings for each."""

from __future__ import annotations

import json
from dataclasses import asdict, replace

from .plan import Fold, Front
from .properties import read_params, write_params
from .sections import Section, SectionParams, section
from .state import paused


def read_one(record) -> Section | None:
    stored = json.loads(record.shape) if record.shape else []
    shape = stored if isinstance(stored, dict) else {"points": stored}
    points = tuple(tuple(p) for p in shape["points"])
    made = section(points, read_params(SectionParams, record), record.name)
    if made is None or len(shape) < 2:
        return made
    return replace(  # The heights are numbered by corner.
        made, points=points, tops=tuple((i, z) for i, z in shape["tops"]),
        folds=tuple(Fold(tuple(map(tuple, f["points"])), tuple(f["loose"]))
                    for f in shape["folds"]),
        fronts=tuple(Front(tuple(f["spot"]), tuple(f["inward"]), f["width"], f["pitch"])
                     for f in shape["fronts"]))


def _shape(one: Section) -> str:
    if not (one.tops or one.folds or one.fronts):
        return json.dumps(one.points)
    return json.dumps({
        "points": one.points, "tops": one.tops,
        "folds": [asdict(f) for f in one.folds], "fronts": [asdict(f) for f in one.fronts]})


def read(settings) -> list[Section]:
    return [s for s in map(read_one, settings.roof_sections) if s]


def stored(settings) -> tuple:
    """The same without working it out, to tell whether anything changed."""
    return tuple((r.name, r.shape, read_params(SectionParams, r)) for r in settings.roof_sections)


def write(settings, sections) -> None:
    """Bring the list up to date, if anything changed."""
    if read(settings) == sections and len(settings.roof_sections) == len(sections):
        return
    names = {s.name for s in sections}
    records = settings.roof_sections
    with paused():
        while len(records) > len(sections):
            records.remove(len(records) - 1)
        for i, one in enumerate(sections):
            record = records[i] if i < len(records) else records.add()
            name, number = one.name, 1
            while not name or name != one.name and name in names:
                name, number = f"Roof_{number}", number + 1
            names.add(name)
            record.name = name
            record.shape = _shape(one)
            write_params(record, one.params)
        if settings.active_section >= len(records):
            settings.active_section = len(records) - 1


def usual(settings) -> SectionParams:
    """The settings for a new section: like the last one, or like the roof that is there."""
    if settings.roof_sections:
        i = settings.active_section
        record = settings.roof_sections[i if 0 <= i < len(settings.roof_sections) else -1]
        return replace(read_params(SectionParams, record), height=0.0, turn=0)
    style = settings.read()
    return SectionParams(
        roof=style.roof if style.roof != "NONE" else "GABLE",
        roof_pitch=min(max(style.roof_pitch, 5.0), 70.0), roof_overhang=style.roof_overhang,
        roof_thickness=style.roof_thickness, roof_material=style.roof_material)
