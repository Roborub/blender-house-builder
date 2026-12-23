"""The House Materials tab offers every material setting."""

from dataclasses import fields, replace

import pytest

bpy = pytest.importorskip("bpy")

from mathutils import Matrix  # noqa: E402

from test_drawn import addon  # noqa: E402, F401
from test_plan import SQUARE, draw  # noqa: E402


class Layout:
    """Notes what a panel draws."""

    def __init__(self, seen):
        self.seen = seen

    def __getattr__(self, name):
        if name in {"row", "column", "split", "box", "grid_flow"}:
            return lambda **_: self
        if name == "prop":
            return lambda settings, prop, **_: self.seen.append((settings, prop))
        if name == "operator":
            return lambda *_, **__: type("Button", (), {})()
        return lambda *_, **__: None


def drawn(panel):
    seen = []
    panel.draw(type("Panel", (), {"layout": Layout(seen)})(), bpy.context)
    return seen


def materials_of(settings):
    return {f.name for f in fields(settings.params)
            if f.metadata.get("material") and hasattr(settings, f.name)}


def test_every_material_can_be_chosen(addon):  # noqa: F811
    from house_builder import material_ui as ui

    scene = bpy.context.scene
    seen = drawn(ui.HOUSE_PT_room_materials) + drawn(ui.HOUSE_PT_outside_materials)
    found = {name for settings, name in seen if settings == scene.house_builder_new}
    assert found == materials_of(scene.house_builder_new) - {"pillar_material"}
    scene.house_builder_window.shutters = "PANELS"
    scene.house_builder_door.design = "CRAFTSMAN"
    for kind, _, name in ui.TEMPLATES:
        settings = getattr(scene, f"house_builder_{name}")
        bpy.context.window_manager.house_builder_part = kind
        found = {n for s, n in drawn(ui.HOUSE_PT_part_materials) if s == settings}
        assert found and found == materials_of(settings)


def test_a_building_that_is_not_selected(addon):  # noqa: F811
    """The panel says how to get to its rooms."""
    from house_builder import building_ui
    from house_builder.drawn import new_building, plan_object, rebuild

    texts = []

    class Labels(Layout):
        def label(self, text="", **_):
            texts.append(text)

    def show():
        texts.clear()
        building_ui.HOUSE_PT_building.draw(
            type("Panel", (), {"layout": Labels([])})(), bpy.context)
        return "Click a building to see its rooms" in texts

    assert not show()
    building = new_building(Matrix())
    rebuild(building, draw(SQUARE))
    bpy.context.view_layer.objects.active = None
    assert show()
    bpy.context.view_layer.objects.active = plan_object(building)
    assert not show()


def test_other_panels_have_no_materials(addon):  # noqa: F811
    from house_builder import building_ui, exterior_ui, opening_ui, stair_ui

    for panel in (building_ui.HOUSE_PT_floor_plan, building_ui.HOUSE_PT_building,
                  exterior_ui.HOUSE_PT_exterior, stair_ui.HOUSE_PT_stairs):
        assert not [n for _, n in drawn(panel) if n.endswith("material")]
    seen = []
    for name in ("door", "window"):
        opening_ui.draw_settings(
            Layout(seen), getattr(bpy.context.scene, f"house_builder_{name}"), False)
    assert seen and not [n for _, n in seen if n.endswith("material")]


def test_roof_sections(addon):  # noqa: F811
    from house_builder import material_ui, section_ui
    from house_builder.drawn import new_building, plan_object, read_plan, rebuild
    from house_builder.meshes import with_role
    from house_builder.plan import Fold, Front
    from house_builder.sections import SectionParams, section

    assert drawn(section_ui.HOUSE_PT_sections) == []
    building = new_building(Matrix())
    plan = draw(SQUARE)
    looks = SectionParams(roof="SHED", roof_pitch=20.0, turn=2)
    plan.sections = [section([(0, 0), (4, 0), (4, 4), (0, 4)]),
                     section([(1, -2), (3, -2), (3, 1), (1, 1)], looks)]
    rebuild(building, plan)
    source = plan_object(building)
    bpy.context.view_layer.objects.active = source
    settings = source.house_builder
    assert [r.name for r in settings.roof_sections] == ["Roof_1", "Roof_2"]
    stored = read_plan(source).sections
    assert [s.points for s in stored] == [s.points for s in plan.sections]
    assert stored[1].params == looks

    def height():
        roof = next(o for o in with_role(building, "PART") if o.name.endswith("_Roof"))
        return max(v.co.z for v in roof.data.vertices)

    settings.active_section = 1
    assert {name for s, name in drawn(section_ui.HOUSE_PT_sections)
            if s == settings.roof_sections[1]} == {
                "roof", "turn", "roof_pitch", "height", "roof_overhang", "roof_thickness"}
    assert (settings.roof_sections[1], "roof_material") in drawn(material_ui.HOUSE_PT_room_materials)
    before = height()
    settings.roof_sections[1].height = 3.0
    assert height() > before + 1
    settings.roof_sections[1].name = "Porch"
    shaped = read_plan(source)
    fold = Fold(((2.0, -2.0, 1.0), (2.0, 1.0, 1.0)))
    front = Front((3.0, 0.0), (-1.0, 0.0), 1.0, 40.0)
    shaped.sections[1] = replace(shaped.sections[1], tops=((0, 0.5),), folds=(fold,), fronts=(front,))
    rebuild(building, shaped)
    assert read_plan(source).sections == shaped.sections
    assert "roof_pitch" not in {name for _, name in drawn(section_ui.HOUSE_PT_sections)}
    assert bpy.ops.house_builder.reset_section() == {"FINISHED"}
    assert not read_plan(source).sections[1].folds
    settings.active_section = 0
    assert bpy.ops.house_builder.remove_section() == {"FINISHED"}
    assert [r.name for r in settings.roof_sections] == ["Porch"]
    assert settings.roof_sections[0].height == 3.0
    settings.active_section = 0
    assert bpy.ops.house_builder.remove_section() == {"FINISHED"}
    assert not settings.roof_sections and height() < before
    assert not bpy.ops.house_builder.remove_section.poll()
