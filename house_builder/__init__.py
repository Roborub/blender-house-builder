"""House Builder: a Blender add-on that generates game-ready houses."""


def register():
    from . import ui

    ui.register()


def unregister():
    from . import ui

    ui.unregister()
