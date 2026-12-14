# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Cross-platform pygame compatibility shim for PyAudioGaming.
# Backed by raw SDL2/SDL2_ttf/SDL2_gfx on desktop (Windows, Linux, macOS)
# and native views on mobile (Android, iOS).

from .locals import *  # noqa: F401,F403
from .rect import Rect
from .surface import Surface
from . import locals
from . import display
from . import event
from . import time
from . import key
from . import draw
from . import font
from . import scrap
from . import mouse
from . import joystick
from . import _sdl2_bridge
from . import _android_bridge
from . import _ios_bridge

error = RuntimeError
_INIT_DONE = False


def init():
    global _INIT_DONE
    display.init()
    font.init()
    _INIT_DONE = True
    return (6, 0)


def quit():
    global _INIT_DONE
    joystick.quit()
    font.quit()
    display.quit()
    _INIT_DONE = False


def get_init():
    return _INIT_DONE
