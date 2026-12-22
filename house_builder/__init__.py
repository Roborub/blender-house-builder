"""House Builder: a Blender add-on for drawing game-ready buildings."""


def register():
    from . import building_ui

    building_ui.register()


def unregister():
    from . import building_ui

    building_ui.unregister()
