# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# PyAudioGaming package entry point (audio, speech, input, and UI toolkit).
# Supports Windows, Linux, macOS, Android, and iOS.

import importlib
import os
import sys


def _install_pygame_shim():
	"""Register lightweight cross-platform pygame_shim (SDL2 desktop / native mobile) as sys.modules['pygame'].
	Set PYAG_BACKEND=pygame to opt out and use upstream pygame instead."""
	if "pygame" in sys.modules:
		return
	if os.environ.get("PYAG_BACKEND", "shim").strip().lower() == "pygame":
		return
	try:
		shim = importlib.import_module(".pygame_shim", __name__)
	except Exception:
		return
	sys.modules["pygame"] = shim
	for sub in (
		"locals", "display", "event", "time", "key", "draw",
		"font", "scrap", "mouse", "joystick", "surface", "rect",
	):
		mod = getattr(shim, sub, None)
		if mod is not None:
			sys.modules["pygame." + sub] = mod


_install_pygame_shim()

_LAZY_SUBMODULES = ("g2access", "sound_modules", "sound_pool", "speech", "window", "vb", "menu", "utils", "system")


def __getattr__(name):
	if name in _LAZY_SUBMODULES:
		mod = importlib.import_module("." + name, __name__)
		globals()[name] = mod
		return mod
	raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
