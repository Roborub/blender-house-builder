"""The House Materials tab offers every material setting."""

from dataclasses import fields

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
