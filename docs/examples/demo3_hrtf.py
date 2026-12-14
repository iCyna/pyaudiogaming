# -*- coding: utf-8 -*-
"""Demo 3 (Advanced): Steam Audio Binaural HRTF, Acoustic Brick Wall Occlusion & Live Room FX.

Put on headphones and run:
    python demo3_hrtf.py

Controls:
    Arrow Keys : Walk relative to your facing direction
    Q / E      : Turn head 45 degrees left / right (360° binaural HRTF)
    D          : Open / close brick acoustic wall (real-time Steam Audio occlusion)
    R          : Cycle live room FX presets (Dry / Hall / Cave / Underwater / Echo)
    C          : Announce facing angle and wall state
    Escape     : Quit
"""
import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.abspath(os.path.join(_HERE, "..", "..", ".."))
if _REPO_ROOT not in sys.path and os.path.isdir(os.path.join(_REPO_ROOT, "pyaudiogaming")):
    sys.path.insert(0, _REPO_ROOT)

from pyaudiogaming.window import Window
from pyaudiogaming.timer import Timer
from pyaudiogaming.sound_pool import (
    output,
    sound,
    add_hrtf_env_box,
    clear_hrtf_env_boxes,
    set_hrtf_auto_raycast,
    set_hrtf_distance_model,
    update_hrtf_listener,
)
from pyaudiogaming.sound_modules import pybass_hrtf

WALL_Y = 4.0
FX_PRESETS = [
    ("Dry (No FX)", None),
    ("Steam Hall", "steam_hall"),
    ("Steam Cave", "steam_cave"),
    ("Underwater", "underwater"),
    ("Multi-Tap Echo", "echo4_multitap"),
]


def asset(name):
    for base in (_HERE, os.getcwd()):
        path = os.path.join(base, "assets", name)
        if os.path.exists(path):
            return path
    return os.path.join("assets", name)


def play_spatial(name, px, py, sx, sy, yaw):
    snd = sound()
    snd.load(asset(name), mono=True, ThreeD=True)
    snd.set3d(px, py, 0.0, sx, sy, 0.0, rotation=yaw)
    snd.play()
    return snd


def main():
    output(ThreeD=True)
    wnd = Window()
    wnd.init(800, 600, "PyAudioGaming — Demo 3: Steam Audio HRTF Lab")

    px, py, yaw = 0.0, 0.0, 0.0
    clock_x, clock_y = 2.0, 7.0
    fire_x, fire_y = -4.0, 6.0
    wall_closed = True
    fx_idx = 0
    step_alt = False
    step_timer = Timer()
    sfx_pool = []

    set_hrtf_distance_model(min_dist=1.0, max_dist=35.0, rolloff=0.14, blend_step=0.25)
    set_hrtf_auto_raycast(True)

    def sync_wall():
        clear_hrtf_env_boxes()
        if wall_closed:
            add_hrtf_env_box(pybass_hrtf.BASS_HRTF_MAT_BRICK, -10.0, 10.0, WALL_Y - 0.5, WALL_Y + 0.5, -3.0, 5.0)

    sync_wall()

    clock_snd = sound()
    clock_snd.stream(asset("clock.ogg"), mono=True, ThreeD=True)
    clock_snd.set_hrtf_source_radius(0.8)
    clock_snd.play_looped()

    fire_snd = sound()
    fire_snd.stream(asset("firelow.ogg"), mono=True, ThreeD=True)
    fire_snd.set_hrtf_source_radius(1.2)
    fire_snd.volume = -6.0
    fire_snd.play_looped()

    def sync_audio():
        update_hrtf_listener(px, py, 0.0, yaw=yaw)
        clock_snd.set3d(px, py, 0.0, clock_x, clock_y, 0.0, rotation=yaw)
        fire_snd.set3d(px, py, 0.0, fire_x, fire_y, 0.0, rotation=yaw)

    sync_audio()
    wnd.say(
        "Steam Audio HRTF Lab. Press D to open or close the brick wall, "
        "Q and E to rotate 360 degrees, R to switch room FX, arrows to walk, Escape to quit."
    )

    try:
        while True:
            wnd.frameUpdate()
            if wnd.keyPressed("esc"):
                break

            if wnd.keyPressed("q"):
                yaw = (yaw - 45.0) % 360.0
                sync_audio()
                wnd.say(f"Facing {int(yaw)} degrees")
            elif wnd.keyPressed("e"):
                yaw = (yaw + 45.0) % 360.0
                sync_audio()
                wnd.say(f"Facing {int(yaw)} degrees")

            if wnd.keyPressed("d"):
                wall_closed = not wall_closed
                sync_wall()
                sync_audio()
                sfx_pool.append(play_spatial("door_close.ogg" if wall_closed else "door_open.ogg", px, py, px, WALL_Y, yaw))
                wnd.say("Brick wall closed. Occlusion active." if wall_closed else "Brick wall open.")

            if wnd.keyPressed("r"):
                fx_idx = (fx_idx + 1) % len(FX_PRESETS)
                label, preset = FX_PRESETS[fx_idx]
                for snd in (clock_snd, fire_snd):
                    snd.remove_all_fx()
                    if preset:
                        snd.setfx(preset)
                wnd.say(f"Room FX: {label}")

            if wnd.keyPressed("c"):
                wnd.say(f"Pos {px:.0f}, {py:.0f}. Facing {int(yaw)} degrees. Wall {'closed' if wall_closed else 'open'}.")

            fwd = (1 if wnd.keyPressing("up") else 0) - (1 if wnd.keyPressing("down") else 0)
            side = (1 if wnd.keyPressing("right") else 0) - (1 if wnd.keyPressing("left") else 0)
            if (fwd or side) and step_timer.elapsed >= 230:
                step_timer.restart()
                rad = math.radians(yaw)
                nx = px + (fwd * math.sin(rad) + side * math.cos(rad))
                ny = py + (fwd * math.cos(rad) - side * math.sin(rad))
                blocked = wall_closed and ((py < WALL_Y <= ny) or (py > WALL_Y >= ny))
                if blocked or not (-10.0 <= nx <= 10.0 and -10.0 <= ny <= 10.0):
                    sfx_pool.append(play_spatial("wall_bump.ogg", px, py, nx, ny, yaw))
                    if blocked:
                        wnd.say("Brick wall! Press D to open.")
                else:
                    px, py = nx, ny
                    step_alt = not step_alt
                    sfx_pool.append(play_spatial("step1.ogg" if step_alt else "step2.ogg", px, py, px, py, yaw))
                    sync_audio()

            if len(sfx_pool) > 10:
                sfx_pool = [snd for snd in sfx_pool if snd.playing]
    finally:
        clock_snd.close()
        fire_snd.close()
        clear_hrtf_env_boxes()


if __name__ == "__main__":
    main()
