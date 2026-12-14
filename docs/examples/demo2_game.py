# -*- coding: utf-8 -*-
"""Demo 2 (Intermediate): Playable 3D Audio Hunt — NO manual HRTF math needed!

Run:
    python demo2_game.py

Controls:
    Arrow Keys : Walk around the room (footsteps + wall bump)
    Space      : Catch the ticking clock when close (+1 score)
    C          : Announce your position and score
    Escape     : Quit
"""
import math
import os
import random
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.abspath(os.path.join(_HERE, "..", "..", ".."))
if _REPO_ROOT not in sys.path and os.path.isdir(os.path.join(_REPO_ROOT, "pyaudiogaming")):
    sys.path.insert(0, _REPO_ROOT)

from pyaudiogaming.window import Window
from pyaudiogaming.timer import Timer
from pyaudiogaming.sound_pool import output, sound


def asset(name):
    for base in (_HERE, os.getcwd()):
        path = os.path.join(base, "assets", name)
        if os.path.exists(path):
            return path
    return os.path.join("assets", name)


def play_sfx(name):
    snd = sound()
    snd.load(asset(name))
    snd.play()
    return snd


def new_target(px, py):
    for attempt in range(20):
        tx, ty = random.randint(-8, 8), random.randint(-8, 8)
        if math.hypot(tx - px, ty - py) >= 4:
            return tx, ty
    return 5, 5


def main():
    output(ThreeD=True)
    wnd = Window()
    wnd.init(800, 600, "PyAudioGaming — Demo 2: 3D Audio Hunt")

    px, py = 0, 0
    tx, ty = new_target(px, py)
    score = 0
    step_alt = False
    step_timer = Timer()
    sfx_pool = []

    clock_snd = sound()
    clock_snd.stream(asset("clock.ogg"), mono=True, ThreeD=True)
    clock_snd.set3d(px, py, 0, tx, ty, 0)
    clock_snd.play_looped()

    wnd.say("3D Audio Hunt! Follow the ticking clock with arrow keys. Press Space to catch, C for status, Escape to quit.")

    try:
        while True:
            wnd.frameUpdate()
            if wnd.keyPressed("esc"):
                break

            if wnd.keyPressed("c"):
                dist = math.hypot(tx - px, ty - py)
                wnd.say(f"Position {px}, {py}. Clock is {dist:.1f} meters away. Score {score}.")

            if wnd.keyPressed("space"):
                dist = math.hypot(tx - px, ty - py)
                if dist <= 2.2:
                    score += 1
                    sfx_pool.append(play_sfx("bell.ogg"))
                    tx, ty = new_target(px, py)
                    clock_snd.set3d(px, py, 0, tx, ty, 0)
                    wnd.say(f"Caught! Score {score}. Find the next clock.")
                else:
                    wnd.say(f"Too far, {dist:.1f} meters away.")

            dx = (1 if wnd.keyPressing("right") else 0) - (1 if wnd.keyPressing("left") else 0)
            dy = (1 if wnd.keyPressing("up") else 0) - (1 if wnd.keyPressing("down") else 0)
            if (dx or dy) and step_timer.elapsed >= 220:
                step_timer.restart()
                nx, ny = px + dx, py + dy
                if -10 <= nx <= 10 and -10 <= ny <= 10:
                    px, py = nx, ny
                    step_alt = not step_alt
                    sfx_pool.append(play_sfx("step1.ogg" if step_alt else "step2.ogg"))
                    clock_snd.set3d(px, py, 0, tx, ty, 0)
                else:
                    sfx_pool.append(play_sfx("wall_bump.ogg"))

            if len(sfx_pool) > 10:
                sfx_pool = [snd for snd in sfx_pool if snd.playing]
    finally:
        clock_snd.close()


if __name__ == "__main__":
    main()
