# PyAudioGaming — From Zero to 3D HRTF Game & 5-OS Build in 60 Seconds

**Write once in Python. Ship native builds for Windows, Linux, macOS, Android, and iOS — with instant SDL2 startup, BASS + Steam Audio 3D HRTF, and built-in screen reader support.**

---

## 1. Try the 3-Level Progressive Demos

Put on headphones and run them in order from `pyaudiogaming/docs/examples/`:

| Level | File | Run Command | What You Experience |
| :--- | :--- | :--- | :--- |
| **1. Basic** (~35 lines) | [`demo1_basic.py`](examples/demo1_basic.py) | `python demo1_basic.py` | Instant SDL2 window, screen reader speech, accessible audio menu with click/select sounds & bell SFX — zero boilerplate. |
| **2. Game** (~85 lines) | [`demo2_game.py`](examples/demo2_game.py) | `python demo2_game.py` | Full playable 3D Audio Hunt (walk with arrow keys, footsteps, wall bump, 3D clock via simple `set3d()`, Space to catch & score) — **no manual HRTF math required**. |
| **3. Advanced** (~130 lines) | [`demo3_hrtf.py`](examples/demo3_hrtf.py) | `python demo3_hrtf.py` | **Steam Audio Binaural HRTF Lab**: 360° head rotation (`Q/E`), live brick-wall acoustic occlusion (`D`), campfire + clock 3D sources, and real-time room FX (`R`: Dry / Hall / Cave / Underwater / Echo). |

> **Need specific API recipes?** Check `01_hello_audio_game.py` through `12_notify_app_link_timer.py` in `docs/examples/` for input mapping, haptics, `vb.form`, 3D slides, FX presets, recording/encoding, MIDI/VST, encrypted `.spak` archives, and timers.

---

## 2. Build a Standalone App in 1 Command

[`examples/build.txt`](examples/build.txt) is pre-configured for `demo2_game.py` (swap `project =` to `demo1_basic` or `demo3_hrtf` anytime).

```bash
cd pyaudiogaming/docs/examples
python -m pyaudiogaming.compile build.txt
```

### Target Any or All 5 Operating Systems from Windows
Edit one line in `build.txt` — no Gradle, Android SDK/NDK, or Xcode required:

```ini
platform = [windows, android, linux, macos, ios]
```

| Platform | Default Arch | Output Artifact | Highlights |
| :--- | :--- | :--- | :--- |
| **Windows** | `x64` (`x86`) | `demo.exe` + runtime DLLs | Cython + MSVC `/Od /MP`, `G2PZ` compression, `G2SG` HMAC-signed payload, native SDL2 shim |
| **Android** | `arm64-v8a` (`x86_64`) | Signed `.apk` | Ready to install directly via USB (`adb install`) |
| **Linux** | `x64` (`arm64`, `armhf`) | `.tar.gz` + `run.sh` | Auto-trimmed `.so` libraries via SmartLibs |
| **macOS** | `arm64` (`x64`) | `.zip` (`.app` bundle) | Auto-trimmed `.dylib` + SDL2 framework |
| **iOS** | `arm64` (`simulator`) | Unsigned `.ipa` | Sign & sideload via `dist/bin/ios_debug_panel.bat` (`rcodesign` + `pymobiledevice3`) or Sideloadly/Xcode |

### Useful CLI Commands
```bash
# Generate a fresh build.txt template
python -m pyaudiogaming.compile create build.txt

# Launch interactive build wizard
python -m pyaudiogaming.compile make
```

---

## 3. Fast Mobile USB Testing (Windows)

* **Android:** Run `dist/bin/debug_panel.bat` (portable `adb`) to install `.apk`, stream `logcat`, and pull crash logs.
* **iOS (iOS 17/18+ without a Mac):** Install **Apple Devices** (Microsoft Store) once for the USB driver, then run `dist/bin/ios_debug_panel.bat` to sign `.ipa` (`rcodesign.exe`), install over USB, and view live `syslog` / crash logs (`pymobiledevice3` + `ios.exe`).

---

## 4. Shipping Safely (Licensing)

Before releasing a free or commercial game, review [`pyaudiogaming/include/licenses/THIRD_PARTY_LICENSES.md`](../include/licenses/THIRD_PARTY_LICENSES.md) and include [`NOTICE.txt`](../include/licenses/NOTICE.txt) in your build folder.
* **Steam Audio, SDL2, SDL2_ttf, SDL2_gfx, NVDA Client, Python core deps:** Commercial-friendly (Apache-2.0 / zlib / FTL / LGPL-2.1 dynamic link / MIT / BSD).
* **BASS Audio Library:** Free for non-commercial use; requires a commercial license from [un4seen.com](https://www.un4seen.com/bass.html#license) for paid/monetized releases.
