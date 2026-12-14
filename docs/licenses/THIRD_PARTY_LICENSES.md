# PyAudioGaming — Third-Party Licenses & Compliance Guide

This document inventories every third-party native library, Python dependency, and optional developer tool used by **PyAudioGaming**, along with its license and practical compliance obligations for developers shipping **free** or **commercial** applications.

> **Disclaimer:** This guide is provided for informational convenience and does not constitute formal legal advice. Always review the original license texts in [`texts/`](texts/) and consult qualified legal counsel if you have specific commercial or distribution questions.

---

## 1. Quick Developer Checklist Before Shipping

### Shipping a Free / Non-Commercial Application
- [ ] Copy [`NOTICE.txt`](NOTICE.txt) into your application's distribution folder (and/or display its contents in your About/Credits screen).
- [ ] Keep `texts/APACHE-2.0.txt`, `texts/FTL.txt`, and `texts/LGPL-2.1.txt` alongside `NOTICE.txt` (or inside a `licenses/` folder in your build).
- [ ] Keep `nvdaControllerClient32.dll` / `nvdaControllerClient64.dll` as separate dynamically linked DLL files (do not statically link them).
- [ ] Credit **Un4seen Developments** for BASS if you bundle any BASS libraries.

### Shipping a Commercial / Monetized Application
Complete everything in the free checklist **plus**:
- [ ] **BASS License (MANDATORY if using BASS):** Purchase the appropriate commercial BASS license (Shareware / Single Commercial / Unlimited Commercial) from [un4seen.com](https://www.un4seen.com/bass.html#license) covering each platform you ship on (Windows, macOS, Linux, Android, iOS).
- [ ] **FreeType Credit (if bundling `SDL2_ttf`):** Include the FreeType Project credit line in your documentation or About screen (already included in [`NOTICE.txt`](NOTICE.txt)).
- [ ] **Optional `PySide6` (Linux/macOS GUI only):** If you opt into `requirements-gui.txt` and ship `PySide6`, dynamically link it and include `texts/LGPL-3.0.txt` (or obtain a Qt Commercial License). If you use the default SDL2 shim / `vb.py`, `PySide6` is **not** used.
- [ ] **Never bundle dev-only tools:** Do **not** ship `pymobiledevice3` (GPL-3.0), `adb`, `ios.exe`, or `rcodesign.exe` inside your end-user game package.

---

## 2. Native C/C++ Libraries (`pyaudiogaming/lib/`)

| Library / Files | Platforms | Author / Upstream | License | Commercial Use | Key Obligation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **BASS Audio Library & Add-ons**<br>`bass`, `bass_fx`, `bassenc*`, `bassflac`, `bassopus`, `bassmidi`, `bassmix`, `bassloud`, `basswasapi`, `basswma`, `bass_aac`, `bass_alac`, `bass_mpc`, `bass_ssl`, `bass_vst`, `tags` | Win, Linux, macOS, Android, iOS | Un4seen Developments (Ian Luck) & add-on authors | **Proprietary / Freeware (Non-Commercial)** | **Paid license required** | Free for non-commercial use. Commercial/monetized apps must buy a BASS license. See [`texts/BASS-LICENSE-NOTES.txt`](texts/BASS-LICENSE-NOTES.txt). |
| **Steam Audio**<br>`phonon.dll`, `libphonon.so`, `libphonon.dylib`, `libphonon.a` | Win, Linux, macOS, Android, iOS | Valve Corporation | **Apache-2.0** | Free | Preserve copyright notice and include [`texts/APACHE-2.0.txt`](texts/APACHE-2.0.txt). |
| **SDL2**<br>`SDL2.dll`, `libSDL2-2.0.so.0`, `SDL2` (macOS) | Win, Linux, macOS | Sam Lantinga & SDL Contributors | **Zlib** | Free | Permissive. Include [`texts/ZLIB.txt`](texts/ZLIB.txt) for source/notice completeness. |
| **SDL2_ttf** *(embeds FreeType & HarfBuzz)*<br>`SDL2_ttf.dll`, `libSDL2_ttf.so`, `libSDL2_ttf.dylib` | Win, Linux, macOS | Sam Lantinga / FreeType Project / HarfBuzz | **Zlib** + **FTL** + **MIT** | Free | Include FreeType credit line (`Portions of this software are copyright © The FreeType Project (www.freetype.org). All rights reserved.`) and [`texts/FTL.txt`](texts/FTL.txt). |
| **SDL2_gfx**<br>`SDL2_gfx.dll`, `libSDL2_gfx.so`, `libSDL2_gfx.dylib` | Win, Linux, macOS | Andreas Schiffler | **Zlib** | Free | Permissive. See [`texts/ZLIB.txt`](texts/ZLIB.txt). |
| **NVDA Controller Client**<br>`nvdaControllerClient32.dll`, `nvdaControllerClient64.dll` | Windows | NV Access Limited | **LGPL-2.1** | Free (dynamic link) | Must remain dynamically linked (replaceable DLL) and include [`texts/LGPL-2.1.txt`](texts/LGPL-2.1.txt). |
| **System Access API**<br>`SAAPI32.dll`, `SAAPI64.dll` | Windows | Serotek / Pneuma Solutions | **Proprietary Redistributable** | Allowed (interoperability) | Client bridge DLL for System Access screen reader. See [`texts/SCREENREADER-SDKS.txt`](texts/SCREENREADER-SDKS.txt). |
| **Dolphin ScreenReader API**<br>`dolapi.dll` | Windows | Dolphin Computer Access | **Proprietary Redistributable** | Allowed (interoperability) | Client bridge DLL for Dolphin SuperNova / Hal. See [`texts/SCREENREADER-SDKS.txt`](texts/SCREENREADER-SDKS.txt). |
| **PC-Talker API**<br>`PCTKUSR.dll`, `PCTKUSR64.dll` | Windows | Kochi System Development | **Proprietary Redistributable** | Allowed (interoperability) | Client bridge DLL for PC-Talker. See [`texts/SCREENREADER-SDKS.txt`](texts/SCREENREADER-SDKS.txt). |
| **Zhengdu (ZDSR) API**<br>`ZDSRAPI.dll`, `ZDSRAPI_x64.dll` | Windows | Zhengdu Technology (争渡) | **Proprietary Redistributable** | Allowed (interoperability) | Client bridge DLL for Zhengdu screen reader. See [`texts/SCREENREADER-SDKS.txt`](texts/SCREENREADER-SDKS.txt). |

> **Note on `bass_hrtf` (`pyaudiogaming/include/bass_hrtf.c`):** `bass_hrtf` is PyAudioGaming's own native bridge module connecting BASS DSP streams to Steam Audio (`phonon`).

---

## 3. Python Runtime Dependencies

### Core Runtime (`requirements.txt`)
| Package | Platforms | License | Commercial Use | License Text |
| :--- | :--- | :--- | :--- | :--- |
| **pycryptodome** | All | BSD-2-Clause & Public Domain | Free | [`texts/BSD-2-CLAUSE.txt`](texts/BSD-2-CLAUSE.txt) |
| **polib** | All | MIT | Free | [`texts/MIT.txt`](texts/MIT.txt) |
| **pywin32** | Windows | PSF-2.0 | Free | [`texts/PSF-2.0.txt`](texts/PSF-2.0.txt) |
| **appscript** | macOS | Public Domain | Free | — |
| **rubicon-objc** | iOS | BSD-3-Clause | Free | [`texts/BSD-3-CLAUSE.txt`](texts/BSD-3-CLAUSE.txt) |
| **plyer** | Android, iOS | MIT | Free | [`texts/MIT.txt`](texts/MIT.txt) |

### Optional Native GUI (`requirements-gui.txt`)
*Not required when using PyAudioGaming's built-in SDL2 shim or `vb.py`.*

| Package | Platforms | License | Commercial Use | License Text |
| :--- | :--- | :--- | :--- | :--- |
| **wxPython** | Windows | wxWindows Library License v3.1 (LGPL-2.0 + binary exception) | Free | [`texts/WXWINDOWS-3.1.txt`](texts/WXWINDOWS-3.1.txt) |
| **PySide6** | Linux, macOS | LGPL-3.0 (or Qt Commercial) | Free (dynamic link) | [`texts/LGPL-3.0.txt`](texts/LGPL-3.0.txt) |

---

## 4. Build-Time & Developer Debug Tools (Not Shipped in End-User Games)

These tools run **only on the developer's machine** during compilation, packaging, or USB device debugging. They are **not** bundled into end-user applications (except PyInstaller's bootloader, which carries an explicit commercial exception).

| Tool | Purpose | License | Notes |
| :--- | :--- | :--- | :--- |
| **Cython** | Compiles Python modules to C/C++ extensions | Apache-2.0 | Generated C output imposes no copyleft restriction on your code. |
| **PyInstaller** | Bundles Python runtime into standalone executables | GPL-2.0 + Bootloader Exception | Explicit exception permits distributing commercial / closed-source executables. |
| **Android Platform-Tools (`adb`)** | Android USB debugging & deployment | Apache-2.0 | Dev machine only. |
| **go-ios (`ios.exe`)** | Portable iOS USB device utility | MIT | Dev machine only. |
| **apple-codesign (`rcodesign.exe`)** | Portable iOS `.app`/`.ipa` code signing | MPL-2.0 | Dev machine only. |
| **pymobiledevice3** | iOS USB install, syslog, crash logs, AFC | GPL-3.0 | **Dev machine only — never bundle inside your distributed application.** |

---

## 5. Directory Layout

```text
pyaudiogaming/include/licenses/
├── THIRD_PARTY_LICENSES.md   # This compliance guide
├── NOTICE.txt                # Ready-to-ship attribution file for end-user builds
└── texts/
    ├── APACHE-2.0.txt        # Steam Audio, Cython, adb
    ├── BASS-LICENSE-NOTES.txt# Un4seen BASS commercial/non-commercial terms
    ├── BSD-2-CLAUSE.txt      # pycryptodome
    ├── BSD-3-CLAUSE.txt      # rubicon-objc
    ├── FTL.txt               # FreeType (embedded in SDL2_ttf)
    ├── LGPL-2.1.txt          # NVDA Controller Client
    ├── LGPL-3.0.txt          # PySide6 (optional)
    ├── MIT.txt               # HarfBuzz, polib, plyer, go-ios
    ├── PSF-2.0.txt           # pywin32
    ├── SCREENREADER-SDKS.txt # SAAPI, Dolphin, PC-Talker, ZDSR notes
    ├── WXWINDOWS-3.1.txt     # wxPython (optional)
    └── ZLIB.txt              # SDL2, SDL2_ttf, SDL2_gfx
```
