# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Platform detection and native shared library path resolver.
# Supports Windows, Linux, macOS, Android, and iOS.

import os
import sys
import ctypes
import struct
from functools import lru_cache

_DLL_DIR_HANDLES = []
_REGISTERED_DLL_DIRS = set()


def _register_dll_dir(dir_path):
	"""Register a directory with Windows DLL search path (Python 3.8+) so dependent DLLs resolve cleanly."""
	if not dir_path or not os.path.isdir(dir_path):
		return
	if hasattr(os, "add_dll_directory"):
		norm = os.path.abspath(dir_path)
		if norm not in _REGISTERED_DLL_DIRS:
			try:
				_DLL_DIR_HANDLES.append(os.add_dll_directory(norm))
				_REGISTERED_DLL_DIRS.add(norm)
			except Exception:
				pass


def _normalize_target_os(os_name):
	s = str(os_name or "").strip().lower()
	return {
		"darwin": "macos", "osx": "macos", "mac": "macos",
		"win": "windows", "win32": "windows", "win64": "windows",
	}.get(s, s)


def _normalize_target_arch(os_name, arch_name):
	s = str(arch_name or "").strip().lower()
	if not s or s in ("null", "none", "auto"):
		return ""
	norm_os = _normalize_target_os(os_name)
	if s in ("x64", "amd64", "x86_64", "intel"):
		return "x64"
	if s in ("x86", "i386", "i686", "win32", "a86"):
		return "x86"
	if s in ("arm64", "aarch64", "arm64-v8a", "a64", "m1", "m2", "apple_silicon", "device", "iphoneos"):
		return "arm64"
	if s in ("arm", "armhf", "armv7", "armv7l", "armeabi-v7a"):
		return "armhf"
	if s in ("sim", "simulator", "iosimulator"):
		return "simulator"
	return s


def _inspect_macho_slice(buf, offset, size):
	"""Parse a single Mach-O slice header + load commands -> (os_name, arch_name) or None."""
	if offset < 0 or offset + 28 > len(buf):
		return None
	magic = struct.unpack_from(">I", buf, offset)[0]
	if magic in (0xFEEDFACE, 0xFEEDFACF):
		endian = ">"
		is64 = (magic == 0xFEEDFACF)
	elif magic in (0xCEFAEDFE, 0xCFFAEDFE):
		endian = "<"
		is64 = (magic == 0xCFFAEDFE)
	else:
		return None

	hdr_size = 32 if is64 else 28
	if offset + hdr_size > len(buf):
		return None
	cputype, _cpusub, _filetype, ncmds, sizeofcmds = struct.unpack_from(endian + "IIIII", buf, offset + 4)
	arch_map = {
		0x0100000C: "arm64",   # CPU_TYPE_ARM64
		0x01000007: "x64",     # CPU_TYPE_X86_64
		0x00000007: "x86",     # CPU_TYPE_X86
		0x0000000C: "armhf",   # CPU_TYPE_ARM
	}
	arch = arch_map.get(cputype, "unknown")
	os_detected = None

	pos = offset + hdr_size
	end = min(len(buf), offset + hdr_size + sizeofcmds, offset + size if size else len(buf))
	for _ in range(min(ncmds, 512)):
		if pos + 8 > end:
			break
		cmd, cmdsize = struct.unpack_from(endian + "II", buf, pos)
		if cmdsize < 8 or pos + cmdsize > end:
			break
		if cmd == 0x32 and cmdsize >= 12:  # LC_BUILD_VERSION
			plat = struct.unpack_from(endian + "I", buf, pos + 8)[0]
			if plat == 1:    # PLATFORM_MACOS
				os_detected = "macos"
			elif plat == 2:  # PLATFORM_IOS
				os_detected = "ios"
			elif plat == 7:  # PLATFORM_IOSSIMULATOR
				os_detected = "ios"
				arch = "simulator"
			break
		elif cmd == 0x24:  # LC_VERSION_MIN_MACOSX
			os_detected = "macos"
			break
		elif cmd == 0x25:  # LC_VERSION_MIN_IPHONEOS
			os_detected = "ios"
			if arch == "x64":
				arch = "simulator"
			break
		pos += cmdsize

	return (os_detected or "macos", arch)


def inspect_binary(file_path):
	"""Inspect native binary header (PE / ELF / Mach-O / Fat Mach-O).
	Returns a set of (os_name, arch_name) pairs, e.g. {('windows', 'x64')}, {('android', 'arm64')},
	{('macos', 'arm64'), ('macos', 'x64')}, or empty set if not a recognized native binary.
	os_name may be 'elf_any' if an ELF has no OS-specific libc/note markers."""
	try:
		with open(file_path, "rb") as f:
			head = f.read(65536)
	except OSError:
		return set()
	if len(head) < 4:
		return set()

	# 1. Windows PE (.dll / .exe / .pyd)
	if head[:2] == b"MZ" and len(head) >= 0x40:
		pe_off = struct.unpack_from("<I", head, 0x3C)[0]
		if pe_off + 6 <= len(head) and head[pe_off:pe_off + 4] == b"PE\x00\x00":
			machine = struct.unpack_from("<H", head, pe_off + 4)[0]
			pe_arch = {0x8664: "x64", 0x014C: "x86", 0xAA64: "arm64"}.get(machine, "unknown")
			return {("windows", pe_arch)}
		try:
			with open(file_path, "rb") as f:
				f.seek(pe_off)
				pe_hdr = f.read(6)
			if len(pe_hdr) == 6 and pe_hdr[:4] == b"PE\x00\x00":
				machine = struct.unpack_from("<H", pe_hdr, 4)[0]
				pe_arch = {0x8664: "x64", 0x014C: "x86", 0xAA64: "arm64"}.get(machine, "unknown")
				return {("windows", pe_arch)}
		except OSError:
			pass
		return set()

	# 2. ELF (.so — Android vs Linux)
	if head[:4] == b"\x7fELF" and len(head) >= 20:
		ei_data = head[5]
		endian = "<" if ei_data == 1 else ">"
		e_machine = struct.unpack_from(endian + "H", head, 18)[0]
		elf_arch = {183: "arm64", 62: "x64", 40: "armhf", 3: "x86"}.get(e_machine, "unknown")

		# Read up to 256 KB + tail to detect Android NDK / Bionic vs Linux glibc / musl reliably
		blob = head
		try:
			fsize = os.path.getsize(file_path)
			if fsize > len(head):
				with open(file_path, "rb") as f:
					blob = f.read(min(fsize, 262144))
					if fsize > 262144:
						f.seek(max(0, fsize - 65536))
						blob += f.read(65536)
		except OSError:
			pass

		is_linux = any(tok in blob for tok in (
			b"libc.so.6", b"GLIBC_", b"ld-linux", b"ld-musl", b"libm.so.6", b"libpthread.so.0", b"libstdc++.so.6"
		))
		is_android = any(tok in blob for tok in (
			b"Android\x00", b"liblog.so", b"libandroid.so", b"__android_log", b"libOpenSLES.so", b"libaaudio.so"
		)) or (b"libc.so\x00" in blob and not is_linux)

		if is_android and not is_linux:
			return {("android", elf_arch)}
		if is_linux and not is_android:
			return {("linux", elf_arch)}
		if is_android:
			return {("android", elf_arch)}

		# Fallback tie-breaker for freestanding ELF without libc: check filename/path hints
		path_low = str(file_path).lower()
		if any(h in path_low for h in ("android", "arm64-v8a", "armeabi-v7a", "jni")):
			return {("android", elf_arch)}
		if any(h in path_low for h in ("linux", "manylinux", "glibc", "musl")):
			return {("linux", elf_arch)}
		return {("elf_any", elf_arch)}

	# 3. Mach-O Single or Universal Fat Binary (.dylib — macOS vs iOS / iOS Simulator)
	magic_be = struct.unpack_from(">I", head, 0)[0]
	if magic_be in (0xFEEDFACE, 0xFEEDFACF, 0xCEFAEDFE, 0xCFFAEDFE):
		res = _inspect_macho_slice(head, 0, len(head))
		return {res} if res else set()

	if magic_be in (0xCAFEBABE, 0xCAFEBABF) and len(head) >= 8:
		# Note: Java .class files also start with 0xCAFEBABE (followed by minor/major version >= 45),
		# whereas Mach-O Fat has nfat_arch typically 1..16.
		nfat = struct.unpack_from(">I", head, 4)[0]
		if 1 <= nfat <= 16:
			is_fat64 = (magic_be == 0xCAFEBABF)
			entry_sz = 32 if is_fat64 else 20
			if 8 + nfat * entry_sz <= len(head):
				results = set()
				try:
					with open(file_path, "rb") as f:
						for idx in range(nfat):
							eoff = 8 + idx * entry_sz
							if is_fat64:
								_ct, _cs, sl_off, sl_sz = struct.unpack_from(">IIQQ", head, eoff)
							else:
								_ct, _cs, sl_off, sl_sz = struct.unpack_from(">IIII", head, eoff)
							f.seek(sl_off)
							sl_buf = f.read(min(sl_sz, 16384))
							res = _inspect_macho_slice(sl_buf, 0, len(sl_buf))
							if res:
								results.add(res)
				except OSError:
					pass
				if results:
					return results

	return set()


def binary_matches_target(file_path, target_os, target_arch=None):
	"""Check whether a native binary's actual header supports (target_os, target_arch)."""
	targets = inspect_binary(file_path)
	if not targets:
		return False
	norm_os = _normalize_target_os(target_os)
	norm_arch = _normalize_target_arch(norm_os, target_arch) if target_arch else ""
	for bin_os, bin_arch in targets:
		os_ok = (bin_os == norm_os) or (bin_os == "elf_any" and norm_os in ("linux", "android"))
		if not os_ok:
			continue
		if not norm_arch or bin_arch == norm_arch:
			return True
	return False


def _collect_candidates(name, os_name, ext, arch_dir):
	"""Build ordered, deduplicated list of candidate library file paths (direct/external + standard dirs)."""
	raw_name = os.fspath(name)
	is_path_like = os.path.isabs(raw_name) or ("/" in raw_name) or ("\\" in raw_name)
	base_name = os.path.basename(raw_name) if is_path_like else raw_name
	filenames = _candidate_filenames(base_name, os_name, ext)

	candidates = []
	# 1. Direct path if caller passed a file path (absolute or relative, with or without extension)
	if is_path_like or os.path.isfile(raw_name) or os.path.isfile(raw_name + ext):
		candidates.append(raw_name)
		if not raw_name.lower().endswith(ext):
			candidates.append(raw_name + ext)
		parent_dir = os.path.dirname(raw_name)
		if parent_dir:
			for fname in filenames:
				candidates.append(os.path.join(parent_dir, fname))

	# 2. Environment variable override (PYAG_NATIVE_LIB_DIR)
	env_native = os.environ.get("PYAG_NATIVE_LIB_DIR")
	if env_native:
		for env_dir in env_native.split(os.pathsep):
			env_dir = env_dir.strip()
			if not env_dir:
				continue
			for fname in filenames:
				candidates.append(os.path.join(env_dir, fname))
				if arch_dir:
					candidates.append(os.path.join(env_dir, arch_dir, fname))

	# 3. Standard & external runtime directories (module, embedded/exe dir, cwd, _MEIPASS, macOS Frameworks)
	roots = [module_path(), embedded_data_path(), os.getcwd()]
	if sys.executable:
		exe_dir = os.path.dirname(os.path.abspath(sys.executable))
		if exe_dir not in roots:
			roots.append(exe_dir)
	meipass = getattr(sys, "_MEIPASS", None)
	if meipass and meipass not in roots:
		roots.append(meipass)

	for root in roots:
		if not root:
			continue
		if arch_dir:
			for fname in filenames:
				candidates.append(os.path.join(root, "lib", arch_dir, fname))
		for fname in filenames:
			candidates.append(os.path.join(root, "lib", fname))
		if os_name == "macos":
			for fw_dir in (
				os.path.join(root, "Frameworks"),
				os.path.join(root, "Contents", "Frameworks"),
				os.path.abspath(os.path.join(root, "..", "Frameworks")),
			):
				for fname in filenames:
					candidates.append(os.path.join(fw_dir, fname))
		elif os_name == "ios":
			for fname in filenames:
				candidates.append(os.path.join(root, "Frameworks", fname))
		for fname in filenames:
			candidates.append(os.path.join(root, fname))

	return list(dict.fromkeys(candidates)), filenames

def is_frozen():
	return bool(getattr(sys, "frozen", False))

def embedded_data_path():
	if is_frozen() and get_platform()["os"] not in ("android", "ios") and sys.executable:
		return os.path.dirname(sys.executable)
	f = globals().get("__file__")
	return os.path.dirname(f) if f else os.getcwd()

def abspath(path):
	return os.path.abspath(path)

def match(*args, abspath=True):
	path = os.path.join(*args)
	if abspath:
		path = os.path.abspath(path)
	return path

def module_path():
	f = globals().get("__file__")
	return os.path.dirname(f) if f else os.getcwd()

def get_functype():
	return ctypes.CFUNCTYPE

def get_path(name):
	ext = get_ext()
	os_name = get_platform()["os"].lower()
	arch_dir = get_arch_dir()
	candidates, filenames = _collect_candidates(name, os_name, ext, arch_dir)
	first_existing = None
	for p in candidates:
		if os.path.isfile(p):
			if first_existing is None:
				first_existing = os.path.abspath(p)
			if binary_matches_target(p, os_name, arch_dir):
				return os.path.abspath(p)
	if first_existing:
		return first_existing
	return os.path.join(embedded_data_path(), "lib", filenames[0])

def _detect_machine_fast():
	if sys.platform == "win32":
		arch = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE")
		if arch:
			return arch.lower()
		return "amd64" if struct.calcsize("P") == 8 else "x86"
	if hasattr(os, "uname"):
		try:
			return os.uname().machine.lower()
		except Exception:
			pass
	import platform as _platform
	return _platform.machine().lower()


@lru_cache(maxsize=1)
def _get_platform_cached():
	machine = _detect_machine_fast()
	os_val = "unknown"
	is_emu = False

	if sys.platform in ("emscripten", "wasi") or "pyodide" in sys.modules:
		os_val = "web"
	elif sys.platform == "ios":
		os_val = "ios"
		if os.environ.get("SIMULATOR_DEVICE_NAME"):
			is_emu = True
	elif sys.platform == "win32":
		os_val = "windows"
	elif sys.platform.startswith("linux"):
		if (
			"ANDROID_ROOT" in os.environ
			or "ANDROID_ARGUMENT" in os.environ
			or "ANDROID_DATA" in os.environ
			or hasattr(sys, "getandroidapilevel")
			or "chaquopy" in os.path.abspath(__file__).lower()
		):
			os_val = "android"
			if "generic" in os.environ.get("BUILD_FINGERPRINT", "").lower():
				is_emu = True
		else:
			os_val = "linux"
	elif sys.platform == "darwin":
		if os.environ.get("SIMULATOR_DEVICE_NAME"):
			os_val = "ios"
			is_emu = True
		else:
			os_val = "macos"
	else:
		import platform as _platform
		sys_name = _platform.system().lower()
		if sys_name == "windows":
			os_val = "windows"
		elif sys_name == "linux":
			os_val = "linux"
		elif sys_name == "darwin":
			os_val = "macos"

	return (os_val, machine, is_emu)


def get_platform():
	os_val, machine, is_emu = _get_platform_cached()
	return {
		"os": os_val,
		"arch": machine,
		"is_emulator": is_emu,
	}


def get_android_activity():
	"""Return ``(activity, bridge_name)`` on Android (Chaquopy or pyjnius), else ``(None, None)``."""
	if get_platform()["os"] != "android":
		return None, None
	try:
		from .pygame_shim import _android_bridge
		act = _android_bridge.get_activity()
		if act is not None:
			return act, "chaquopy"
	except Exception:
		pass
	try:
		from jnius import autoclass
		act = autoclass("org.kivy.android.PythonActivity").mActivity
		if act is not None:
			return act, "pyjnius"
	except Exception:
		pass
	return None, None

@lru_cache(maxsize=1)
def _get_arch_cached():
	machine = _detect_machine_fast()
	is_arm = any(keyword in machine for keyword in ["arm", "aarch64", "v7a", "v8a"])
	return (struct.calcsize("P") * 8, machine, is_arm)


def get_arch() -> dict:
	bit, machine, is_arm = _get_arch_cached()
	return {"bit": bit, "machine": machine, "is arm": is_arm}


@lru_cache(maxsize=1)
def get_arch_dir():
	arch_dir = None
	info = get_platform()
	os_name = info["os"].lower()
	arch = get_arch()
	bit = arch.get("bit", 64)
	machine = arch.get("machine", "").lower()

	if os_name == "windows":
		arch_dir = "x64" if bit == 64 else "x86"
	elif os_name == "macos":
		arch_dir = "mac"
	elif os_name == "ios":
		arch_dir = "iosimulator" if info.get("is_emulator") else "ios"
	elif os_name == "android":
		if "aarch64" in machine or "arm64" in machine or "v8a" in machine:
			arch_dir = "arm64-v8a"
		elif "arm" in machine or "v7a" in machine:
			arch_dir = "armeabi-v7a"
		elif "x86_64" in machine or "amd64" in machine:
			arch_dir = "x86_64"
		else:
			arch_dir = "x86"
	elif os_name == "linux":
		if "aarch64" in machine or "arm64" in machine:
			arch_dir = "aarch64"
		elif "arm" in machine:
			arch_dir = "armhf"
		else:
			arch_dir = "x64" if bit == 64 else "x86"
	return arch_dir


@lru_cache(maxsize=1)
def get_ext():
	os_name = get_platform()["os"].lower()
	if os_name == "windows":
		return ".dll"
	elif os_name in ("linux", "android"):
		return ".so"
	elif os_name in ("macos", "ios"):
		return ".dylib"
	else:
		raise RuntimeError("Unsupported OS")

def _candidate_filenames(name, os_name, ext):
	base = name if name.endswith(ext) else name + ext
	candidates = [base]
	if os_name in ("android", "linux", "macos", "ios"):
		if not base.startswith("lib"):
			candidates.insert(0, "lib" + base)
		else:
			candidates.append(base[3:])
	return list(dict.fromkeys(candidates))

def load_dll(name, ot="all", WinDLL=False):
	os_name = get_platform()["os"]
	if ot != "all" and os_name != ot:
		raise OSError(f"Library '{name}' not allowed on {os_name}, expected '{ot}'")

	ext = get_ext()
	arch_dir = get_arch_dir()
	rtld_mode = getattr(ctypes, "RTLD_GLOBAL", ctypes.DEFAULT_MODE)
	candidates, filenames = _collect_candidates(name, os_name, ext, arch_dir)

	def _load_one(lib_path):
		if os_name == "windows":
			parent = os.path.dirname(lib_path)
			if parent:
				_register_dll_dir(parent)
			return ctypes.WinDLL(lib_path) if WinDLL else ctypes.CDLL(lib_path)
		return ctypes.CDLL(lib_path, mode=rtld_mode)

	# ===== ANDROID / IOS =====
	if os_name in ("android", "ios"):
		last_err = None
		# 1. Load directly from APK jniLibs (where Android grants native execute permission)
		for fname in filenames:
			try:
				return ctypes.CDLL(fname, mode=rtld_mode)
			except Exception as e:
				last_err = e

		# 2. Fallback: direct paths, PYAG_NATIVE_LIB_DIR, and lib/Frameworks folders
		for p in candidates:
			if os.path.isfile(p):
				try:
					return ctypes.CDLL(p, mode=rtld_mode)
				except Exception as e:
					last_err = e

		raise OSError(f"[{os_name}] Cannot load {filenames[0]}: {last_err}")

	# ===== WINDOWS / LINUX / MACOS =====
	last_error = None
	for p in candidates:
		if os.path.isfile(p):
			# Skip binaries belonging to a different OS/architecture
			targets = inspect_binary(p)
			if targets and not binary_matches_target(p, os_name, arch_dir):
				continue
			try:
				return _load_one(os.path.abspath(p))
			except Exception as e:
				last_error = e

	# Fallback 1: let OS resolve via PATH / LD_LIBRARY_PATH / DYLD_LIBRARY_PATH / rpath
	for fname in filenames:
		try:
			return _load_one(fname)
		except Exception as e:
			last_error = e

	# Fallback 2: ctypes.util.find_library (system-installed libraries on Linux, macOS, Windows)
	import ctypes.util as _ctypes_util
	raw_base = os.path.basename(os.fspath(name))
	stem = raw_base[:-len(ext)] if raw_base.lower().endswith(ext) else raw_base
	stem_candidates = (stem, stem[3:]) if (stem.startswith("lib") and len(stem) > 3) else (stem,)
	for lib_query in stem_candidates:
		try:
			found = _ctypes_util.find_library(lib_query)
			if found:
				return _load_one(found)
		except Exception as e:
			last_error = e

	print(f"Cannot load library {filenames[0]}: {last_error}")