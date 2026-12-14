# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# pygame.Surface shim backed by SDL2 on desktop and Android Bitmap/Canvas on mobile.
# Supports Windows, Linux, macOS, Android, and iOS.

from .rect import Rect
from . import _android_bridge
from . import _sdl2_bridge

_Bitmap = None
_BitmapConfig = None
_Canvas = None
_Paint = None
_Color = None
_RectF = None
_jint = None
_jfloat = None

if _android_bridge.is_android_java_available():
    try:
        from java import jclass as _jclass, jint as _java_jint, jfloat as _java_jfloat
        _Bitmap = _jclass("android.graphics.Bitmap")
        _BitmapConfig = _jclass("android.graphics.Bitmap$Config")
        _Canvas = _jclass("android.graphics.Canvas")
        _Paint = _jclass("android.graphics.Paint")
        _Color = _jclass("android.graphics.Color")
        _RectF = _jclass("android.graphics.RectF")
        _jint = _java_jint
        _jfloat = _java_jfloat
    except Exception:
        _Bitmap = None


def to_jfloat(val):
    f = float(val)
    return _jfloat(f) if _jfloat is not None else f


_NAMED_COLORS = {
    "black": (255, 0, 0, 0),
    "white": (255, 255, 255, 255),
    "red": (255, 255, 0, 0),
    "green": (255, 0, 255, 0),
    "blue": (255, 0, 0, 255),
    "yellow": (255, 255, 255, 0),
    "cyan": (255, 0, 255, 255),
    "magenta": (255, 255, 0, 255),
    "gray": (255, 128, 128, 128),
    "grey": (255, 128, 128, 128),
    "orange": (255, 255, 165, 0),
    "purple": (255, 128, 0, 128),
    "transparent": (0, 0, 0, 0),
}


def _parse_argb(color):
    if isinstance(color, int):
        return 255, (color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF
    if isinstance(color, str):
        s = color.strip().lower()
        if s in _NAMED_COLORS:
            return _NAMED_COLORS[s]
        hx = s[1:] if s.startswith("#") else (s[2:] if s.startswith("0x") else "")
        if len(hx) == 3:
            r, g, b = int(hx[0] * 2, 16), int(hx[1] * 2, 16), int(hx[2] * 2, 16)
            return 255, r, g, b
        if len(hx) == 6:
            return 255, int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
        if len(hx) == 8:
            return int(hx[6:8], 16), int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
        raise ValueError(f"Unsupported color string: {color!r}")
    r, g, b = int(color[0]) & 0xFF, int(color[1]) & 0xFF, int(color[2]) & 0xFF
    a = int(color[3]) & 0xFF if len(color) >= 4 else 255
    return a, r, g, b


def parse_rgba(color):
    a, r, g, b = _parse_argb(color)
    return r, g, b, a


def to_android_color(color):
    a, r, g, b = _parse_argb(color)
    val = (a << 24) | (r << 16) | (g << 8) | b
    if val >= 0x80000000:
        val -= 0x100000000
    return _jint(val) if _jint is not None else val


class Surface:
    def __init__(self, size, flags=0, depth=32, masks=None):
        self._w = max(1, int(size[0]))
        self._h = max(1, int(size[1]))
        self._flags = int(flags)
        self._bitmap = None
        self._canvas = None
        self._sdl_surf = None
        self._sdl_ren = None
        self._sdl_owns = False
        self._is_display = False
        self._clip = None

    @classmethod
    def _for_display(cls, w, h, flags=0):
        obj = cls((w, h), flags)
        obj._is_display = True
        return obj

    @classmethod
    def _from_sdl_ptr(cls, ptr, owns=True):
        w, h = _sdl2_bridge.surface_dimensions(ptr)
        obj = cls((max(1, w), max(1, h)), 0)
        obj._sdl_surf = ptr
        obj._sdl_owns = bool(owns)
        return obj

    def _ensure_android_canvas(self):
        if self._canvas is None and _Bitmap is not None:
            self._bitmap = _Bitmap.createBitmap(self._w, self._h, _BitmapConfig.ARGB_8888)
            self._canvas = _Canvas(self._bitmap)
        return self._canvas

    def _ensure_sdl_surface(self):
        if not _sdl2_bridge.is_desktop_os():
            return None
        if self._is_display:
            ptr = _sdl2_bridge.get_window_surface_ptr()
            if ptr != self._sdl_surf:
                if self._sdl_ren:
                    _sdl2_bridge.destroy_renderer(self._sdl_ren)
                    self._sdl_ren = None
                self._sdl_surf = ptr
                if ptr:
                    sw, sh = _sdl2_bridge.surface_dimensions(ptr)
                    if sw > 0 and sh > 0:
                        self._w, self._h = sw, sh
            return self._sdl_surf
        if self._sdl_surf is None:
            self._sdl_surf = _sdl2_bridge.create_rgba_surface(self._w, self._h)
            self._sdl_owns = bool(self._sdl_surf)
        return self._sdl_surf

    def _ensure_sdl_renderer(self):
        ptr = self._ensure_sdl_surface()
        if not ptr:
            return None
        if self._sdl_ren is None:
            self._sdl_ren = _sdl2_bridge.create_sw_renderer(ptr)
            if self._sdl_ren and self._clip is not None:
                c = self._clip
                _sdl2_bridge.surface_set_clip(ptr, self._sdl_ren, (c.x, c.y, c.width, c.height))
        return self._sdl_ren

    def _on_display_resized(self, w, h):
        self._w = max(1, int(w))
        self._h = max(1, int(h))
        if self._sdl_ren:
            _sdl2_bridge.destroy_renderer(self._sdl_ren)
            self._sdl_ren = None
        self._sdl_surf = None

    def _release(self):
        if self._sdl_ren:
            _sdl2_bridge.destroy_renderer(self._sdl_ren)
            self._sdl_ren = None
        if self._sdl_surf and self._sdl_owns:
            _sdl2_bridge.free_surface(self._sdl_surf)
        self._sdl_surf = None
        self._sdl_owns = False

    def __del__(self):
        try:
            self._release()
        except Exception:
            pass

    def get_size(self):
        return (self._w, self._h)

    def get_width(self):
        return self._w

    def get_height(self):
        return self._h

    def get_rect(self, **kwargs):
        r = Rect(0, 0, self._w, self._h)
        for k, v in kwargs.items():
            setattr(r, k, v)
        return r

    def fill(self, color, rect=None, special_flags=0):
        a, r_c, g_c, b_c = _parse_argb(color)
        if _sdl2_bridge.is_desktop_os():
            ptr = self._ensure_sdl_surface()
            if ptr:
                if rect is None:
                    _sdl2_bridge.surface_fill(ptr, r_c, g_c, b_c, a, None)
                    return Rect(0, 0, self._w, self._h)
                r = rect if isinstance(rect, Rect) else Rect(rect)
                _sdl2_bridge.surface_fill(ptr, r_c, g_c, b_c, a, (r.x, r.y, r.width, r.height))
                return r
        canvas = self._ensure_android_canvas()
        if canvas is not None:
            if rect is None:
                canvas.drawARGB(a, r_c, g_c, b_c)
                return Rect(0, 0, self._w, self._h)
            r = rect if isinstance(rect, Rect) else Rect(rect)
            p = _Paint()
            p.setColor(to_android_color(color))
            canvas.drawRect(to_jfloat(r.x), to_jfloat(r.y), to_jfloat(r.right), to_jfloat(r.bottom), p)
            return r
        return Rect(0, 0, self._w, self._h) if rect is None else (rect if isinstance(rect, Rect) else Rect(rect))

    def blit(self, source, dest, area=None, special_flags=0):
        if isinstance(dest, Rect):
            dx, dy = dest.x, dest.y
        else:
            dx, dy = int(dest[0]), int(dest[1])
        sw = source.get_width() if source is not None else 0
        sh = source.get_height() if source is not None else 0
        area_rect = None
        if area is not None:
            area_rect = area if isinstance(area, Rect) else Rect(area)
            sw, sh = max(0, area_rect.width), max(0, area_rect.height)

        if _sdl2_bridge.is_desktop_os() and source is not None:
            dst_ptr = self._ensure_sdl_surface()
            src_ptr = source._ensure_sdl_surface() if hasattr(source, "_ensure_sdl_surface") else None
            if dst_ptr and src_ptr:
                area_t = (area_rect.x, area_rect.y, area_rect.width, area_rect.height) if area_rect is not None else None
                _sdl2_bridge.surface_blit(dst_ptr, src_ptr, dx, dy, area_t)
            return Rect(dx, dy, sw, sh)

        canvas = self._ensure_android_canvas()
        if canvas is not None and source is not None and getattr(source, "_bitmap", None) is not None:
            if area_rect is not None and _RectF is not None:
                try:
                    from java import jclass as _jc
                    _ARect = _jc("android.graphics.Rect")
                    src_r = _ARect(area_rect.x, area_rect.y, area_rect.right, area_rect.bottom)
                    dst_r = _RectF(to_jfloat(dx), to_jfloat(dy), to_jfloat(dx + sw), to_jfloat(dy + sh))
                    canvas.drawBitmap(source._bitmap, src_r, dst_r, None)
                except Exception:
                    canvas.drawBitmap(source._bitmap, to_jfloat(dx), to_jfloat(dy), None)
            else:
                canvas.drawBitmap(source._bitmap, to_jfloat(dx), to_jfloat(dy), None)
        return Rect(dx, dy, sw, sh)

    def copy(self):
        s = Surface((self._w, self._h), self._flags)
        if _sdl2_bridge.is_desktop_os():
            src_ptr = self._ensure_sdl_surface()
            dst_ptr = s._ensure_sdl_surface()
            if src_ptr and dst_ptr:
                _sdl2_bridge.surface_blit(dst_ptr, src_ptr, 0, 0, None)
            return s
        if self._bitmap is not None:
            dst_canvas = s._ensure_android_canvas()
            if dst_canvas is not None:
                dst_canvas.drawBitmap(self._bitmap, to_jfloat(0.0), to_jfloat(0.0), None)
        return s

    def set_clip(self, rect=None):
        self._clip = None if rect is None else (rect if isinstance(rect, Rect) else Rect(rect))
        if _sdl2_bridge.is_desktop_os() and self._sdl_surf:
            c = self._clip
            rect_t = None if c is None else (c.x, c.y, c.width, c.height)
            _sdl2_bridge.surface_set_clip(self._sdl_surf, self._sdl_ren, rect_t)

    def get_clip(self):
        return self._clip or Rect(0, 0, self._w, self._h)

    def convert(self):
        return self

    def convert_alpha(self):
        return self
