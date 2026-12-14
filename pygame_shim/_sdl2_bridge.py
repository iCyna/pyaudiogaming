# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Cross-platform desktop SDL2 / SDL2_ttf / SDL2_gfx ctypes bridge for pygame_shim.
# Supports Windows (x64/x86), Linux (x64/x86/aarch64/armhf), and macOS (arm64/x64).

import ctypes
import os
import sys
import threading

from .. import system
from . import locals as _L

_LOCK = threading.RLock()

_SDL = None
_TTF = None
_GFX = None
_SDL_TRIED = False
_TTF_TRIED = False
_GFX_TRIED = False

_VIDEO_INIT = False
_JOY_INIT = False
_TTF_INIT = False

_WINDOW = None
_WIN_W = 800
_WIN_H = 600
_WIN_FLAGS = 0
_WIN_TITLE = ""
_WIN_GRAB = False

_FONT_CACHE = None

# ---------------------------------------------------------------------------
# SDL2 Constants
# ---------------------------------------------------------------------------
SDL_INIT_VIDEO = 0x00000020
SDL_INIT_JOYSTICK = 0x00000200
SDL_INIT_EVENTS = 0x00004000

SDL_WINDOWPOS_CENTERED = 0x2FFF0000
SDL_WINDOW_FULLSCREEN = 0x00000001
SDL_WINDOW_SHOWN = 0x00000004
SDL_WINDOW_HIDDEN = 0x00000008
SDL_WINDOW_BORDERLESS = 0x00000010
SDL_WINDOW_RESIZABLE = 0x00000020
SDL_WINDOW_INPUT_FOCUS = 0x00000200
SDL_WINDOW_FULLSCREEN_DESKTOP = 0x00001001

SDL_BLENDMODE_NONE = 0x00000000
SDL_BLENDMODE_BLEND = 0x00000001

SDL_PIXELFORMAT_ABGR8888 = 0x16762004  # R, G, B, A bytes in little-endian memory

SDL_QUIT_EV = 0x100
SDL_WINDOWEVENT = 0x200
SDL_KEYDOWN = 0x300
SDL_KEYUP = 0x301
SDL_TEXTEDITING = 0x302
SDL_TEXTINPUT = 0x303
SDL_MOUSEMOTION = 0x400
SDL_MOUSEBUTTONDOWN = 0x401
SDL_MOUSEBUTTONUP = 0x402
SDL_MOUSEWHEEL = 0x403
SDL_JOYAXISMOTION = 0x600
SDL_JOYHATMOTION = 0x602
SDL_JOYBUTTONDOWN = 0x603
SDL_JOYBUTTONUP = 0x604
SDL_FINGERDOWN = 0x700
SDL_FINGERUP = 0x701
SDL_FINGERMOTION = 0x702
SDL_MULTIGESTURE = 0x802

SDL_WINDOWEVENT_SHOWN = 1
SDL_WINDOWEVENT_HIDDEN = 2
SDL_WINDOWEVENT_EXPOSED = 3
SDL_WINDOWEVENT_MOVED = 4
SDL_WINDOWEVENT_RESIZED = 5
SDL_WINDOWEVENT_SIZE_CHANGED = 6
SDL_WINDOWEVENT_MINIMIZED = 7
SDL_WINDOWEVENT_MAXIMIZED = 8
SDL_WINDOWEVENT_RESTORED = 9
SDL_WINDOWEVENT_ENTER = 10
SDL_WINDOWEVENT_LEAVE = 11
SDL_WINDOWEVENT_FOCUS_GAINED = 12
SDL_WINDOWEVENT_FOCUS_LOST = 13
SDL_WINDOWEVENT_CLOSE = 14

SDL_TOUCH_MOUSEID = 0xFFFFFFFF
SDL_MOUSEWHEEL_FLIPPED = 1

SDL_SYSWM_WINDOWS = 1
SDL_SYSWM_X11 = 2
SDL_SYSWM_COCOA = 4
SDL_SYSWM_WAYLAND = 6

TTF_STYLE_NORMAL = 0x00
TTF_STYLE_BOLD = 0x01
TTF_STYLE_ITALIC = 0x02


# ---------------------------------------------------------------------------
# SDL2 C Structures
# ---------------------------------------------------------------------------
class SDL_Rect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("w", ctypes.c_int),
        ("h", ctypes.c_int),
    ]


class SDL_Color(ctypes.Structure):
    _fields_ = [
        ("r", ctypes.c_uint8),
        ("g", ctypes.c_uint8),
        ("b", ctypes.c_uint8),
        ("a", ctypes.c_uint8),
    ]


class SDL_Surface(ctypes.Structure):
    _fields_ = [
        ("flags", ctypes.c_uint32),
        ("format", ctypes.c_void_p),
        ("w", ctypes.c_int),
        ("h", ctypes.c_int),
        ("pitch", ctypes.c_int),
        ("pixels", ctypes.c_void_p),
    ]


class SDL_version(ctypes.Structure):
    _fields_ = [
        ("major", ctypes.c_uint8),
        ("minor", ctypes.c_uint8),
        ("patch", ctypes.c_uint8),
    ]


class _SysWMWin(ctypes.Structure):
    _fields_ = [
        ("window", ctypes.c_void_p),
        ("hdc", ctypes.c_void_p),
        ("hinstance", ctypes.c_void_p),
    ]


class _SysWMX11(ctypes.Structure):
    _fields_ = [
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
    ]


class _SysWMCocoa(ctypes.Structure):
    _fields_ = [
        ("window", ctypes.c_void_p),
    ]


class _SysWMWayland(ctypes.Structure):
    _fields_ = [
        ("display", ctypes.c_void_p),
        ("surface", ctypes.c_void_p),
        ("shell_surface", ctypes.c_void_p),
    ]


class _SysWMUnion(ctypes.Union):
    _fields_ = [
        ("win", _SysWMWin),
        ("x11", _SysWMX11),
        ("cocoa", _SysWMCocoa),
        ("wl", _SysWMWayland),
        ("dummy", ctypes.c_uint8 * 64),
    ]


class SDL_SysWMinfo(ctypes.Structure):
    _fields_ = [
        ("version", SDL_version),
        ("subsystem", ctypes.c_int),
        ("info", _SysWMUnion),
    ]


class SDL_Keysym(ctypes.Structure):
    _fields_ = [
        ("scancode", ctypes.c_int32),
        ("sym", ctypes.c_int32),
        ("mod", ctypes.c_uint16),
        ("unused", ctypes.c_uint32),
    ]


class SDL_WindowEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("event", ctypes.c_uint8),
        ("pad1", ctypes.c_uint8),
        ("pad2", ctypes.c_uint8),
        ("pad3", ctypes.c_uint8),
        ("data1", ctypes.c_int32),
        ("data2", ctypes.c_int32),
    ]


class SDL_KeyboardEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("state", ctypes.c_uint8),
        ("repeat", ctypes.c_uint8),
        ("pad2", ctypes.c_uint8),
        ("pad3", ctypes.c_uint8),
        ("keysym", SDL_Keysym),
    ]


class SDL_TextEditingEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("text", ctypes.c_char * 32),
        ("start", ctypes.c_int32),
        ("length", ctypes.c_int32),
    ]


class SDL_TextInputEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("text", ctypes.c_char * 32),
    ]


class SDL_MouseMotionEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("which", ctypes.c_uint32),
        ("state", ctypes.c_uint32),
        ("x", ctypes.c_int32),
        ("y", ctypes.c_int32),
        ("xrel", ctypes.c_int32),
        ("yrel", ctypes.c_int32),
    ]


class SDL_MouseButtonEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("which", ctypes.c_uint32),
        ("button", ctypes.c_uint8),
        ("state", ctypes.c_uint8),
        ("clicks", ctypes.c_uint8),
        ("pad1", ctypes.c_uint8),
        ("x", ctypes.c_int32),
        ("y", ctypes.c_int32),
    ]


class SDL_MouseWheelEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("which", ctypes.c_uint32),
        ("x", ctypes.c_int32),
        ("y", ctypes.c_int32),
        ("direction", ctypes.c_uint32),
        ("preciseX", ctypes.c_float),
        ("preciseY", ctypes.c_float),
        ("mouseX", ctypes.c_int32),
        ("mouseY", ctypes.c_int32),
    ]


class SDL_TouchFingerEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("touchId", ctypes.c_int64),
        ("fingerId", ctypes.c_int64),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("dx", ctypes.c_float),
        ("dy", ctypes.c_float),
        ("pressure", ctypes.c_float),
        ("windowID", ctypes.c_uint32),
    ]


class SDL_MultiGestureEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("touchId", ctypes.c_int64),
        ("dTheta", ctypes.c_float),
        ("dDist", ctypes.c_float),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("numFingers", ctypes.c_uint16),
        ("padding", ctypes.c_uint16),
    ]


class SDL_JoyAxisEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("which", ctypes.c_int32),
        ("axis", ctypes.c_uint8),
        ("pad1", ctypes.c_uint8),
        ("pad2", ctypes.c_uint8),
        ("pad3", ctypes.c_uint8),
        ("value", ctypes.c_int16),
        ("pad4", ctypes.c_uint16),
    ]


class SDL_JoyHatEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("which", ctypes.c_int32),
        ("hat", ctypes.c_uint8),
        ("value", ctypes.c_uint8),
        ("pad1", ctypes.c_uint8),
        ("pad2", ctypes.c_uint8),
    ]


class SDL_JoyButtonEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("which", ctypes.c_int32),
        ("button", ctypes.c_uint8),
        ("state", ctypes.c_uint8),
        ("pad1", ctypes.c_uint8),
        ("pad2", ctypes.c_uint8),
    ]


class SDL_Event(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("window", SDL_WindowEvent),
        ("key", SDL_KeyboardEvent),
        ("edit", SDL_TextEditingEvent),
        ("text", SDL_TextInputEvent),
        ("motion", SDL_MouseMotionEvent),
        ("button", SDL_MouseButtonEvent),
        ("wheel", SDL_MouseWheelEvent),
        ("tfinger", SDL_TouchFingerEvent),
        ("mgesture", SDL_MultiGestureEvent),
        ("jaxis", SDL_JoyAxisEvent),
        ("jhat", SDL_JoyHatEvent),
        ("jbutton", SDL_JoyButtonEvent),
        ("padding", ctypes.c_uint8 * 64),
    ]


# ---------------------------------------------------------------------------
# Native Library Loading (Lazy)
# ---------------------------------------------------------------------------
def is_desktop_os():
    return system.get_platform()["os"] in ("windows", "linux", "macos")


def _configure_sdl2_api(lib):
    c_vp = ctypes.c_void_p
    c_i = ctypes.c_int
    c_u32 = ctypes.c_uint32
    c_u16 = ctypes.c_uint16
    c_u8 = ctypes.c_uint8
    c_cp = ctypes.c_char_p

    lib.SDL_Init.argtypes = [c_u32]
    lib.SDL_Init.restype = c_i
    lib.SDL_InitSubSystem.argtypes = [c_u32]
    lib.SDL_InitSubSystem.restype = c_i
    lib.SDL_QuitSubSystem.argtypes = [c_u32]
    lib.SDL_QuitSubSystem.restype = None
    lib.SDL_WasInit.argtypes = [c_u32]
    lib.SDL_WasInit.restype = c_u32
    lib.SDL_Quit.argtypes = []
    lib.SDL_Quit.restype = None
    lib.SDL_GetVersion.argtypes = [ctypes.POINTER(SDL_version)]
    lib.SDL_GetVersion.restype = None
    lib.SDL_free.argtypes = [c_vp]
    lib.SDL_free.restype = None

    lib.SDL_CreateWindow.argtypes = [c_cp, c_i, c_i, c_i, c_i, c_u32]
    lib.SDL_CreateWindow.restype = c_vp
    lib.SDL_DestroyWindow.argtypes = [c_vp]
    lib.SDL_DestroyWindow.restype = None
    lib.SDL_SetWindowTitle.argtypes = [c_vp, c_cp]
    lib.SDL_SetWindowTitle.restype = None
    lib.SDL_SetWindowSize.argtypes = [c_vp, c_i, c_i]
    lib.SDL_SetWindowSize.restype = None
    lib.SDL_GetWindowSize.argtypes = [c_vp, ctypes.POINTER(c_i), ctypes.POINTER(c_i)]
    lib.SDL_GetWindowSize.restype = None
    lib.SDL_GetWindowFlags.argtypes = [c_vp]
    lib.SDL_GetWindowFlags.restype = c_u32
    lib.SDL_SetWindowFullscreen.argtypes = [c_vp, c_u32]
    lib.SDL_SetWindowFullscreen.restype = c_i
    lib.SDL_SetWindowGrab.argtypes = [c_vp, c_i]
    lib.SDL_SetWindowGrab.restype = None
    lib.SDL_GetWindowGrab.argtypes = [c_vp]
    lib.SDL_GetWindowGrab.restype = c_i
    lib.SDL_GetWindowWMInfo.argtypes = [c_vp, ctypes.POINTER(SDL_SysWMinfo)]
    lib.SDL_GetWindowWMInfo.restype = c_i
    lib.SDL_GetWindowSurface.argtypes = [c_vp]
    lib.SDL_GetWindowSurface.restype = c_vp
    lib.SDL_UpdateWindowSurface.argtypes = [c_vp]
    lib.SDL_UpdateWindowSurface.restype = c_i
    lib.SDL_RaiseWindow.argtypes = [c_vp]
    lib.SDL_RaiseWindow.restype = None

    lib.SDL_PollEvent.argtypes = [ctypes.POINTER(SDL_Event)]
    lib.SDL_PollEvent.restype = c_i
    lib.SDL_PumpEvents.argtypes = []
    lib.SDL_PumpEvents.restype = None

    lib.SDL_StartTextInput.argtypes = []
    lib.SDL_StartTextInput.restype = None
    lib.SDL_StopTextInput.argtypes = []
    lib.SDL_StopTextInput.restype = None
    lib.SDL_SetTextInputRect.argtypes = [ctypes.POINTER(SDL_Rect)]
    lib.SDL_SetTextInputRect.restype = None

    lib.SDL_GetClipboardText.argtypes = []
    lib.SDL_GetClipboardText.restype = c_vp
    lib.SDL_SetClipboardText.argtypes = [c_cp]
    lib.SDL_SetClipboardText.restype = c_i
    lib.SDL_HasClipboardText.argtypes = []
    lib.SDL_HasClipboardText.restype = c_i

    lib.SDL_ShowCursor.argtypes = [c_i]
    lib.SDL_ShowCursor.restype = c_i

    # Surfaces & Software Renderer
    lib.SDL_CreateRGBSurfaceWithFormat.argtypes = [c_u32, c_i, c_i, c_i, c_u32]
    lib.SDL_CreateRGBSurfaceWithFormat.restype = c_vp
    lib.SDL_FreeSurface.argtypes = [c_vp]
    lib.SDL_FreeSurface.restype = None
    lib.SDL_MapRGBA.argtypes = [c_vp, c_u8, c_u8, c_u8, c_u8]
    lib.SDL_MapRGBA.restype = c_u32
    lib.SDL_FillRect.argtypes = [c_vp, ctypes.POINTER(SDL_Rect), c_u32]
    lib.SDL_FillRect.restype = c_i
    lib.SDL_UpperBlit.argtypes = [c_vp, ctypes.POINTER(SDL_Rect), c_vp, ctypes.POINTER(SDL_Rect)]
    lib.SDL_UpperBlit.restype = c_i
    lib.SDL_SetClipRect.argtypes = [c_vp, ctypes.POINTER(SDL_Rect)]
    lib.SDL_SetClipRect.restype = c_i
    lib.SDL_SetSurfaceBlendMode.argtypes = [c_vp, c_i]
    lib.SDL_SetSurfaceBlendMode.restype = c_i

    lib.SDL_CreateSoftwareRenderer.argtypes = [c_vp]
    lib.SDL_CreateSoftwareRenderer.restype = c_vp
    lib.SDL_DestroyRenderer.argtypes = [c_vp]
    lib.SDL_DestroyRenderer.restype = None
    lib.SDL_SetRenderDrawBlendMode.argtypes = [c_vp, c_i]
    lib.SDL_SetRenderDrawBlendMode.restype = c_i
    lib.SDL_SetRenderDrawColor.argtypes = [c_vp, c_u8, c_u8, c_u8, c_u8]
    lib.SDL_SetRenderDrawColor.restype = c_i
    lib.SDL_RenderFillRect.argtypes = [c_vp, ctypes.POINTER(SDL_Rect)]
    lib.SDL_RenderFillRect.restype = c_i
    lib.SDL_RenderDrawRect.argtypes = [c_vp, ctypes.POINTER(SDL_Rect)]
    lib.SDL_RenderDrawRect.restype = c_i
    lib.SDL_RenderDrawLine.argtypes = [c_vp, c_i, c_i, c_i, c_i]
    lib.SDL_RenderDrawLine.restype = c_i
    lib.SDL_RenderSetClipRect.argtypes = [c_vp, ctypes.POINTER(SDL_Rect)]
    lib.SDL_RenderSetClipRect.restype = c_i

    # Joystick
    lib.SDL_NumJoysticks.argtypes = []
    lib.SDL_NumJoysticks.restype = c_i
    lib.SDL_JoystickOpen.argtypes = [c_i]
    lib.SDL_JoystickOpen.restype = c_vp
    lib.SDL_JoystickClose.argtypes = [c_vp]
    lib.SDL_JoystickClose.restype = None
    lib.SDL_JoystickName.argtypes = [c_vp]
    lib.SDL_JoystickName.restype = c_cp
    lib.SDL_JoystickNumAxes.argtypes = [c_vp]
    lib.SDL_JoystickNumAxes.restype = c_i
    lib.SDL_JoystickGetAxis.argtypes = [c_vp, c_i]
    lib.SDL_JoystickGetAxis.restype = ctypes.c_int16
    lib.SDL_JoystickNumButtons.argtypes = [c_vp]
    lib.SDL_JoystickNumButtons.restype = c_i
    lib.SDL_JoystickGetButton.argtypes = [c_vp, c_i]
    lib.SDL_JoystickGetButton.restype = c_u8
    lib.SDL_JoystickNumHats.argtypes = [c_vp]
    lib.SDL_JoystickNumHats.restype = c_i
    lib.SDL_JoystickGetHat.argtypes = [c_vp, c_i]
    lib.SDL_JoystickGetHat.restype = c_u8
    if hasattr(lib, "SDL_JoystickRumble"):
        lib.SDL_JoystickRumble.argtypes = [c_vp, c_u16, c_u16, c_u32]
        lib.SDL_JoystickRumble.restype = c_i


def _configure_ttf_api(lib):
    c_vp = ctypes.c_void_p
    c_i = ctypes.c_int
    c_cp = ctypes.c_char_p

    lib.TTF_Init.argtypes = []
    lib.TTF_Init.restype = c_i
    lib.TTF_Quit.argtypes = []
    lib.TTF_Quit.restype = None
    lib.TTF_WasInit.argtypes = []
    lib.TTF_WasInit.restype = c_i
    lib.TTF_OpenFont.argtypes = [c_cp, c_i]
    lib.TTF_OpenFont.restype = c_vp
    lib.TTF_CloseFont.argtypes = [c_vp]
    lib.TTF_CloseFont.restype = None
    lib.TTF_SetFontStyle.argtypes = [c_vp, c_i]
    lib.TTF_SetFontStyle.restype = None
    lib.TTF_FontHeight.argtypes = [c_vp]
    lib.TTF_FontHeight.restype = c_i
    lib.TTF_FontLineSkip.argtypes = [c_vp]
    lib.TTF_FontLineSkip.restype = c_i
    lib.TTF_SizeUTF8.argtypes = [c_vp, c_cp, ctypes.POINTER(c_i), ctypes.POINTER(c_i)]
    lib.TTF_SizeUTF8.restype = c_i
    lib.TTF_RenderUTF8_Blended.argtypes = [c_vp, c_cp, SDL_Color]
    lib.TTF_RenderUTF8_Blended.restype = c_vp
    lib.TTF_RenderUTF8_Shaded.argtypes = [c_vp, c_cp, SDL_Color, SDL_Color]
    lib.TTF_RenderUTF8_Shaded.restype = c_vp
    lib.TTF_RenderUTF8_Solid.argtypes = [c_vp, c_cp, SDL_Color]
    lib.TTF_RenderUTF8_Solid.restype = c_vp


def _configure_gfx_api(lib):
    c_vp = ctypes.c_void_p
    c_i = ctypes.c_int
    c_i16 = ctypes.c_int16
    c_u8 = ctypes.c_uint8

    for fn_name in ("roundedBoxRGBA", "roundedRectangleRGBA"):
        if hasattr(lib, fn_name):
            fn = getattr(lib, fn_name)
            fn.argtypes = [c_vp, c_i16, c_i16, c_i16, c_i16, c_i16, c_u8, c_u8, c_u8, c_u8]
            fn.restype = c_i
    for fn_name in ("filledCircleRGBA", "aacircleRGBA", "circleRGBA"):
        if hasattr(lib, fn_name):
            fn = getattr(lib, fn_name)
            fn.argtypes = [c_vp, c_i16, c_i16, c_i16, c_u8, c_u8, c_u8, c_u8]
            fn.restype = c_i
    if hasattr(lib, "thickLineRGBA"):
        lib.thickLineRGBA.argtypes = [c_vp, c_i16, c_i16, c_i16, c_i16, c_u8, c_u8, c_u8, c_u8, c_u8]
        lib.thickLineRGBA.restype = c_i
    if hasattr(lib, "aalineRGBA"):
        lib.aalineRGBA.argtypes = [c_vp, c_i16, c_i16, c_i16, c_i16, c_u8, c_u8, c_u8, c_u8]
        lib.aalineRGBA.restype = c_i


def _ensure_sdl2():
    global _SDL, _SDL_TRIED
    if _SDL is not None:
        return _SDL
    if _SDL_TRIED:
        return None
    with _LOCK:
        if _SDL is not None:
            return _SDL
        if _SDL_TRIED:
            return None
        _SDL_TRIED = True
        os_name = system.get_platform()["os"]
        if os_name not in ("windows", "linux", "macos"):
            return None
        lib = None
        if os_name == "macos":
            rtld_mode = getattr(ctypes, "RTLD_GLOBAL", ctypes.DEFAULT_MODE)
            for root in (system.module_path(), system.embedded_data_path(), getattr(sys, "_MEIPASS", None)):
                if not root:
                    continue
                fw_bin = os.path.join(root, "lib", "mac", "Frameworks", "SDL2.framework", "Versions", "A", "SDL2")
                if os.path.isfile(fw_bin):
                    try:
                        lib = ctypes.CDLL(fw_bin, mode=rtld_mode)
                        break
                    except Exception:
                        pass
            if lib is None:
                lib = system.load_dll("SDL2")
        elif os_name == "linux":
            lib = system.load_dll("libSDL2-2.0.so.0")
            if lib is None:
                lib = system.load_dll("SDL2")
        else:
            lib = system.load_dll("SDL2")
        if lib is not None:
            try:
                _configure_sdl2_api(lib)
                _SDL = lib
            except Exception:
                _SDL = None
        return _SDL


def _ensure_ttf():
    global _TTF, _TTF_TRIED
    if _TTF is not None:
        return _TTF
    if _TTF_TRIED:
        return None
    with _LOCK:
        if _TTF is not None:
            return _TTF
        if _TTF_TRIED:
            return None
        _TTF_TRIED = True
        if _ensure_sdl2() is None:
            return None
        lib = system.load_dll("SDL2_ttf")
        if lib is not None:
            try:
                _configure_ttf_api(lib)
                _TTF = lib
            except Exception:
                _TTF = None
        return _TTF


def _ensure_gfx():
    global _GFX, _GFX_TRIED
    if _GFX is not None:
        return _GFX
    if _GFX_TRIED:
        return None
    with _LOCK:
        if _GFX is not None:
            return _GFX
        if _GFX_TRIED:
            return None
        _GFX_TRIED = True
        if _ensure_sdl2() is None:
            return None
        lib = system.load_dll("SDL2_gfx")
        if lib is not None:
            try:
                _configure_gfx_api(lib)
                _GFX = lib
            except Exception:
                _GFX = None
        return _GFX


def is_available():
    return is_desktop_os() and (_ensure_sdl2() is not None)


# ---------------------------------------------------------------------------
# Display & Window Lifecycle
# ---------------------------------------------------------------------------
def init_video():
    global _VIDEO_INIT
    sdl = _ensure_sdl2()
    if sdl is None:
        return False
    if not _VIDEO_INIT:
        if sdl.SDL_WasInit(SDL_INIT_VIDEO) == 0:
            if sdl.SDL_InitSubSystem(SDL_INIT_VIDEO) != 0:
                if sdl.SDL_Init(SDL_INIT_VIDEO) != 0:
                    return False
        _VIDEO_INIT = True
    return True


def quit_video():
    global _VIDEO_INIT, _WINDOW
    sdl = _SDL
    if sdl is not None:
        if _WINDOW:
            try:
                sdl.SDL_PumpEvents()
                sdl.SDL_DestroyWindow(_WINDOW)
            except Exception:
                pass
            _WINDOW = None
        if _VIDEO_INIT:
            try:
                sdl.SDL_QuitSubSystem(SDL_INIT_VIDEO)
            except Exception:
                pass
    _VIDEO_INIT = False


def is_video_init():
    return _VIDEO_INIT


def create_window(width, height, flags=0, title=""):
    global _WINDOW, _WIN_W, _WIN_H, _WIN_FLAGS, _WIN_TITLE
    if not init_video():
        return None
    sdl = _SDL
    w = max(1, int(width))
    h = max(1, int(height))

    sdl_flags = SDL_WINDOW_HIDDEN if (flags & _L.HIDDEN) else SDL_WINDOW_SHOWN
    if flags & _L.NOFRAME:
        sdl_flags |= SDL_WINDOW_BORDERLESS
    if flags & _L.RESIZABLE:
        sdl_flags |= SDL_WINDOW_RESIZABLE
    if flags & _L.FULLSCREEN:
        sdl_flags |= SDL_WINDOW_FULLSCREEN_DESKTOP

    if _WINDOW:
        try:
            sdl.SDL_PumpEvents()
            sdl.SDL_DestroyWindow(_WINDOW)
        except Exception:
            pass
        _WINDOW = None

    title_bytes = str(title or _WIN_TITLE or "").encode("utf-8")
    win = sdl.SDL_CreateWindow(
        title_bytes,
        SDL_WINDOWPOS_CENTERED,
        SDL_WINDOWPOS_CENTERED,
        w,
        h,
        sdl_flags,
    )
    if not win:
        return None

    _WINDOW = win
    _WIN_W = w
    _WIN_H = h
    _WIN_FLAGS = int(flags)
    if title:
        _WIN_TITLE = str(title)

    # Pump once so OS delivers initial window activation/focus cleanly
    sdl.SDL_PumpEvents()
    from . import key as _key
    win_flags = sdl.SDL_GetWindowFlags(win)
    _key._set_focused(bool(win_flags & SDL_WINDOW_INPUT_FOCUS) or not (flags & _L.HIDDEN))
    return win


def set_caption(title):
    global _WIN_TITLE
    _WIN_TITLE = str(title or "")
    if _SDL is not None and _WINDOW:
        _SDL.SDL_SetWindowTitle(_WINDOW, _WIN_TITLE.encode("utf-8"))


def get_window_size():
    global _WIN_W, _WIN_H
    if _SDL is not None and _WINDOW:
        cw = ctypes.c_int(0)
        ch = ctypes.c_int(0)
        _SDL.SDL_GetWindowSize(_WINDOW, ctypes.byref(cw), ctypes.byref(ch))
        if cw.value > 0 and ch.value > 0:
            _WIN_W, _WIN_H = cw.value, ch.value
    return (_WIN_W, _WIN_H)


def set_fullscreen(enabled):
    if _SDL is not None and _WINDOW:
        flag = SDL_WINDOW_FULLSCREEN_DESKTOP if enabled else 0
        _SDL.SDL_SetWindowFullscreen(_WINDOW, flag)
        return bool(enabled)
    return False


def set_grab(enabled):
    global _WIN_GRAB
    _WIN_GRAB = bool(enabled)
    if _SDL is not None and _WINDOW:
        _SDL.SDL_SetWindowGrab(_WINDOW, 1 if _WIN_GRAB else 0)


def get_grab():
    if _SDL is not None and _WINDOW:
        return bool(_SDL.SDL_GetWindowGrab(_WINDOW))
    return _WIN_GRAB


def get_wm_info():
    if _SDL is None or not _WINDOW:
        return {}
    info = SDL_SysWMinfo()
    _SDL.SDL_GetVersion(ctypes.byref(info.version))
    if not _SDL.SDL_GetWindowWMInfo(_WINDOW, ctypes.byref(info)):
        return {}
    sub = info.subsystem
    if sub == SDL_SYSWM_WINDOWS:
        hwnd = int(info.info.win.window or 0)
        return {
            "window": hwnd,
            "hwnd": hwnd,
            "hdc": int(info.info.win.hdc or 0),
            "hinstance": int(info.info.win.hinstance or 0),
        }
    if sub == SDL_SYSWM_X11:
        return {
            "window": int(info.info.x11.window or 0),
            "display": int(info.info.x11.display or 0),
        }
    if sub == SDL_SYSWM_COCOA:
        return {"window": int(info.info.cocoa.window or 0)}
    if sub == SDL_SYSWM_WAYLAND:
        return {
            "display": int(info.info.wl.display or 0),
            "surface": int(info.info.wl.surface or 0),
        }
    return {}


# ---------------------------------------------------------------------------
# Event Pump & Translation
# ---------------------------------------------------------------------------
def pump_events():
    global _WIN_W, _WIN_H
    if _SDL is None or not _VIDEO_INIT:
        return
    from . import event as _event
    from . import key as _key
    from . import mouse as _mouse

    ev = SDL_Event()
    while _SDL.SDL_PollEvent(ctypes.byref(ev)):
        etype = ev.type
        if etype == SDL_QUIT_EV:
            _event._enqueue_native(_event.Event(_L.QUIT))
        elif etype == SDL_KEYDOWN:
            sym = int(ev.key.keysym.sym)
            sc = int(ev.key.keysym.scancode)
            mod = int(ev.key.keysym.mod)
            _key._set_key_state(sym, True, mods=mod)
            _event._enqueue_native(_event.Event(_L.KEYDOWN, {
                "key": sym, "scancode": sc, "mod": mod, "unicode": "",
            }))
        elif etype == SDL_KEYUP:
            sym = int(ev.key.keysym.sym)
            sc = int(ev.key.keysym.scancode)
            mod = int(ev.key.keysym.mod)
            _key._set_key_state(sym, False, mods=mod)
            _event._enqueue_native(_event.Event(_L.KEYUP, {
                "key": sym, "scancode": sc, "mod": mod,
            }))
        elif etype == SDL_TEXTINPUT:
            txt = ev.text.text.decode("utf-8", errors="ignore")
            if txt:
                _event._enqueue_native(_event.Event(_L.TEXTINPUT, {"text": txt}))
        elif etype == SDL_TEXTEDITING:
            txt = ev.edit.text.decode("utf-8", errors="ignore")
            _event._enqueue_native(_event.Event(_L.TEXTEDITING, {
                "text": txt, "start": int(ev.edit.start), "length": int(ev.edit.length),
            }))
        elif etype == SDL_MOUSEMOTION:
            pos = (int(ev.motion.x), int(ev.motion.y))
            rel = (int(ev.motion.xrel), int(ev.motion.yrel))
            st = ev.motion.state
            btns = (bool(st & 1), bool(st & 2), bool(st & 4))
            _mouse._update_pos(pos)
            _event._enqueue_native(_event.Event(_L.MOUSEMOTION, {
                "pos": pos, "rel": rel, "buttons": btns,
                "touch": bool(ev.motion.which == SDL_TOUCH_MOUSEID),
            }))
        elif etype == SDL_MOUSEBUTTONDOWN:
            pos = (int(ev.button.x), int(ev.button.y))
            btn = int(ev.button.button)
            is_touch = bool(ev.button.which == SDL_TOUCH_MOUSEID)
            if not is_touch:
                _mouse._update_pos(pos)
                _mouse._update_button(btn, True)
            _event._enqueue_native(_event.Event(_L.MOUSEBUTTONDOWN, {
                "pos": pos, "button": btn, "touch": is_touch,
            }))
        elif etype == SDL_MOUSEBUTTONUP:
            pos = (int(ev.button.x), int(ev.button.y))
            btn = int(ev.button.button)
            is_touch = bool(ev.button.which == SDL_TOUCH_MOUSEID)
            if not is_touch:
                _mouse._update_pos(pos)
                _mouse._update_button(btn, False)
            _event._enqueue_native(_event.Event(_L.MOUSEBUTTONUP, {
                "pos": pos, "button": btn, "touch": is_touch,
            }))
        elif etype == SDL_MOUSEWHEEL:
            flipped = bool(ev.wheel.direction == SDL_MOUSEWHEEL_FLIPPED)
            wx = -int(ev.wheel.x) if flipped else int(ev.wheel.x)
            wy = -int(ev.wheel.y) if flipped else int(ev.wheel.y)
            _event._enqueue_native(_event.Event(_L.MOUSEWHEEL, {
                "x": wx, "y": wy, "flipped": flipped,
                "touch": bool(ev.wheel.which == SDL_TOUCH_MOUSEID),
            }))
        elif etype == SDL_WINDOWEVENT:
            wev = ev.window.event
            if wev == SDL_WINDOWEVENT_FOCUS_GAINED:
                _key._set_focused(True)
                _event._enqueue_native(_event.Event(_L.WINDOWFOCUSGAINED))
            elif wev == SDL_WINDOWEVENT_FOCUS_LOST:
                _key._set_focused(False)
                _event._enqueue_native(_event.Event(_L.WINDOWFOCUSLOST))
            elif wev == SDL_WINDOWEVENT_MINIMIZED:
                _key._set_focused(False)
                _event._enqueue_native(_event.Event(_L.WINDOWMINIMIZED))
            elif wev == SDL_WINDOWEVENT_MAXIMIZED:
                _event._enqueue_native(_event.Event(_L.WINDOWMAXIMIZED))
            elif wev == SDL_WINDOWEVENT_RESTORED:
                _event._enqueue_native(_event.Event(_L.WINDOWRESTORED))
            elif wev in (SDL_WINDOWEVENT_RESIZED, SDL_WINDOWEVENT_SIZE_CHANGED):
                nw, nh = int(ev.window.data1), int(ev.window.data2)
                if nw > 0 and nh > 0:
                    _WIN_W, _WIN_H = nw, nh
                    from . import display as _disp
                    _disp._on_sdl_resize(nw, nh)
                ev_code = _L.WINDOWRESIZED if wev == SDL_WINDOWEVENT_RESIZED else _L.WINDOWSIZECHANGED
                _event._enqueue_native(_event.Event(ev_code, {"x": nw, "y": nh}))
            elif wev == SDL_WINDOWEVENT_EXPOSED:
                _event._enqueue_native(_event.Event(_L.WINDOWEXPOSED))
            elif wev == SDL_WINDOWEVENT_ENTER:
                _event._enqueue_native(_event.Event(_L.WINDOWENTER))
            elif wev == SDL_WINDOWEVENT_LEAVE:
                _event._enqueue_native(_event.Event(_L.WINDOWLEAVE))
            elif wev == SDL_WINDOWEVENT_CLOSE:
                _event._enqueue_native(_event.Event(_L.WINDOWCLOSE))
            elif wev == SDL_WINDOWEVENT_SHOWN:
                _event._enqueue_native(_event.Event(_L.WINDOWSHOWN))
            elif wev == SDL_WINDOWEVENT_HIDDEN:
                _event._enqueue_native(_event.Event(_L.WINDOWHIDDEN))
        elif etype in (SDL_FINGERDOWN, SDL_FINGERUP, SDL_FINGERMOTION):
            pg_type = (
                _L.FINGERDOWN if etype == SDL_FINGERDOWN
                else (_L.FINGERUP if etype == SDL_FINGERUP else _L.FINGERMOTION)
            )
            _event._enqueue_native(_event.Event(pg_type, {
                "touch_id": int(ev.tfinger.touchId),
                "finger_id": int(ev.tfinger.fingerId),
                "x": float(ev.tfinger.x),
                "y": float(ev.tfinger.y),
                "dx": float(ev.tfinger.dx),
                "dy": float(ev.tfinger.dy),
                "pressure": float(ev.tfinger.pressure),
            }))
        elif etype == SDL_MULTIGESTURE:
            _event._enqueue_native(_event.Event(_L.MULTIGESTURE, {
                "touch_id": int(ev.mgesture.touchId),
                "x": float(ev.mgesture.x),
                "y": float(ev.mgesture.y),
                "pinched": float(ev.mgesture.dDist),
                "rotated": float(ev.mgesture.dTheta),
                "num_fingers": int(ev.mgesture.numFingers),
            }))
        elif etype == SDL_JOYBUTTONDOWN:
            _event._enqueue_native(_event.Event(_L.JOYBUTTONDOWN, {
                "joy": int(ev.jbutton.which), "instance_id": int(ev.jbutton.which),
                "button": int(ev.jbutton.button),
            }))
        elif etype == SDL_JOYBUTTONUP:
            _event._enqueue_native(_event.Event(_L.JOYBUTTONUP, {
                "joy": int(ev.jbutton.which), "instance_id": int(ev.jbutton.which),
                "button": int(ev.jbutton.button),
            }))
        elif etype == SDL_JOYAXISMOTION:
            _event._enqueue_native(_event.Event(_L.JOYAXISMOTION, {
                "joy": int(ev.jaxis.which), "instance_id": int(ev.jaxis.which),
                "axis": int(ev.jaxis.axis), "value": float(ev.jaxis.value) / 32767.0,
            }))
        elif etype == SDL_JOYHATMOTION:
            hat_v = int(ev.jhat.value)
            hx = (1 if (hat_v & 2) else 0) - (1 if (hat_v & 8) else 0)
            hy = (1 if (hat_v & 1) else 0) - (1 if (hat_v & 4) else 0)
            _event._enqueue_native(_event.Event(_L.JOYHATMOTION, {
                "joy": int(ev.jhat.which), "instance_id": int(ev.jhat.which),
                "hat": int(ev.jhat.hat), "value": (hx, hy),
            }))


# ---------------------------------------------------------------------------
# Text Input / IME, Clipboard, Cursor
# ---------------------------------------------------------------------------
def start_text_input():
    if _SDL is not None and _VIDEO_INIT:
        _SDL.SDL_StartTextInput()


def stop_text_input():
    if _SDL is not None and _VIDEO_INIT:
        _SDL.SDL_StopTextInput()


def set_text_input_rect(x, y, w, h):
    if _SDL is not None and _VIDEO_INIT:
        r = SDL_Rect(int(x), int(y), max(1, int(w)), max(1, int(h)))
        _SDL.SDL_SetTextInputRect(ctypes.byref(r))


def set_clipboard_text(text):
    sdl = _ensure_sdl2()
    if sdl is None:
        return False
    return sdl.SDL_SetClipboardText(str(text).encode("utf-8")) == 0


def get_clipboard_text():
    sdl = _ensure_sdl2()
    if sdl is None:
        return ""
    ptr = sdl.SDL_GetClipboardText()
    if not ptr:
        return ""
    try:
        raw = ctypes.cast(ptr, ctypes.c_char_p).value
        return raw.decode("utf-8", errors="replace") if raw else ""
    finally:
        sdl.SDL_free(ptr)


def set_cursor_visible(visible):
    if _SDL is not None and _VIDEO_INIT:
        _SDL.SDL_ShowCursor(1 if visible else 0)


# ---------------------------------------------------------------------------
# 2D Surface, Software Renderer, SDL2_gfx Primitives
# ---------------------------------------------------------------------------
def get_window_surface_ptr():
    if _SDL is None or not _WINDOW:
        return None
    return _SDL.SDL_GetWindowSurface(_WINDOW)


def present_window():
    if _SDL is not None and _WINDOW:
        _SDL.SDL_UpdateWindowSurface(_WINDOW)


def create_rgba_surface(w, h):
    sdl = _ensure_sdl2()
    if sdl is None:
        return None
    ptr = sdl.SDL_CreateRGBSurfaceWithFormat(0, max(1, int(w)), max(1, int(h)), 32, SDL_PIXELFORMAT_ABGR8888)
    if ptr:
        sdl.SDL_SetSurfaceBlendMode(ptr, SDL_BLENDMODE_BLEND)
    return ptr


def free_surface(ptr):
    if _SDL is not None and ptr:
        try:
            _SDL.SDL_FreeSurface(ptr)
        except Exception:
            pass


def create_sw_renderer(surf_ptr):
    if _SDL is None or not surf_ptr:
        return None
    ren = _SDL.SDL_CreateSoftwareRenderer(surf_ptr)
    if ren:
        _SDL.SDL_SetRenderDrawBlendMode(ren, SDL_BLENDMODE_BLEND)
    return ren


def destroy_renderer(ren_ptr):
    if _SDL is not None and ren_ptr:
        try:
            _SDL.SDL_DestroyRenderer(ren_ptr)
        except Exception:
            pass


def surface_dimensions(surf_ptr):
    if not surf_ptr:
        return (0, 0)
    s = ctypes.cast(surf_ptr, ctypes.POINTER(SDL_Surface)).contents
    return (int(s.w), int(s.h))


def surface_set_clip(surf_ptr, ren_ptr, rect_tuple):
    if _SDL is None or not surf_ptr:
        return
    if rect_tuple is None:
        _SDL.SDL_SetClipRect(surf_ptr, None)
        if ren_ptr:
            _SDL.SDL_RenderSetClipRect(ren_ptr, None)
    else:
        r = SDL_Rect(int(rect_tuple[0]), int(rect_tuple[1]), max(0, int(rect_tuple[2])), max(0, int(rect_tuple[3])))
        _SDL.SDL_SetClipRect(surf_ptr, ctypes.byref(r))
        if ren_ptr:
            _SDL.SDL_RenderSetClipRect(ren_ptr, ctypes.byref(r))


def surface_fill(surf_ptr, r, g, b, a, rect_tuple=None):
    if _SDL is None or not surf_ptr:
        return
    s = ctypes.cast(surf_ptr, ctypes.POINTER(SDL_Surface)).contents
    pixel = _SDL.SDL_MapRGBA(s.format, int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF, int(a) & 0xFF)
    if rect_tuple is None:
        _SDL.SDL_FillRect(surf_ptr, None, pixel)
    else:
        rc = SDL_Rect(int(rect_tuple[0]), int(rect_tuple[1]), max(0, int(rect_tuple[2])), max(0, int(rect_tuple[3])))
        _SDL.SDL_FillRect(surf_ptr, ctypes.byref(rc), pixel)


def surface_blit(dst_ptr, src_ptr, dx, dy, area_tuple=None):
    if _SDL is None or not dst_ptr or not src_ptr:
        return
    dst_rc = SDL_Rect(int(dx), int(dy), 0, 0)
    if area_tuple is not None:
        src_rc = SDL_Rect(int(area_tuple[0]), int(area_tuple[1]), max(0, int(area_tuple[2])), max(0, int(area_tuple[3])))
        _SDL.SDL_UpperBlit(src_ptr, ctypes.byref(src_rc), dst_ptr, ctypes.byref(dst_rc))
    else:
        _SDL.SDL_UpperBlit(src_ptr, None, dst_ptr, ctypes.byref(dst_rc))


def draw_rect(ren_ptr, x, y, w, h, r, g, b, a, width=0, border_radius=0):
    if _SDL is None or not ren_ptr or w <= 0 or h <= 0:
        return
    x, y, w, h = int(x), int(y), int(w), int(h)
    r, g, b, a = int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF, int(a) & 0xFF
    br = max(0, int(border_radius))
    if br > 0:
        max_rad = max(0, min(w // 2, h // 2))
        br = min(br, max_rad)

    gfx = _ensure_gfx() if br > 0 else None
    if br > 0 and gfx is not None:
        x1, y1, x2, y2 = x, y, x + w - 1, y + h - 1
        if not width or width <= 0:
            gfx.roundedBoxRGBA(ren_ptr, x1, y1, x2, y2, br, r, g, b, a)
        else:
            steps = min(int(width), max(1, min(w, h) // 2))
            for idx in range(steps):
                rad_i = max(0, br - idx)
                if rad_i > 0:
                    gfx.roundedRectangleRGBA(ren_ptr, x1 + idx, y1 + idx, x2 - idx, y2 - idx, rad_i, r, g, b, a)
                else:
                    _SDL.SDL_SetRenderDrawColor(ren_ptr, r, g, b, a)
                    rc = SDL_Rect(x + idx, y + idx, w - idx * 2, h - idx * 2)
                    _SDL.SDL_RenderDrawRect(ren_ptr, ctypes.byref(rc))
        return

    _SDL.SDL_SetRenderDrawColor(ren_ptr, r, g, b, a)
    if not width or width <= 0:
        rc = SDL_Rect(x, y, w, h)
        _SDL.SDL_RenderFillRect(ren_ptr, ctypes.byref(rc))
    else:
        steps = min(int(width), max(1, min(w, h) // 2))
        for idx in range(steps):
            rc = SDL_Rect(x + idx, y + idx, w - idx * 2, h - idx * 2)
            _SDL.SDL_RenderDrawRect(ren_ptr, ctypes.byref(rc))


def draw_line(ren_ptr, x1, y1, x2, y2, r, g, b, a, width=1):
    if _SDL is None or not ren_ptr:
        return
    ix1, iy1, ix2, iy2 = int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))
    r, g, b, a = int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF, int(a) & 0xFF
    w = max(1, int(width))
    if w > 1:
        gfx = _ensure_gfx()
        if gfx is not None and hasattr(gfx, "thickLineRGBA"):
            gfx.thickLineRGBA(ren_ptr, ix1, iy1, ix2, iy2, min(255, w), r, g, b, a)
            return
    _SDL.SDL_SetRenderDrawColor(ren_ptr, r, g, b, a)
    _SDL.SDL_RenderDrawLine(ren_ptr, ix1, iy1, ix2, iy2)


def draw_circle(ren_ptr, cx, cy, rad, r, g, b, a, width=0):
    if _SDL is None or not ren_ptr or rad <= 0:
        return
    icx, icy, irad = int(round(cx)), int(round(cy)), int(round(rad))
    r, g, b, a = int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF, int(a) & 0xFF
    gfx = _ensure_gfx()
    if gfx is not None:
        if not width or width <= 0:
            gfx.filledCircleRGBA(ren_ptr, icx, icy, irad, r, g, b, a)
            if hasattr(gfx, "aacircleRGBA"):
                gfx.aacircleRGBA(ren_ptr, icx, icy, irad, r, g, b, a)
        else:
            steps = min(int(width), max(1, irad))
            for idx in range(steps):
                cur_r = max(1, irad - idx)
                if hasattr(gfx, "aacircleRGBA"):
                    gfx.aacircleRGBA(ren_ptr, icx, icy, cur_r, r, g, b, a)
                else:
                    gfx.circleRGBA(ren_ptr, icx, icy, cur_r, r, g, b, a)
        return
    # Fallback without SDL2_gfx: draw bounding rect
    draw_rect(ren_ptr, icx - irad, icy - irad, irad * 2, irad * 2, r, g, b, a, width=width)


# ---------------------------------------------------------------------------
# SDL2_ttf Font Bridge & Cross-OS Font Resolver
# ---------------------------------------------------------------------------
def ttf_init():
    global _TTF_INIT
    ttf = _ensure_ttf()
    if ttf is None:
        return False
    if not _TTF_INIT:
        if ttf.TTF_WasInit() == 0:
            if ttf.TTF_Init() != 0:
                return False
        _TTF_INIT = True
    return True


def ttf_quit():
    global _TTF_INIT
    if _TTF is not None and _TTF_INIT:
        try:
            _TTF.TTF_Quit()
        except Exception:
            pass
    _TTF_INIT = False


def ttf_is_init():
    return _TTF_INIT


def _build_font_index():
    global _FONT_CACHE
    if _FONT_CACHE is not None:
        return _FONT_CACHE
    os_name = system.get_platform()["os"]
    dirs = []
    if os_name == "windows":
        win_dir = os.environ.get("WINDIR", "C:\\Windows")
        dirs.append(os.path.join(win_dir, "Fonts"))
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            dirs.append(os.path.join(local_app, "Microsoft", "Windows", "Fonts"))
    elif os_name == "macos":
        dirs.extend([
            "/System/Library/Fonts",
            "/System/Library/Fonts/Supplemental",
            "/Library/Fonts",
            os.path.expanduser("~/Library/Fonts"),
        ])
    else:
        dirs.extend([
            "/usr/share/fonts",
            "/usr/local/share/fonts",
            os.path.expanduser("~/.local/share/fonts"),
            os.path.expanduser("~/.fonts"),
        ])

    index = {}
    for root_dir in dirs:
        if not os.path.isdir(root_dir):
            continue
        if os_name == "windows":
            try:
                for entry in os.scandir(root_dir):
                    if entry.is_file():
                        low = entry.name.lower()
                        if low.endswith((".ttf", ".otf", ".ttc")):
                            stem = os.path.splitext(low)[0]
                            index.setdefault(stem, entry.path)
            except OSError:
                pass
        else:
            for walk_root, walk_dirs, walk_files in os.walk(root_dir):
                for fname in walk_files:
                    low = fname.lower()
                    if low.endswith((".ttf", ".otf", ".ttc")):
                        stem = os.path.splitext(low)[0]
                        index.setdefault(stem, os.path.join(walk_root, fname))
    _FONT_CACHE = index
    return index


_WIN_FONT_ALIASES = {
    "segoeui": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"),
    "segoe ui": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"),
    "arial": ("arial", "arialbd", "ariali", "arialbi"),
    "tahoma": ("tahoma", "tahomabd", "tahoma", "tahomabd"),
    "consolas": ("consola", "consolab", "consolai", "consolaz"),
    "verdana": ("verdana", "verdanab", "verdanai", "verdanaz"),
    "calibri": ("calibri", "calibrib", "calibrii", "calibriz"),
    "sans": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"),
    "sans-serif": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"),
    "monospace": ("consola", "consolab", "consolai", "consolaz"),
}

_FALLBACK_STEMS = (
    "segoeui", "arial", "tahoma", "calibri", "verdana",
    "dejavusans", "liberationsans-regular", "notosans-regular", "ubuntu-r", "freesans",
    "sfns", "helvetica", "helveticaneue", "arial unicode",
)


def resolve_sysfont_path(names, bold=False, italic=False):
    if isinstance(names, str) and os.path.isfile(names):
        return names, False
    idx = _build_font_index()
    if not idx:
        return None, False

    if isinstance(names, str):
        candidates = [n.strip().lower() for n in names.split(",") if n.strip()]
    elif isinstance(names, (list, tuple)):
        candidates = [str(n).strip().lower() for n in names if n]
    else:
        candidates = []

    variant_slot = (1 if bold else 0) + (2 if italic else 0)
    for cname in candidates:
        if os.path.isfile(cname):
            return cname, False
        alias_tuple = _WIN_FONT_ALIASES.get(cname)
        if alias_tuple:
            wanted = alias_tuple[variant_slot]
            if wanted in idx:
                return idx[wanted], (wanted != alias_tuple[variant_slot] or (variant_slot > 0 and wanted == alias_tuple[0]))
            if alias_tuple[0] in idx:
                return idx[alias_tuple[0]], (bold or italic)
        norm = cname.replace(" ", "").replace("-", "")
        for stem, fpath in idx.items():
            snorm = stem.replace(" ", "").replace("-", "")
            if snorm == norm or snorm.startswith(norm):
                return fpath, (bold or italic)

    for fb in _FALLBACK_STEMS:
        if fb in idx:
            return idx[fb], (bold or italic)
    return next(iter(idx.values()), None), (bold or italic)


def ttf_open_font(name_or_list, pt_size, bold=False, italic=False):
    if not ttf_init():
        return None
    fpath, need_synth_style = resolve_sysfont_path(name_or_list, bold=bold, italic=italic)
    if not fpath:
        return None
    f_ptr = _TTF.TTF_OpenFont(fpath.encode("utf-8"), max(6, int(pt_size)))
    if f_ptr and need_synth_style:
        style = TTF_STYLE_NORMAL
        if bold:
            style |= TTF_STYLE_BOLD
        if italic:
            style |= TTF_STYLE_ITALIC
        if style:
            _TTF.TTF_SetFontStyle(f_ptr, style)
    return f_ptr


def ttf_close_font(font_ptr):
    if _TTF is not None and font_ptr:
        try:
            _TTF.TTF_CloseFont(font_ptr)
        except Exception:
            pass


def ttf_font_height(font_ptr):
    if _TTF is None or not font_ptr:
        return 18
    return max(1, int(_TTF.TTF_FontHeight(font_ptr)))


def ttf_font_linesize(font_ptr):
    if _TTF is None or not font_ptr:
        return 18
    return max(1, int(_TTF.TTF_FontLineSkip(font_ptr)))


def ttf_size_utf8(font_ptr, text):
    if _TTF is None or not font_ptr:
        return (0, 18)
    s = str(text)
    if not s:
        return (0, ttf_font_height(font_ptr))
    cw = ctypes.c_int(0)
    ch = ctypes.c_int(0)
    if _TTF.TTF_SizeUTF8(font_ptr, s.encode("utf-8"), ctypes.byref(cw), ctypes.byref(ch)) == 0:
        return (int(cw.value), int(ch.value))
    return (0, ttf_font_height(font_ptr))


def ttf_render_utf8(font_ptr, text, antialias, fg_rgba, bg_rgba=None):
    if _TTF is None or not font_ptr:
        return None
    s = str(text)
    if not s:
        return None
    fg = SDL_Color(int(fg_rgba[0]) & 0xFF, int(fg_rgba[1]) & 0xFF, int(fg_rgba[2]) & 0xFF, int(fg_rgba[3]) & 0xFF)
    raw = s.encode("utf-8")
    if bg_rgba is not None:
        bg = SDL_Color(int(bg_rgba[0]) & 0xFF, int(bg_rgba[1]) & 0xFF, int(bg_rgba[2]) & 0xFF, int(bg_rgba[3]) & 0xFF)
        surf_ptr = _TTF.TTF_RenderUTF8_Shaded(font_ptr, raw, fg, bg)
    elif antialias:
        surf_ptr = _TTF.TTF_RenderUTF8_Blended(font_ptr, raw, fg)
    else:
        surf_ptr = _TTF.TTF_RenderUTF8_Solid(font_ptr, raw, fg)
    if surf_ptr and _SDL is not None:
        _SDL.SDL_SetSurfaceBlendMode(surf_ptr, SDL_BLENDMODE_BLEND)
    return surf_ptr


# ---------------------------------------------------------------------------
# Joystick / Gamepad Bridge
# ---------------------------------------------------------------------------
def joy_init():
    global _JOY_INIT
    sdl = _ensure_sdl2()
    if sdl is None:
        return False
    if not _JOY_INIT:
        if sdl.SDL_WasInit(SDL_INIT_JOYSTICK) == 0:
            if sdl.SDL_InitSubSystem(SDL_INIT_JOYSTICK) != 0:
                return False
        _JOY_INIT = True
    return True


def joy_quit():
    global _JOY_INIT
    if _SDL is not None and _JOY_INIT:
        try:
            _SDL.SDL_QuitSubSystem(SDL_INIT_JOYSTICK)
        except Exception:
            pass
    _JOY_INIT = False


def joy_count():
    if _SDL is None or not _JOY_INIT:
        return 0
    return max(0, int(_SDL.SDL_NumJoysticks()))


def joy_open(idx):
    if _SDL is None or not _JOY_INIT:
        return None
    return _SDL.SDL_JoystickOpen(int(idx))


def joy_close(ptr):
    if _SDL is not None and ptr:
        _SDL.SDL_JoystickClose(ptr)


def joy_name(ptr):
    if _SDL is None or not ptr:
        return ""
    raw = _SDL.SDL_JoystickName(ptr)
    return raw.decode("utf-8", errors="replace") if raw else ""


def joy_rumble(ptr, low_freq, high_freq, duration_ms):
    if _SDL is None or not ptr or not hasattr(_SDL, "SDL_JoystickRumble"):
        return False
    lo = max(0, min(65535, int(round(float(low_freq) * 65535))))
    hi = max(0, min(65535, int(round(float(high_freq) * 65535))))
    dur = max(0, int(duration_ms))
    return _SDL.SDL_JoystickRumble(ptr, lo, hi, dur) == 0


def joy_num_axes(ptr):
    return int(_SDL.SDL_JoystickNumAxes(ptr)) if (_SDL is not None and ptr) else 0


def joy_get_axis(ptr, axis):
    if _SDL is None or not ptr:
        return 0.0
    return float(_SDL.SDL_JoystickGetAxis(ptr, int(axis))) / 32767.0


def joy_num_buttons(ptr):
    return int(_SDL.SDL_JoystickNumButtons(ptr)) if (_SDL is not None and ptr) else 0


def joy_get_button(ptr, btn):
    return int(_SDL.SDL_JoystickGetButton(ptr, int(btn))) if (_SDL is not None and ptr) else 0


def joy_num_hats(ptr):
    return int(_SDL.SDL_JoystickNumHats(ptr)) if (_SDL is not None and ptr) else 0


def joy_get_hat(ptr, hat):
    if _SDL is None or not ptr:
        return (0, 0)
    hat_v = int(_SDL.SDL_JoystickGetHat(ptr, int(hat)))
    hx = (1 if (hat_v & 2) else 0) - (1 if (hat_v & 8) else 0)
    hy = (1 if (hat_v & 1) else 0) - (1 if (hat_v & 4) else 0)
    return (hx, hy)
