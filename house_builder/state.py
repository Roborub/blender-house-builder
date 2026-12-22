"""Lets code change settings without each change rebuilding a building."""

from contextlib import contextmanager

_paused = False


@contextmanager
def paused():
    global _paused
    before, _paused = _paused, True
    try:
        yield
    finally:
        _paused = before


def is_paused() -> bool:
    return _paused
