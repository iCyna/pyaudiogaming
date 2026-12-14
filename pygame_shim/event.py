# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Thread-safe pygame.event queue shim.
# Supports Windows, Linux, macOS, Android, and iOS.

from collections import deque
import threading

from . import _sdl2_bridge

_LOCK = threading.Lock()
_COND = threading.Condition(_LOCK)
_QUEUE = deque()
_NEXT_CUSTOM_TYPE = 32867
_GRAB = False


class Event:
    def __init__(self, event_type, dict_obj=None, **kwargs):
        self.type = int(event_type)
        data = {}
        if isinstance(dict_obj, dict):
            data.update(dict_obj)
        data.update(kwargs)
        for k, v in data.items():
            setattr(self, k, v)
        self.__dict__["_attrs"] = data

    @property
    def dict(self):
        return dict(self.__dict__.get("_attrs", {}))

    def __eq__(self, other):
        if not isinstance(other, Event):
            return NotImplemented
        return self.type == other.type and self.dict == other.dict

    def __repr__(self):
        return f"<Event({self.type} {self.dict})>"


def _enqueue_native(ev):
    if ev is None:
        return
    with _COND:
        _QUEUE.append(ev)
        _COND.notify_all()


def _pump_native():
    if _sdl2_bridge.is_video_init():
        _sdl2_bridge.pump_events()


def post(ev):
    if ev is None:
        return False
    with _COND:
        _QUEUE.append(ev)
        _COND.notify_all()
    return True


def get(eventtype=None):
    _pump_native()
    with _LOCK:
        if eventtype is None:
            items = list(_QUEUE)
            _QUEUE.clear()
            return items
        types = {eventtype} if isinstance(eventtype, int) else set(eventtype)
        matched = []
        kept = deque()
        for ev in _QUEUE:
            if ev.type in types:
                matched.append(ev)
            else:
                kept.append(ev)
        _QUEUE.clear()
        _QUEUE.extend(kept)
        return matched


def poll():
    _pump_native()
    with _LOCK:
        if _QUEUE:
            return _QUEUE.popleft()
    from . import locals as _L
    return Event(_L.NOEVENT)


def peek(eventtype=None):
    _pump_native()
    with _LOCK:
        if eventtype is None:
            return bool(_QUEUE)
        types = {eventtype} if isinstance(eventtype, int) else set(eventtype)
        return any(ev.type in types for ev in _QUEUE)


def clear(eventtype=None):
    _pump_native()
    with _LOCK:
        if eventtype is None:
            _QUEUE.clear()
            return
        types = {eventtype} if isinstance(eventtype, int) else set(eventtype)
        kept = deque(ev for ev in _QUEUE if ev.type not in types)
        _QUEUE.clear()
        _QUEUE.extend(kept)


def wait(timeout=0):
    _pump_native()
    ms = int(timeout or 0)
    with _COND:
        if not _QUEUE:
            if ms > 0:
                _COND.wait(timeout=ms / 1000.0)
            else:
                _COND.wait(timeout=0.016 if _sdl2_bridge.is_video_init() else None)
        if _QUEUE:
            return _QUEUE.popleft()
    if _sdl2_bridge.is_video_init():
        _pump_native()
        with _LOCK:
            if _QUEUE:
                return _QUEUE.popleft()
    from . import locals as _L
    return Event(_L.NOEVENT)


def custom_type():
    global _NEXT_CUSTOM_TYPE
    with _LOCK:
        t = _NEXT_CUSTOM_TYPE
        _NEXT_CUSTOM_TYPE += 1
        return t


def pump():
    _pump_native()
    return None


def set_grab(grab):
    global _GRAB
    _GRAB = bool(grab)
    if _sdl2_bridge.is_video_init():
        _sdl2_bridge.set_grab(_GRAB)


def get_grab():
    if _sdl2_bridge.is_video_init():
        return _sdl2_bridge.get_grab()
    return _GRAB
