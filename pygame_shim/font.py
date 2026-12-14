# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# pygame.font shim backed by SDL2_ttf on desktop and Android Paint/Typeface on mobile.
# Supports Windows, Linux, macOS, Android, and iOS.

import math
from .surface import Surface, parse_rgba, to_android_color, to_jfloat
from . import _android_bridge
from . import _sdl2_bridge

_INITIALIZED = False
_Paint = None
_Typeface = None

if _android_bridge.is_android_java_available():
    try:
        from java import jclass as _jclass
        _Paint = _jclass("android.graphics.Paint")
        _Typeface = _jclass("android.graphics.Typeface")
    except Exception:
        _Paint = None


def init():
    global _INITIALIZED
    if _sdl2_bridge.is_desktop_os():
        _sdl2_bridge.ttf_init()
    _INITIALIZED = True


def quit():
    global _INITIALIZED
    if _sdl2_bridge.is_desktop_os():
        _sdl2_bridge.ttf_quit()
    _INITIALIZED = False


def get_init():
    return _INITIALIZED


class Font:
    def __init__(self, name=None, size=18, bold=False, italic=False):
        self._size = max(8, int(size))
        self._bold = bool(bold)
        self._italic = bool(italic)
        self._paint = None
        self._ttf_font = None
        self._cache = {}
        self._cache_order = []

        if _sdl2_bridge.is_desktop_os():
            self._ttf_font = _sdl2_bridge.ttf_open_font(name, self._size, bold=self._bold, italic=self._italic)
        elif _Paint is not None:
            p = _Paint(_Paint.ANTI_ALIAS_FLAG)
            p.setTextSize(to_jfloat(self._size))
            if _Typeface is not None:
                style = _Typeface.NORMAL
                if self._bold and self._italic:
                    style = _Typeface.BOLD_ITALIC
                elif self._bold:
                    style = _Typeface.BOLD
                elif self._italic:
                    style = _Typeface.ITALIC
                family = _Typeface.SANS_SERIF
                picked = name[0] if isinstance(name, (list, tuple)) and name else name
                if isinstance(picked, str) and ("mono" in picked.lower() or "consolas" in picked.lower()):
                    family = _Typeface.MONOSPACE
                p.setTypeface(_Typeface.create(family, style))
            self._paint = p

    def __del__(self):
        if getattr(self, "_ttf_font", None):
            try:
                _sdl2_bridge.ttf_close_font(self._ttf_font)
            except Exception:
                pass
            self._ttf_font = None

    def get_height(self):
        if self._ttf_font:
            return _sdl2_bridge.ttf_font_height(self._ttf_font)
        if self._paint is not None:
            fm = self._paint.getFontMetrics()
            return max(1, int(math.ceil(fm.descent - fm.ascent)))
        return int(self._size * 1.25)

    def get_linesize(self):
        if self._ttf_font:
            return _sdl2_bridge.ttf_font_linesize(self._ttf_font)
        return self.get_height()

    def size(self, text):
        s = str(text)
        if self._ttf_font:
            return _sdl2_bridge.ttf_size_utf8(self._ttf_font, s)
        if self._paint is not None:
            w = max(1, int(math.ceil(self._paint.measureText(s)))) if s else 0
            return (w, self.get_height())
        return (int(len(s) * self._size * 0.55), self.get_height())

    def render(self, text, antialias, color, background=None):
        s = str(text)
        col_key = tuple(color) if isinstance(color, (list, tuple)) else color
        bg_key = tuple(background) if isinstance(background, (list, tuple)) else background
        ckey = (s, bool(antialias), col_key, bg_key)
        cached = self._cache.get(ckey)
        if cached is not None:
            return cached

        if self._ttf_font:
            if not s:
                surf = Surface((1, self.get_height()))
                if background is not None:
                    surf.fill(background)
            else:
                fg_rgba = parse_rgba(color)
                bg_rgba = parse_rgba(background) if background is not None else None
                ptr = _sdl2_bridge.ttf_render_utf8(self._ttf_font, s, bool(antialias), fg_rgba, bg_rgba)
                if ptr:
                    surf = Surface._from_sdl_ptr(ptr, owns=True)
                else:
                    surf = Surface((max(1, len(s) * self._size // 2), self.get_height()))
        else:
            w, h = self.size(s)
            surf = Surface((max(1, w + 2), max(1, h + 2)))
            if background is not None:
                surf.fill(background)
            if self._paint is not None and s:
                canvas = surf._ensure_android_canvas()
                if canvas is not None:
                    self._paint.setAntiAlias(bool(antialias))
                    self._paint.setColor(to_android_color(color))
                    fm = self._paint.getFontMetrics()
                    baseline = -fm.ascent
                    canvas.drawText(s, to_jfloat(1.0), to_jfloat(baseline), self._paint)

        self._cache[ckey] = surf
        self._cache_order.append(ckey)
        if len(self._cache_order) > 128:
            old_k = self._cache_order.pop(0)
            self._cache.pop(old_k, None)
        return surf


def SysFont(name, size, bold=False, italic=False):
    return Font(name, size=size, bold=bold, italic=italic)
