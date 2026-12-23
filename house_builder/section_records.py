"""The roof sections that a plan object keeps, with a name and settings for each."""

from __future__ import annotations

import json
from dataclasses import replace

from .properties import read_params, write_params
from .sections import Section, SectionParams, section
from .state import paused


def outline(record) -> list[tuple[float, float]]:
    return [tuple(p) for p in json.loads(record.shape)] if record.shape else []


def read(settings) -> list[Section]:
    found = (section(outline(r), read_params(SectionParams, r), r.name)
             for r in settings.roof_sections)
    return [s for s in found if s]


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
            record.shape = json.dumps(one.points)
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
