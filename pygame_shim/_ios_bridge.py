# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# iOS UIKit/Rubicon-ObjC native bridge for the pygame shim.
# Supports iOS.

import ctypes
import math
import sys
import threading

from . import locals as _L
from . import event as _event
from . import key as _key
from . import mouse as _mouse

_IS_IOS = (sys.platform == "ios")
_HAS_RUBICON = False
_ObjCClass = None
_ObjCInstance = None
_ObjCProtocol = None
_objc_method = None
_objc_id = ctypes.c_void_p
_Block = None
_send_super = None
_CGRect = None
_CGPoint = None
_CGSize = None
_ns_from_py = None

if _IS_IOS:
    try:
        from rubicon.objc import (
            ObjCClass,
            ObjCInstance,
            ObjCProtocol,
            Block,
            objc_method,
            objc_id,
            send_super,
            CGRect,
            CGPoint,
            CGSize,
            py_from_ns,
            ns_from_py,
        )
        _ObjCClass, _ObjCInstance, _ObjCProtocol = ObjCClass, ObjCInstance, ObjCProtocol
        _Block, _objc_method, _objc_id, _send_super = Block, objc_method, objc_id, send_super
        _CGRect, _CGPoint, _CGSize, _ns_from_py = CGRect, CGPoint, CGSize, ns_from_py
        _HAS_RUBICON = True
    except Exception:
        _HAS_RUBICON = False

_LOCK = threading.Lock()
_BOOTSTRAPPED = False
_VIEW = None
_TOUCH_VIEW_CLS = None
_LIFECYCLE_OBSERVER = None
_OVERLAY_LABEL = None
_WINDOW = None
_LOGICAL_SIZE = (800, 600)
_TOUCH_IDS = {}
_NEXT_TOUCH_ID = 1
_LAST_TOUCH = {}
_LAST_PX = {}
_TWO_FINGER_ACTIVE = False
_PREV_PINCH_DIST = 0.0
_PREV_PINCH_ANGLE = 0.0
_ACTIVE_BLOCKS = []  # Keep strong refs to ObjC blocks until invoked

# USB HID Keyboard Usage IDs (iOS UIKeyboardHIDUsage) -> pygame.K_*
_IOS_HID_KEYMAP = {
    4: _L.K_a, 5: _L.K_b, 6: _L.K_c, 7: _L.K_d, 8: _L.K_e, 9: _L.K_f,
    10: _L.K_g, 11: _L.K_h, 12: _L.K_i, 13: _L.K_j, 14: _L.K_k, 15: _L.K_l,
    16: _L.K_m, 17: _L.K_n, 18: _L.K_o, 19: _L.K_p, 20: _L.K_q, 21: _L.K_r,
    22: _L.K_s, 23: _L.K_t, 24: _L.K_u, 25: _L.K_v, 26: _L.K_w, 27: _L.K_x,
    28: _L.K_y, 29: _L.K_z,
    30: _L.K_1, 31: _L.K_2, 32: _L.K_3, 33: _L.K_4, 34: _L.K_5,
    35: _L.K_6, 36: _L.K_7, 37: _L.K_8, 38: _L.K_9, 39: _L.K_0,
    40: _L.K_RETURN,
    41: _L.K_ESCAPE,
    42: _L.K_BACKSPACE,
    43: _L.K_TAB,
    44: _L.K_SPACE,
    45: _L.K_MINUS,
    46: _L.K_EQUALS,
    47: _L.K_LEFTBRACKET,
    48: _L.K_RIGHTBRACKET,
    49: _L.K_BACKSLASH,
    51: _L.K_SEMICOLON,
    52: _L.K_QUOTE,
    53: _L.K_BACKQUOTE,
    54: _L.K_COMMA,
    55: _L.K_PERIOD,
    56: _L.K_SLASH,
    57: _L.K_CAPSLOCK,
    58: _L.K_F1, 59: _L.K_F2, 60: _L.K_F3, 61: _L.K_F4,
    62: _L.K_F5, 63: _L.K_F6, 64: _L.K_F7, 65: _L.K_F8,
    66: _L.K_F9, 67: _L.K_F10, 68: _L.K_F11, 69: _L.K_F12,
    73: _L.K_INSERT,
    74: _L.K_HOME,
    75: _L.K_PAGEUP,
    76: _L.K_DELETE,
    77: _L.K_END,
    78: _L.K_PAGEDOWN,
    79: _L.K_RIGHT,
    80: _L.K_LEFT,
    81: _L.K_DOWN,
    82: _L.K_UP,
    224: _L.K_LCTRL,
    225: _L.K_LSHIFT,
    226: _L.K_LALT,
    227: _L.K_LGUI,
    228: _L.K_RCTRL,
    229: _L.K_RSHIFT,
    230: _L.K_RALT,
    231: _L.K_RGUI,
}


def _ios_mods_to_kmod(flags):
    m = 0
    if flags & (1 << 16):  # UIKeyModifierAlphaShift (Caps Lock)
        m |= _L.KMOD_CAPS
    if flags & (1 << 17):  # UIKeyModifierShift
        m |= _L.KMOD_LSHIFT
    if flags & (1 << 18):  # UIKeyModifierControl
        m |= _L.KMOD_LCTRL
    if flags & (1 << 19):  # UIKeyModifierAlternate
        m |= _L.KMOD_LALT
    if flags & (1 << 20):  # UIKeyModifierCommand
        m |= _L.KMOD_LGUI
    return m


def set_fullscreen(enabled=True):
    """Toggle iOS status bar visibility safely on the UIKit main thread."""
    if not is_ios_available():
        return False
    want_fs = bool(enabled)

    def _do():
        try:
            UIApplication = _ObjCClass("UIApplication")
            app = UIApplication.sharedApplication
            if app is not None and hasattr(app, "setStatusBarHidden_withAnimation_"):
                app.setStatusBarHidden_withAnimation_(want_fs, 0)
        except Exception:
            pass
        try:
            vc = _get_top_vc()
            if vc is not None and hasattr(vc, "setNeedsStatusBarAppearanceUpdate"):
                vc.setNeedsStatusBarAppearanceUpdate()
        except Exception:
            pass

    _run_on_main(_do)
    return True


def is_ios_available():
    return _IS_IOS and _HAS_RUBICON


def _run_on_main(fn):
    """Execute fn on the iOS main UIKit thread with valid Rubicon @Block typing."""
    if not _HAS_RUBICON:
        return
    try:
        NSThread = _ObjCClass("NSThread")
        if NSThread.isMainThread:
            fn()
            return
        NSOperationQueue = _ObjCClass("NSOperationQueue")

        @_Block
        def _blk() -> None:
            try:
                fn()
            except Exception:
                pass
            finally:
                try:
                    _ACTIVE_BLOCKS.remove(_blk)
                except ValueError:
                    pass

        _ACTIVE_BLOCKS.append(_blk)
        NSOperationQueue.mainQueue.addOperationWithBlock(_blk)
    except Exception:
        pass


def _run_on_main_sync(fn, timeout=2.0):
    """Execute fn on the iOS main UIKit thread and wait for completion."""
    if not _HAS_RUBICON:
        return False
    try:
        NSThread = _ObjCClass("NSThread")
        if NSThread.isMainThread:
            fn()
            return True
    except Exception:
        pass
    done = threading.Event()

    def _wrapped():
        try:
            fn()
        finally:
            done.set()

    _run_on_main(_wrapped)
    return done.wait(timeout)


def _get_key_window():
    if not _HAS_RUBICON:
        return None
    try:
        UIApplication = _ObjCClass("UIApplication")
        app = UIApplication.sharedApplication
        if app is None:
            return None
        if hasattr(app, "connectedScenes"):
            scenes = app.connectedScenes
            if scenes is not None:
                for sc in scenes.allObjects():
                    if hasattr(sc, "windows"):
                        wins = sc.windows
                        if wins is not None and len(wins) > 0:
                            for w in wins:
                                if getattr(w, "isKeyWindow", False):
                                    return w
                            return wins[0]
        if hasattr(app, "keyWindow") and app.keyWindow is not None:
            return app.keyWindow
        wins = getattr(app, "windows", None)
        if wins is not None and len(wins) > 0:
            return wins[0]
    except Exception:
        pass
    return None


def _get_top_vc():
    win = _WINDOW or _get_key_window()
    if win is None:
        return None
    vc = getattr(win, "rootViewController", None)
    while vc is not None and getattr(vc, "presentedViewController", None) is not None:
        vc = vc.presentedViewController
    return vc


def _dispatch_touches(view, touches, action):
    """Convert UIKit UITouch set into pygame FINGERDOWN/MOTION/UP + MULTIGESTURE events."""
    global _NEXT_TOUCH_ID, _TWO_FINGER_ACTIVE, _PREV_PINCH_DIST, _PREV_PINCH_ANGLE
    if touches is None or view is None:
        return
    try:
        bounds = view.bounds
        vw = max(1.0, float(bounds.size.width))
        vh = max(1.0, float(bounds.size.height))
    except Exception:
        vw, vh = 1.0, 1.0
    lw, lh = _LOGICAL_SIZE
    t_list = list(touches.allObjects()) if hasattr(touches, "allObjects") else list(touches)
    for t in t_list:
        ptr = int(getattr(t, "ptr", id(t)).value) if hasattr(getattr(t, "ptr", None), "value") else id(t)
        pt = t.locationInView(view)
        nx = max(0.0, min(1.0, float(pt.x) / vw))
        ny = max(0.0, min(1.0, float(pt.y) / vh))
        px, py = int(nx * lw), int(ny * lh)

        if action == 0:
            pid = _TOUCH_IDS.get(ptr)
            if pid is None:
                pid = _NEXT_TOUCH_ID
                _NEXT_TOUCH_ID += 1
                _TOUCH_IDS[ptr] = pid
            _LAST_TOUCH[pid] = (nx, ny)
            _LAST_PX[pid] = (px, py)
            _event.post(_event.Event(_L.FINGERDOWN, {
                "finger_id": pid, "x": nx, "y": ny, "dx": 0.0, "dy": 0.0, "touch_id": 0
            }))
            _mouse._update_pos((px, py))
            if len(_TOUCH_IDS) == 1:
                _mouse._update_button(1, True)
                _event.post(_event.Event(_L.MOUSEBUTTONDOWN, {"pos": (px, py), "button": 1, "touch": True}))
        elif action == 1:
            pid = _TOUCH_IDS.get(ptr)
            if pid is None:
                continue
            prev = _LAST_TOUCH.get(pid, (nx, ny))
            prev_px = _LAST_PX.get(pid, (px, py))
            dx, dy = nx - prev[0], ny - prev[1]
            rx, ry = px - prev_px[0], py - prev_px[1]
            _LAST_TOUCH[pid] = (nx, ny)
            _LAST_PX[pid] = (px, py)
            _event.post(_event.Event(_L.FINGERMOTION, {
                "finger_id": pid, "x": nx, "y": ny, "dx": dx, "dy": dy, "touch_id": 0
            }))
            _mouse._update_pos((px, py))
            _event.post(_event.Event(_L.MOUSEMOTION, {
                "pos": (px, py), "rel": (rx, ry), "buttons": _mouse.get_pressed(3), "touch": True
            }))
        else:
            pid = _TOUCH_IDS.pop(ptr, None)
            if pid is None:
                continue
            prev = _LAST_TOUCH.pop(pid, (nx, ny))
            _LAST_PX.pop(pid, None)
            dx, dy = nx - prev[0], ny - prev[1]
            _event.post(_event.Event(_L.FINGERUP, {
                "finger_id": pid, "x": nx, "y": ny, "dx": dx, "dy": dy, "touch_id": 0
            }))
            _mouse._update_pos((px, py))
            if not _TOUCH_IDS:
                _mouse._update_button(1, False)
                _event.post(_event.Event(_L.MOUSEBUTTONUP, {"pos": (px, py), "button": 1, "touch": True}))

    # Track 2-finger pinch / rotate gestures (MULTIGESTURE)
    active_coords = list(_LAST_TOUCH.values())
    if len(active_coords) >= 2 and action in (0, 1):
        (x0, y0), (x1, y1) = active_coords[0], active_coords[1]
        dist = math.hypot(x1 - x0, y1 - y0)
        angle = math.atan2(y1 - y0, x1 - x0)
        if _TWO_FINGER_ACTIVE and action == 1:
            d_pinch = dist - _PREV_PINCH_DIST
            d_rot = angle - _PREV_PINCH_ANGLE
            if d_rot > math.pi:
                d_rot -= 2.0 * math.pi
            elif d_rot < -math.pi:
                d_rot += 2.0 * math.pi
            if abs(d_pinch) > 0.002 or abs(d_rot) > 0.01:
                _event.post(_event.Event(_L.MULTIGESTURE, {
                    "pinched": float(d_pinch),
                    "rotated": float(d_rot),
                    "x": float((x0 + x1) * 0.5),
                    "y": float((y0 + y1) * 0.5),
                    "num_fingers": len(active_coords),
                }))
        _TWO_FINGER_ACTIVE = True
        _PREV_PINCH_DIST = dist
        _PREV_PINCH_ANGLE = angle
    elif len(active_coords) < 2:
        _TWO_FINGER_ACTIVE = False


def _dispatch_presses(presses, is_down):
    """Convert iOS UIPresses (external Bluetooth/iPad keyboard) into KEYDOWN/KEYUP/TEXTINPUT."""
    if presses is None:
        return
    p_list = list(presses.allObjects()) if hasattr(presses, "allObjects") else list(presses)
    for press in p_list:
        try:
            uikey = getattr(press, "key", None)
            if uikey is None:
                continue
            usage = int(getattr(uikey, "keyCode", 0))
            mods = _ios_mods_to_kmod(int(getattr(uikey, "modifierFlags", 0)))
            chars = str(getattr(uikey, "characters", "") or "")
            pg_key = _IOS_HID_KEYMAP.get(usage)
            if pg_key is None and len(chars) == 1:
                ch = chars.lower()
                if "a" <= ch <= "z" or "0" <= ch <= "9":
                    pg_key = ord(ch)
            if pg_key is None:
                continue
            _key._set_key_state(pg_key, bool(is_down), mods)
            ev_type = _L.KEYDOWN if is_down else _L.KEYUP
            _event.post(_event.Event(ev_type, {
                "key": pg_key, "mod": mods, "unicode": chars if is_down else "", "scancode": usage
            }))
            if is_down and chars and all(ord(c) >= 32 for c in chars):
                _event.post(_event.Event(_L.TEXTINPUT, {"text": chars}))
        except Exception:
            pass


def _get_or_create_touch_view_class():
    global _TOUCH_VIEW_CLS
    if _TOUCH_VIEW_CLS is not None:
        return _TOUCH_VIEW_CLS
    UIView = _ObjCClass("UIView")
    try:
        key_input_proto = _ObjCProtocol("UIKeyInput")
        proto_kw = {"protocols": [key_input_proto]}
    except Exception:
        proto_kw = {}

    class PyagIOSTouchView(UIView, **proto_kw):
        @_objc_method
        def canBecomeFirstResponder(self) -> bool:
            return True

        @_objc_method
        def hasText(self) -> bool:
            return True

        @_objc_method
        def insertText_(self, text: _objc_id) -> None:
            s = str(text) if text is not None else ""
            if s == "\n":
                _key._set_key_state(_L.K_RETURN, True, 0)
                _event.post(_event.Event(_L.KEYDOWN, {"key": _L.K_RETURN, "mod": 0, "unicode": "\r", "scancode": 0}))
                _key._set_key_state(_L.K_RETURN, False, 0)
                _event.post(_event.Event(_L.KEYUP, {"key": _L.K_RETURN, "mod": 0, "unicode": "", "scancode": 0}))
            elif s:
                _event.post(_event.Event(_L.TEXTINPUT, {"text": s}))

        @_objc_method
        def deleteBackward(self) -> None:
            _key._set_key_state(_L.K_BACKSPACE, True, 0)
            _event.post(_event.Event(_L.KEYDOWN, {"key": _L.K_BACKSPACE, "mod": 0, "unicode": "\b", "scancode": 0}))
            _key._set_key_state(_L.K_BACKSPACE, False, 0)
            _event.post(_event.Event(_L.KEYUP, {"key": _L.K_BACKSPACE, "mod": 0, "unicode": "", "scancode": 0}))

        @_objc_method
        def touchesBegan_withEvent_(self, touches: _objc_id, ev: _objc_id) -> None:
            _dispatch_touches(self, touches, 0)

        @_objc_method
        def touchesMoved_withEvent_(self, touches: _objc_id, ev: _objc_id) -> None:
            _dispatch_touches(self, touches, 1)

        @_objc_method
        def touchesEnded_withEvent_(self, touches: _objc_id, ev: _objc_id) -> None:
            _dispatch_touches(self, touches, 2)

        @_objc_method
        def touchesCancelled_withEvent_(self, touches: _objc_id, ev: _objc_id) -> None:
            _dispatch_touches(self, touches, 2)

        @_objc_method
        def pressesBegan_withEvent_(self, presses: _objc_id, ev: _objc_id) -> None:
            _dispatch_presses(presses, True)

        @_objc_method
        def pressesEnded_withEvent_(self, presses: _objc_id, ev: _objc_id) -> None:
            _dispatch_presses(presses, False)

    _TOUCH_VIEW_CLS = PyagIOSTouchView
    return _TOUCH_VIEW_CLS


def _install_ios_lifecycle_observers():
    global _LIFECYCLE_OBSERVER
    if _LIFECYCLE_OBSERVER is not None or not _HAS_RUBICON:
        return
    try:
        NSObject = _ObjCClass("NSObject")
        NSNotificationCenter = _ObjCClass("NSNotificationCenter")

        class PyagIOSLifecycleObserver(NSObject):
            @_objc_method
            def onBecomeActive_(self, notif: _objc_id) -> None:
                _key._set_focused(True)
                _event.post(_event.Event(_L.WINDOWFOCUSGAINED))
                _event.post(_event.Event(_L.ACTIVEEVENT, {"gain": 1, "state": 2}))

            @_objc_method
            def onResignActive_(self, notif: _objc_id) -> None:
                _key._set_focused(False)
                _event.post(_event.Event(_L.WINDOWFOCUSLOST))
                _event.post(_event.Event(_L.ACTIVEEVENT, {"gain": 0, "state": 2}))

            @_objc_method
            def onEnterBackground_(self, notif: _objc_id) -> None:
                _event.post(_event.Event(_L.APP_DIDENTERBACKGROUND))

            @_objc_method
            def onWillTerminate_(self, notif: _objc_id) -> None:
                _event.post(_event.Event(_L.QUIT))

        obs = PyagIOSLifecycleObserver.alloc().init()
        nc = NSNotificationCenter.defaultCenter
        from rubicon.objc import SEL
        nc.addObserver(obs, selector=SEL("onBecomeActive:"), name="UIApplicationDidBecomeActiveNotification", object=None)
        nc.addObserver(obs, selector=SEL("onResignActive:"), name="UIApplicationWillResignActiveNotification", object=None)
        nc.addObserver(obs, selector=SEL("onEnterBackground:"), name="UIApplicationDidEnterBackgroundNotification", object=None)
        nc.addObserver(obs, selector=SEL("onWillTerminate:"), name="UIApplicationWillTerminateNotification", object=None)
        _LIFECYCLE_OBSERVER = obs
    except Exception:
        pass


def bootstrap_ios():
    """Attach a VoiceOver-friendly UIKit multi-touch + keyboard view on iOS."""
    global _BOOTSTRAPPED, _VIEW, _OVERLAY_LABEL, _WINDOW
    with _LOCK:
        if _BOOTSTRAPPED:
            return _VIEW is not None
        if not is_ios_available():
            _BOOTSTRAPPED = True
            return False

    def _setup():
        global _BOOTSTRAPPED, _VIEW, _OVERLAY_LABEL, _WINDOW
        try:
            UILabel = _ObjCClass("UILabel")
            UIColor = _ObjCClass("UIColor")
            UIScreen = _ObjCClass("UIScreen")
            UIWindow = _ObjCClass("UIWindow")
            UIViewController = _ObjCClass("UIViewController")

            PyagIOSTouchView = _get_or_create_touch_view_class()

            win = _get_key_window()
            bounds = UIScreen.mainScreen.bounds
            if win is None:
                win = UIWindow.alloc().initWithFrame(bounds)
                vc = UIViewController.alloc().init()
                win.rootViewController = vc
                win.makeKeyAndVisible()
            _WINDOW = win

            view = PyagIOSTouchView.alloc().initWithFrame(bounds)
            view.multipleTouchEnabled = True
            view.userInteractionEnabled = True
            view.backgroundColor = UIColor.colorWithRed(0.06, green=0.07, blue=0.09, alpha=1.0)
            # UIAccessibilityTraitAllowsDirectInteraction (0x2000) lets VoiceOver pass gestures straight to the audio game
            try:
                view.isAccessibilityElement = True
                view.accessibilityTraits = 0x2000
            except Exception:
                pass

            lbl = UILabel.alloc().initWithFrame(_CGRect(_CGPoint(16.0, 48.0), _CGSize(max(100.0, float(bounds.size.width) - 32.0), max(100.0, float(bounds.size.height) - 96.0))))
            lbl.numberOfLines = 0
            lbl.textColor = UIColor.whiteColor
            lbl.text = ""
            view.addSubview(lbl)

            if win.rootViewController is not None:
                win.rootViewController.view = view
            else:
                win.addSubview(view)

            _VIEW = view
            _OVERLAY_LABEL = lbl
            _install_ios_lifecycle_observers()
            _BOOTSTRAPPED = True
        except Exception as exc:
            print(f"[pygame_shim:ios] Bootstrap warning: {exc}")
            _BOOTSTRAPPED = True

    _run_on_main_sync(_setup, timeout=2.0)
    return _VIEW is not None


def set_logical_size(w, h):
    global _LOGICAL_SIZE
    _LOGICAL_SIZE = (max(1, int(w)), max(1, int(h)))


def set_title(title):
    return None


def set_overlay_text(text, is_error=False):
    if not is_ios_available() or _OVERLAY_LABEL is None:
        return
    def _upd():
        try:
            UIColor = _ObjCClass("UIColor")
            _OVERLAY_LABEL.text = str(text or "")
            _OVERLAY_LABEL.textColor = UIColor.redColor if is_error else UIColor.whiteColor
            if _VIEW is not None:
                # Allow VoiceOver to read error text when an error overlay is shown
                _VIEW.isAccessibilityElement = not bool(is_error)
        except Exception:
            pass
    _run_on_main(_upd)


def show_keyboard():
    if not is_ios_available() or _VIEW is None:
        return
    _run_on_main(lambda: _VIEW.becomeFirstResponder())


def hide_keyboard():
    if not is_ios_available() or _VIEW is None:
        return
    _run_on_main(lambda: _VIEW.resignFirstResponder())


def set_clipboard(text):
    if not is_ios_available():
        return False
    ok = [False]

    def _do():
        try:
            UIPasteboard = _ObjCClass("UIPasteboard")
            UIPasteboard.generalPasteboard.string = str(text or "")
            ok[0] = True
        except Exception:
            pass

    _run_on_main_sync(_do, timeout=1.0)
    return ok[0]


def get_clipboard():
    if not is_ios_available():
        return ""
    res = [""]

    def _do():
        try:
            UIPasteboard = _ObjCClass("UIPasteboard")
            val = UIPasteboard.generalPasteboard.string
            if val is not None:
                res[0] = str(val)
        except Exception:
            pass

    _run_on_main_sync(_do, timeout=1.0)
    return res[0]


def show_error_dialog(title, message):
    """Show native iOS UIAlertController with Copy and Close buttons."""
    if not is_ios_available():
        return False
    safe_title = str(title or "Error")
    safe_msg = str(message or "")
    set_overlay_text(f"{safe_title}\n{safe_msg}", is_error=True)
    shown = [False]

    def _present():
        try:
            UIAlertController = _ObjCClass("UIAlertController")
            UIAlertAction = _ObjCClass("UIAlertAction")

            vc = _get_top_vc()
            if vc is None:
                return
            alert = UIAlertController.alertControllerWithTitle(safe_title, message=safe_msg[:3000], preferredStyle=1)

            @_Block
            def _on_copy(action: _objc_id) -> None:
                set_clipboard(safe_msg)
                for b in (_on_copy, _on_close):
                    try:
                        _ACTIVE_BLOCKS.remove(b)
                    except ValueError:
                        pass

            @_Block
            def _on_close(action: _objc_id) -> None:
                for b in (_on_copy, _on_close):
                    try:
                        _ACTIVE_BLOCKS.remove(b)
                    except ValueError:
                        pass

            _ACTIVE_BLOCKS.extend((_on_copy, _on_close))
            alert.addAction(UIAlertAction.actionWithTitle("Copy", style=0, handler=_on_copy))
            alert.addAction(UIAlertAction.actionWithTitle("Close", style=1, handler=_on_close))
            vc.presentViewController(alert, animated=True, completion=None)
            shown[0] = True
        except Exception:
            pass

    _run_on_main_sync(_present, timeout=2.0)
    return shown[0]


def close_app():
    return False
