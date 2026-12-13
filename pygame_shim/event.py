# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Thread-safe pygame.event queue shim.
# Supports Android and iOS.

from collections import deque
import threading

_LOCK = threading.Lock()
_COND = threading.Condition(_LOCK)
_QUEUE = deque()
_NEXT_CUSTOM_TYPE = 32867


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


def post(ev):
    if ev is None:
        return False
    with _COND:
        _QUEUE.append(ev)
        _COND.notify_all()
    return True


def get(eventtype=None):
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
    with _LOCK:
        if _QUEUE:
            return _QUEUE.popleft()
    from . import locals as _L
    return Event(_L.NOEVENT)


def peek(eventtype=None):
    with _LOCK:
        if eventtype is None:
            return bool(_QUEUE)
        types = {eventtype} if isinstance(eventtype, int) else set(eventtype)
        return any(ev.type in types for ev in _QUEUE)


def clear(eventtype=None):
    with _LOCK:
        if eventtype is None:
            _QUEUE.clear()
            return
        types = {eventtype} if isinstance(eventtype, int) else set(eventtype)
        kept = deque(ev for ev in _QUEUE if ev.type not in types)
        _QUEUE.clear()
        _QUEUE.extend(kept)


def wait(timeout=0):
    ms = int(timeout or 0)
    with _COND:
        if not _QUEUE:
            if ms > 0:
                _COND.wait(timeout=ms / 1000.0)
            else:
                _COND.wait()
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
    return None
