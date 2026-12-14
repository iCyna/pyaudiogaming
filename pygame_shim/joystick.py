# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# pygame.joystick compatibility shim backed by SDL2 on desktop and stub on mobile.
# Supports Windows, Linux, macOS, Android, and iOS.

from . import _sdl2_bridge

_INIT_DONE = False


def init():
    global _INIT_DONE
    if _sdl2_bridge.is_desktop_os():
        _sdl2_bridge.joy_init()
    _INIT_DONE = True


def quit():
    global _INIT_DONE
    if _sdl2_bridge.is_desktop_os():
        _sdl2_bridge.joy_quit()
    _INIT_DONE = False


def get_init():
    return _INIT_DONE


def get_count():
    if _sdl2_bridge.is_desktop_os() and _INIT_DONE:
        return _sdl2_bridge.joy_count()
    return 0


class Joystick:
    def __init__(self, idx=0):
        self._id = int(idx)
        self._inited = False
        self._ptr = None

    def init(self):
        if _sdl2_bridge.is_desktop_os():
            if not _INIT_DONE:
                init()
            if self._ptr is None:
                self._ptr = _sdl2_bridge.joy_open(self._id)
            self._inited = self._ptr is not None
        else:
            self._inited = True

    def quit(self):
        if self._ptr is not None:
            _sdl2_bridge.joy_close(self._ptr)
            self._ptr = None
        self._inited = False

    def __del__(self):
        if getattr(self, "_ptr", None) is not None:
            try:
                _sdl2_bridge.joy_close(self._ptr)
            except Exception:
                pass
            self._ptr = None

    def get_init(self):
        return self._inited

    def get_id(self):
        return self._id

    def get_name(self):
        if self._ptr is not None:
            return _sdl2_bridge.joy_name(self._ptr)
        return ""

    def get_numaxes(self):
        return _sdl2_bridge.joy_num_axes(self._ptr) if self._ptr else 0

    def get_axis(self, axis_number):
        return _sdl2_bridge.joy_get_axis(self._ptr, axis_number) if self._ptr else 0.0

    def get_numbuttons(self):
        return _sdl2_bridge.joy_num_buttons(self._ptr) if self._ptr else 0

    def get_button(self, button):
        return _sdl2_bridge.joy_get_button(self._ptr, button) if self._ptr else 0

    def get_numhats(self):
        return _sdl2_bridge.joy_num_hats(self._ptr) if self._ptr else 0

    def get_hat(self, hat_number):
        return _sdl2_bridge.joy_get_hat(self._ptr, hat_number) if self._ptr else (0, 0)

    def rumble(self, low_frequency, high_frequency, duration):
        if self._ptr is not None:
            return _sdl2_bridge.joy_rumble(self._ptr, low_frequency, high_frequency, duration)
        return False

    def stop_rumble(self):
        if self._ptr is not None:
            _sdl2_bridge.joy_rumble(self._ptr, 0.0, 0.0, 0)
        return None
