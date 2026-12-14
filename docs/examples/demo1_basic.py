# -*- coding: utf-8 -*-
"""Demo 1 (Basic): Window + Screen Reader + Audio Menu in ~30 lines.

Run:
    python demo1_basic.py
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.abspath(os.path.join(_HERE, "..", "..", ".."))
if _REPO_ROOT not in sys.path and os.path.isdir(os.path.join(_REPO_ROOT, "pyaudiogaming")):
    sys.path.insert(0, _REPO_ROOT)

from pyaudiogaming.window import Window
from pyaudiogaming.menu import menu
from pyaudiogaming.sound_pool import output, sound


def asset(name):
    for base in (_HERE, os.getcwd()):
        path = os.path.join(base, "assets", name)
        if os.path.exists(path):
            return path
    return os.path.join("assets", name)


def main():
    output()
    wnd = Window()
    wnd.init(800, 600, "PyAudioGaming — Demo 1: Basic")

    bell = sound()
    bell.load(asset("bell.ogg"))

    m = menu()
    m.init(
        wnd,
        ttl="Basic Audio Menu",
        items=["Ring Bell&R", "Say Hello&H", "Exit&E"],
        cursorSound=asset("ui_click.ogg"),
        enterSound=asset("ui_select.ogg"),
        keyRead=True,
        readNP=True,
    )
    m.open()

    while True:
        wnd.frameUpdate()
        choice = m.frameUpdate()
        if choice == 0:
            bell.play()
            wnd.say("Ding!")
        elif choice == 1:
            wnd.say("Welcome to PyAudioGaming! Zero setup, instant SDL2 window and speech.")
        elif choice in (2, -1):
            break

    bell.close()


if __name__ == "__main__":
    main()
