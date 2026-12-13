# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Cross-platform per-window full-keyboard grab (Windows, macOS, Linux).
# Intercepts keys (including Caps Lock / Insert / screen-reader navigation keys)
# strictly while a registered window is focused, while ALWAYS preserving system
# escape shortcuts (Win, Alt+Tab, Alt+F4, Ctrl+Shift+Esc, Cmd+Tab, etc.) and
# enforcing a deadman watchdog so a frozen app can NEVER lock up the machine.

import atexit
import os
import sys
import threading
import time
from collections import deque

import pygame

WATCHDOG_TIMEOUT_SEC = 2.0

_STATE_LOCK = threading.RLock()
_BACKEND = None


def resolve_window_id(target=None):
    """Resolve a native OS window handle (HWND on Windows, X11 Window ID on Linux, etc.)."""
    if isinstance(target, int):
        return target if target > 0 else 0
    if target is not None:
        for attr in ("hwnd", "window_id", "_hwnd", "_window_id"):
            val = getattr(target, attr, None)
            if isinstance(val, int) and val > 0:
                return val
    try:
        if pygame.display.get_init():
            wm = pygame.display.get_wm_info()
            if isinstance(wm, dict):
                for key_name in ("window", "hwnd"):
                    val = wm.get(key_name)
                    if isinstance(val, int) and val > 0:
                        return val
    except Exception:
        pass
    return 0


class _BaseGrabBackend:
    """Common per-window state, watchdog, and safe lifecycle management."""

    platform_name = "generic"

    def __init__(self):
        self._targets = set()
        self._last_heartbeat = time.monotonic()
        self._queue = deque(maxlen=512)
        self._active = False
        self._emergency_released = False

    def heartbeat(self):
        self._last_heartbeat = time.monotonic()

    def is_watchdog_alive(self):
        return (time.monotonic() - self._last_heartbeat) <= WATCHDOG_TIMEOUT_SEC

    def set_window(self, window_id, enabled):
        wid = int(window_id) if window_id else 0
        with _STATE_LOCK:
            self._emergency_released = False
            self.heartbeat()
            if enabled:
                self._targets.add(wid)
            else:
                self._targets.discard(wid)
            self._sync_state_locked()
            return bool(enabled and (wid in self._targets))

    def is_window_enabled(self, window_id=None):
        with _STATE_LOCK:
            if self._emergency_released or not self._targets:
                return False
            if window_id is None:
                return True
            wid = int(window_id) if window_id else 0
            return wid in self._targets

    def enabled_windows(self):
        with _STATE_LOCK:
            return set(self._targets)

    def clear_all(self):
        with _STATE_LOCK:
            self._targets.clear()
            self._queue.clear()
            self._sync_state_locked()

    def on_focus_change(self, window_id, focused):
        """Called by WindowBase when window focus changes."""
        self.heartbeat()
        if not focused:
            self._queue.clear()

    def drain_events(self):
        """Return list of synthetic pygame.event.Event objects captured since last frame."""
        return []

    def _sync_state_locked(self):
        self._active = bool(self._targets)

    def shutdown(self):
        self.clear_all()


# ---------------------------------------------------------------------------
# Windows Backend (WH_KEYBOARD_LL on dedicated daemon thread)
# ---------------------------------------------------------------------------
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _WH_KEYBOARD_LL = 13
    _WM_KEYDOWN = 0x0100
    _WM_KEYUP = 0x0101
    _WM_SYSKEYDOWN = 0x0104
    _WM_SYSKEYUP = 0x0105
    _WM_QUIT = 0x0012

    _LLKHF_EXTENDED = 0x01
    _LLKHF_INJECTED = 0x10
    _LLKHF_ALTDOWN = 0x20

    _VK_LSHIFT = 0xA0
    _VK_RSHIFT = 0xA1
    _VK_SHIFT = 0x10
    _VK_LCONTROL = 0xA2
    _VK_RCONTROL = 0xA3
    _VK_CONTROL = 0x11
    _VK_LMENU = 0xA4
    _VK_RMENU = 0xA5
    _VK_MENU = 0x12
    _VK_LWIN = 0x5B
    _VK_RWIN = 0x5C
    _VK_TAB = 0x09
    _VK_ESCAPE = 0x1B
    _VK_F4 = 0x73
    _VK_PAUSE = 0x13
    _VK_SNAPSHOT = 0x2C
    _VK_CAPITAL = 0x14
    _VK_NUMLOCK = 0x90
    _VK_RETURN = 0x0D

    # Modifier keys always pass through to Windows so Alt+Tab, Ctrl+Shift+Esc,
    # Win shortcuts, and OS modifier state NEVER get stuck.
    _WIN_MODIFIER_VKS = frozenset((
        _VK_SHIFT, _VK_LSHIFT, _VK_RSHIFT,
        _VK_CONTROL, _VK_LCONTROL, _VK_RCONTROL,
        _VK_MENU, _VK_LMENU, _VK_RMENU,
    ))

    # System / hardware keys that must NEVER be blocked.
    _WIN_ALWAYS_PASSTHROUGH_VKS = frozenset((
        _VK_LWIN, _VK_RWIN,
        _VK_SNAPSHOT,
        0xAD, 0xAE, 0xAF,  # Volume Mute / Down / Up
        0xB0, 0xB1, 0xB2, 0xB3,  # Media Next / Prev / Stop / Play-Pause
        0x5F,  # VK_SLEEP
    ))

    _VK_TO_PYGAME = {
        0x08: pygame.K_BACKSPACE,
        0x09: pygame.K_TAB,
        0x0D: pygame.K_RETURN,
        0x13: pygame.K_PAUSE,
        0x14: pygame.K_CAPSLOCK,
        0x1B: pygame.K_ESCAPE,
        0x20: pygame.K_SPACE,
        0x21: pygame.K_PAGEUP,
        0x22: pygame.K_PAGEDOWN,
        0x23: pygame.K_END,
        0x24: pygame.K_HOME,
        0x25: pygame.K_LEFT,
        0x26: pygame.K_UP,
        0x27: pygame.K_RIGHT,
        0x28: pygame.K_DOWN,
        0x2C: pygame.K_PRINT,
        0x2D: pygame.K_INSERT,
        0x2E: pygame.K_DELETE,
        0x5D: getattr(pygame, "K_APPLICATION", pygame.K_MENU),
        0x60: pygame.K_KP0,
        0x61: pygame.K_KP1,
        0x62: pygame.K_KP2,
        0x63: pygame.K_KP3,
        0x64: pygame.K_KP4,
        0x65: pygame.K_KP5,
        0x66: pygame.K_KP6,
        0x67: pygame.K_KP7,
        0x68: pygame.K_KP8,
        0x69: pygame.K_KP9,
        0x6A: pygame.K_KP_MULTIPLY,
        0x6B: pygame.K_KP_PLUS,
        0x6D: pygame.K_KP_MINUS,
        0x6E: pygame.K_KP_PERIOD,
        0x6F: pygame.K_KP_DIVIDE,
        0x70: pygame.K_F1,
        0x71: pygame.K_F2,
        0x72: pygame.K_F3,
        0x73: pygame.K_F4,
        0x74: pygame.K_F5,
        0x75: pygame.K_F6,
        0x76: pygame.K_F7,
        0x77: pygame.K_F8,
        0x78: pygame.K_F9,
        0x79: pygame.K_F10,
        0x7A: pygame.K_F11,
        0x7B: pygame.K_F12,
        0x7C: pygame.K_F13,
        0x7D: pygame.K_F14,
        0x7E: pygame.K_F15,
        0x90: pygame.K_NUMLOCK,
        0x91: pygame.K_SCROLLLOCK,
        0xBA: pygame.K_SEMICOLON,
        0xBB: pygame.K_EQUALS,
        0xBC: pygame.K_COMMA,
        0xBD: pygame.K_MINUS,
        0xBE: pygame.K_PERIOD,
        0xBF: pygame.K_SLASH,
        0xC0: pygame.K_BACKQUOTE,
        0xDB: pygame.K_LEFTBRACKET,
        0xDC: pygame.K_BACKSLASH,
        0xDD: pygame.K_RIGHTBRACKET,
        0xDE: pygame.K_QUOTE,
    }
    for _digit_i in range(10):
        _VK_TO_PYGAME[0x30 + _digit_i] = pygame.K_0 + _digit_i
    for _alpha_i in range(26):
        _VK_TO_PYGAME[0x41 + _alpha_i] = pygame.K_a + _alpha_i

    class _KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    _HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    _user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _user32.SetWindowsHookExW.restype = wintypes.HHOOK
    _user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    _user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    _user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _user32.CallNextHookEx.restype = ctypes.c_ssize_t
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.GetKeyState.argtypes = [ctypes.c_int]
    _user32.GetKeyState.restype = ctypes.c_short
    _user32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
    _user32.GetKeyboardLayout.restype = wintypes.HKL
    _user32.ToUnicodeEx.argtypes = [
        wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ubyte),
        ctypes.c_wchar_p, ctypes.c_int, wintypes.UINT, wintypes.HKL,
    ]
    _user32.ToUnicodeEx.restype = ctypes.c_int
    _user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    _user32.MapVirtualKeyW.restype = wintypes.UINT
    _user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostThreadMessageW.restype = wintypes.BOOL
    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    def _win_key_down(vk):
        return bool(_user32.GetAsyncKeyState(vk) & 0x8000)

    def _win_key_toggled(vk):
        return bool(_user32.GetKeyState(vk) & 0x0001)

    def _win_current_mods():
        mod = 0
        if _win_key_down(_VK_LSHIFT):
            mod |= pygame.KMOD_LSHIFT
        if _win_key_down(_VK_RSHIFT):
            mod |= pygame.KMOD_RSHIFT
        if _win_key_down(_VK_LCONTROL):
            mod |= pygame.KMOD_LCTRL
        if _win_key_down(_VK_RCONTROL):
            mod |= pygame.KMOD_RCTRL
        if _win_key_down(_VK_LMENU):
            mod |= pygame.KMOD_LALT
        if _win_key_down(_VK_RMENU):
            mod |= pygame.KMOD_RALT
        if _win_key_down(_VK_LWIN):
            mod |= pygame.KMOD_LMETA
        if _win_key_down(_VK_RWIN):
            mod |= pygame.KMOD_RMETA
        if _win_key_toggled(_VK_CAPITAL):
            mod |= pygame.KMOD_CAPS
        if _win_key_toggled(_VK_NUMLOCK):
            mod |= pygame.KMOD_NUM
        return mod

    def _win_vk_to_unicode(vk, scan, mod):
        # Never produce text when Ctrl or Alt is held (unless AltGr = Ctrl+Alt)
        has_ctrl = bool(mod & pygame.KMOD_CTRL)
        has_alt = bool(mod & pygame.KMOD_ALT)
        if (has_ctrl and not has_alt) or (has_alt and not has_ctrl):
            return ""
        kb_state = (ctypes.c_ubyte * 256)()
        if mod & pygame.KMOD_SHIFT:
            kb_state[_VK_SHIFT] = 0x80
        if mod & pygame.KMOD_LSHIFT:
            kb_state[_VK_LSHIFT] = 0x80
        if mod & pygame.KMOD_RSHIFT:
            kb_state[_VK_RSHIFT] = 0x80
        if has_ctrl:
            kb_state[_VK_CONTROL] = 0x80
        if has_alt:
            kb_state[_VK_MENU] = 0x80
        if mod & pygame.KMOD_CAPS:
            kb_state[_VK_CAPITAL] = 0x01
        if mod & pygame.KMOD_NUM:
            kb_state[_VK_NUMLOCK] = 0x01
        buf = ctypes.create_unicode_buffer(8)
        fg = _user32.GetForegroundWindow()
        fg_tid = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
        hkl = _user32.GetKeyboardLayout(fg_tid)
        # Flag 0x04 = do not disturb dead-key keyboard state (Win10 1607+)
        res = _user32.ToUnicodeEx(vk, scan, kb_state, buf, len(buf), 0x04, hkl)
        if res > 0:
            text = buf.value[:res]
            if text and all(ord(ch) >= 32 for ch in text):
                return text
        return ""

    def _win_vk_to_pygame(vk, flags):
        if vk == _VK_RETURN and (flags & _LLKHF_EXTENDED):
            return pygame.K_KP_ENTER
        code = _VK_TO_PYGAME.get(vk)
        if code is not None:
            return code
        ch_val = _user32.MapVirtualKeyW(vk, 2) & 0xFFFF
        if ch_val >= 32:
            try:
                return pygame.key.key_code(chr(ch_val).lower())
            except Exception:
                pass
        return None

    class _WindowsGrabBackend(_BaseGrabBackend):
        platform_name = "windows"

        def __init__(self):
            super().__init__()
            self._pid = os.getpid()
            self._thread = None
            self._thread_id = 0
            self._hhook = None
            self._ready_event = threading.Event()
            self._hook_proc = _HOOKPROC(self._low_level_proc)
            self._swallowed_vks = set()

        def _sync_state_locked(self):
            want = bool(self._targets) and not self._emergency_released
            self._active = want
            if want:
                if self._thread is None or not self._thread.is_alive():
                    self._start_hook_thread_locked()
            else:
                self._stop_hook_thread_locked()

        def _start_hook_thread_locked(self):
            self._ready_event.clear()
            self._thread = threading.Thread(
                target=self._hook_loop,
                name="kgrab-win32",
                daemon=True,
            )
            self._thread.start()
            self._ready_event.wait(timeout=1.0)

        def _stop_hook_thread_locked(self):
            tid = self._thread_id
            if tid:
                try:
                    _user32.PostThreadMessageW(tid, _WM_QUIT, 0, 0)
                except Exception:
                    pass
            th = self._thread
            if th is not None and th.is_alive() and th is not threading.current_thread():
                th.join(timeout=0.5)
            self._thread = None
            self._thread_id = 0
            self._hhook = None
            self._swallowed_vks.clear()

        def _hook_loop(self):
            self._thread_id = _kernel32.GetCurrentThreadId()
            # Passing NULL hMod works reliably for WH_KEYBOARD_LL on modern Windows
            hhook = _user32.SetWindowsHookExW(_WH_KEYBOARD_LL, self._hook_proc, None, 0)
            if not hhook:
                hmod = _kernel32.GetModuleHandleW(None)
                hhook = _user32.SetWindowsHookExW(_WH_KEYBOARD_LL, self._hook_proc, hmod, 0)
            self._hhook = hhook
            self._ready_event.set()
            if not hhook:
                return
            msg = wintypes.MSG()
            try:
                while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    pass
            finally:
                try:
                    _user32.UnhookWindowsHookEx(hhook)
                except Exception:
                    pass
                self._hhook = None

        def _low_level_proc(self, nCode, wParam, lParam):
            try:
                if nCode != 0 or not self._active or self._emergency_released:
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                # Deadman watchdog: if main loop is frozen/stalled, NEVER block the OS.
                if not self.is_watchdog_alive():
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                kb = ctypes.cast(lParam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                vk = kb.vkCode
                flags = kb.flags

                # Always pass through injected events (IME, accessibility synthetic input)
                if flags & _LLKHF_INJECTED:
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                # Always pass through hardware/system escape keys & modifiers
                if vk in _WIN_ALWAYS_PASSTHROUGH_VKS or vk in _WIN_MODIFIER_VKS:
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                is_down = wParam in (_WM_KEYDOWN, _WM_SYSKEYDOWN)
                is_up = wParam in (_WM_KEYUP, _WM_SYSKEYUP)
                if not (is_down or is_up):
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                # Strict foreground HWND + PID verification
                fg = _user32.GetForegroundWindow()
                if not fg:
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)
                targets = self._targets
                if fg not in targets:
                    # If user released a key we previously swallowed before focus changed, clean up cleanly
                    if is_up and vk in self._swallowed_vks:
                        self._swallowed_vks.discard(vk)
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                fg_pid = wintypes.DWORD(0)
                _user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
                if fg_pid.value != self._pid:
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                alt_down = bool(flags & _LLKHF_ALTDOWN) or _win_key_down(_VK_LMENU) or _win_key_down(_VK_RMENU)
                ctrl_down = _win_key_down(_VK_LCONTROL) or _win_key_down(_VK_RCONTROL)
                shift_down = _win_key_down(_VK_LSHIFT) or _win_key_down(_VK_RSHIFT)
                win_down = _win_key_down(_VK_LWIN) or _win_key_down(_VK_RWIN)

                # Unblockable OS shortcuts: Win+*, Alt+Tab, Alt+Esc, Alt+F4, Ctrl+Shift+Esc
                if win_down:
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)
                if alt_down and vk in (_VK_TAB, _VK_ESCAPE, _VK_F4):
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)
                if ctrl_down and shift_down and vk == _VK_ESCAPE:
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                # Emergency manual kill-switch: Ctrl+Alt+Pause immediately releases grab
                if ctrl_down and alt_down and vk == _VK_PAUSE:
                    self._emergency_released = True
                    self._active = False
                    return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

                # Swallow key so NVDA / OS cannot hijack it, and queue for main thread
                if is_down:
                    self._swallowed_vks.add(vk)
                else:
                    self._swallowed_vks.discard(vk)
                self._queue.append((is_down, vk, kb.scanCode, flags))
                return 1
            except Exception:
                return _user32.CallNextHookEx(self._hhook, nCode, wParam, lParam)

        def on_focus_change(self, window_id, focused):
            super().on_focus_change(window_id, focused)
            if not focused:
                self._swallowed_vks.clear()

        def drain_events(self):
            if not self._queue:
                return []
            events = []
            mod = _win_current_mods()
            while self._queue:
                try:
                    is_down, vk, scan, flags = self._queue.popleft()
                except IndexError:
                    break
                pg_key = _win_vk_to_pygame(vk, flags)
                if pg_key is None:
                    continue
                if is_down:
                    text = _win_vk_to_unicode(vk, scan, mod)
                    events.append(pygame.event.Event(pygame.KEYDOWN, {
                        "key": pg_key,
                        "mod": mod,
                        "unicode": text,
                        "scancode": scan,
                    }))
                    if text:
                        events.append(pygame.event.Event(pygame.TEXTINPUT, {
                            "text": text,
                        }))
                else:
                    events.append(pygame.event.Event(pygame.KEYUP, {
                        "key": pg_key,
                        "mod": mod,
                        "scancode": scan,
                    }))
            return events


# ---------------------------------------------------------------------------
# macOS Backend (CGEventTap with automatic fallback to pygame grab)
# ---------------------------------------------------------------------------
elif sys.platform == "darwin":
    class _MacOSGrabBackend(_BaseGrabBackend):
        platform_name = "macos"

        def __init__(self):
            super().__init__()
            self._pid = os.getpid()
            self._thread = None
            self._run_loop = None
            self._tap = None
            self._using_event_tap = False

        def _sync_state_locked(self):
            want = bool(self._targets) and not self._emergency_released
            self._active = want
            if want:
                if not self._using_event_tap:
                    if not self._try_start_event_tap():
                        self._set_sdl_grab(True)
            else:
                self._stop_event_tap()
                self._set_sdl_grab(False)

        @staticmethod
        def _set_sdl_grab(enabled):
            try:
                if pygame.display.get_init():
                    pygame.event.set_grab(bool(enabled))
            except Exception:
                pass

        def _try_start_event_tap(self):
            try:
                import Quartz
                from AppKit import NSWorkspace
            except Exception:
                return False

            ready = threading.Event()
            created = [False]

            def _tap_callback(proxy, event_type, event, refcon):
                try:
                    if not self._active or self._emergency_released or not self.is_watchdog_alive():
                        return event
                    if event_type in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                        if self._tap is not None:
                            Quartz.CGEventTapEnable(self._tap, True)
                        return event
                    front = NSWorkspace.sharedWorkspace().frontmostApplication()
                    if front is None or front.processIdentifier() != self._pid:
                        return event
                    flags = Quartz.CGEventGetFlags(event)
                    keycode = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                    cmd = bool(flags & Quartz.kCGEventFlagMaskCommand)
                    opt = bool(flags & Quartz.kCGEventFlagMaskAlternate)
                    # Always preserve Cmd+Tab (48), Cmd+Q (12), Cmd+H (4), Cmd+Space (49), Cmd+Opt+Esc (53)
                    if cmd and keycode in (48, 12, 4, 49):
                        return event
                    if cmd and opt and keycode == 53:
                        return event
                    # On macOS, pass normal keys to SDL while intercepting Caps Lock (57) / Help-Insert (114)
                    if keycode in (57, 114):
                        is_down = (event_type == Quartz.kCGEventKeyDown)
                        pg_key = pygame.K_CAPSLOCK if keycode == 57 else pygame.K_INSERT
                        self._queue.append((is_down, pg_key))
                        return None
                except Exception:
                    pass
                return event

            def _loop():
                mask = (
                    (1 << Quartz.kCGEventKeyDown)
                    | (1 << Quartz.kCGEventKeyUp)
                    | (1 << Quartz.kCGEventFlagsChanged)
                )
                tap = Quartz.CGEventTapCreate(
                    Quartz.kCGSessionEventTap,
                    Quartz.kCGHeadInsertEventTap,
                    Quartz.kCGEventTapOptionDefault,
                    mask,
                    _tap_callback,
                    None,
                )
                if not tap:
                    ready.set()
                    return
                self._tap = tap
                source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
                self._run_loop = Quartz.CFRunLoopGetCurrent()
                Quartz.CFRunLoopAddSource(self._run_loop, source, Quartz.kCFRunLoopCommonModes)
                Quartz.CGEventTapEnable(tap, True)
                created[0] = True
                ready.set()
                Quartz.CFRunLoopRun()

            self._thread = threading.Thread(target=_loop, name="kgrab-macos", daemon=True)
            self._thread.start()
            ready.wait(timeout=0.8)
            self._using_event_tap = created[0]
            if created[0]:
                self._set_sdl_grab(True)
            return created[0]

        def _stop_event_tap(self):
            if self._run_loop is not None:
                try:
                    import Quartz
                    Quartz.CFRunLoopStop(self._run_loop)
                except Exception:
                    pass
            self._run_loop = None
            self._tap = None
            self._using_event_tap = False

        def on_focus_change(self, window_id, focused):
            super().on_focus_change(window_id, focused)
            if self._active:
                self._set_sdl_grab(bool(focused and self.is_window_enabled(window_id)))

        def drain_events(self):
            if not self._queue:
                return []
            events = []
            mod = pygame.key.get_mods()
            while self._queue:
                try:
                    is_down, pg_key = self._queue.popleft()
                except IndexError:
                    break
                ev_type = pygame.KEYDOWN if is_down else pygame.KEYUP
                payload = {"key": pg_key, "mod": mod, "scancode": 0}
                if is_down:
                    payload["unicode"] = ""
                events.append(pygame.event.Event(ev_type, payload))
            return events


# ---------------------------------------------------------------------------
# Linux Backend (SDL2 keyboard grab: works on both X11 and Wayland safely)
# ---------------------------------------------------------------------------
elif sys.platform.startswith("linux"):
    class _LinuxGrabBackend(_BaseGrabBackend):
        platform_name = "linux"

        def _sync_state_locked(self):
            want = bool(self._targets) and not self._emergency_released
            self._active = want
            self._apply_sdl_grab(want)

        @staticmethod
        def _apply_sdl_grab(enabled):
            try:
                os.environ["SDL_GRAB_KEYBOARD"] = "1" if enabled else "0"
                if pygame.display.get_init():
                    pygame.event.set_grab(bool(enabled))
            except Exception:
                pass

        def on_focus_change(self, window_id, focused):
            super().on_focus_change(window_id, focused)
            if self._active:
                self._apply_sdl_grab(bool(focused and self.is_window_enabled(window_id)))


# ---------------------------------------------------------------------------
# Fallback Backend (Android / iOS / other platforms)
# ---------------------------------------------------------------------------
else:
    class _FallbackGrabBackend(_BaseGrabBackend):
        platform_name = "fallback"


def _get_backend():
    global _BACKEND
    if _BACKEND is None:
        with _STATE_LOCK:
            if _BACKEND is None:
                if sys.platform == "win32":
                    _BACKEND = _WindowsGrabBackend()
                elif sys.platform == "darwin":
                    _BACKEND = _MacOSGrabBackend()
                elif sys.platform.startswith("linux"):
                    _BACKEND = _LinuxGrabBackend()
                else:
                    _BACKEND = _FallbackGrabBackend()
                atexit.register(shutdown)
    return _BACKEND


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def set_fullkeyboard(enabled=True, window=None):
    """Enable or disable full keyboard grab for the given (or current) window."""
    wid = resolve_window_id(window)
    return _get_backend().set_window(wid, bool(enabled))


def is_fullkeyboard(window=None):
    """Return True if full keyboard grab is active for the given (or current) window."""
    wid = resolve_window_id(window) if window is not None else resolve_window_id(None)
    return _get_backend().is_window_enabled(wid)


def set_multi_fullkeyboard(windows=None, enabled=True):
    """Configure full keyboard grab across multiple windows independently.

    Supported forms:
      - set_multi_fullkeyboard(window_or_hwnd, True/False)
      - set_multi_fullkeyboard([win1, win2, ...], True/False)
      - set_multi_fullkeyboard({win1: True, win2: False})
      - set_multi_fullkeyboard(True/False)  -> toggles current window
    """
    backend = _get_backend()
    if isinstance(windows, bool) or windows is None:
        flag = bool(enabled) if windows is None else windows
        return set_fullkeyboard(flag, window=None)
    if isinstance(windows, dict):
        results = {}
        for win_ref, flag in windows.items():
            wid = resolve_window_id(win_ref)
            results[wid] = backend.set_window(wid, bool(flag))
        return results
    if isinstance(windows, (list, tuple, set)):
        results = {}
        for win_ref in windows:
            wid = resolve_window_id(win_ref)
            results[wid] = backend.set_window(wid, bool(enabled))
        return results
    wid = resolve_window_id(windows)
    return backend.set_window(wid, bool(enabled))


def enabled_windows():
    """Return set of native window IDs currently enabled for full keyboard grab."""
    return _get_backend().enabled_windows()


def heartbeat():
    """Refresh deadman watchdog timestamp; call once per frame from the main loop."""
    if _BACKEND is not None:
        _BACKEND.heartbeat()


def on_focus_change(focused, window=None):
    """Notify backend when a window gains or loses focus."""
    if _BACKEND is not None:
        _BACKEND.on_focus_change(resolve_window_id(window), bool(focused))


def drain_events():
    """Drain any captured low-level events as pygame.event.Event objects."""
    if _BACKEND is None:
        return []
    return _BACKEND.drain_events()


def shutdown():
    """Immediately release all keyboard grabs and stop background hook threads."""
    global _BACKEND
    if _BACKEND is not None:
        try:
            _BACKEND.shutdown()
        except Exception:
            pass
