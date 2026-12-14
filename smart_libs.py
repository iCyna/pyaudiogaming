# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Smart Follow Libs: AST + asset dependency analyzer for pyaudiogaming native libraries.
# Automatically selects only the native DLL/SO/DYLIB files required by a user's project.

import ast
import os
import struct
import zipfile
from pathlib import Path

EXCLUDE_SCAN_DIRS = {
	"__pycache__", "android", "build", "dist", "venv", ".venv", "env",
	".git", ".idea", ".vscode", "logs", "pyaudiogaming", "server",
	"lib", "include", "scripts", "tests", "tools", "res", "share",
}

EXCLUDE_SCAN_FILES = {
	"compile.py", "compile_2.py", "builder.py", "android_build.py",
	"setup.py", "buildapp.py", "buildtranslation.py", "@build.py",
}

# Mapping: feature -> logical library stems (without lib prefix or OS extension)
FEATURE_TO_AUDIO_STEMS = {
	"audio_core": ("bass",),
	"audio_mixer": ("bassmix",),
	"audio_fx": ("bass_fx",),
	"audio_hrtf": ("bass_hrtf", "phonon"),
	"audio_encode": ("bassenc", "bassenc_mp3", "bassenc_ogg", "bassenc_opus", "bassenc_flac"),
	"audio_midi": ("bassmidi",),
	"audio_vst": ("bass_vst",),
	"audio_loud": ("bassloud",),
	"audio_tags": ("tags",),
	"audio_wasapi": ("basswasapi",),
	"audio_ssl": ("bass_ssl",),
	"window_sdl2": ("SDL2", "SDL2_ttf", "SDL2_gfx"),
	"codec_flac": ("bassflac",),
	"codec_opus": ("bassopus",),
	"codec_aac": ("bass_aac",),
	"codec_alac": ("bass_alac",),
	"codec_wma": ("basswma",),
	"codec_mpc": ("bass_mpc",),
}

# Windows screen reader DLLs per architecture (avoids bundling 32-bit DLLs into 64-bit builds and vice versa)
WIN_SPEECH_DLLS_X64 = (
	"nvdaControllerClient64.dll",
	"ZDSRAPI_x64.dll",
	"SAAPI64.dll",
	"dolapi.dll",
	"PCTKUSR64.dll",
)
WIN_SPEECH_DLLS_X86 = (
	"nvdaControllerClient32.dll",
	"ZDSRAPI.dll",
	"SAAPI32.dll",
	"dolapi.dll",
	"PCTKUSR.dll",
)

EXT_TO_CODEC_FEATURE = {
	".flac": "codec_flac",
	".opus": "codec_opus",
	".aac": "codec_aac",
	".m4a": "codec_aac",
	".mp4": "codec_aac",
	".alac": "codec_alac",
	".wma": "codec_wma",
	".mpc": "codec_mpc",
	".mid": "audio_midi",
	".midi": "audio_midi",
}


def _collect_user_py_files(entry_path):
	entry_p = Path(entry_path).resolve()
	app_root = entry_p.parent
	py_files = []
	seen = set()

	def _add(fp):
		rp = fp.resolve()
		if rp not in seen and rp.is_file():
			seen.add(rp)
			py_files.append(rp)

	_add(entry_p)
	for item in sorted(app_root.iterdir()):
		low = item.name.lower()
		if item.is_file() and item.suffix == ".py":
			if low not in EXCLUDE_SCAN_FILES and not low.startswith(("compile", "#", "@")):
				_add(item)
		elif item.is_dir():
			if low in EXCLUDE_SCAN_DIRS or low.startswith((".", "#", "@", "venv")):
				continue
			if (item / "pyvenv.cfg").exists() or (item / "Lib" / "site-packages").exists():
				continue
			for sub_py in sorted(item.rglob("*.py")):
				if "__pycache__" in sub_py.parts:
					continue
				_add(sub_py)
	return app_root, py_files


def _scan_audio_extensions_in_data(app_root, data):
	"""Inspect data directories and .zb/.zip archives to detect non-core audio codecs actually present."""
	found_exts = set()
	for item in (data or ()):
		cand = Path(item) if Path(item).is_absolute() else (app_root / item)
		if not cand.exists():
			continue
		if cand.is_file():
			suf = cand.suffix.lower()
			if suf in EXT_TO_CODEC_FEATURE:
				found_exts.add(suf)
			elif suf in (".zb", ".zip"):
				try:
					with zipfile.ZipFile(cand, "r") as zf:
						for name in zf.namelist():
							esuf = os.path.splitext(name)[1].lower()
							if esuf in EXT_TO_CODEC_FEATURE:
								found_exts.add(esuf)
				except Exception:
					pass
		elif cand.is_dir():
			for root_dir, dir_names, file_names in os.walk(cand):
				dir_names[:] = [d for d in dir_names if d != "__pycache__"]
				for fn in file_names:
					suf = os.path.splitext(fn)[1].lower()
					if suf in EXT_TO_CODEC_FEATURE:
						found_exts.add(suf)
					elif suf in (".zb", ".zip"):
						fp = Path(root_dir) / fn
						try:
							with zipfile.ZipFile(fp, "r") as zf:
								for name in zf.namelist():
									esuf = os.path.splitext(name)[1].lower()
									if esuf in EXT_TO_CODEC_FEATURE:
										found_exts.add(esuf)
						except Exception:
							pass
	return found_exts


def analyze_project_features(entry_path, data=(), extra_features=()):
	"""Statically scan project AST + audio assets and return the set of required pyaudiogaming feature tokens."""
	app_root, py_files = _collect_user_py_files(entry_path)
	features = set(str(f).strip().lower() for f in (extra_features or ()) if f)

	imported_names = set()
	attr_or_name_refs = set()
	call_keywords = set()
	string_lits = []

	for fp in py_files:
		try:
			src = fp.read_text(encoding="utf-8-sig", errors="ignore")
			tree = ast.parse(src, filename=str(fp))
		except Exception:
			continue

		for node in ast.walk(tree):
			if isinstance(node, ast.Import):
				for alias in node.names:
					if alias.name:
						imported_names.add(alias.name.lower())
			elif isinstance(node, ast.ImportFrom):
				mod = (node.module or "").lower()
				if mod:
					imported_names.add(mod)
				for alias in node.names:
					if alias.name and alias.name != "*":
						imported_names.add(f"{mod}.{alias.name.lower()}" if mod else alias.name.lower())
						attr_or_name_refs.add(alias.name.lower())
			elif isinstance(node, ast.Attribute):
				attr_or_name_refs.add(node.attr.lower())
			elif isinstance(node, ast.Name):
				attr_or_name_refs.add(node.id.lower())
			elif isinstance(node, ast.Call):
				for kw in node.keywords:
					if kw.arg:
						call_keywords.add(kw.arg.lower())
						if kw.arg.lower() in ("threed", "hrtf"):
							if isinstance(kw.value, ast.Constant) and kw.value.value is True:
								features.add("audio_hrtf")
							elif not isinstance(kw.value, ast.Constant):
								features.add("audio_hrtf")
			elif isinstance(node, ast.Constant) and isinstance(node.value, str):
				val = node.value
				if len(val) <= 120:
					string_lits.append(val.lower())

	# 1. Core audio detection
	audio_imports = ("pyaudiogaming.sound_pool", "sound_pool", "pyaudiogaming.sound_modules", "pyaudiogaming.bgsounds", "pyaudiogaming.sound_fx", "pyaudiogaming.window", "pyaudiogaming.vb", "pyaudiogaming.menu")
	if any(any(imp == a or imp.startswith(a + ".") for a in audio_imports) for imp in imported_names):
		features.add("audio_core")
	if attr_or_name_refs & {"playsingle", "sound", "output", "input", "load_sound", "sound_cast", "load_spak"}:
		features.add("audio_core")

	# 2. Speech / Screen readers detection
	speech_imports = ("pyaudiogaming.speech", "pyaudiogaming.g2access", "pyaudiogaming.window", "pyaudiogaming.vb", "pyaudiogaming.menu")
	if any(any(imp == s or imp.startswith(s + ".") for s in speech_imports) for imp in imported_names):
		if attr_or_name_refs & {"say", "saync", "say3d", "speech3d", "speech", "window", "menu", "form", "message", "auto", "router"}:
			features.add("speech")

	# 2b. Desktop SDL2 window/UI backend detection (pygame_shim)
	ui_imports = (
		"pyaudiogaming.window", "pyaudiogaming.vb", "pyaudiogaming.menu",
		"pyaudiogaming.key", "pyaudiogaming.kgrab", "pyaudiogaming.input_map",
		"pyaudiogaming.pygame_shim", "pygame",
	)
	if any(any(imp == u or imp.startswith(u + ".") for u in ui_imports) for imp in imported_names):
		features.add("window_sdl2")

	# 3. Mixer detection
	if attr_or_name_refs & {"mixer", "mixernode", "set_mixer", "add_mixer", "pybassmix", "bassmix", "bass_mixer_streamcreate"}:
		features.add("audio_core")
		features.add("audio_mixer")

	# 4. BASS_FX detection
	fx_tokens = {
		"add_fx", "set_fx", "update_fx", "remove_fx", "get_fx", "set_speech_fx",
		"sound_fx", "pybass_fx", "bass_fx", "tempo", "tone", "pitch_shift",
		"set_pitch_semitones", "bass_fx_tempostreamcreate", "reverb", "compressor",
		"eq", "echo", "chorus", "flanger", "distortion", "biquad",
	}
	if (attr_or_name_refs & fx_tokens) or any("sound_fx" in imp or "pybass_fx" in imp for imp in imported_names):
		features.add("audio_core")
		features.add("audio_fx")

	# 5. Steam Audio / HRTF 3D detection
	hrtf_tokens = {
		"say3d", "speech3d", "set_3d", "set_position", "set_listener", "update_3d",
		"set_speech_hrtf", "get_speech_hrtf", "pybass_hrtf", "steam_audio",
		"phonon", "prewarm_hrtf", "prewarm_hrtf_async", "set_hrtf_frame_size",
		"hrtf_enabled", "enable_hrtf",
	}
	if (attr_or_name_refs & hrtf_tokens) or ("hrtf" in call_keywords) or ("threed" in call_keywords):
		features.add("audio_core")
		features.add("audio_hrtf")

	# 6. Optional BASS addons
	if attr_or_name_refs & {"pybassenc", "bassenc", "start_encode", "encode_to_file", "record_to_file"}:
		features.add("audio_core")
		features.add("audio_encode")
	if attr_or_name_refs & {"pybassmidi", "bassmidi", "midi", "soundfont", "load_soundfont"}:
		features.add("audio_core")
		features.add("audio_midi")
	if attr_or_name_refs & {"pybassvst", "bass_vst", "vst", "load_vst"}:
		features.add("audio_core")
		features.add("audio_vst")
	if attr_or_name_refs & {"pybassloud", "bassloud", "loudness", "get_loudness"}:
		features.add("audio_core")
		features.add("audio_loud")
	if attr_or_name_refs & {"pytags", "tags_read", "get_tags"}:
		features.add("audio_core")
		features.add("audio_tags")
	if attr_or_name_refs & {"pybasswasapi", "basswasapi"}:
		features.add("audio_core")
		features.add("audio_wasapi")
	if any("bass_ssl" in s for s in string_lits):
		features.add("audio_ssl")

	# 7. Codec plugins: check explicit load_codec_plugins() or actual asset extensions
	if "load_codec_plugins" in attr_or_name_refs:
		features.update(("codec_flac", "codec_opus", "codec_aac", "codec_alac", "codec_wma", "codec_mpc"))
	for ext in _scan_audio_extensions_in_data(app_root, data):
		feat = EXT_TO_CODEC_FEATURE.get(ext)
		if feat:
			features.add(feat)
	for lit in string_lits:
		for ext, feat in EXT_TO_CODEC_FEATURE.items():
			if lit.endswith(ext):
				features.add(feat)

	return features


def _format_native_lib_name(stem, target_os):
	low_os = str(target_os or "windows").strip().lower()
	if low_os == "windows":
		return f"{stem}.dll".lower()
	if low_os in ("macos", "darwin", "ios"):
		return f"lib{stem}.dylib".lower() if not stem.startswith("lib") else f"{stem}.dylib".lower()
	return f"lib{stem}.so".lower() if not stem.startswith("lib") else f"{stem}.so".lower()


def _format_native_lib_names(stem, target_os):
	"""Return all canonical lowercase native filenames for (stem, target_os), including SONAMEs/framework binaries."""
	low_os = str(target_os or "windows").strip().lower()
	low_stem = str(stem or "").strip().lower()
	primary = _format_native_lib_name(stem, low_os)
	names = [primary]
	if low_os == "linux" and low_stem == "sdl2":
		names.extend(("libsdl2-2.0.so.0", "libsdl2-2.0.so"))
	elif low_os in ("macos", "darwin") and low_stem == "sdl2":
		names.extend(("libsdl2-2.0.0.dylib", "sdl2"))
	elif low_os == "ios":
		if low_stem == "bass_hrtf":
			names.append("bass_hrtf.so")
		elif low_stem == "phonon":
			names.append("libphonon.a")
	return tuple(dict.fromkeys(names))


def resolve_needed_libs(entry_path, data=(), target_os="windows", arch=None, extra_features=(), verbose=True):
	"""Return a set of lowercase native library filenames needed for (entry_path, target_os, arch)."""
	features = analyze_project_features(entry_path, data=data, extra_features=extra_features)
	needed = set()
	low_os = str(target_os or "windows").strip().lower()
	if low_os == "darwin":
		low_os = "macos"

	# Mobile platforms use native Java/UIKit bridges instead of desktop SDL2
	if low_os in ("android", "ios"):
		features.discard("window_sdl2")

	for feat in features:
		for stem in FEATURE_TO_AUDIO_STEMS.get(feat, ()):
			needed.update(_format_native_lib_names(stem, low_os))

	if low_os == "windows" and "speech" in features:
		is_x86 = str(arch or "").strip().lower() in ("x86", "32", "win32", "i386", "i686")
		if not arch:
			is_x86 = (struct.calcsize("P") == 4)
		dlls = WIN_SPEECH_DLLS_X86 if is_x86 else WIN_SPEECH_DLLS_X64
		for d in dlls:
			needed.add(d.lower())

	if verbose:
		feat_list = ", ".join(sorted(features)) if features else "none"
		print(f"[SmartLibs] Features ({low_os}): {feat_list} -> {len(needed)} native lib(s)")
	return needed


# Companion top-level items in site-packages that belong together when any member is imported
_SITE_COMPANIONS = {
	"win32com": ("win32", "win32com", "win32comext", "pywin32_system32", "pythoncom", "pywintypes"),
	"win32api": ("win32", "win32com", "pywin32_system32", "pythoncom", "pywintypes"),
	"win32gui": ("win32", "pywin32_system32", "pywintypes"),
	"win32con": ("win32", "pywin32_system32", "pywintypes"),
	"pythoncom": ("win32", "win32com", "pywin32_system32", "pythoncom", "pywintypes"),
	"pywintypes": ("win32", "pywin32_system32", "pywintypes"),
	"cryptography": ("cryptography", "cffi", "_cffi_backend", "pycparser"),
	"cffi": ("cffi", "_cffi_backend", "pycparser"),
	"gevent": ("gevent", "greenlet", "zope", "cffi", "_cffi_backend", "pycparser"),
	"requests": ("requests", "urllib3", "certifi", "charset_normalizer", "idna"),
	"crypto": ("crypto",),
	"pycryptodome": ("crypto",),
	"pil": ("pil", "pillow.libs"),
	"pillow": ("pil", "pillow.libs"),
	"pygame": ("pygame", "pygame.libs"),
	"pygame_ce": ("pygame", "pygame.libs"),
	"wx": ("wx",),
	"numpy": ("numpy", "numpy.libs"),
	"scipy": ("scipy", "scipy.libs", "numpy", "numpy.libs"),
	"comtypes": ("comtypes",),
	"psutil": ("psutil",),
	"opuslib": ("opuslib",),
	"pyaudio": ("pyaudio",),
	"sounddevice": ("sounddevice", "_sounddevice_data", "cffi", "_cffi_backend", "numpy", "numpy.libs"),
	"googletrans": ("googletrans", "httpx", "httpcore", "h11", "h2", "hpack", "hyperframe", "rfc3986", "sniffio", "anyio", "idna", "certifi", "chardet"),
	"deep_translator": ("deep_translator", "requests", "bs4", "soupsieve", "urllib3", "certifi", "charset_normalizer", "idna"),
	"bs4": ("bs4", "soupsieve"),
}


def _scan_imports_from_file(fp):
	mods = set()
	try:
		src = fp.read_text(encoding="utf-8-sig", errors="ignore")
		tree = ast.parse(src, filename=str(fp))
	except Exception:
		return mods
	for node in ast.walk(tree):
		if isinstance(node, ast.Import):
			for alias in node.names:
				top = (alias.name or "").split(".")[0].strip()
				if top:
					mods.add(top.lower())
		elif isinstance(node, ast.ImportFrom):
			if node.level == 0 and node.module:
				top = node.module.split(".")[0].strip()
				if top:
					mods.add(top.lower())
	return mods


def resolve_needed_site_packages(entry_path, site_dir, pyag_root, force_include=(), extra_exclude=()):
	"""Compute the transitive set of site-packages top-level names actually required by the project + pyaudiogaming."""
	import sys as _sys
	site_p = Path(site_dir)
	if not site_p.is_dir():
		return None

	stdlib = {m.lower() for m in getattr(_sys, "stdlib_module_names", ())} | {m.lower() for m in _sys.builtin_module_names}
	# Map lowercase stem/name -> actual top-level Path(s) in site-packages
	site_index = {}
	for item in site_p.iterdir():
		low = item.name.lower()
		if low.endswith((".dist-info", ".egg-info", ".pth")) or low == "__pycache__":
			continue
		stem = item.stem.lower() if item.is_file() else low
		# Handle compiled extensions like _cffi_backend.cp312-win_amd64.pyd -> _cffi_backend
		base_mod = stem.split(".")[0]
		site_index.setdefault(low, []).append(item)
		site_index.setdefault(base_mod, []).append(item)

	# 1. Seed imports from all user project .py files
	_app_root, user_py_files = _collect_user_py_files(entry_path)
	seed_mods = set()
	for fp in user_py_files:
		seed_mods.update(_scan_imports_from_file(fp))

	# 2. Add imports from pyaudiogaming runtime modules that are actually referenced
	pyag_p = Path(pyag_root)
	# Always include core pyaudiogaming deps that user code might pull via pyaudiogaming
	pyag_skip_dirs = {"__pycache__", "android", "toolchain", "projects", ".git", "lib", "docs", "include", "g2rt", "pygame_shim"}
	for root_d, dir_names, file_names in os.walk(pyag_p):
		dir_names[:] = [d for d in dir_names if d not in pyag_skip_dirs]
		for fn in file_names:
			low = fn.lower()
			if not low.endswith(".py") or low.startswith("compile") or low in EXCLUDE_SCAN_FILES:
				continue
			# Skip optional heavy GUI/speech wrappers unless user explicitly references them
			if low in ("gui.py", "inputbox.py") and not (seed_mods & {"wx", "gui", "inputbox"}):
				continue
			seed_mods.update(_scan_imports_from_file(Path(root_d) / fn))

	# 3. Add explicit force_include
	for inc in (force_include or ()):
		tok = str(inc).strip().lower()
		if tok:
			seed_mods.add(tok)

	exclude_low = {str(ex).strip().lower() for ex in (extra_exclude or ()) if ex}
	# Never accidentally pull build/dev tools
	exclude_low.update({
		"pip", "setuptools", "wheel", "cython", "pyinstaller", "nuitka",
		"briefcase", "pytest", "mypy", "black", "ruff", "flake8", "pylint",
		"sphinx", "docutils", "cookiecutter", "git", "dmgbuild", "toga",
		"lief", "pygments",
	})
	# Desktop defaults to built-in pyaudiogaming.pygame_shim + bundled SDL2 DLLs (~3.3 MB);
	# skip 21+ MB upstream pygame unless explicitly force-included (-h pygame) or PYAG_BACKEND=pygame.
	force_inc_check = {str(inc).strip().lower() for inc in (force_include or ()) if inc}
	if not (force_inc_check & {"pygame", "pygame_ce"}) and os.environ.get("PYAG_BACKEND", "shim").strip().lower() != "pygame":
		exclude_low.update({"pygame", "pygame.libs"})
	# Heavy optional ecosystems (e.g. pygame.surfarray -> numpy -> scipy/numba/llvmlite):
	# ONLY include if directly imported by USER code (not via transitive optional imports in site-packages) or force_include.
	user_direct_mods = set()
	for fp in user_py_files:
		user_direct_mods.update(_scan_imports_from_file(fp))
	for inc in (force_include or ()):
		tok = str(inc).strip().lower()
		if tok:
			user_direct_mods.add(tok)
	heavy_opt_mods = {
		"numpy", "numpy.libs", "scipy", "scipy.libs", "llvmlite", "numba",
		"sklearn", "scikit_learn", "torch", "torchvision", "torchaudio",
		"tensorflow", "cv2", "matplotlib", "mpl_toolkits", "pandas",
		"wx", "pyqt5", "pyqt6", "pyside2", "pyside6", "panda3d", "panda3d_tools",
		"pyroomacoustics", "rhvoice_wrapper", "rhvoice_wrapper_data", "rhvoice_wrapper_bin",
		"pil", "pillow", "pillow.libs",
	}
	for hm in heavy_opt_mods:
		base_hm = hm.split(".")[0]
		if hm not in user_direct_mods and base_hm not in user_direct_mods:
			exclude_low.add(hm)

	# 4. BFS transitive closure inside site-packages (up to depth 4, fast & bounded)
	needed_top_names = set()
	queue = [m for m in seed_mods if m not in stdlib and m not in exclude_low]
	visited_mods = set()

	while queue:
		mod = queue.pop()
		if mod in visited_mods or mod in stdlib or mod in exclude_low:
			continue
		visited_mods.add(mod)

		# Expand known companion packages
		for comp in _SITE_COMPANIONS.get(mod, ()):
			if comp not in visited_mods and comp not in exclude_low:
				queue.append(comp)

		# Also include <mod>.libs if present
		libs_key = f"{mod}.libs"
		if libs_key in site_index:
			for it in site_index[libs_key]:
				needed_top_names.add(it.name.lower())

		matched_items = site_index.get(mod, ())
		for it in matched_items:
			needed_top_names.add(it.name.lower())
			if it.is_dir():
				py_cnt = 0
				for sub_py in it.rglob("*.py"):
					if "__pycache__" in sub_py.parts or "tests" in sub_py.parts or "test" in sub_py.parts:
						continue
					py_cnt += 1
					if py_cnt > 250:
						break
					for dep in _scan_imports_from_file(sub_py):
						if dep not in visited_mods and dep not in stdlib and dep not in exclude_low:
							queue.append(dep)
			elif it.is_file() and it.suffix.lower() == ".py":
				for dep in _scan_imports_from_file(it):
					if dep not in visited_mods and dep not in stdlib and dep not in exclude_low:
						queue.append(dep)

	return needed_top_names

