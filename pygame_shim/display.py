# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# pygame.display shim backed by SDL2 on desktop and native mobile views on Android/iOS.
# Supports Windows, Linux, macOS, Android, and iOS.

from .surface import Surface
from . import _sdl2_bridge
from . import _android_bridge
from . import _ios_bridge

_INITIALIZED = False
_SURFACE = None
_CAPTION = ""


def _bootstrap_mobile():
    if _android_bridge.is_android_java_available():
        _android_bridge.bootstrap_android()
    elif _ios_bridge.is_ios_available():
        _ios_bridge.bootstrap_ios()


def _on_sdl_resize(w, h):
    if _SURFACE is not None:
        _SURFACE._on_display_resized(w, h)


def init():
    global _INITIALIZED
    if _sdl2_bridge.is_desktop_os():
        _INITIALIZED = _sdl2_bridge.init_video()
        return
    _INITIALIZED = True
    _bootstrap_mobile()


def quit():
    global _INITIALIZED, _SURFACE
    if _SURFACE is not None:
        _SURFACE._release()
        _SURFACE = None
    if _sdl2_bridge.is_desktop_os():
        _sdl2_bridge.quit_video()
    _INITIALIZED = False


def get_init():
    return _INITIALIZED


def set_mode(size=(0, 0), flags=0, depth=0, display=0, vsync=0):
    global _INITIALIZED, _SURFACE
    w = int(size[0]) if size and size[0] > 0 else 800
    h = int(size[1]) if size and size[1] > 0 else 600
    if _sdl2_bridge.is_desktop_os():
        if _SURFACE is not None:
            _SURFACE._release()
            _SURFACE = None
        win = _sdl2_bridge.create_window(w, h, flags, _CAPTION)
        _INITIALIZED = bool(win)
        _SURFACE = Surface._for_display(w, h, flags)
        return _SURFACE
    _INITIALIZED = True
    _bootstrap_mobile()
    _SURFACE = Surface((w, h), flags)
    if _android_bridge.is_android_java_available():
        _android_bridge.set_logical_size(w, h)
    elif _ios_bridge.is_ios_available():
        _ios_bridge.set_logical_size(w, h)
    return _SURFACE


def get_surface():
    return _SURFACE


def get_window_size():
    if _sdl2_bridge.is_desktop_os() and _INITIALIZED:
        return _sdl2_bridge.get_window_size()
    if _SURFACE is not None:
        return _SURFACE.get_size()
    return (800, 600)


def set_caption(title, icontitle=None):
    global _CAPTION
    _CAPTION = str(title)
    if _sdl2_bridge.is_desktop_os():
        _sdl2_bridge.set_caption(_CAPTION)
    elif _android_bridge.is_android_java_available():
        _android_bridge.set_title(_CAPTION)


def get_caption():
    return (_CAPTION, _CAPTION)


def get_wm_info():
    if _sdl2_bridge.is_desktop_os():
        return _sdl2_bridge.get_wm_info()
    return {}


def flip():
    if _sdl2_bridge.is_desktop_os():
        _sdl2_bridge.present_window()
        return
    if _SURFACE is not None and _SURFACE._bitmap is not None:
        _android_bridge.present_bitmap(_SURFACE._bitmap)


def update(rectangle=None):
    flip()
