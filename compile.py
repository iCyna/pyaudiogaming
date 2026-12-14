# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Unified application build and packaging tool (PyInstaller & BeeWare).
# Supports Windows, Linux, macOS, Android, and iOS.

import os
import sys
import re
import shutil
import glob
import ast
import concurrent.futures
import fnmatch
import hashlib
import importlib.util
import struct
import sysconfig
import subprocess
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

# Abort immediately if a Briefcase/Gradle child process accidentally re-invokes this file
if os.environ.get("PYAG_BUILDING_ANDROID") == "1" or os.environ.get("PYAG_BUILDING_BEEWARE") == "1":
	if __name__ == "__main__":
		sys.exit(0)

try:
	from pyaudiogaming import utils as common
	from pyaudiogaming.file import *
	from pyaudiogaming import system as sys_checker
except ImportError:
	sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
	from pyaudiogaming import utils as common
	from pyaudiogaming.file import *
	from pyaudiogaming import system as sys_checker


# ==============================================================================
# PART 1: ANDROID BEEWARE (BRIEFCASE) BUILDER (Integrated from android_build.py)
# ==============================================================================

ROOT = Path(__file__).resolve().parent
ABIS = {"arm64-v8a", "armeabi-v7a", "x86", "x86_64"}

# Global cache directory lives OUTSIDE pyaudiogaming/include to avoid bloating the project folder (6GB+)
_CACHE_BASE = Path(os.environ.get("PYAG_TOOLCHAIN_HOME") or (
	Path(os.environ.get("LOCALAPPDATA", "")) / "PyAudioGaming"
	if os.name == "nt" and os.environ.get("LOCALAPPDATA")
	else Path.home() / ".cache" / "pyaudiogaming"
))
GLOBAL_CACHE_HOME = _CACHE_BASE
_LEGACY_PORTABLE_HOME = ROOT / "include" / "android" / "toolchain"
# Backward compatibility: reuse existing toolchain in include/android/toolchain if present;
# new setups (or after moving the old folder to %LOCALAPPDATA%\PyAudioGaming\toolchain) use GLOBAL_CACHE_HOME.
PORTABLE_HOME = _LEGACY_PORTABLE_HOME if _LEGACY_PORTABLE_HOME.is_dir() else (GLOBAL_CACHE_HOME / "toolchain")

# Compiler/packaging scripts strictly excluded when copying into the Android project
EXCLUDE_BUILD_FILES = {
	"compile.py", "compile_2.py", "builder.py", "android_build.py", "setup.py",
	"buildapp.py", "buildtranslation.py", "@build.py"
}

EXCLUDE_DIRS = {
	"__pycache__", "android", "build", "dist", "venv", ".venv", "env", ".git", ".idea", ".vscode", "logs"
}

DESKTOP_BIN_PATTERNS = (
	"*.dll", "*.exe", "*.pyd", "*.dylib", "*.chm", "*.pdb", "*.lib", "*.exp", "*.obj", "*.a", "*.bat", "*.cmd"
)


_LOW_PRIORITY_FLAGS = 0x00004000 if os.name == "nt" else 0  # BELOW_NORMAL_PRIORITY_CLASS on Windows


def _normalize_error_mode(error_mode=1):
	"""Normalize error_mode: 0 = export traceback to file, 1 = show GUI error dialog (default), 2 = hide/silent."""
	if error_mode is None:
		return 1
	if isinstance(error_mode, bool):
		return 1 if error_mode else 0
	s = str(error_mode).strip().lower()
	if s in ("0", "file", "export", "log"):
		return 0
	if s in ("2", "hide", "hidden", "silent", "none", "off"):
		return 2
	return 1


DEFAULT_USER_CONFIG_PATTERNS = (
	"account", "account/*",
	"data/options.dat", "data/char.dat", "data/*.dat", "data/*.sav",
	"idref*", "*.dat", "*.sav", "*.cfg",
	"config.json", "settings.json", "user_config.*",
	"logOperate.script", "error.log", "pyag_error.log",
)


def _normalize_preserve_patterns(extra_patterns=None):
	patterns = list(DEFAULT_USER_CONFIG_PATTERNS)
	if extra_patterns:
		raw = [extra_patterns] if isinstance(extra_patterns, str) else list(extra_patterns)
		for pat in raw:
			p = str(pat).strip().replace("\\", "/").lstrip("/")
			if p and p not in patterns:
				patterns.append(p)
	return tuple(patterns)


def _is_preserved_user_path(rel_posix, patterns):
	norm = str(rel_posix).replace("\\", "/").lstrip("/")
	if not norm:
		return False
	fname = norm.rsplit("/", 1)[-1]
	parts = norm.split("/")
	for pat in patterns:
		pat_clean = pat.rstrip("/")
		if fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(fname, pat):
			return True
		if any(fnmatch.fnmatch(seg, pat_clean) for seg in parts[:-1]):
			return True
	return False


def _replace_data_preserving_config(src, dst, preserve_patterns=None, ignore_fn=None):
	"""Manifest-based non-destructive sync: cleans stale shipped files from previous build
	and copies new data while NEVER deleting user-created files/folders or overwriting user configs."""
	import json
	src_p, dst_p = Path(src), Path(dst)
	if not src_p.exists():
		raise FileNotFoundError(f"Data source not found: {src_p}")
	if src_p.is_file():
		dst_p.parent.mkdir(parents=True, exist_ok=True)
		if dst_p.is_dir():
			shutil.rmtree(dst_p)
		elif dst_p.is_file():
			try:
				s_st, d_st = src_p.stat(), dst_p.stat()
				if s_st.st_size == d_st.st_size and int(s_st.st_mtime) == int(d_st.st_mtime):
					return 0
			except OSError:
				pass
			dst_p.unlink()
		shutil.copy2(src_p, dst_p)
		return 0

	patterns = _normalize_preserve_patterns(preserve_patterns)
	dst_p.mkdir(parents=True, exist_ok=True)
	manifest_file = dst_p / ".pyag_manifest.json"
	old_shipped = set()
	if manifest_file.is_file():
		try:
			old_shipped = set(json.loads(manifest_file.read_text(encoding="utf-8")))
		except Exception:
			old_shipped = set()

	new_shipped = set()
	preserved_cnt = 0
	for root_dir, dir_names, file_names in os.walk(src_p):
		if ignore_fn is not None:
			ignored = set(ignore_fn(root_dir, list(dir_names) + list(file_names)))
			dir_names[:] = [d for d in dir_names if d not in ignored]
			file_names = [fn for fn in file_names if fn not in ignored]
		for fn in file_names:
			fp = Path(root_dir) / fn
			rel_posix = fp.relative_to(src_p).as_posix()
			new_shipped.add(rel_posix)
			out_p = dst_p / rel_posix
			if out_p.is_file() and _is_preserved_user_path(rel_posix, patterns):
				preserved_cnt += 1
				continue
			if out_p.is_file():
				try:
					s_st, d_st = fp.stat(), out_p.stat()
					if s_st.st_size == d_st.st_size and int(s_st.st_mtime) == int(d_st.st_mtime):
						continue
				except OSError:
					pass
			out_p.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(fp, out_p)

	for stale_rel in sorted(old_shipped - new_shipped, reverse=True):
		stale_p = dst_p / stale_rel
		if stale_p.is_file() and not _is_preserved_user_path(stale_rel, patterns):
			try:
				stale_p.unlink()
			except OSError:
				pass
		par = stale_p.parent
		while par != dst_p and par.is_dir():
			try:
				if any(par.iterdir()):
					break
				par.rmdir()
			except OSError:
				break
			par = par.parent

	try:
		manifest_file.write_text(json.dumps(sorted(new_shipped)), encoding="utf-8")
	except Exception:
		pass
	return preserved_cnt


def _collect_project_py_files(entry_path):
	"""Collect entry script and project .py files for syntax/import preflight."""
	entry_p = Path(entry_path).resolve()
	app_root = entry_p.parent
	skip_dirs = set(EXCLUDE_DIRS) | {"pyaudiogaming", "server", "lib", "include", "scripts", "tests", "tools", "res", "share"}
	py_files = []
	seen = set()

	def _add_file(fp):
		rp = fp.resolve()
		if rp not in seen and rp.is_file():
			seen.add(rp)
			py_files.append(rp)

	_add_file(entry_p)
	for item in sorted(app_root.iterdir()):
		if item.is_file() and item.suffix == ".py":
			low = item.name.lower()
			if low not in EXCLUDE_BUILD_FILES and not low.startswith(("compile", "#", "@")):
				_add_file(item)
		elif item.is_dir():
			low = item.name.lower()
			if low in skip_dirs or low.startswith((".", "#", "@", "venv")):
				continue
			if (item / "pyvenv.cfg").exists() or (item / "Lib" / "site-packages").exists():
				continue
			for sub_py in sorted(item.rglob("*.py")):
				if "__pycache__" in sub_py.parts:
					continue
				_add_file(sub_py)
	return app_root, py_files


def _scan_ast_imports(tree):
	"""Return (required_mods, optional_mods) top-level module names from an AST."""
	required, optional = set(), set()

	def _record(node, is_opt):
		target = optional if is_opt else required
		if isinstance(node, ast.Import):
			for alias in node.names:
				top = (alias.name or "").split(".")[0]
				if top:
					target.add(top)
		elif isinstance(node, ast.ImportFrom):
			if node.level == 0 and node.module:
				top = node.module.split(".")[0]
				if top:
					target.add(top)

	def _walk(node, in_try=False):
		if isinstance(node, ast.Try):
			for stmt in node.body:
				_walk(stmt, in_try=True)
			for handler in node.handlers:
				for stmt in handler.body:
					_walk(stmt, in_try=in_try)
			for stmt in node.orelse:
				_walk(stmt, in_try=in_try)
			for stmt in node.finalbody:
				_walk(stmt, in_try=in_try)
			return
		if isinstance(node, (ast.Import, ast.ImportFrom)):
			_record(node, in_try)
			return
		for child in ast.iter_child_nodes(node):
			_walk(child, in_try=in_try)

	_walk(tree, in_try=False)
	return required - optional, optional


def preflight_check(project, data=(), target_os=None, extra_reqs=(), test_run=False, test_timeout=5.0):
	"""Verify syntax, detect missing modules, check data paths, and optionally smoke-test the project."""
	entry = Path(str(project) + ".py").resolve() if not str(project).endswith(".py") else Path(str(project)).resolve()
	if not entry.is_file():
		raise ValueError(f"[Preflight] Entry script does not exist: {entry}")

	app_root, py_files = _collect_project_py_files(entry)
	print(f"[Preflight] Checking syntax & imports across {len(py_files)} Python files...")

	syntax_errors = []
	required_imports = {}
	local_mods = {"pyaudiogaming"}
	for fp in py_files:
		rel = fp.relative_to(app_root)
		local_mods.add(rel.parts[0] if len(rel.parts) > 1 else fp.stem)
	if (ROOT / "pygame_shim").is_dir() and str(target_os or "").lower() in ("android", "ios", "web"):
		local_mods.add("pygame")

	for fp in py_files:
		try:
			src = fp.read_text(encoding="utf-8-sig", errors="strict")
		except UnicodeDecodeError:
			src = fp.read_text(encoding="utf-8-sig", errors="replace")
		try:
			tree = ast.parse(src, filename=str(fp))
			compile(tree, str(fp), "exec")
		except SyntaxError as exc:
			line_txt = (exc.text or "").strip()
			syntax_errors.append(f"  - {fp.name}:{exc.lineno}:{exc.offset or 0} -> {exc.msg}: {line_txt}")
			continue
		req_mods, opt_mods = _scan_ast_imports(tree)
		for mod in req_mods:
			required_imports.setdefault(mod, []).append(fp.name)

	if syntax_errors:
		raise RuntimeError("[Preflight] Syntax errors detected! Build aborted:\n" + "\n".join(syntax_errors))
	print(f"[Preflight] Syntax check passed ({len(py_files)} files OK).")

	stdlib_names = set(getattr(sys, "stdlib_module_names", ())) | set(sys.builtin_module_names)
	extra_req_names = {re.split(r"[=<>!~\[]", str(r).strip().lower())[0].replace("-", "_") for r in (extra_reqs or ()) if r}
	req_aliases = {"pycryptodome": "Crypto", "pillow": "PIL", "pyyaml": "yaml", "beautifulsoup4": "bs4"}
	for rk, rv in req_aliases.items():
		if rk in extra_req_names:
			extra_req_names.add(rv.lower())

	missing_mods = {}
	old_sys_path = list(sys.path)
	if str(app_root) not in sys.path:
		sys.path.insert(0, str(app_root))
	try:
		for mod, refs in sorted(required_imports.items()):
			if mod in stdlib_names or mod in local_mods or mod.lower() in extra_req_names:
				continue
			try:
				spec = importlib.util.find_spec(mod)
			except Exception:
				spec = None
			if spec is None:
				missing_mods[mod] = sorted(set(refs))
	finally:
		sys.path[:] = old_sys_path

	if missing_mods:
		details = "\n".join(f"  - '{m}' (imported by: {', '.join(files[:4])})" for m, files in missing_mods.items())
		print(f"[Preflight] Warning: Unresolved top-level modules detected:\n{details}")
	else:
		print("[Preflight] Module detection passed (all required imports resolved).")

	missing_data = []
	for item in (data or ()):
		cand = Path(item) if Path(item).is_absolute() else (app_root / item)
		if not cand.exists():
			missing_data.append(str(item))
	if missing_data:
		print(f"[Preflight] Warning: Missing data path(s): {', '.join(missing_data)}")

	if test_run:
		py_exe = _find_real_python()
		timeout_val = max(2.0, float(test_timeout or 5.0))
		print(f"[Preflight] Running project smoke test ({entry.name}, timeout={timeout_val:.0f}s)...")
		proc = subprocess.Popen(
			[py_exe, str(entry)],
			cwd=str(app_root),
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			text=True,
			encoding="utf-8",
			errors="replace",
		)
		try:
			out_txt, err_txt = proc.communicate(timeout=timeout_val)
			if proc.returncode != 0:
				msg = (err_txt or out_txt or "").strip()
				raise RuntimeError(f"[Preflight] Project smoke test crashed (exit code {proc.returncode}):\n{msg}")
			print("[Preflight] Smoke test exited cleanly (exit code 0).")
		except subprocess.TimeoutExpired:
			proc.terminate()
			try:
				proc.wait(timeout=2.0)
			except subprocess.TimeoutExpired:
				proc.kill()
			print(f"[Preflight] Smoke test passed (running stably for {timeout_val:.0f}s with no startup crash).")
	return True


def _resolve_worker_count(workers=None, task_count=None, memory_per_task_mb=512):
	"""Return a hardware-safe worker count based on host CPU & free RAM via pyaudiogaming.worker."""
	try:
		from pyaudiogaming import worker as _pyag_worker
		return _pyag_worker.recommended_workers(
			task_count=task_count,
			requested=workers,
			memory_per_task_mb=memory_per_task_mb,
			max_cap=4,
		)
	except Exception:
		cpu_total = os.cpu_count() or 4
		if workers is not None and str(workers).strip().lower() not in ("", "none", "null", "auto"):
			try:
				val = int(workers)
				if val > 0:
					return max(1, min(val, cpu_total))
			except (TypeError, ValueError):
				pass
		return max(1, min(cpu_total // 2, 4))


class _TeeStream:
	def __init__(self, orig, log_file):
		self._orig = orig
		self._log = log_file

	def write(self, data):
		self._orig.write(data)
		try:
			self._log.write(data)
			self._log.flush()
		except Exception:
			pass
		return len(data)

	def flush(self):
		self._orig.flush()
		try:
			self._log.flush()
		except Exception:
			pass

	def isatty(self):
		return getattr(self._orig, "isatty", lambda: False)()


class _BuildLogContext:
	"""Optionally tee stdout/stderr to a log file when log=True or log='path/to/file.log'."""
	def __init__(self, log_opt, default_name="build"):
		self.log_path = None
		if log_opt is True:
			self.log_path = Path(f"{default_name}-build.log").resolve()
		elif isinstance(log_opt, str) and log_opt.strip().lower() not in ("", "false", "0", "none", "null"):
			val = log_opt.strip()
			if val.lower() in ("true", "1", "yes"):
				self.log_path = Path(f"{default_name}-build.log").resolve()
			else:
				self.log_path = Path(val).resolve()
		self._fh = None
		self._orig_out = None
		self._orig_err = None

	def __enter__(self):
		if self.log_path:
			self.log_path.parent.mkdir(parents=True, exist_ok=True)
			self._fh = open(self.log_path, "w", encoding="utf-8", errors="replace")
			self._orig_out, self._orig_err = sys.stdout, sys.stderr
			sys.stdout = _TeeStream(self._orig_out, self._fh)
			sys.stderr = _TeeStream(self._orig_err, self._fh)
			print(f"[Compile] Logging build output to: {self.log_path}")
		return self

	def __exit__(self, exc_type, exc_val, exc_tb):
		if self._fh:
			sys.stdout, sys.stderr = self._orig_out, self._orig_err
			try:
				self._fh.close()
			except Exception:
				pass


def _save_text(content, path):
	path = Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(str(content), encoding="utf-8")


def _load_text(path):
	return Path(path).read_text(encoding="utf-8")


def _find_real_python():
	"""Locate the real Python interpreter to avoid sys.executable pointing to a frozen compile.py."""
	exe = Path(sys.executable).resolve()
	if exe.stem.lower().startswith("python"):
		return str(exe)

	for cand in ("python3", "python", "py"):
		found = shutil.which(cand)
		if found and Path(found).resolve() != exe:
			return found

	for rel in ("python.exe", "bin/python3", "bin/python"):
		base_py = Path(sys.base_prefix) / rel
		if base_py.exists():
			return str(base_py)

	return str(exe)


def _get_portable_env():
	PORTABLE_HOME.mkdir(parents=True, exist_ok=True)
	gradle_home = PORTABLE_HOME / "gradle_cache"
	gradle_home.mkdir(parents=True, exist_ok=True)

	env = os.environ.copy()
	env.pop("PYTHONPATH", None)
	env.pop("PYTHONHOME", None)
	env.pop("PYTHONSTARTUP", None)
	env["PYTHONNOUSERSITE"] = "1"
	env["PYTHONUTF8"] = "1"
	env["PYTHONIOENCODING"] = "utf-8"
	env["BRIEFCASE_HOME"] = str(PORTABLE_HOME)
	env["GRADLE_USER_HOME"] = str(gradle_home)
	env["PYAG_BUILDING_ANDROID"] = "1"
	env["PYAG_BUILDING_BEEWARE"] = "1"

	tools_dir = PORTABLE_HOME / "tools"
	if tools_dir.is_dir():
		for jdk_cand in sorted(tools_dir.glob("java*"), reverse=True):
			if (jdk_cand / "bin").is_dir():
				env["JAVA_HOME"] = str(jdk_cand)
				env["PATH"] = str(jdk_cand / "bin") + os.pathsep + env.get("PATH", "")
				break
		sdk_cand = tools_dir / "android_sdk"
		if sdk_cand.is_dir():
			env["ANDROID_HOME"] = str(sdk_cand)
			env["ANDROID_SDK_ROOT"] = str(sdk_cand)

	return env


def _ensure_briefcase(env=None):
	run_env = env or _get_portable_env()
	py_exe = _find_real_python()
	try:
		subprocess.run(
			[py_exe, "-I", "-m", "briefcase", "--version"],
			stdout=subprocess.DEVNULL,
			stderr=subprocess.DEVNULL,
			env=run_env,
			check=True
		)
	except (subprocess.CalledProcessError, FileNotFoundError):
		print("[BeeWare] Installing Briefcase automatically...")
		subprocess.run(
			[py_exe, "-I", "-m", "pip", "install", "briefcase"],
			env=run_env,
			check=True
		)


def _run_briefcase(args_list, cwd, env):
	py_exe = _find_real_python()
	# Run with -I (Isolated Mode) to isolate from cwd and prevent re-invoking compile.py
	cmd = [py_exe, "-I", "-m", "briefcase"] + list(args_list)
	res = subprocess.run(cmd, cwd=cwd, env=env)
	if res.returncode != 0:
		raise RuntimeError(
			f"Briefcase failed at command: briefcase {' '.join(args_list)} (exit code {res.returncode})"
		)


def _normalize_abis(arch=None):
	raw = arch if isinstance(arch, list) else [arch or "arm64-v8a"]
	# Note: users often keep arch="x64" from Windows configs; Android devices should default to arm64-v8a
	aliases = {
		"a64": "arm64-v8a",
		"arm64": "arm64-v8a",
		"aarch64": "arm64-v8a",
		"x64": "arm64-v8a",
		"arm": "armeabi-v7a",
		"armv7": "armeabi-v7a",
		"a86": "x86"
	}
	abis = []
	for a in raw:
		if not a or str(a).lower() in ("null", "none", "auto"):
			abis.append("arm64-v8a")
		else:
			abis.append(aliases.get(str(a).lower().strip(), str(a).strip()))
	abis = list(dict.fromkeys(abis))
	if any(a not in ABIS for a in abis):
		raise ValueError(f"Unsupported Android ABI: {abis}")
	if sys.version_info >= (3, 12):
		supported_64 = [a for a in abis if a in ("arm64-v8a", "x86_64")]
		if supported_64 != abis:
			print(
				f"[BeeWare] Notice: Python {sys.version_info.major}.{sys.version_info.minor} on Android "
				f"only supports 64-bit ABIs. Adjusting ABIs {abis} -> {supported_64 or ['arm64-v8a']}"
			)
			abis = supported_64 or ["arm64-v8a"]
	return abis


def _collect_and_verify_libs(abis, app_root, staging_native_dir, package_lib_dir, extra_lib_specs=(), ignore_missing_libs=False, allowed_libs=None):
	if staging_native_dir.exists():
		shutil.rmtree(staging_native_dir)
	staging_native_dir.mkdir(parents=True, exist_ok=True)
	if package_lib_dir.exists():
		shutil.rmtree(package_lib_dir)

	allow_set = {str(x).lower() for x in allowed_libs} if allowed_libs is not None else None
	for abi in abis:
		src_dirs = [
			ROOT / "lib" / abi,
			app_root / "lib" / abi,
			app_root / "pyaudiogaming" / "lib" / abi
		]
		target_jni = staging_native_dir / abi
		target_jni.mkdir(parents=True, exist_ok=True)

		copied_files = set()
		skipped_cnt, saved_bytes = 0, 0
		for sdir in src_dirs:
			if not sdir.is_dir():
				continue
			for so_file in sdir.glob("*.so"):
				fname = so_file.name
				lib_fname = fname if fname.startswith("lib") else f"lib{fname}"
				if allow_set is not None and lib_fname.lower() not in allow_set and fname.lower() not in allow_set:
					skipped_cnt += 1
					try:
						saved_bytes += so_file.stat().st_size
					except OSError:
						pass
					continue
				shutil.copy2(so_file, target_jni / lib_fname)
				copied_files.add(lib_fname)
		if allow_set is not None:
			print(f"[SmartLibs] Bundled {len(copied_files)}/{len(copied_files) + skipped_cnt} native libs for android/{abi} (skipped {skipped_cnt}, saved {saved_bytes / (1024 * 1024):.1f} MB).")

		if extra_lib_specs:
			extra_libs = _discover_extra_libs(extra_lib_specs, app_root, "android", abi, ignore_missing=ignore_missing_libs)
			names_log = []
			for so_file, out_name in extra_libs:
				lib_fname = out_name if out_name.startswith("lib") else f"lib{out_name}"
				shutil.copy2(so_file, target_jni / lib_fname)
				copied_files.add(lib_fname)
				names_log.append(f"{so_file.name}->{lib_fname}" if so_file.name != lib_fname else lib_fname)
			if extra_libs:
				print(f"[BeeWare] Bundled {len(extra_libs)} extra .so via -L for {abi}: {', '.join(names_log)}")

		req_check = ("libbass.so", "libbassmix.so", "libbass_fx.so")
		if allow_set is not None:
			req_check = tuple(r for r in req_check if r in allow_set) or ("libbass.so",)
		for required in req_check:
			if required not in copied_files:
				raise ValueError(
					f"Missing required Android library '{required}' for ABI '{abi}'. "
					f"Expected inside: {ROOT / 'lib' / abi}"
				)


def _patch_android_manifest(manifest_path):
	if not manifest_path.exists():
		return
	text = _load_text(manifest_path)
	# Normalize permissions missing the android.permission. prefix
	for short_perm in ("INTERNET", "ACCESS_NETWORK_STATE", "RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS", "WAKE_LOCK", "VIBRATE", "POST_NOTIFICATIONS", "USE_FULL_SCREEN_INTENT"):
		bad_tag = f'<uses-permission android:name="{short_perm}"/>'
		good_tag = f'<uses-permission android:name="android.permission.{short_perm}"/>'
		if bad_tag in text:
			if good_tag in text:
				text = text.replace(bad_tag, "")
			else:
				text = text.replace(bad_tag, good_tag)
	if 'android:extractNativeLibs=' not in text and '<application' in text:
		text = text.replace('<application', '<application\n        android:extractNativeLibs="true"', 1)
	if 'android:showWhenLocked=' not in text and '<activity' in text:
		text = text.replace('<activity', '<activity\n            android:showWhenLocked="true"\n            android:turnScreenOn="true"', 1)
	_save_text(text, manifest_path)


def _patch_gradle_properties(gradle_project_dir, workers=None):
	"""Configure Gradle parallel, cache, daemon, RAM, and worker cap for fast builds without freezing CPU."""
	props_path = Path(gradle_project_dir) / "gradle.properties"
	if not props_path.exists():
		return
	text = _load_text(props_path)
	marker = "# [PYAUDIOGAMING_GRADLE_SPEED_PATCH]"
	if marker in text:
		text = text.split(marker)[0].rstrip()
	# Remove old jvmargs/parallel/workers lines so our tuned settings take effect
	lines = []
	for ln in text.splitlines():
		s = ln.strip()
		if s.startswith(("org.gradle.jvmargs=", "org.gradle.parallel=", "org.gradle.caching=", "org.gradle.daemon=", "org.gradle.workers.max=")):
			continue
		lines.append(ln)
	max_w = _resolve_worker_count(workers)
	speed_block = f"""
{marker}
org.gradle.daemon=true
org.gradle.parallel=true
org.gradle.caching=true
org.gradle.configureondemand=true
org.gradle.workers.max={max_w}
org.gradle.jvmargs=-Xmx4g -XX:+UseParallelGC -Dfile.encoding=UTF-8
"""
	_save_text("\n".join(lines).rstrip() + "\n" + speed_block, props_path)


def _inject_gradle_jnilibs(workspace, slug, staging_native_dir, abis, workers=None):
	gradle_project_dir = workspace / "build" / slug / "android" / "gradle"
	gradle_app_dir = gradle_project_dir / "app"
	if not gradle_app_dir.exists():
		raise RuntimeError(f"Gradle project directory not found at: {gradle_app_dir}")

	_patch_gradle_properties(gradle_project_dir, workers=workers)

	jni_libs_dir = gradle_app_dir / "src" / "main" / "jniLibs"
	if jni_libs_dir.exists():
		shutil.rmtree(jni_libs_dir)
	jni_libs_dir.mkdir(parents=True, exist_ok=True)

	for abi in abis:
		src_abi = staging_native_dir / abi
		dst_abi = jni_libs_dir / abi
		if src_abi.is_dir():
			shutil.copytree(src_abi, dst_abi, dirs_exist_ok=True)
			so_list = [p.name for p in dst_abi.glob("*.so")]
			print(f"[BeeWare] Injected {len(so_list)} native libraries into jniLibs/{abi}: {', '.join(so_list)}")

	java_src_dir = ROOT / "pygame_shim" / "java"
	if not java_src_dir.is_dir():
		java_src_dir = ROOT / "include" / "android" / "java"
	if java_src_dir.is_dir():
		gradle_java_dir = gradle_app_dir / "src" / "main" / "java"
		shutil.copytree(java_src_dir, gradle_java_dir, dirs_exist_ok=True)
		java_files = [p.name for p in java_src_dir.rglob("*.java")]
		if java_files:
			print(f"[BeeWare] Injected Android native Java bridge: {', '.join(java_files)}")

	_patch_android_manifest(gradle_app_dir / "src" / "main" / "AndroidManifest.xml")

	build_gradle_path = gradle_app_dir / "build.gradle"
	if build_gradle_path.exists():
		gradle_text = _load_text(build_gradle_path)
		marker = "// [PYAUDIOGAMING_JNILIBS_PATCH]"
		if marker in gradle_text:
			gradle_text = gradle_text.split(marker)[0].rstrip()

		abi_filters = ", ".join(f'"{a}"' for a in abis)
		patch_block = f"""
{marker}
android {{
    defaultConfig {{
        targetSdkVersion 34
        ndk {{
            abiFilters.clear()
            abiFilters {abi_filters}
        }}
        python {{
            extractPackages "*"
            pyc {{
                src true
            }}
        }}
    }}
    buildTypes {{
        release {{
            signingConfig signingConfigs.debug
        }}
    }}
    packagingOptions {{
        jniLibs {{
            useLegacyPackaging true
        }}
    }}
    aaptOptions {{
        noCompress "zb", "ogg", "mp3", "wav", "pak", "pkg", "flac", "opus"
    }}
}}
"""
		_save_text(gradle_text + "\n" + patch_block, build_gradle_path)


def _is_apk_signed(apk_path):
	apk_path = Path(apk_path)
	if not apk_path.is_file() or apk_path.name.lower().endswith("-unsigned.apk"):
		return False
	try:
		with zipfile.ZipFile(apk_path, "r") as zf:
			names = zf.namelist()
			if any(
				n.startswith("META-INF/") and n.upper().endswith((".RSA", ".DSA", ".EC"))
				for n in names
			):
				return True
		with apk_path.open("rb") as f:
			size = apk_path.stat().st_size
			read_len = min(size, 65536 + 1024)
			f.seek(max(0, size - read_len))
			tail = f.read()
			if b"APK Sig Block 42" in tail:
				return True
	except Exception:
		return False
	return False


def _ensure_apk_signed(apk_path, env):
	apk_path = Path(apk_path)
	if _is_apk_signed(apk_path):
		return apk_path

	print(f"[BeeWare] APK '{apk_path.name}' is unsigned. Signing with Android debug keystore...")
	sdk_dir = PORTABLE_HOME / "tools" / "android_sdk"
	signers = sorted(sdk_dir.glob("build-tools/*/apksigner.bat"), reverse=True) if sdk_dir.exists() else []
	if not signers:
		raise RuntimeError(f"APK '{apk_path}' is unsigned and apksigner was not found in {sdk_dir}")

	keystore = Path.home() / ".android" / "debug.keystore"
	if not keystore.exists():
		keystore = PORTABLE_HOME / "debug.keystore"
	if not keystore.exists():
		keystore.parent.mkdir(parents=True, exist_ok=True)
		keytool_cands = sorted((PORTABLE_HOME / "tools").glob("java*/bin/keytool.exe"), reverse=True)
		keytool = str(keytool_cands[0]) if keytool_cands else "keytool"
		subprocess.run(
			[
				keytool, "-genkeypair", "-v",
				"-keystore", str(keystore),
				"-storepass", "android",
				"-alias", "androiddebugkey",
				"-keypass", "android",
				"-keyalg", "RSA",
				"-keysize", "2048",
				"-validity", "10000",
				"-dname", "CN=Android Debug,O=Android,C=US"
			],
			env=env,
			check=True
		)

	subprocess.run(
		[
			str(signers[0]), "sign",
			"--ks", str(keystore),
			"--ks-pass", "pass:android",
			"--ks-key-alias", "androiddebugkey",
			"--key-pass", "pass:android",
			str(apk_path)
		],
		env=env,
		check=True
	)
	return apk_path


def _chacha20_xor(key, nonce, data, counter=1):
	"""Pure-Python RFC 8439 ChaCha20 stream cipher (matches native C vault byte-for-byte)."""
	if len(key) != 32 or len(nonce) != 12:
		raise ValueError("ChaCha20 requires 32-byte key and 12-byte nonce")
	consts = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)
	k_words = struct.unpack("<8I", key)
	n_words = struct.unpack("<3I", nonce)
	out = bytearray(len(data))
	pos = 0
	n = len(data)
	blk_cnt = counter & 0xFFFFFFFF
	while pos < n:
		st = [
			consts[0], consts[1], consts[2], consts[3],
			k_words[0], k_words[1], k_words[2], k_words[3],
			k_words[4], k_words[5], k_words[6], k_words[7],
			blk_cnt, n_words[0], n_words[1], n_words[2],
		]
		x = st[:]
		for _ in range(10):
			for a, b, c, d in (
				(0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15),
				(0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14),
			):
				x[a] = (x[a] + x[b]) & 0xFFFFFFFF; v = x[d] ^ x[a]; x[d] = ((v << 16) | (v >> 16)) & 0xFFFFFFFF
				x[c] = (x[c] + x[d]) & 0xFFFFFFFF; v = x[b] ^ x[c]; x[b] = ((v << 12) | (v >> 20)) & 0xFFFFFFFF
				x[a] = (x[a] + x[b]) & 0xFFFFFFFF; v = x[d] ^ x[a]; x[d] = ((v << 8) | (v >> 24)) & 0xFFFFFFFF
				x[c] = (x[c] + x[d]) & 0xFFFFFFFF; v = x[b] ^ x[c]; x[b] = ((v << 7) | (v >> 25)) & 0xFFFFFFFF
		ks = struct.pack("<16I", *(((x[i] + st[i]) & 0xFFFFFFFF) for i in range(16)))
		chunk = min(64, n - pos)
		for i in range(chunk):
			out[pos + i] = data[pos + i] ^ ks[i]
		pos += chunk
		blk_cnt = (blk_cnt + 1) & 0xFFFFFFFF
	return bytes(out)


def _find_android_ndk_bin():
	"""Locate Android NDK LLVM prebuilt bin directory if installed."""
	candidates = []
	for env_var in ("ANDROID_NDK_HOME", "ANDROID_NDK_ROOT", "NDK_HOME"):
		val = os.environ.get(env_var)
		if val:
			candidates.append(Path(val))
	for sdk_root in (
		PORTABLE_HOME / "tools" / "android_sdk",
		Path(os.environ.get("ANDROID_HOME", "")) if os.environ.get("ANDROID_HOME") else None,
		Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" if os.environ.get("LOCALAPPDATA") else None,
	):
		if sdk_root and (sdk_root / "ndk").is_dir():
			candidates.extend(sorted((sdk_root / "ndk").iterdir(), reverse=True))
		if sdk_root and (sdk_root / "ndk-bundle").is_dir():
			candidates.append(sdk_root / "ndk-bundle")
	host_tag = "windows-x86_64" if os.name == "nt" else ("darwin-x86_64" if sys.platform == "darwin" else "linux-x86_64")
	for ndk_dir in candidates:
		if not ndk_dir or not ndk_dir.is_dir():
			continue
		bin_dir = ndk_dir / "toolchains" / "llvm" / "prebuilt" / host_tag / "bin"
		if bin_dir.is_dir():
			return bin_dir
	return None


def _ensure_android_ndk(env=None):
	"""Find Android NDK; if missing, auto-download the NDK LTS via sdkmanager into PORTABLE_HOME."""
	ndk_bin = _find_android_ndk_bin()
	if ndk_bin is not None:
		return ndk_bin

	sdk_root = PORTABLE_HOME / "tools" / "android_sdk"
	if not sdk_root.is_dir():
		return None

	sdkman_name = "sdkmanager.bat" if os.name == "nt" else "sdkmanager"
	sdkman = None
	for cand in sorted((sdk_root / "cmdline-tools").glob(f"*/bin/{sdkman_name}"), reverse=True):
		if cand.is_file():
			sdkman = cand
			break
	if sdkman is None:
		return None

	run_env = env or _get_portable_env()
	ndk_pkg = "ndk;26.3.11579264"
	print(f"[BeeWare] Android NDK not found. Downloading {ndk_pkg} via sdkmanager (one-time setup)...")
	try:
		res = subprocess.run(
			[str(sdkman), f"--sdk_root={sdk_root}", "--install", ndk_pkg],
			input="y\n" * 20,
			text=True,
			env=run_env,
		)
		if res.returncode == 0:
			return _find_android_ndk_bin()
	except Exception as e:
		print(f"[BeeWare] Warning: Could not auto-download Android NDK ({e}). Falling back to standard packaging mode.")
	return None


def _get_chaquopy_python_sdk(abi):
	"""Extract and cache Python headers + libpython*.so from Chaquopy gradle_cache for the target ABI."""
	target_root = PORTABLE_HOME / "gradle_cache" / "caches" / "modules-2" / "files-2.1" / "com.chaquo.python" / "target"
	if not target_root.is_dir():
		return None

	py_mm = f"{sys.version_info.major}.{sys.version_info.minor}"
	all_zips = sorted(target_root.rglob(f"target-*-{abi}.zip"), reverse=True)
	if not all_zips:
		return None
	chosen_zip = next((z for z in all_zips if f"target-{py_mm}." in z.name), all_zips[0])

	m = re.search(r"target-(\d+\.\d+)\.", chosen_zip.name)
	py_ver = m.group(1) if m else py_mm
	cache_dir = GLOBAL_CACHE_HOME / "cython_sdk" / f"py{py_ver}" / abi
	inc_dir = cache_dir / "include" / f"python{py_ver}"
	lib_dir = cache_dir / "jniLibs" / abi
	lib_so = lib_dir / f"libpython{py_ver}.so"

	if not (inc_dir / "Python.h").is_file() or not lib_so.is_file():
		cache_dir.mkdir(parents=True, exist_ok=True)
		with zipfile.ZipFile(chosen_zip, "r") as zf:
			for name in zf.namelist():
				if name.startswith(f"include/python{py_ver}/") or name == f"jniLibs/{abi}/libpython{py_ver}.so":
					zf.extract(name, cache_dir)

	if not (inc_dir / "Python.h").is_file() or not lib_so.is_file():
		return None
	return inc_dir, lib_dir, f"python{py_ver}", py_ver


def _compile_cython_android_modules(app_src, abis, staging_native_dir, env=None, workers=None):
	"""Compile .py modules in parallel to native .so using Cython + Android NDK with SHA-256 caching."""
	ndk_bin = _ensure_android_ndk(env)
	if ndk_bin is None:
		return {}

	py_exe = _find_real_python()
	run_env = env or _get_portable_env()
	cy_chk = subprocess.run(
		[py_exe, "-I", "-c", "import Cython; print(Cython.__version__)"],
		capture_output=True, text=True, env=run_env
	)
	if cy_chk.returncode != 0:
		print("[BeeWare] Installing Cython for native .so compilation...")
		inst = subprocess.run([py_exe, "-I", "-m", "pip", "install", "cython"], env=run_env)
		if inst.returncode != 0:
			return {}
		cy_chk = subprocess.run(
			[py_exe, "-I", "-c", "import Cython; print(Cython.__version__)"],
			capture_output=True, text=True, env=run_env
		)
		if cy_chk.returncode != 0:
			return {}
	cy_ver = cy_chk.stdout.strip() or "0"

	abi_clang = {
		"arm64-v8a": "aarch64-linux-android24-clang",
		"armeabi-v7a": "armv7a-linux-androideabi24-clang",
		"x86_64": "x86_64-linux-android24-clang",
		"x86": "i686-linux-android24-clang",
	}
	ext = ".cmd" if os.name == "nt" else ""

	abi_toolchains = {}
	for abi in abis:
		sdk_info = _get_chaquopy_python_sdk(abi)
		if not sdk_info:
			print(f"[BeeWare] Chaquopy Python SDK not cached yet for '{abi}' (Cython native build will activate automatically after first Gradle download).")
			return {}
		clang_name = abi_clang.get(abi)
		if not clang_name:
			return {}
		clang_exe = ndk_bin / (clang_name + ext)
		if not clang_exe.exists():
			clang_exe = ndk_bin / clang_name
		if not clang_exe.exists():
			return {}
		abi_toolchains[abi] = (clang_exe, sdk_info)

	skip_top = {"pyaudiogaming", "pygame", "res", "lib", "include", "utils"}
	skip_root_files = {"__init__.py", "__main__.py", "_pyag_entry.py", "main.py"}
	targets = []
	for py_path in sorted(app_src.rglob("*.py")):
		rel = py_path.relative_to(app_src)
		if rel.parts[0] in skip_top:
			continue
		if len(rel.parts) == 1 and rel.name in skip_root_files:
			continue
		if rel.name == "__init__.py":
			continue
		mod_name = ".".join(rel.with_suffix("").parts)
		if not mod_name or not all(p.isidentifier() for p in mod_name.split(".")):
			continue
		src_bytes = py_path.read_bytes()
		mangled = mod_name.replace(".", "__")
		so_filename = f"libg2rt_{mangled}.so"
		src_hash = hashlib.sha256(src_bytes).hexdigest()[:20]
		targets.append((py_path, mod_name, rel.as_posix(), so_filename, src_hash))

	if not targets:
		return {}

	t0 = time.time()
	max_workers = _resolve_worker_count(workers)
	build_tmp = staging_native_dir / "_cython_tmp"
	if build_tmp.exists():
		shutil.rmtree(build_tmp, ignore_errors=True)
	build_tmp.mkdir(parents=True, exist_ok=True)

	# Check cache first to skip unchanged files completely
	need_cython = []
	cached_count = 0
	for item in targets:
		py_path, mod_name, rel_posix, so_filename, src_hash = item
		all_cached = True
		for abi, (_, (_, _, _, py_ver)) in abi_toolchains.items():
			c_so = GLOBAL_CACHE_HOME / "cython_cache" / f"py{py_ver}" / abi / f"{so_filename}.{cy_ver}.{src_hash}.so"
			if not c_so.is_file():
				all_cached = False
				break
		if all_cached:
			cached_count += 1
		else:
			need_cython.append(item)

	print(
		f"[BeeWare] Cython + NDK: {len(targets)} modules ({cached_count} cached, "
		f"{len(need_cython)} to build across {max_workers} threads)..."
	)

	c_files = {}
	if need_cython:
		def _cythonize_one(item):
			py_path, mod_name, rel_posix, so_filename, src_hash = item
			out_c = build_tmp / f"{mod_name.replace('.', '__')}.c"
			cmd = [
				py_exe, "-I", "-m", "cython", "-3", "--fast-fail",
				"-X", "language_level=3,embedsignature=False,binding=False,linetrace=False",
				"-o", str(out_c), str(py_path)
			]
			res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=run_env, creationflags=_LOW_PRIORITY_FLAGS)
			if res.returncode == 0 and out_c.is_file():
				return mod_name, out_c
			return mod_name, None

		with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
			for mod_name, out_c in pool.map(_cythonize_one, need_cython):
				if out_c is not None:
					c_files[mod_name] = out_c

	# Compile .c -> .so in parallel using NDK clang (-O2 -fvisibility=hidden -s)
	compile_jobs = []
	for item in targets:
		py_path, mod_name, rel_posix, so_filename, src_hash = item
		for abi, (clang_exe, (inc_dir, lib_dir, py_lib_name, py_ver)) in abi_toolchains.items():
			cache_so = GLOBAL_CACHE_HOME / "cython_cache" / f"py{py_ver}" / abi / f"{so_filename}.{cy_ver}.{src_hash}.so"
			dst_so = staging_native_dir / abi / so_filename
			dst_so.parent.mkdir(parents=True, exist_ok=True)
			if cache_so.is_file():
				shutil.copy2(cache_so, dst_so)
			elif mod_name in c_files:
				compile_jobs.append((mod_name, abi, clang_exe, inc_dir, lib_dir, py_lib_name, c_files[mod_name], dst_so, cache_so))

	failed_mods = set()
	if compile_jobs:
		def _clang_one(job):
			mod_name, abi, clang_exe, inc_dir, lib_dir, py_lib_name, c_path, dst_so, cache_so = job
			cmd = [
				str(clang_exe), "-shared", "-fPIC", "-O1",
				"-fvisibility=hidden", "-s",
				f"-I{inc_dir}", f"-L{lib_dir}",
				str(c_path), f"-l{py_lib_name}",
				"-o", str(dst_so)
			]
			res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_LOW_PRIORITY_FLAGS)
			if res.returncode == 0 and dst_so.is_file():
				cache_so.parent.mkdir(parents=True, exist_ok=True)
				shutil.copy2(dst_so, cache_so)
				return mod_name, True
			return mod_name, False

		with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
			for mod_name, ok in pool.map(_clang_one, compile_jobs):
				if not ok:
					failed_mods.add(mod_name)

	shutil.rmtree(build_tmp, ignore_errors=True)

	native_mods = {}
	for py_path, mod_name, rel_posix, so_filename, src_hash in targets:
		if mod_name in failed_mods:
			continue
		if all((staging_native_dir / abi / so_filename).is_file() for abi in abis):
			native_mods[mod_name] = (so_filename, rel_posix)
			try:
				py_path.unlink()
			except OSError:
				pass
		else:
			for abi in abis:
				p = staging_native_dir / abi / so_filename
				if p.is_file():
					try:
						p.unlink()
					except OSError:
						pass

	elapsed = time.time() - t0
	print(f"[BeeWare] Cython + NDK completed: {len(native_mods)}/{len(targets)} native .so modules in {elapsed:.1f}s.")
	return native_mods


def _compile_native_vault_so(key, abis, staging_native_dir):
	"""Auto-compile libg2rt.so with obfuscated random key for each ABI using Android NDK."""
	ndk_bin = _find_android_ndk_bin()
	if ndk_bin is None:
		return False

	abi_clang = {
		"arm64-v8a": "aarch64-linux-android21-clang",
		"armeabi-v7a": "armv7a-linux-androideabi21-clang",
		"x86_64": "x86_64-linux-android21-clang",
		"x86": "i686-linux-android21-clang",
	}
	ext = ".cmd" if os.name == "nt" else ""
	strip_exe = ndk_bin / ("llvm-strip.exe" if os.name == "nt" else "llvm-strip")

	mask = os.urandom(32)
	obf = bytes(key[i] ^ mask[i] for i in range(32))
	obf_c = ", ".join(str(b) for b in obf)
	mask_c = ", ".join(str(b) for b in mask)

	c_code = f"""#include <stdint.h>
#include <stddef.h>

static inline uint32_t rotl32(uint32_t v, int c) {{ return (v << c) | (v >> (32 - c)); }}
static inline uint32_t load32(const uint8_t *p) {{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}}
static inline void store32(uint8_t *p, uint32_t v) {{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}}
static void qr(uint32_t *x, int a, int b, int c, int d) {{
    x[a] += x[b]; x[d] = rotl32(x[d] ^ x[a], 16);
    x[c] += x[d]; x[b] = rotl32(x[b] ^ x[c], 12);
    x[a] += x[b]; x[d] = rotl32(x[d] ^ x[a], 8);
    x[c] += x[d]; x[b] = rotl32(x[b] ^ x[c], 7);
}}

__attribute__((visibility("default")))
int g2rt_unlock(const uint8_t *nonce12, uint8_t *buf, size_t len) {{
    if (!nonce12 || !buf) return -1;
    static const uint8_t k_a[32] = {{{obf_c}}};
    static const uint8_t k_b[32] = {{{mask_c}}};
    uint8_t key[32];
    for (int i = 0; i < 32; i++) key[i] = (uint8_t)(k_a[i] ^ k_b[i]);
    uint32_t st[16];
    st[0] = 0x61707865u; st[1] = 0x3320646eu; st[2] = 0x79622d32u; st[3] = 0x6b206574u;
    for (int i = 0; i < 8; i++) st[4 + i] = load32(key + i * 4);
    st[12] = 1u;
    st[13] = load32(nonce12);
    st[14] = load32(nonce12 + 4);
    st[15] = load32(nonce12 + 8);
    size_t pos = 0;
    while (pos < len) {{
        uint32_t x[16];
        for (int i = 0; i < 16; i++) x[i] = st[i];
        for (int r = 0; r < 10; r++) {{
            qr(x, 0, 4, 8, 12); qr(x, 1, 5, 9, 13); qr(x, 2, 6, 10, 14); qr(x, 3, 7, 11, 15);
            qr(x, 0, 5, 10, 15); qr(x, 1, 6, 11, 12); qr(x, 2, 7, 8, 13); qr(x, 3, 4, 9, 14);
        }}
        uint8_t ks[64];
        for (int i = 0; i < 16; i++) store32(ks + i * 4, x[i] + st[i]);
        size_t chunk = (len - pos < 64) ? (len - pos) : 64;
        for (size_t i = 0; i < chunk; i++) buf[pos + i] ^= ks[i];
        pos += chunk;
        st[12]++;
    }}
    for (int i = 0; i < 32; i++) key[i] = 0;
    return 0;
}}
"""
	tmp_c = staging_native_dir / "_pyag_vault_tmp.c"
	tmp_c.write_text(c_code, encoding="utf-8")
	try:
		for abi in abis:
			clang_name = abi_clang.get(abi)
			if not clang_name:
				return False
			clang_exe = ndk_bin / (clang_name + ext)
			if not clang_exe.exists():
				clang_exe = ndk_bin / clang_name
			if not clang_exe.exists():
				return False
			out_so = staging_native_dir / abi / "libg2rt.so"
			out_so.parent.mkdir(parents=True, exist_ok=True)
			cmd = [
				str(clang_exe), "-shared", "-fPIC", "-O3",
				"-fvisibility=hidden", "-s",
				str(tmp_c), "-o", str(out_so)
			]
			res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
			if res.returncode != 0 or not out_so.is_file():
				return False
			if strip_exe.exists():
				subprocess.run([str(strip_exe), "--strip-unneeded", str(out_so)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
		return True
	finally:
		try:
			if tmp_c.exists():
				tmp_c.unlink()
		except OSError:
			pass


def _dir_has_py_modules(dir_path):
	"""Return True if dir_path contains any .py files (supports both regular packages and PEP 420 namespace packages)."""
	try:
		for p in Path(dir_path).rglob("*.py"):
			if "__pycache__" not in p.parts:
				return True
	except OSError:
		pass
	return False


def _pack_android_sources(app_src, abis, staging_native_dir, native_mods=None):
	"""Encrypt all game .py modules into _app.pkg with a per-build random 256-bit key and remove plaintext .py files."""
	skip_top = {"pyaudiogaming", "pygame", "res", "lib", "include", "utils"}
	entries = []
	seen_mods = set()
	py_files_to_remove = []

	for py_path in sorted(app_src.rglob("*.py")):
		rel = py_path.relative_to(app_src)
		if rel.parts[0] in skip_top:
			continue
		if len(rel.parts) == 1 and rel.name in ("__init__.py", "__main__.py"):
			continue
		is_pkg = (rel.name == "__init__.py")
		if is_pkg:
			mod_name = ".".join(rel.parts[:-1])
		else:
			mod_name = ".".join(rel.with_suffix("").parts)
		if not mod_name:
			continue
		src_bytes = py_path.read_bytes()
		rel_posix = rel.as_posix()
		entries.append((mod_name, is_pkg, rel_posix, src_bytes))
		seen_mods.add(mod_name)
		py_files_to_remove.append(py_path)

	# Synthesize virtual package entries for PEP 420 namespace packages (e.g. maps/ without __init__.py)
	all_dotted = list(seen_mods) + list((native_mods or {}).keys())
	for mname in all_dotted:
		parts = mname.split(".")
		for depth in range(1, len(parts)):
			pkg = ".".join(parts[:depth])
			if pkg not in seen_mods:
				seen_mods.add(pkg)
				entries.append((pkg, True, "/".join(parts[:depth]) + "/__init__.py", b""))

	if not entries:
		return "none", None

	buf = bytearray()
	buf.extend(struct.pack("<I", len(entries)))
	for mod_name, is_pkg, rel_posix, src_bytes in entries:
		nb = mod_name.encode("utf-8")
		rb = rel_posix.encode("utf-8")
		buf.extend(struct.pack("<H", len(nb)))
		buf.extend(nb)
		buf.append(1 if is_pkg else 0)
		buf.extend(struct.pack("<H", len(rb)))
		buf.extend(rb)
		buf.extend(struct.pack("<I", len(src_bytes)))
		buf.extend(src_bytes)

	compressed = zlib.compress(bytes(buf), 6)
	key = os.urandom(32)
	nonce = os.urandom(12)
	ciphertext = _chacha20_xor(key, nonce, compressed, counter=1)

	pkg_path = app_src / "_app.pkg"
	pkg_path.write_bytes(b"PYAG" + nonce + ciphertext)

	# Remove all packed plaintext .py files and clean empty package directories
	for py_path in py_files_to_remove:
		try:
			py_path.unlink()
		except OSError:
			pass
	for dir_path in sorted(app_src.rglob("*"), reverse=True):
		if dir_path.is_dir() and dir_path.relative_to(app_src).parts[0] not in skip_top:
			try:
				if not any(dir_path.iterdir()):
					dir_path.rmdir()
			except OSError:
				pass

	native_ok = _compile_native_vault_so(key, abis, staging_native_dir)
	if native_ok:
		print(f"[BeeWare] Packaged {len(entries)} application modules (native protection).")
		return "native", None

	print(f"[BeeWare] Packaged {len(entries)} application modules (standard protection).")
	return "py", key


def _build_vault_bootstrap_snippet(vault_mode, vault_key, native_mods=None):
	"""Generate RAM-only sys.meta_path import hook snippet for __main__.py (native Cython .so + encrypted _app.pkg)."""
	native_snippet = ""
	if native_mods:
		native_snippet = f"""_NATIVE_MODS = {native_mods!r}


def _find_android_native_lib_dir():
    try:
        from java import jclass
        app = jclass("com.chaquo.python.Python").getPlatform().getApplication()
        ndir = app.getApplicationInfo().nativeLibraryDir
        if ndir and os.path.isdir(ndir):
            return ndir
    except Exception:
        pass
    try:
        with open("/proc/self/maps", "r", encoding="utf-8", errors="ignore") as _mf:
            for _ln in _mf:
                if "libpython" in _ln or "libbass.so" in _ln or "libg2rt.so" in _ln:
                    _idx = _ln.find("/")
                    if _idx != -1:
                        _cand = os.path.dirname(_ln[_idx:].strip())
                        if _cand and os.path.isdir(_cand):
                            return _cand
    except Exception:
        pass
    try:
        from pyaudiogaming import system as _sys_chk
        if hasattr(_sys_chk, "get_android_native_lib_dir"):
            ndir = _sys_chk.get_android_native_lib_dir()
            if ndir and os.path.isdir(ndir):
                return ndir
    except Exception:
        pass
    return None


class _NativeModLoader:
    def __init__(self, fullname, so_path, rel_path, app_dir):
        import importlib.machinery
        self._inner = importlib.machinery.ExtensionFileLoader(fullname, so_path)
        self.rel_path = rel_path
        self.app_dir = app_dir

    def create_module(self, spec):
        mod = self._inner.create_module(spec)
        if mod is not None:
            try:
                mod.__file__ = os.path.join(self.app_dir, self.rel_path)
            except Exception:
                pass
        return mod

    def exec_module(self, module):
        try:
            module.__file__ = os.path.join(self.app_dir, self.rel_path)
        except Exception:
            pass
        self._inner.exec_module(module)
        try:
            module.__file__ = os.path.join(self.app_dir, self.rel_path)
        except Exception:
            pass


class _NativeModFinder:
    def __init__(self, mods, lib_dir, app_dir):
        self._mods = mods
        self._lib_dir = lib_dir
        self._app_dir = app_dir

    def find_spec(self, fullname, path=None, target=None):
        entry = self._mods.get(fullname)
        if entry is None or not self._lib_dir:
            return None
        so_name, rel_path = entry
        so_path = os.path.join(self._lib_dir, so_name)
        if not os.path.isfile(so_path):
            return None
        import importlib.machinery
        loader = _NativeModLoader(fullname, so_path, rel_path, self._app_dir)
        return importlib.machinery.ModuleSpec(fullname, loader, origin=so_path, is_package=False)


_NATIVE_LIB_DIR = _find_android_native_lib_dir()
if _NATIVE_LIB_DIR:
    sys.meta_path.insert(0, _NativeModFinder(_NATIVE_MODS, _NATIVE_LIB_DIR, _APP_DIR))
"""

	if vault_mode == "none":
		return native_snippet
	if vault_mode == "native":
		unlock_fn = r"""def _vault_decrypt(nonce, raw):
    import ctypes
    lib = None
    for _cand in ("libg2rt.so", "g2rt"):
        try:
            lib = ctypes.CDLL(_cand)
            break
        except Exception:
            pass
    if lib is None:
        from pyaudiogaming import system as _sys_chk
        lib = _sys_chk.load_dll("libg2rt")
    buf = ctypes.create_string_buffer(raw, len(raw))
    fn = lib.g2rt_unlock
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
    fn.restype = ctypes.c_int
    if fn(nonce, buf, len(raw)) != 0:
        raise RuntimeError("Native g2rt unlock failed")
    return buf.raw
"""
	else:
		mask = os.urandom(32)
		obf = bytes(vault_key[i] ^ mask[i] for i in range(32))
		unlock_fn = f"""_VAULT_A = {list(obf)!r}
_VAULT_B = {list(mask)!r}


def _vault_decrypt(nonce, raw):
    import struct
    key = bytes(_VAULT_A[i] ^ _VAULT_B[i] for i in range(32))
    consts = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)
    kw = struct.unpack("<8I", key)
    nw = struct.unpack("<3I", nonce)
    out = bytearray(len(raw))
    pos, n, cnt = 0, len(raw), 1
    while pos < n:
        st = [consts[0], consts[1], consts[2], consts[3], kw[0], kw[1], kw[2], kw[3], kw[4], kw[5], kw[6], kw[7], cnt, nw[0], nw[1], nw[2]]
        x = st[:]
        for _ in range(10):
            for a, b, c, d in ((0,4,8,12),(1,5,9,13),(2,6,10,14),(3,7,11,15),(0,5,10,15),(1,6,11,12),(2,7,8,13),(3,4,9,14)):
                x[a] = (x[a] + x[b]) & 0xFFFFFFFF; v = x[d] ^ x[a]; x[d] = ((v << 16) | (v >> 16)) & 0xFFFFFFFF
                x[c] = (x[c] + x[d]) & 0xFFFFFFFF; v = x[b] ^ x[c]; x[b] = ((v << 12) | (v >> 20)) & 0xFFFFFFFF
                x[a] = (x[a] + x[b]) & 0xFFFFFFFF; v = x[d] ^ x[a]; x[d] = ((v << 8) | (v >> 24)) & 0xFFFFFFFF
                x[c] = (x[c] + x[d]) & 0xFFFFFFFF; v = x[b] ^ x[c]; x[b] = ((v << 7) | (v >> 25)) & 0xFFFFFFFF
        ks = struct.pack("<16I", *(((x[i] + st[i]) & 0xFFFFFFFF) for i in range(16)))
        ch = min(64, n - pos)
        for i in range(ch):
            out[pos + i] = raw[pos + i] ^ ks[i]
        pos += ch
        cnt = (cnt + 1) & 0xFFFFFFFF
    return bytes(out)
"""

	loader_code = r"""
class _VaultLoader:
    def __init__(self, fullname, is_pkg, rel_path, src_bytes, app_dir):
        self.fullname = fullname
        self.is_pkg = is_pkg
        self.rel_path = rel_path
        self.src_bytes = src_bytes
        self.app_dir = app_dir

    def create_module(self, spec):
        return None

    def get_code(self, fullname):
        return compile(self.src_bytes, f"<{self.fullname}>", "exec")

    def get_source(self, fullname):
        return None

    def is_package(self, fullname):
        return self.is_pkg

    def exec_module(self, module):
        module.__file__ = os.path.join(self.app_dir, self.rel_path)
        if self.is_pkg:
            module.__path__ = [os.path.dirname(module.__file__)]
            module.__package__ = self.fullname
        else:
            module.__package__ = self.fullname.rpartition(".")[0]
        exec(self.get_code(self.fullname), module.__dict__)


class _VaultFinder:
    def __init__(self, mods, app_dir):
        self._mods = mods
        self._app_dir = app_dir

    def find_spec(self, fullname, path=None, target=None):
        entry = self._mods.get(fullname)
        if entry is None:
            return None
        import importlib.machinery
        is_pkg, rel_path, src_bytes = entry
        loader = _VaultLoader(fullname, is_pkg, rel_path, src_bytes, self._app_dir)
        spec = importlib.machinery.ModuleSpec(fullname, loader, is_package=is_pkg)
        if is_pkg:
            spec.submodule_search_locations = [os.path.dirname(os.path.join(self._app_dir, rel_path))]
        return spec


def _install_vault_hook():
    import struct, zlib
    pkg_file = os.path.join(_APP_DIR, "_app.pkg")
    if not os.path.isfile(pkg_file):
        return
    with open(pkg_file, "rb") as _f:
        blob = _f.read()
    if len(blob) < 16 or blob[:4] != b"PYAG":
        raise RuntimeError("Invalid encrypted application bundle")
    nonce, enc = blob[4:16], blob[16:]
    plain = zlib.decompress(_vault_decrypt(nonce, enc))
    off = 0
    (count,) = struct.unpack_from("<I", plain, off); off += 4
    mods = {}
    for _ in range(count):
        (nlen,) = struct.unpack_from("<H", plain, off); off += 2
        mname = plain[off:off + nlen].decode("utf-8"); off += nlen
        is_pkg = bool(plain[off]); off += 1
        (rlen,) = struct.unpack_from("<H", plain, off); off += 2
        rpath = plain[off:off + rlen].decode("utf-8"); off += rlen
        (slen,) = struct.unpack_from("<I", plain, off); off += 4
        sbytes = plain[off:off + slen]; off += slen
        mods[mname] = (is_pkg, rpath, sbytes)
    sys.meta_path.insert(0, _VaultFinder(mods, _APP_DIR))


_install_vault_hook()
"""
	return native_snippet + "\n" + unlock_fn + loader_code


def _is_ignored_app_dir(item_path, root_path):
	if item_path.resolve() == root_path.resolve():
		return True
	name_low = item_path.name.lower()
	if name_low in EXCLUDE_DIRS or name_low in ("pyaudiogaming", "server", "lib", "include", "scripts"):
		return True
	if name_low.startswith((".", "#", "@", "venv")):
		return True
	if (item_path / "pyvenv.cfg").exists() or (item_path / "Lib" / "site-packages").exists():
		return True
	return False


def prepare_android(project, name, data=(), arch=None, extra_reqs=(), workers=None, error_mode=1, find_lib_specs=(), ignore_missing_libs=False):
	err_mode = _normalize_error_mode(error_mode)
	entry = Path(str(project) + ".py").resolve()
	if not entry.is_file():
		raise ValueError(f"Entry script does not exist: {entry}")

	abis = _normalize_abis(arch)
	slug = re.sub(r"[^a-z0-9_]", "", str(name).lower().replace(" ", "_"))
	slug = re.sub(r"_+", "_", slug).strip("_")
	if not slug or not slug[0].isalpha():
		slug = "app_" + slug
	if slug in ("main", "test", "app", "sys", "os", "pyaudiogaming"):
		slug = "app_" + slug
	if any(c in str(name) for c in "\r\n"):
		raise ValueError("Application name must be a single line")

	workspace = ROOT / "include" / "android" / "projects" / slug
	app_src = workspace / "src" / slug

	if app_src.exists():
		shutil.rmtree(app_src)
	app_src.mkdir(parents=True, exist_ok=True)

	package = app_src / "pyaudiogaming"
	package.mkdir(parents=True, exist_ok=True)
	for item in ROOT.glob("*.py"):
		if item.name.lower() not in EXCLUDE_BUILD_FILES and not item.name.lower().startswith("compile"):
			shutil.copy2(item, package / item.name)

	for folder in ("sound_modules", "g2access", "include", "utils"):
		src_folder = ROOT / folder
		if src_folder.is_dir():
			ignore_fn = shutil.ignore_patterns(
				"__pycache__", "*.pyc", "desktop.ini", "android",
				"compile*.py", "android_build.py", "builder.py",
				*DESKTOP_BIN_PATTERNS
			)
			shutil.copytree(src_folder, package / folder, dirs_exist_ok=True, ignore=ignore_fn)

	app_root = entry.parent
	for item in app_root.iterdir():
		if item.is_file() and item.suffix == ".py":
			fname_low = item.name.lower()
			if (
				fname_low not in EXCLUDE_BUILD_FILES
				and not fname_low.startswith(("compile", "#", "@"))
			):
				shutil.copy2(item, app_src / item.name)
		elif item.is_dir() and not _is_ignored_app_dir(item, ROOT) and _dir_has_py_modules(item):
			shutil.copytree(
				item,
				app_src / item.name,
				dirs_exist_ok=True,
				ignore=shutil.ignore_patterns(
					"__pycache__", "*.pyc", "desktop.ini",
					"compile*.py", "android_build.py", "builder.py",
					"Lib", "Scripts", "Include",
					*DESKTOP_BIN_PATTERNS
				)
			)

	shutil.copy2(entry, app_src / "main.py")
	shutil.copy2(entry, app_src / "_pyag_entry.py")

	pygame_shim_src = ROOT / "pygame_shim"
	if pygame_shim_src.is_dir():
		shutil.copytree(
			pygame_shim_src,
			app_src / "pygame",
			dirs_exist_ok=True,
			ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "desktop.ini", "java")
		)
		print("[BeeWare] Embedded native Android pygame shim into app package.")

	staging_native_dir = workspace / "native_libs"
	package_lib_dir = package / "lib"
	android_allowed_libs = None
	try:
		from pyaudiogaming import smart_libs as _smart_libs
		android_allowed_libs = _smart_libs.resolve_needed_libs(entry, data=data, target_os="android", arch=abis[0] if abis else None)
	except Exception as _sl_err:
		print(f"[BeeWare] SmartLibs fallback (bundling full lib/): {_sl_err}")
	_collect_and_verify_libs(abis, app_root, staging_native_dir, package_lib_dir, extra_lib_specs=find_lib_specs, ignore_missing_libs=ignore_missing_libs, allowed_libs=android_allowed_libs)

	native_mods = _compile_cython_android_modules(app_src, abis, staging_native_dir, workers=workers)
	vault_mode, vault_key = _pack_android_sources(app_src, abis, staging_native_dir, native_mods=native_mods)
	vault_snippet = _build_vault_bootstrap_snippet(vault_mode, vault_key, native_mods=native_mods)

	_save_text("# Auto-generated package init\n", app_src / "__init__.py")
	bootstrap_code = r"""# -*- coding: utf-8 -*-
import os
import runpy
import sys
import threading
import traceback

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)
sys.frozen = True
try:
    os.chdir(_APP_DIR)
except Exception:
    pass

_ANDROID_UI = False
try:
    import pygame
    if hasattr(pygame, "_android_bridge") and pygame._android_bridge.is_android_java_available():
        _ANDROID_UI = bool(pygame._android_bridge.bootstrap_android())
except Exception as _e:
    print(f"[Bootstrap] Warning initializing Android pygame view: {_e}")
    traceback.print_exc()

try:
    from pyaudiogaming import system as _sys_chk
    if _sys_chk.get_platform().get("os") == "android":
        for _core_lib in ("libbass", "libbassmix", "libbass_fx"):
            try:
                _sys_chk.load_dll(_core_lib)
            except Exception as _e:
                print(f"[Bootstrap] Warning preloading {_core_lib}: {_e}")
except Exception:
    pass
""" + "\n" + vault_snippet + r"""

def _show_android_status(msg, is_error=False):
    try:
        import pygame
        if hasattr(pygame, "_android_bridge") and hasattr(pygame._android_bridge, "set_overlay_text"):
            pygame._android_bridge.set_overlay_text(msg, is_error=is_error)
    except Exception:
        pass


def _shutdown_android_app():
    try:
        from pyaudiogaming.sound_modules import control as _snd_ctrl
        _snd_ctrl.shutdown_sound()
    except Exception:
        pass
    try:
        import pygame
        if hasattr(pygame, "_android_bridge") and hasattr(pygame._android_bridge, "close_app"):
            pygame._android_bridge.close_app()
    except Exception:
        pass


def _log_android_usb_debug(tb):
    try:
        from java import jclass
        Log = jclass("android.util.Log")
        for _ln in str(tb).splitlines():
            Log.e("PyAudioGaming", _ln[:3500])
    except Exception:
        pass
    try:
        sys.stderr.write("[PyAudioGaming ERROR]\n" + str(tb) + "\n")
        sys.stderr.flush()
    except Exception:
        pass


def _show_android_fallback_dialog(title, tb):
    try:
        from java import jclass, dynamic_proxy
        act = None
        try:
            act = getattr(jclass("org.beeware.android.MainActivity"), "singletonThis", None)
        except Exception:
            act = None
        if act is None:
            return False
        AlertDialogBuilder = jclass("android.app.AlertDialog$Builder")
        ScrollView = jclass("android.widget.ScrollView")
        TextView = jclass("android.widget.TextView")
        DialogOnClick = jclass("android.content.DialogInterface$OnClickListener")
        Runnable = jclass("java.lang.Runnable")

        class _CloseClick(dynamic_proxy(DialogOnClick)):
            def onClick(self, dlg, which):
                _shutdown_android_app()

        class _ShowRun(dynamic_proxy(Runnable)):
            def run(self):
                sv = ScrollView(act)
                tv = TextView(act)
                tv.setText(str(tb))
                tv.setTextIsSelectable(True)
                tv.setPadding(32, 24, 32, 24)
                sv.addView(tv)
                b = AlertDialogBuilder(act)
                b.setTitle(str(title))
                b.setView(sv)
                b.setCancelable(False)
                b.setPositiveButton("Close", _CloseClick())
                b.show()

        act.runOnUiThread(_ShowRun())
        return True
    except Exception:
        return False


def _show_android_error(title, tb):
    try:
        import pygame
        if hasattr(pygame, "_android_bridge") and hasattr(pygame._android_bridge, "show_error_dialog"):
            if pygame._android_bridge.show_error_dialog(title, tb):
                return True
    except Exception:
        pass
    if _show_android_fallback_dialog(title, tb):
        return True
    _show_android_status(title + ":\n" + tb, is_error=True)
    return False


_REPORTED_ERRORS = set()


def _handle_android_exception(exc_info, prefix=""):
    tb = prefix + "".join(traceback.format_exception(*exc_info))
    sig = tb.strip()
    if sig in _REPORTED_ERRORS:
        return
    _REPORTED_ERRORS.add(sig)
    _em = """ + str(err_mode) + r"""
    if _em != 2:
        _log_android_usb_debug(tb)
        try:
            _base = os.environ.get("HOME") or os.path.expanduser("~") or _APP_DIR
            _log_path = os.path.join(_base, "error.log")
            with open(_log_path, "w", encoding="utf-8", errors="replace") as _ef:
                _ef.write(tb + "\n")
        except Exception:
            pass
    if _em == 1:
        _show_android_error("Application Error", tb)
    # _em == 2: hidden/silent exit


def _install_android_hooks():
    import faulthandler
    if """ + str(err_mode) + r""" != 2:
        try:
            _base = os.environ.get("HOME") or os.path.expanduser("~") or _APP_DIR
            faulthandler.enable(file=open(os.path.join(_base, "pyag_crash.log"), "a+", encoding="utf-8", errors="replace"), all_threads=True)
        except Exception:
            pass
    def _sys_hook(et, ev, etb):
        if issubclass(et, (SystemExit, KeyboardInterrupt)):
            return
        _handle_android_exception((et, ev, etb))
    def _thr_hook(args):
        if issubclass(args.exc_type, (SystemExit, KeyboardInterrupt)):
            return
        tname = getattr(args.thread, "name", "Thread")
        _handle_android_exception((args.exc_type, args.exc_value, args.exc_traceback), prefix=f"[Thread: {tname}]\n")
    sys.excepthook = _sys_hook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thr_hook


_install_android_hooks()


def _run_entry():
    _clean_exit = False
    try:
        _show_android_status("Starting application...", is_error=False)
        runpy.run_module("_pyag_entry", run_name="__main__", alter_sys=True)
        _clean_exit = True
    except SystemExit:
        _clean_exit = True
    except Exception:
        _handle_android_exception(sys.exc_info())
    if _clean_exit or """ + str(err_mode) + r""" in (0, 2):
        _shutdown_android_app()


if _ANDROID_UI:
    _GAME_THREAD = threading.Thread(target=_run_entry, name="PyAudioGamingMain", daemon=True)
    _GAME_THREAD.start()
else:
    _run_entry()
"""
	_save_text(bootstrap_code, app_src / "__main__.py")

	for value in (data or ()):
		relative = Path(value)
		if relative.is_absolute() or ".." in relative.parts:
			raise ValueError(f"Data must be a relative path inside the application: {value}")
		if relative.suffix.lower() in (".dll", ".exe", ".pyd", ".dylib", ".lib", ".pdb"):
			print(f"[BeeWare] Skipping desktop binary in Android data: {value}")
			continue
		original = app_root / relative
		if not original.exists():
			original = Path(value).resolve()
		if not original.exists():
			raise ValueError(f"Missing application data: {original}")
		destination = app_src / relative
		if original.is_dir():
			data_ignore = shutil.ignore_patterns(
				"__pycache__", "*.pyc", "desktop.ini",
				"x64", "x86", "mac", "ios", "iosimulator", "armhf", "aarch64", "a86",
				*DESKTOP_BIN_PATTERNS
			)
			shutil.copytree(original, destination, dirs_exist_ok=True, ignore=data_ignore)
		else:
			destination.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(original, destination)

	_save_text("MIT License\n", workspace / "LICENSE")

	default_reqs = ["pycryptodome", "cryptography", "polib"]
	for r in (extra_reqs or ()):
		r_clean = str(r).strip()
		if r_clean and not r_clean.startswith("-") and r_clean not in default_reqs:
			default_reqs.append(r_clean)

	req_formatted = ",\n    ".join(f'"{r}"' for r in default_reqs)
	abis_formatted = ", ".join(f'"{a}"' for a in abis)
	safe_name = str(name).replace('"', '\\"')
	pyproject_content = f"""[build-system]
requires = ["briefcase"]

[tool.briefcase]
project_name = "{safe_name}"
bundle = "org.pyaudiogaming"
version = "0.1.0"
url = "https://pyaudiogaming.org"
license = "MIT"
license-files = ["LICENSE"]
author = "PyAudioGaming"
author_email = "dev@pyaudiogaming.org"

[tool.briefcase.app.{slug}]
formal_name = "{safe_name}"
description = "{safe_name} built with PyAudioGaming BeeWare Backend"
sources = ["src/{slug}"]
requires = [
    {req_formatted}
]

[tool.briefcase.app.{slug}.android]
requires = []
android_abis = [{abis_formatted}]
build_gradle_dependencies = [
    "androidx.appcompat:appcompat:1.0.2",
    "androidx.constraintlayout:constraintlayout:1.1.3",
    "androidx.swiperefreshlayout:swiperefreshlayout:1.1.0",
]

[tool.briefcase.app.{slug}.android.permission]
"android.permission.INTERNET" = true
"android.permission.ACCESS_NETWORK_STATE" = true
"android.permission.RECORD_AUDIO" = true
"android.permission.MODIFY_AUDIO_SETTINGS" = true
"android.permission.WAKE_LOCK" = true
"android.permission.VIBRATE" = true
"android.permission.POST_NOTIFICATIONS" = true
"android.permission.USE_FULL_SCREEN_INTENT" = true
"""
	_save_text(pyproject_content, workspace / "pyproject.toml")
	return workspace, slug, abis, staging_native_dir, app_root


def build_android(project, name, data=(), arch=None, args=(), prepare_only=False, rename_file=None, out_dir=None, workers=None, error_mode=1):
	cleaned_args, find_lib_specs, ignore_missing_libs = _extract_find_libs_args(args)
	extra_reqs = [a for a in cleaned_args if not str(a).startswith("-")]
	clean_rebuild = "--clean" in cleaned_args or "--clean" in sys.argv

	workspace, slug, abis, staging_native_dir, app_root = prepare_android(
		project, name, data, arch, extra_reqs=extra_reqs, workers=workers, error_mode=error_mode, find_lib_specs=find_lib_specs, ignore_missing_libs=ignore_missing_libs
	)
	print(f"[BeeWare] Android workspace prepared: {workspace}")
	print(f"[BeeWare] Portable Toolchain location: {PORTABLE_HOME}")

	if prepare_only:
		return True

	env = _get_portable_env()
	_ensure_briefcase(env)

	gradle_project_dir = workspace / "build" / slug / "android" / "gradle"
	if clean_rebuild and (workspace / "build" / slug / "android").exists():
		print("[BeeWare] Cleaning previous Android build cache...")
		shutil.rmtree(workspace / "build" / slug / "android")

	# Remove old APK files (especially unsigned APKs from previous builds) in workspace/dist
	if (workspace / "dist").exists():
		shutil.rmtree(workspace / "dist")

	if not gradle_project_dir.exists():
		if (workspace / "build" / slug / "android").exists():
			shutil.rmtree(workspace / "build" / slug / "android")
		print("[BeeWare] Step 1/4: Creating Android project template...")
		_run_briefcase(["create", "android", "--no-input"], cwd=workspace, env=env)
	else:
		print("[BeeWare] Step 1/4: Updating existing Android project sources...")
		_run_briefcase(["update", "android", "-r", "--no-input"], cwd=workspace, env=env)

	print("[BeeWare] Step 2/4: Embedding native .so libraries into Android jniLibs...")
	_inject_gradle_jnilibs(workspace, slug, staging_native_dir, abis, workers=workers)

	print("[BeeWare] Step 3/4: Building Android project via Gradle...")
	_run_briefcase(["build", "android", "--no-input"], cwd=workspace, env=env)

	def _collect_built_apks():
		apks = []
		for search_root in (workspace / "dist", gradle_project_dir / "app" / "build" / "outputs" / "apk"):
			if search_root.exists():
				for p in search_root.rglob("*.apk"):
					if not p.name.lower().endswith("-unsigned.apk"):
						apks.append(p)
		return apks

	found_apks = _collect_built_apks()
	if not found_apks:
		print("[BeeWare] Step 4/4: Packaging signed standalone APK...")
		_run_briefcase(
			["package", "android", "--packaging-format", "debug-apk", "--no-input"],
			cwd=workspace, env=env
		)
		found_apks = _collect_built_apks()
	else:
		print("[BeeWare] Step 4/4: Skipped redundant Gradle package step (APK already built by Gradle).")

	if not found_apks:
		raise RuntimeError("Briefcase finished but no signed .apk file was found in outputs!")

	found_apks.sort(key=lambda p: (_is_apk_signed(p), p.stat().st_mtime), reverse=True)
	best_apk = _ensure_apk_signed(found_apks[0], env)

	target_dist = Path(out_dir) if out_dir else (app_root / "dist" / str(name))
	target_dist.mkdir(parents=True, exist_ok=True)

	apk_base = rename_file if rename_file else slug
	if not str(apk_base).lower().endswith(".apk"):
		apk_base = f"{apk_base}.apk"

	final_apk_path = target_dist / apk_base
	shutil.copy2(best_apk, final_apk_path)

	print("=" * 60)
	print(f"[BeeWare] Standalone signed APK successfully generated:")
	print(f" -> {final_apk_path.resolve()}")
	print("=" * 60)
	return True


# ==============================================================================
# PART 1B: MULTI-PLATFORM BEEWARE (BRIEFCASE) BUILDER (iOS, macOS, Linux, Windows, Web)
# ==============================================================================

_BEEWARE_TARGET_MAP = {
	"ios": "iOS",
	"macos": "macOS",
	"darwin": "macOS",
	"linux": "linux",
	"windows": "windows",
	"win": "windows",
	"web": "web",
}


def _make_app_slug(name):
	slug = re.sub(r"[^a-z0-9_]", "", str(name).lower().replace(" ", "_"))
	slug = re.sub(r"_+", "_", slug).strip("_")
	if not slug or not slug[0].isalpha():
		slug = "app_" + slug
	if slug in ("main", "test", "app", "sys", "os", "pyaudiogaming"):
		slug = "app_" + slug
	if any(c in str(name) for c in "\r\n"):
		raise ValueError("Application name must be a single line")
	return slug


def _prepare_beeware_native_libs(package_dir, target_os, arch=None, allowed_libs=None):
	"""Copy matching native libraries (BASS, Phonon, SDL2, Screen Reader...) into pyaudiogaming/lib for target_os (with SmartLibs filtering)."""
	target_os = target_os.lower()
	if target_os == "web":
		return
	src_lib = ROOT / "lib"
	if not src_lib.is_dir():
		return

	ext, arch_dirs = get_target_lib_info(target_os, arch)
	allow_set = {str(x).lower() for x in allowed_libs} if allowed_libs is not None else None
	dst_lib = package_dir / "lib"
	dst_lib.mkdir(parents=True, exist_ok=True)

	copied_cnt, skipped_cnt, saved_bytes = 0, 0, 0

	def _is_matching_ext(fname_low, allowed_exts):
		if fname_low.endswith(allowed_exts):
			return True
		if ".so" in allowed_exts and ".so." in fname_low:
			return True
		return False

	def _copy_if_ok(src_f, dst_f):
		nonlocal copied_cnt, skipped_cnt, saved_bytes
		if allow_set is not None and src_f.name.lower() not in allow_set:
			skipped_cnt += 1
			try:
				saved_bytes += src_f.stat().st_size
			except OSError:
				pass
			return
		dst_f.parent.mkdir(parents=True, exist_ok=True)
		shutil.copy2(src_f, dst_f)
		copied_cnt += 1

	# Copy top-level libs matching target extension (e.g., screen-reader DLLs on Windows)
	for item in src_lib.iterdir():
		if item.is_file() and _is_matching_ext(item.name.lower(), (ext,)):
			_copy_if_ok(item, dst_lib / item.name)

	# On iOS also allow static libs (.a) or .so if present
	allowed_exts = (ext, ".so", ".a") if target_os == "ios" else (ext,)
	extra_dirs = list(arch_dirs)
	if target_os == "ios" and "iosimulator" not in extra_dirs:
		extra_dirs.append("iosimulator")

	for sub in extra_dirs:
		s_sub = src_lib / sub
		if s_sub.is_dir():
			d_sub = dst_lib / sub
			d_sub.mkdir(parents=True, exist_ok=True)
			for root_dir, dir_names, files in os.walk(s_sub):
				rel = os.path.relpath(root_dir, s_sub)
				t_sub = d_sub / rel if rel != "." else d_sub
				for fname in files:
					low_fn = fname.lower()
					if _is_matching_ext(low_fn, allowed_exts) or (target_os in ("macos", "darwin") and low_fn == "sdl2"):
						_copy_if_ok(Path(root_dir) / fname, t_sub / fname)
	if allow_set is not None:
		print(f"[SmartLibs] Bundled {copied_cnt}/{copied_cnt + skipped_cnt} native libs for {target_os} (skipped {skipped_cnt}, saved {saved_bytes / (1024 * 1024):.1f} MB).")


def prepare_beeware(project, name, target_os, data=(), arch=None, extra_reqs=(), error_mode=1, find_lib_specs=(), ignore_missing_libs=False):
	"""Prepare a complete Briefcase workspace for iOS, macOS, Linux, Windows, or Web."""
	err_mode = _normalize_error_mode(error_mode)
	target_os = target_os.lower().strip()
	if target_os not in _BEEWARE_TARGET_MAP:
		raise ValueError(f"Unsupported BeeWare target platform: {target_os}")

	entry = Path(str(project) + ".py").resolve()
	if not entry.is_file():
		raise ValueError(f"Entry script does not exist: {entry}")

	slug = _make_app_slug(name)
	workspace = ROOT / "include" / "beeware" / "projects" / f"{slug}_{target_os}"
	app_src = workspace / "src" / slug

	if app_src.exists():
		shutil.rmtree(app_src)
	app_src.mkdir(parents=True, exist_ok=True)

	# 1. Copy pyaudiogaming package
	package = app_src / "pyaudiogaming"
	package.mkdir(parents=True, exist_ok=True)
	for item in ROOT.glob("*.py"):
		if item.name.lower() not in EXCLUDE_BUILD_FILES and not item.name.lower().startswith("compile"):
			shutil.copy2(item, package / item.name)

	ignore_bin = DESKTOP_BIN_PATTERNS if target_os in ("ios", "web") else ("*.pdb", "*.lib", "*.exp", "*.obj", "*.bat", "*.cmd")
	for folder in ("sound_modules", "g2access", "pygame_shim"):
		src_folder = ROOT / folder
		if src_folder.is_dir():
			ignore_fn = shutil.ignore_patterns(
				"__pycache__", "*.pyc", "desktop.ini", "android", "beeware", "java",
				"compile*.py", "android_build.py", "builder.py",
				*ignore_bin
			)
			shutil.copytree(src_folder, package / folder, dirs_exist_ok=True, ignore=ignore_fn)

	bw_allowed_libs = None
	if target_os != "web":
		try:
			from pyaudiogaming import smart_libs as _smart_libs
			bw_allowed_libs = _smart_libs.resolve_needed_libs(entry, data=data, target_os=target_os, arch=arch)
		except Exception as _sl_err:
			print(f"[BeeWare:{target_os}] SmartLibs fallback (bundling full lib/): {_sl_err}")
	_prepare_beeware_native_libs(package, target_os, arch, allowed_libs=bw_allowed_libs)
	if find_lib_specs and target_os != "web":
		extra_libs = _discover_extra_libs(find_lib_specs, entry.parent, target_os, arch, ignore_missing=ignore_missing_libs)
		_copy_extra_libs_to_dir(extra_libs, package, target_os, arch, label=f"BeeWare:{target_os}")

	# 2. Copy user project scripts & packages
	app_root = entry.parent
	for item in app_root.iterdir():
		if item.is_file() and item.suffix == ".py":
			fname_low = item.name.lower()
			if fname_low not in EXCLUDE_BUILD_FILES and not fname_low.startswith(("compile", "#", "@")):
				shutil.copy2(item, app_src / item.name)
		elif item.is_dir() and (item / "__init__.py").exists() and not _is_ignored_app_dir(item, ROOT):
			shutil.copytree(
				item,
				app_src / item.name,
				dirs_exist_ok=True,
				ignore=shutil.ignore_patterns(
					"__pycache__", "*.pyc", "desktop.ini",
					"compile*.py", "android_build.py", "builder.py",
					"Lib", "Scripts", "Include",
					*ignore_bin
				)
			)

	shutil.copy2(entry, app_src / "main.py")
	shutil.copy2(entry, app_src / "_pyag_entry.py")

	# On iOS / Web embed pygame shim if available so pygame imports don't crash where SDL2 wheel is absent
	if target_os in ("ios", "web"):
		pygame_shim_src = ROOT / "pygame_shim"
		if pygame_shim_src.is_dir():
			shutil.copytree(
				pygame_shim_src,
				app_src / "pygame",
				dirs_exist_ok=True,
				ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "desktop.ini", "java")
			)

	# 3. Copy user data files/folders
	skip_exts = {
		"ios": (".dll", ".exe", ".pyd", ".so", ".lib", ".pdb"),
		"macos": (".dll", ".exe", ".pyd", ".so", ".lib", ".pdb"),
		"linux": (".dll", ".exe", ".pyd", ".dylib", ".lib", ".pdb"),
		"windows": (".so", ".dylib"),
		"web": (".dll", ".exe", ".pyd", ".so", ".dylib", ".lib", ".pdb"),
	}.get(target_os, ())

	for value in (data or ()):
		relative = Path(value)
		if relative.is_absolute() or ".." in relative.parts:
			raise ValueError(f"Data must be a relative path inside the application: {value}")
		if relative.suffix.lower() in skip_exts:
			print(f"[BeeWare:{target_os}] Skipping incompatible binary in data: {value}")
			continue
		original = app_root / relative
		if not original.exists():
			original = Path(value).resolve()
		if not original.exists():
			raise ValueError(f"Missing application data: {original}")
		destination = app_src / relative
		if original.is_dir():
			shutil.copytree(
				original,
				destination,
				dirs_exist_ok=True,
				ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "desktop.ini")
			)
		else:
			destination.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(original, destination)

	# 4. Generate __init__.py & __main__.py bootstrap
	_save_text("# Auto-generated package init\n", app_src / "__init__.py")
	safe_bw_title = str(name).replace("\\", "\\\\").replace('"', '\\"').replace("'", "\\'")
	bootstrap_code = f"""# -*- coding: utf-8 -*-
import os
import runpy
import subprocess
import sys
import traceback

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)
sys.frozen = True
try:
    os.chdir(_APP_DIR)
except Exception:
    pass


def _show_gui_error(title, msg):
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, str(msg), str(title), 0x10)
            return True
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            esc = str(msg).replace("\\\\", "\\\\\\\\").replace('"', '\\\\"')[:1800]
            subprocess.run(["osascript", "-e", f'display dialog "{{esc}}" with title "{{title}}" buttons {{"OK"}} default button "OK" with icon stop'], check=False)
            return True
        except Exception:
            pass
    else:
        for cmd in (["zenity", "--error", "--title", str(title), "--text", str(msg)[:2000]], ["kdialog", "--error", str(msg)[:2000], "--title", str(title)]):
            try:
                if subprocess.run(cmd, check=False).returncode == 0:
                    return True
            except Exception:
                pass
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(str(title), str(msg))
        root.destroy()
        return True
    except Exception:
        return False


_ERR_MODE = {err_mode}
_REPORTED = set()


def _report_bw_error(tb_text):
    sig = str(tb_text).strip()
    if _ERR_MODE == 2 or sig in _REPORTED:
        return
    _REPORTED.add(sig)
    try:
        sys.stderr.write(tb_text + "\\n")
        sys.stderr.flush()
    except Exception:
        pass
    try:
        _base = os.environ.get("HOME") or os.path.expanduser("~") or _APP_DIR
        with open(os.path.join(_base, "error.log"), "w", encoding="utf-8", errors="replace") as _ef:
            _ef.write(tb_text + "\\n")
    except Exception:
        pass
    if _ERR_MODE == 1:
        _show_gui_error("{safe_bw_title} - Error", tb_text)


def _install_bw_hooks():
    import faulthandler, threading
    if _ERR_MODE != 2:
        try:
            _base = os.environ.get("HOME") or os.path.expanduser("~") or _APP_DIR
            faulthandler.enable(file=open(os.path.join(_base, "pyag_crash.log"), "a+", encoding="utf-8", errors="replace"), all_threads=True)
        except Exception:
            pass
    def _sys_hook(et, ev, etb):
        if issubclass(et, (SystemExit, KeyboardInterrupt)):
            return
        _report_bw_error("".join(traceback.format_exception(et, ev, etb)))
    def _thr_hook(args):
        if issubclass(args.exc_type, (SystemExit, KeyboardInterrupt)):
            return
        tname = getattr(args.thread, "name", "Thread")
        _report_bw_error(f"[Thread: {{tname}}]\\n" + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
    sys.excepthook = _sys_hook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thr_hook


_install_bw_hooks()
try:
    runpy.run_module("_pyag_entry", run_name="__main__", alter_sys=True)
except SystemExit:
    raise
except Exception:
    _report_bw_error(traceback.format_exc())
    if _ERR_MODE != 2:
        raise
"""
	_save_text(bootstrap_code, app_src / "__main__.py")
	_save_text("MIT License\n", workspace / "LICENSE")

	# 5. Generate pyproject.toml
	default_reqs = ["pycryptodome", "cryptography", "polib"]
	if target_os in ("windows", "linux", "macos"):
		default_reqs.append("pygame")
	for r in (extra_reqs or ()):
		r_clean = str(r).strip()
		if r_clean and not r_clean.startswith("-") and r_clean not in default_reqs:
			default_reqs.append(r_clean)

	req_formatted = ",\n    ".join(f'"{r}"' for r in default_reqs)
	safe_name = str(name).replace('"', '\\"')
	bw_section = _BEEWARE_TARGET_MAP[target_os]

	platform_block = f"""
[tool.briefcase.app.{slug}.{bw_section}]
requires = []
"""
	if target_os == "ios":
		platform_block += f"""
[tool.briefcase.app.{slug}.iOS.info]
NSMicrophoneUsageDescription = "{safe_name} requires microphone access for voice chat and audio features."
"""
	elif target_os == "macos":
		platform_block += f"""universal_build = true

[tool.briefcase.app.{slug}.macOS.info]
NSMicrophoneUsageDescription = "{safe_name} requires microphone access for voice chat and audio features."
"""
	elif target_os == "linux":
		platform_block += """
[tool.briefcase.app.""" + slug + """.linux.system.debian]
system_requires = []
system_runtime_requires = ["libasound2", "libsdl2-2.0-0"]
"""

	pyproject_content = f"""[build-system]
requires = ["briefcase"]

[tool.briefcase]
project_name = "{safe_name}"
bundle = "org.pyaudiogaming"
version = "0.1.0"
url = "https://pyaudiogaming.org"
license = "MIT"
license-files = ["LICENSE"]
author = "PyAudioGaming"
author_email = "dev@pyaudiogaming.org"

[tool.briefcase.app.{slug}]
formal_name = "{safe_name}"
description = "{safe_name} built with PyAudioGaming BeeWare Backend"
sources = ["src/{slug}"]
requires = [
    {req_formatted}
]
{platform_block}
"""
	_save_text(pyproject_content, workspace / "pyproject.toml")
	return workspace, slug, app_root


def build_beeware(project, name, target_os, data=(), arch=None, args=(), prepare_only=False, rename_file=None, out_dir=None, error_mode=1):
	"""Build application via BeeWare (Briefcase) for iOS, macOS, Linux, Windows, or Web."""
	target_os = target_os.lower().strip()
	if target_os == "android":
		return build_android(project, name, data=data, arch=arch, args=args, prepare_only=prepare_only, rename_file=rename_file, out_dir=out_dir, error_mode=error_mode)

	bw_plat = _BEEWARE_TARGET_MAP.get(target_os)
	if not bw_plat:
		raise ValueError(f"Unsupported BeeWare target platform: {target_os}")

	host_os = sys_checker.get_platform()["os"].lower()
	cleaned_args, find_lib_specs, ignore_missing_libs = _extract_find_libs_args(args)
	extra_reqs = [a for a in cleaned_args if not str(a).startswith("-")]
	clean_rebuild = "--clean" in cleaned_args or "--clean" in sys.argv
	use_docker = "--docker" in cleaned_args or "--use-docker" in cleaned_args

	workspace, slug, app_root = prepare_beeware(
		project, name, target_os, data=data, arch=arch, extra_reqs=extra_reqs, error_mode=error_mode, find_lib_specs=find_lib_specs, ignore_missing_libs=ignore_missing_libs
	)
	print(f"[BeeWare:{bw_plat}] Workspace prepared: {workspace}")

	if prepare_only:
		return True

	# Check required host OS constraints for each target platform
	if target_os in ("ios", "macos") and host_os != "macos":
		print("=" * 64)
		print(f"[BeeWare:{bw_plat}] Workspace is ready at: {workspace}")
		print(f"Notice: Building/packaging '{bw_plat}' requires a macOS host with Xcode installed.")
		print("You can copy the prepared workspace above to a Mac (or run on GitHub Actions 'macos-latest')")
		print(f"and execute: briefcase create {bw_plat} && briefcase build {bw_plat} && briefcase package {bw_plat}")
		print("=" * 64)
		return True

	if target_os == "windows" and host_os != "windows":
		print("=" * 64)
		print(f"[BeeWare:{bw_plat}] Workspace is ready at: {workspace}")
		print("Notice: Packaging Windows MSI via BeeWare requires running on a Windows host.")
		print("=" * 64)
		return True

	if target_os == "linux" and host_os != "linux" and not (use_docker and shutil.which("docker")):
		print("=" * 64)
		print(f"[BeeWare:{bw_plat}] Workspace is ready at: {workspace}")
		print("Notice: Packaging Linux via BeeWare requires a Linux host (or pass '--docker' with Docker installed).")
		print(f"On Linux, run inside workspace: briefcase create linux && briefcase build linux && briefcase package linux")
		print("=" * 64)
		return True

	env = _get_portable_env()
	_ensure_briefcase(env)

	plat_build_dir = workspace / "build" / slug / target_os
	if clean_rebuild and plat_build_dir.exists():
		print(f"[BeeWare:{bw_plat}] Cleaning previous build cache...")
		shutil.rmtree(plat_build_dir)

	if (workspace / "dist").exists():
		shutil.rmtree(workspace / "dist")

	extra_bw_flags = []
	if target_os == "linux" and host_os != "linux" and use_docker:
		extra_bw_flags.append("--use-docker")

	if not plat_build_dir.exists():
		print(f"[BeeWare:{bw_plat}] Step 1/3: Creating {bw_plat} project template...")
		_run_briefcase(["create", bw_plat, "--no-input"] + extra_bw_flags, cwd=workspace, env=env)
	else:
		print(f"[BeeWare:{bw_plat}] Step 1/3: Updating {bw_plat} project sources...")
		_run_briefcase(["update", bw_plat, "-r", "--no-input"] + extra_bw_flags, cwd=workspace, env=env)

	print(f"[BeeWare:{bw_plat}] Step 2/3: Building {bw_plat} project...")
	_run_briefcase(["build", bw_plat, "--no-input"] + extra_bw_flags, cwd=workspace, env=env)

	print(f"[BeeWare:{bw_plat}] Step 3/3: Packaging {bw_plat} distributable...")
	pkg_cmd = ["package", bw_plat, "--no-input"] + extra_bw_flags
	if target_os == "macos" and "--adhoc-sign" not in pkg_cmd:
		pkg_cmd.append("--adhoc-sign")
	elif target_os == "ios":
		# On iOS, package may require signing identity; fall back gracefully if no Apple Dev cert is present
		try:
			_run_briefcase(pkg_cmd, cwd=workspace, env=env)
		except RuntimeError as e:
			print(f"[BeeWare:iOS] Packaging note (code signing may be required for .ipa): {e}")
			print(f"[BeeWare:iOS] Xcode project built successfully at: {workspace / 'build' / slug / 'ios'}")
			pkg_cmd = None
	if pkg_cmd is not None:
		_run_briefcase(pkg_cmd, cwd=workspace, env=env)

	target_dist = Path(out_dir) if out_dir else (app_root / "dist" / str(name))
	target_dist.mkdir(parents=True, exist_ok=True)

	copied = []
	ws_dist = workspace / "dist"
	if ws_dist.is_dir():
		for item in ws_dist.iterdir():
			dst_item = target_dist / item.name
			if item.is_dir():
				shutil.copytree(item, dst_item, dirs_exist_ok=True)
			else:
				shutil.copy2(item, dst_item)
			copied.append(dst_item)

	print("=" * 60)
	if copied:
		print(f"[BeeWare:{bw_plat}] Build artifacts copied to:")
		for c in copied:
			print(f" -> {c.resolve()}")
	else:
		print(f"[BeeWare:{bw_plat}] Build finished. Check workspace build directory:")
		print(f" -> {workspace.resolve()}")
	print("=" * 60)
	return True


# ==============================================================================
# PART 2: MAIN COMPILER & CONFIGURATION (compile.py)
# ==============================================================================

def parse_val(val):
	val = val.strip()
	if val.lower() in ("null", "none", ""):
		return None
	if val in ("1", "true", "True", "yes"):
		return True
	if val in ("0", "false", "False", "no"):
		return False
	if (val.startswith("[") and val.endswith("]")) or (val.startswith("(") and val.endswith(")")):
		try:
			parsed = ast.literal_eval(val)
			return [str(x).strip() for x in parsed]
		except Exception:
			content = val[1:-1].strip()
			if not content:
				return []
			return [x.strip().strip("'\"") for x in content.split(",") if x.strip()]
	if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
		return val[1:-1]
	return val


def get_target_lib_info(os_name, arch_override=None):
	os_name = os_name.lower()
	info = sys_checker.get_arch()
	bit = info.get("bit", 64)
	machine = info.get("machine", "").lower()

	ext_map = {
		"windows": ".dll",
		"linux": ".so",
		"android": ".so",
		"macos": ".dylib",
		"ios": ".dylib"
	}
	ext = ext_map.get(os_name, ".dll")
	arch_dirs = []

	if arch_override:
		if isinstance(arch_override, list):
			arch_dirs = arch_override
		else:
			arch_dirs = [str(arch_override)]
	else:
		if os_name == "windows":
			arch_dirs = ["x64" if bit == 64 else "x86"]
		elif os_name == "macos":
			arch_dirs = ["mac"]
		elif os_name == "linux":
			if "aarch64" in machine or "arm64" in machine:
				arch_dirs = ["aarch64"]
			elif "arm" in machine:
				arch_dirs = ["armhf"]
			else:
				arch_dirs = ["x64" if bit == 64 else "x86"]
		elif os_name == "android":
			arch_dirs = ["arm64-v8a", "armeabi-v7a", "a64", "a86", "aarch64", "x86", "x64"]
		elif os_name == "ios":
			arch_dirs = ["ios", "arm64"]

	return ext, arch_dirs


def copy_platform_libs(src_root, dst_root, target_os, arch_override=None, allowed_libs=None):
	ext, arch_dirs = get_target_lib_info(target_os, arch_override)
	allow_set = {str(x).lower() for x in allowed_libs} if allowed_libs is not None else None

	# When SmartLibs is active, skip unused dev tools in utils/ (e.g. xgettext.exe)
	# Never copy build-only artifacts (g2rt_toolkit.*, *.c, *.h) from include/ into game dist/
	copy_folders = ("include",) if allow_set is not None else ("include", "utils")
	_inc_ignore = shutil.ignore_patterns("android", "g2rt", "g2rt_toolkit*", "__pycache__", "*.pyc", "*.c", "*.h")
	for folder in copy_folders:
		src_dir = os.path.join(src_root, folder)
		if not os.path.exists(src_dir):
			continue
		dst_folder = os.path.join(dst_root, folder)
		if folder == "include":
			# Clean stale g2rt_toolkit.* left by older builds, and skip creating empty include/ if nothing runtime-needed exists
			if os.path.isdir(dst_folder):
				for stale_tk in glob.glob(os.path.join(dst_folder, "g2rt_toolkit*")):
					try:
						if os.path.isdir(stale_tk):
							shutil.rmtree(stale_tk, ignore_errors=True)
						else:
							os.remove(stale_tk)
					except OSError:
						pass
			has_runtime_files = False
			for _r, _ds, _fs in os.walk(src_dir):
				_ds[:] = [d for d in _ds if d not in ("android", "g2rt", "__pycache__") and not d.startswith("g2rt_toolkit")]
				if any(not f.endswith((".pyc", ".c", ".h")) and not f.startswith("g2rt_toolkit") for f in _fs):
					has_runtime_files = True
					break
			if not has_runtime_files:
				continue
		shutil.copytree(
			src_dir,
			dst_folder,
			dirs_exist_ok=True,
			ignore=_inc_ignore,
		)

	src_lib = os.path.join(src_root, "lib")
	dst_lib = os.path.join(dst_root, "lib")
	if not os.path.exists(src_lib):
		return

	os.makedirs(dst_lib, exist_ok=True)
	copied_cnt = 0
	skipped_cnt = 0
	saved_bytes = 0

	def _copy_if_allowed(src_file, dst_file, fname):
		nonlocal copied_cnt, skipped_cnt, saved_bytes
		low_fn = fname.lower()
		if allow_set is not None and low_fn not in allow_set:
			skipped_cnt += 1
			try:
				saved_bytes += os.path.getsize(src_file)
			except OSError:
				pass
			if os.path.isfile(dst_file):
				try:
					os.remove(dst_file)
				except OSError:
					pass
			return
		copied_cnt += 1
		if os.path.isfile(dst_file):
			try:
				s_st, d_st = os.stat(src_file), os.stat(dst_file)
				if s_st.st_size == d_st.st_size and int(s_st.st_mtime) == int(d_st.st_mtime):
					return
			except OSError:
				pass
		shutil.copy2(src_file, dst_file)

	for item in os.listdir(src_lib):
		s_item = os.path.join(src_lib, item)
		if os.path.isfile(s_item) and item.lower().endswith(ext):
			_copy_if_allowed(s_item, os.path.join(dst_lib, item), item)

	for sub in arch_dirs:
		s_sub = os.path.join(src_lib, sub)
		if os.path.exists(s_sub) and os.path.isdir(s_sub):
			d_sub = os.path.join(dst_lib, sub)
			os.makedirs(d_sub, exist_ok=True)
			for root_d, dirs, files in os.walk(s_sub):
				rel = os.path.relpath(root_d, s_sub)
				target_sub = os.path.join(d_sub, rel) if rel != "." else d_sub
				os.makedirs(target_sub, exist_ok=True)
				for fname in files:
					low_fn = fname.lower()
					if low_fn.endswith(ext) or (ext == ".so" and ".so." in low_fn) or (target_os in ("macos", "darwin") and low_fn == "sdl2"):
						_copy_if_allowed(os.path.join(root_d, fname), os.path.join(target_sub, fname), fname)

	if allow_set is not None:
		total_cnt = copied_cnt + skipped_cnt
		print(f"[SmartLibs] Bundled {copied_cnt}/{total_cnt} native libs (skipped {skipped_cnt}, saved {saved_bytes / (1024 * 1024):.1f} MB).")


_FIND_LIBS_FLAGS = ("-l", "--libs", "--lib", "--find-libs", "--find_libs", "--find-lib", "--find_lib", "--add-libs", "--add_libs", "--add-lib", "--add_lib")
_IGNORE_MISSING_LIBS_FLAGS = ("-il", "--ignore-libs", "--ignore-missing-libs", "--ignore_missing_libs", "--skip-missing-libs", "--skip_missing_libs", "--allow-missing-libs", "--optional-libs")
_ADDITIVE_CONFIG_KEYS = {"args_compile", "data", "preserve_user_files"}
_SCOPED_KEY_RE = re.compile(r"^([a-zA-Z0-9_]+)\s*&\s*\[(.*)\]$")


def _split_lib_spec(spec):
	"""Split 'path:outname' while preserving Windows drive letters like 'C:\\foo\\bar.dll'."""
	s = str(spec or "").strip().strip("'\"")
	colon_idx = s.rfind(":")
	if colon_idx > 1:
		cand_out = s[colon_idx + 1:].strip()
		if cand_out and "/" not in cand_out and "\\" not in cand_out:
			return s[:colon_idx].strip(), cand_out
	return s, None


def _normalize_bundled_lib_name(src_path, target_os, custom_name=None):
	"""Normalize output library filename across OSes.
	- If custom_name == 'keep': keep exact original filename.
	- If custom_name is given (e.g. '-L=libs:test'): produce 'test.dll' / 'libtest.so' / 'libtest.dylib'.
	- Otherwise: automatically strip '(...)' / '[...]' OS/arch tags (e.g. 'libtest(android_arm64_v8a).so' -> 'libtest.so')."""
	norm_os = _normalize_os_token(target_os)
	ext_map = {"windows": ".dll", "linux": ".so", "android": ".so", "macos": ".dylib", "ios": ".dylib"}
	ext = ext_map.get(norm_os, Path(src_path).suffix)
	orig_name = Path(src_path).name

	if custom_name:
		if custom_name.lower() == "keep":
			out = orig_name
		else:
			stem = custom_name
			for suf in (".dll", ".so", ".dylib"):
				if stem.lower().endswith(suf):
					stem = stem[:-len(suf)]
					break
			if norm_os in ("android", "linux", "macos", "ios") and not stem.startswith("lib"):
				stem = f"lib{stem}"
			out = f"{stem}{ext}"
	else:
		# Strip parenthesized/bracketed tags like (android_arm64_v8a), [win64], (64)
		m_so = re.search(r"(\.so(?:\.\d+)*)$", orig_name, re.IGNORECASE)
		if m_so:
			suf = m_so.group(1)
			stem = orig_name[:-len(suf)]
		else:
			stem, suf = os.path.splitext(orig_name)
		cleaned_stem = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", stem).strip(" _-.")
		out = f"{cleaned_stem or stem}{suf or ext}"
		if norm_os == "android" and not out.startswith("lib"):
			out = f"lib{out}"
	return out


def _extract_find_libs_args(args_list):
	"""Extract -L / --libs / --find-libs[=path[:outname]] and -IL / --ignore-libs flags from compiler args.
	Returns (cleaned_args, find_lib_specs, ignore_missing_libs)."""
	cleaned = []
	specs = []
	ignore_missing = False
	items = list(args_list) if isinstance(args_list, (list, tuple)) else ([str(args_list)] if args_list else [])
	i = 0
	while i < len(items):
		raw = str(items[i]).strip()
		low = raw.lower()
		if low in _IGNORE_MISSING_LIBS_FLAGS:
			ignore_missing = True
			i += 1
			continue
		matched = False
		for flg in _FIND_LIBS_FLAGS:
			# Avoid hijacking GCC '-L/usr/lib' unless exact '-L' or '-L=...'
			if flg == "-l":
				if raw in ("-L", "-l"):
					matched = True
					if i + 1 < len(items) and not str(items[i + 1]).strip().startswith("-"):
						val = str(items[i + 1]).strip()
						i += 1
					else:
						val = "auto"
					for part in re.split(r"[;,]", val):
						p = part.strip().strip("'\"")
						if p:
							specs.append(p)
					break
				if raw.startswith(("-L=", "-l=")):
					matched = True
					val = raw.split("=", 1)[1].strip() or "auto"
					for part in re.split(r"[;,]", val):
						p = part.strip().strip("'\"")
						if p:
							specs.append(p)
					break
				continue
			if low == flg:
				matched = True
				if i + 1 < len(items) and not str(items[i + 1]).strip().startswith("-"):
					val = str(items[i + 1]).strip()
					i += 1
				else:
					val = "auto"
				for part in re.split(r"[;,]", val):
					p = part.strip().strip("'\"")
					if p:
						specs.append(p)
				break
			if low.startswith(flg + "="):
				matched = True
				val = raw.split("=", 1)[1].strip() or "auto"
				for part in re.split(r"[;,]", val):
					p = part.strip().strip("'\"")
					if p:
						specs.append(p)
				break
		if not matched:
			cleaned.append(items[i])
		i += 1
	return cleaned, list(dict.fromkeys(specs)), ignore_missing


def _is_any_native_lib_file(file_path):
	name_low = Path(file_path).name.lower()
	return (
		name_low.endswith((".dll", ".so", ".dylib"))
		or bool(re.search(r"\.so(\.\d+)+$", name_low))
	)


def _discover_extra_libs(find_lib_specs, app_root, target_os, arch=None, ignore_missing=False):
	"""Inspect binary headers (PE / ELF / Mach-O) to pick ONLY native libraries actually matching
	(target_os, target_arch), and compute unified output names.
	Returns list of (src_path: Path, out_filename: str).
	Raises RuntimeError by default if a -L / --find-libs spec has no supporting library for this OS/arch,
	unless ignore_missing=True (-IL / --ignore-missing-libs)."""
	if not find_lib_specs:
		return []
	app_root = Path(app_root).resolve()
	norm_os = _normalize_os_token(target_os)
	if isinstance(arch, (list, tuple)):
		target_arch = arch[0] if arch else _default_arch_for_os(norm_os)
	else:
		target_arch = arch or _default_arch_for_os(norm_os)

	all_found = []
	seen_out_names = set()

	def _collect_candidates_from_dir(dpath, bucket):
		for root_dir, dir_names, file_names in os.walk(dpath):
			dir_names[:] = [d for d in dir_names if d not in EXCLUDE_DIRS]
			for fn in sorted(file_names):
				fp = Path(root_dir) / fn
				if _is_any_native_lib_file(fp):
					bucket.append(fp.resolve())

	for spec in find_lib_specs:
		src_spec, custom_out = _split_lib_spec(spec)
		if not src_spec:
			continue
		raw_candidates = []
		if src_spec.lower() == "auto":
			for cand_name in ("lib", "libs", "dlls", "native"):
				cd = app_root / cand_name
				if cd.is_dir():
					_collect_candidates_from_dir(cd, raw_candidates)
		elif any(ch in src_spec for ch in ("*", "?", "[")):
			pat = src_spec if os.path.isabs(src_spec) else str(app_root / src_spec)
			for m in sorted(glob.glob(pat, recursive=True)):
				mp = Path(m)
				if mp.is_file() and _is_any_native_lib_file(mp):
					raw_candidates.append(mp.resolve())
				elif mp.is_dir():
					_collect_candidates_from_dir(mp, raw_candidates)
		else:
			cand = Path(src_spec) if Path(src_spec).is_absolute() else (app_root / src_spec)
			if cand.is_file():
				raw_candidates.append(cand.resolve())
			elif cand.is_dir():
				_collect_candidates_from_dir(cand, raw_candidates)

		spec_matched = []
		detected_summary = []
		for fp in dict.fromkeys(raw_candidates):
			targets = sys_checker.inspect_binary(fp)
			if not targets:
				continue
			if sys_checker.binary_matches_target(fp, norm_os, target_arch):
				out_name = _normalize_bundled_lib_name(fp, norm_os, custom_name=custom_out)
				spec_matched.append((fp, out_name))
				if out_name not in seen_out_names:
					seen_out_names.add(out_name)
					all_found.append((fp, out_name))
			else:
				desc = "/".join(sorted({f"{o}.{a}" for o, a in targets}))
				detected_summary.append(f"{fp.name} ({desc})")

		if not spec_matched:
			extra_hint = f" Found incompatible binaries: {', '.join(detected_summary[:6])}" if detected_summary else " No native binaries found at path."
			msg = (
				f"[find-libs] No supporting library for this OS ({norm_os}/{target_arch or 'any'}) "
				f"in -L='{spec}'.{extra_hint} "
				f"Pass -IL (or --ignore-missing-libs) to skip."
			)
			if ignore_missing:
				print(f"Warning: {msg}")
			else:
				raise RuntimeError(msg)

	return all_found


def _copy_extra_libs_to_dir(extra_libs, dst_root, target_os, arch=None, label="Compile"):
	if not extra_libs:
		return []
	_, arch_dirs = get_target_lib_info(target_os, arch)
	dst_lib = Path(dst_root) / "lib"
	dst_dir = (dst_lib / str(arch_dirs[0])) if arch_dirs else dst_lib
	dst_dir.mkdir(parents=True, exist_ok=True)
	copied = []
	names_log = []
	for item in extra_libs:
		lib_p, out_name = item if isinstance(item, tuple) else (Path(item), Path(item).name)
		out_p = dst_dir / out_name
		shutil.copy2(lib_p, out_p)
		copied.append(out_p)
		names_log.append(f"{lib_p.name}->{out_name}" if lib_p.name != out_name else out_name)
	print(f"[{label}] Bundled {len(copied)} extra library file(s) via -L -> {dst_dir}: {', '.join(names_log)}")
	return copied


def _normalize_os_token(os_name):
	s = str(os_name or "").strip().lower()
	aliases = {
		"darwin": "macos",
		"osx": "macos",
		"mac": "macos",
		"win": "windows",
		"win32": "windows",
		"win64": "windows",
	}
	return aliases.get(s, s)


def _normalize_arch_token(target_os, arch_name):
	s = str(arch_name or "").strip().lower()
	if not s or s in ("null", "none", "auto"):
		return ""
	norm_os = _normalize_os_token(target_os)
	if s in ("x64", "amd64", "x86_64", "intel"):
		return "x86_64" if norm_os == "android" else "x64"
	if s in ("x86", "i386", "i686", "win32", "a86"):
		return "x86"
	if s in ("arm64", "aarch64", "arm64-v8a", "a64", "m1", "m2", "apple_silicon", "device", "iphoneos"):
		return "arm64-v8a" if norm_os == "android" else "arm64"
	if s in ("arm", "armhf", "armv7", "armv7l", "armeabi-v7a"):
		return "armeabi-v7a" if norm_os == "android" else "armhf"
	if s in ("sim", "simulator", "iosimulator"):
		return "simulator"
	return s


def _default_arch_for_os(target_os):
	norm_os = _normalize_os_token(target_os)
	info = sys_checker.get_arch()
	bit = info.get("bit", 64)
	machine = info.get("machine", "").lower()
	if norm_os == "windows":
		return "x64" if bit == 64 else "x86"
	if norm_os == "android":
		return "arm64-v8a"
	if norm_os in ("macos", "ios"):
		return "arm64"
	if norm_os == "linux":
		if "aarch64" in machine or "arm64" in machine:
			return "arm64"
		if "arm" in machine:
			return "armhf"
		return "x64" if bit == 64 else "x86"
	return ""


def _selector_match_specificity(selector, target_os, target_arch=None):
	"""Return 0 (no match), 1 (OS-only or wildcard arch match), or 2 (exact os.arch match)."""
	sel = str(selector or "").strip().lower()
	if not sel:
		return 0
	if sel in ("*", "all"):
		return 1
	norm_os = _normalize_os_token(target_os)
	norm_arch = _normalize_arch_token(norm_os, target_arch) if target_arch else ""
	if "." in sel:
		sel_os_raw, sel_arch_raw = sel.split(".", 1)
		sel_os = _normalize_os_token(sel_os_raw)
		if sel_os not in ("*", "all", norm_os):
			return 0
		if not norm_arch:
			return 0
		sel_arch = _normalize_arch_token(norm_os, sel_arch_raw)
		if sel_arch in ("*", "all"):
			return 1
		if sel_arch == norm_arch:
			return 2 if sel_os == norm_os else 1
		return 0
	if _normalize_os_token(sel) == norm_os:
		return 1
	return 0


def _merge_list_unique(base_val, extra_val):
	out = []
	for src in (base_val, extra_val):
		if src is None:
			continue
		items = list(src) if isinstance(src, (list, tuple)) else [src]
		for x in items:
			if x not in out:
				out.append(x)
	return out


def _resolve_scoped_config(base_cfg, scoped_overrides, target_os, target_arch=None):
	"""Resolve global config + matching &[os, os.arch, ...] overrides for a specific (target_os, target_arch)."""
	resolved = {}
	for k, v in base_cfg.items():
		resolved[k] = list(v) if isinstance(v, list) else v
	if not scoped_overrides:
		return resolved

	matches = []
	for idx, (key, selectors, val) in enumerate(scoped_overrides):
		best_spec = 0
		for sel in selectors:
			sp = _selector_match_specificity(sel, target_os, target_arch)
			if sp > best_spec:
				best_spec = sp
		if best_spec > 0:
			matches.append((best_spec, idx, key, val))

	# Apply less-specific (OS-level) rules first, then exact os.arch rules so more specific overrides win
	matches.sort(key=lambda t: (t[0], t[1]))
	for _spec, _idx, key, val in matches:
		if key in _ADDITIVE_CONFIG_KEYS:
			resolved[key] = _merge_list_unique(resolved.get(key), val)
		else:
			resolved[key] = list(val) if isinstance(val, list) else val
	return resolved


def _has_arch_specific_overrides(scoped_overrides, target_os):
	if not scoped_overrides:
		return False
	norm_os = _normalize_os_token(target_os)
	for _key, selectors, _val in scoped_overrides:
		for sel in selectors:
			s = str(sel or "").strip().lower()
			if "." in s:
				sel_os = _normalize_os_token(s.split(".", 1)[0])
				if sel_os in ("*", "all", norm_os):
					return True
	return False


def dopackage(PROJECT, PROJECT_FULL_NAME, target_os="windows"):
	print(f"Creating installer/package for {target_os}...")
	dist_dir = f"dist/{PROJECT_FULL_NAME}"
	
	if target_os == "windows":
		rar_path = r"C:\Program Files\WinRAR\rar.exe"
		if not os.path.exists(rar_path):
			print("Error: WinRAR not found at %s" % rar_path)
			return
		f = File(password="", encode=False, aes=False)
		cmd_bat = "\"%s\" a -cfg- -ed -ep1 -k -m5 -r -sfx \"-ztools\\rar_options.txt\" \"%s.exe\" \"%s\\*\"" % (rar_path, PROJECT_FULL_NAME, dist_dir)
		f.save(cmd_bat, "_build.bat", mode="w+", type="txt")
		common.run("cmd /c _build.bat")
		if os.path.exists("_build.bat"):
			os.remove("_build.bat")
	else:
		shutil.make_archive(PROJECT_FULL_NAME, 'zip', dist_dir)
		print(f"Created archive: {PROJECT_FULL_NAME}.zip")


def quote_arg(path_str):
	path_str = str(path_str).strip()
	if " " in path_str and not (path_str.startswith('"') and path_str.endswith('"')):
		return f'"{path_str}"'
	return path_str


def find_local_gcc_or_clang(is_cpp=False):
	exe_gcc = "g++.exe" if is_cpp else "gcc.exe"
	exe_clang = "clang++.exe" if is_cpp else "clang.exe"

	if shutil.which(exe_gcc[:-4]):
		return exe_gcc[:-4]
	if shutil.which(exe_clang[:-4]):
		return exe_clang[:-4]

	search_patterns = [
		rf"C:\MinGW\bin\{exe_gcc}",
		rf"C:\MinGW64\bin\{exe_gcc}",
		rf"C:\mingw64\bin\{exe_gcc}",
		rf"C:\mingw32\bin\{exe_gcc}",
		rf"C:\TDM-GCC-64\bin\{exe_gcc}",
		rf"C:\TDM-GCC-32\bin\{exe_gcc}",
		rf"C:\msys64\mingw64\bin\{exe_gcc}",
		rf"C:\msys64\ucrt64\bin\{exe_gcc}",
		rf"C:\msys64\mingw32\bin\{exe_gcc}",
		rf"C:\msys64\usr\bin\{exe_gcc}",
		rf"C:\cygwin64\bin\{exe_gcc}",
		rf"C:\w64devkit\bin\{exe_gcc}",
		rf"C:\Program Files\mingw-w64\*\mingw64\bin\{exe_gcc}",
		rf"C:\Program Files (x86)\mingw-w64\*\mingw32\bin\{exe_gcc}",
		rf"C:\Program Files\LLVM\bin\{exe_clang}",
		rf"C:\Program Files (x86)\LLVM\bin\{exe_clang}",
		rf"C:\Program Files (x86)\Microsoft Visual Studio\*\*\VC\Tools\Llvm\x64\bin\{exe_clang}",
		rf"C:\Program Files (x86)\Microsoft Visual Studio\*\*\VC\Tools\Llvm\bin\{exe_clang}",
		rf"C:\Program Files\Microsoft Visual Studio\*\*\VC\Tools\Llvm\x64\bin\{exe_clang}",
		rf"C:\Program Files\Microsoft Visual Studio\*\*\VC\Tools\Llvm\bin\{exe_clang}",
		rf"C:\Program Files (x86)\CodeBlocks\MinGW\bin\{exe_gcc}",
		rf"C:\Program Files\CodeBlocks\MinGW\bin\{exe_gcc}",
		rf"C:\Program Files (x86)\Dev-Cpp\MinGW64\bin\{exe_gcc}",
		rf"C:\Program Files\Dev-Cpp\MinGW64\bin\{exe_gcc}"
	]
	for pattern in search_patterns:
		matches = glob.glob(pattern)
		if matches:
			return quote_arg(matches[0])
	return None


def find_vs_vcvars(arch=None):
	arch_str = str(arch).lower() if arch else "x64"
	bat_name = "vcvars32.bat" if arch_str == "x86" else "vcvars64.bat"
	
	vs_roots = [
		os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
		os.environ.get("ProgramFiles", r"C:\Program Files")
	]
	
	for root in vs_roots:
		vswhere = os.path.join(root, "Microsoft Visual Studio", "Installer", "vswhere.exe")
		if os.path.exists(vswhere):
			for year in ["2022", "2019", "2017", "*"]:
				for ed in ["BuildTools", "Community", "Professional", "Enterprise", "*"]:
					pattern = os.path.join(root, "Microsoft Visual Studio", year, ed, "VC", "Auxiliary", "Build", bat_name)
					matches = glob.glob(pattern)
					if matches:
						return matches[0]

	for root in vs_roots:
		if not root or not os.path.exists(root):
			continue
		patterns = [
			os.path.join(root, "Microsoft Visual Studio", "*", "*", "VC", "Auxiliary", "Build", bat_name),
			os.path.join(root, "Microsoft Visual Studio", "*", "VC", "Auxiliary", "Build", bat_name),
			os.path.join(root, "Microsoft Visual Studio *", "VC", "bin", "amd64" if bat_name == "vcvars64.bat" else "", bat_name)
		]
		for p in patterns:
			matches = glob.glob(p)
			if matches:
				return matches[0]
	return None


def resolve_gcc_binary(host_os, target_os, arch=None, is_cpp=False):
	base_compiler = "g++" if is_cpp else "gcc"
	clang_compiler = "clang++" if is_cpp else "clang"
	arch_str = str(arch).lower() if arch else "x64"

	if host_os != target_os:
		candidates = []
		if target_os == "linux":
			if arch_str in ("arm64", "aarch64", "a64"):
				candidates = [f"aarch64-linux-gnu-{base_compiler}", f"aarch64-linux-musl-{base_compiler}"]
			elif arch_str in ("arm", "armhf", "armeabi-v7a"):
				candidates = [f"arm-linux-gnueabihf-{base_compiler}"]
			elif arch_str == "x86":
				candidates = [f"i686-linux-gnu-{base_compiler}"]
			else:
				candidates = [f"x86_64-linux-gnu-{base_compiler}", f"x86_64-linux-musl-{base_compiler}"]
		elif target_os == "macos":
			if arch_str in ("arm64", "aarch64", "m1", "m2"):
				candidates = [f"oa64-{clang_compiler}", f"arm64-apple-darwin-{base_compiler}"]
			else:
				candidates = [f"o64-{clang_compiler}", f"x86_64-apple-darwin-{base_compiler}"]
		elif target_os == "windows":
			candidates = [f"i686-w64-mingw32-{base_compiler}" if arch_str == "x86" else f"x86_64-w64-mingw32-{base_compiler}"]
		elif target_os == "android":
			candidates = [
				f"aarch64-linux-android21-{clang_compiler}" if arch_str in ("arm64-v8a", "a64", "aarch64") else f"armv7a-linux-androideabi21-{clang_compiler}",
				f"x86_64-linux-android21-{clang_compiler}" if arch_str == "x64" else f"i686-linux-android21-{clang_compiler}"
			]
		for cand in candidates:
			if shutil.which(cand.split()[0]):
				return ("gcc", cand)

	if host_os == "windows":
		found_gcc = find_local_gcc_or_clang(is_cpp)
		if found_gcc:
			return ("gcc", found_gcc)
		vcvars = find_vs_vcvars(arch)
		if vcvars:
			print(f"-> Found Visual Studio Build Tools: {vcvars}")
			return ("msvc", vcvars)

	return ("gcc", base_compiler)


def build_command(tool, PROJECT, PROJECT_FULL_NAME, rename_file, args_compile, zstandard, target_os, arch=None):
	tool = tool.lower().strip()
	host_os = sys_checker.get_platform()["os"].lower()
	if target_os in ("android", "ios", "web"):
		raise ValueError(f"'{target_os}' builds must use the dedicated BeeWare backend")
	args = list(args_compile) if isinstance(args_compile, list) else []
	if host_os != "windows":
		args = [a for a in args if a.strip().lower() != "--mingw64"]
	out_dir = f"dist/{PROJECT_FULL_NAME}"
	ext_bin = ".exe" if target_os == "windows" else ""
	py_exe = _find_real_python()

	if host_os != target_os and tool in ("pyinstaller", "nuitka", "cx_freeze"):
		raise RuntimeError(
			f"'{tool}' cannot cross-compile from '{host_os}' to '{target_os}'. "
			f"To build for '{target_os}', run compile.py on a '{target_os}' machine (or CI/GitHub Actions), "
			f"or set 'mode = beeware' to prepare a portable BeeWare project workspace."
		)

	if tool == "pyinstaller":
		if zstandard:
			if not any(a.strip().startswith(("--onefile", "-F", "--onedir", "-D")) for a in args):
				args.append("--onefile")
			args = [a for a in args if not a.strip().startswith(("--name", "--distpath"))]
			args.append(f"--name {quote_arg(rename_file)}")
			args.append(f"--distpath {quote_arg(out_dir)}")
		return f"{quote_arg(py_exe)} -m PyInstaller {' '.join(args)} {quote_arg(f'{PROJECT}.py')}"

	elif tool == "nuitka":
		if zstandard:
			if not any(a.strip().startswith(("--onefile", "--standalone")) for a in args):
				args.append("--onefile")
			args = [a for a in args if not a.strip().startswith(("--output-dir", "--output-filename", "-o"))]
			args.append(f"--output-dir={quote_arg(out_dir)}")
			args.append(f"--output-filename={quote_arg(f'{rename_file}{ext_bin}')}")
		return f"{quote_arg(py_exe)} -m nuitka {' '.join(args)} {quote_arg(f'{PROJECT}.py')}"

	elif tool in ("gcc", "g++", "clang", "msvc", "cl", "cython"):
		os.makedirs(out_dir, exist_ok=True)
		is_cpp = (tool == "g++") or os.path.exists(f"{PROJECT}.cpp")
		
		if tool in ("msvc", "cl"):
			vcvars = find_vs_vcvars(arch)
			comp_type, compiler = ("msvc", vcvars) if vcvars else ("msvc", "cl")
		elif tool == "clang" and shutil.which("clang"):
			comp_type, compiler = ("gcc", "clang")
		else:
			comp_type, compiler = resolve_gcc_binary(host_os, target_os, arch, is_cpp)

		if host_os != target_os and comp_type == "msvc":
			raise RuntimeError(
				f"Cannot cross-compile from '{host_os}' to '{target_os}' using Windows MSVC. "
				f"Install a target cross-compiler or build natively on '{target_os}'."
			)

		out_file = os.path.normpath(f"{out_dir}/{rename_file}{ext_bin}")

		need_cython = False
		if tool != "cython" and os.path.exists(f"{PROJECT}.c"):
			src_file = f"{PROJECT}.c"
		elif tool != "cython" and os.path.exists(f"{PROJECT}.cpp"):
			src_file = f"{PROJECT}.cpp"
		else:
			need_cython = True
			src_file = f"{PROJECT}.c"

		cmds = []
		if need_cython:
			py_file = f"{PROJECT}.py"
			cython_bin = "cython" if shutil.which("cython") else f"{quote_arg(py_exe)} -m cython"
			cmds.append(f"{cython_bin} --embed -o {quote_arg(src_file)} {quote_arg(py_file)}")

		if comp_type == "msvc":
			inc_dir = sysconfig.get_path("include")
			libs_dir = os.path.join(sys.base_prefix, "libs")
			py_ver_num = f"{sys.version_info.major}{sys.version_info.minor}"
			
			msvc_flags = []
			if inc_dir and os.path.exists(inc_dir):
				msvc_flags.append(f'/I"{inc_dir}"')
			if libs_dir and os.path.exists(libs_dir):
				msvc_flags.append(f'/link /LIBPATH:"{libs_dir}" python{py_ver_num}.lib')

			py_flags = " ".join(msvc_flags) if need_cython else ""
			extra_args = " ".join(args)
			
			if compiler != "cl" and os.path.exists(compiler):
				bat_content = f'@echo off\ncall "{compiler}"\ncl /nologo /O2 {extra_args} {quote_arg(src_file)} {py_flags} /Fe:{quote_arg(out_file)}\n'
				f = File(password="", encode=False, aes=False)
				f.save(bat_content, "_vs_build.bat", mode="w+", type="txt")
				cmds.append("cmd /c _vs_build.bat")
			else:
				cmds.append(f"cl /nologo /O2 {extra_args} {quote_arg(src_file)} {py_flags} /Fe:{quote_arg(out_file)}")
		else:
			arch_flag = ""
			if arch and str(arch).lower() == "x86" and "-m32" not in compiler and "-m32" not in args:
				arch_flag = "-m32"
			elif arch and str(arch).lower() == "x64" and "-m64" not in compiler and "-m64" not in args and "arm" not in compiler and "aarch64" not in compiler:
				arch_flag = "-m64"
			extra_args = " ".join(filter(None, [arch_flag] + args))
			
			inc_dir = sysconfig.get_path("include")
			gcc_flags = []
			if inc_dir and os.path.exists(inc_dir):
				gcc_flags.append(f'-I"{inc_dir}"')
			if host_os == "windows":
				libs_dir = os.path.join(sys.base_prefix, "libs")
				py_ver_num = f"{sys.version_info.major}{sys.version_info.minor}"
				if os.path.exists(libs_dir):
					gcc_flags.append(f'-L"{libs_dir}"')
				gcc_flags.append(f'-lpython{py_ver_num}')
			else:
				libs_dir = sysconfig.get_config_var("LIBDIR") or ""
				if libs_dir and os.path.exists(libs_dir):
					gcc_flags.append(f'-L"{libs_dir}"')
				ldlib = sysconfig.get_config_var("LDLIBRARY") or ""
				py_lib_flag = f"-lpython{sys.version_info.major}.{sys.version_info.minor}"
				if ldlib.startswith("lib"):
					stem = ldlib[3:]
					for suf in (".so", ".dylib", ".a"):
						if stem.endswith(suf):
							stem = stem[:-len(suf)]
							break
					if stem:
						py_lib_flag = f"-l{stem}"
				gcc_flags.append(py_lib_flag)
				extra_ld = sysconfig.get_config_var("LIBS") or ""
				if extra_ld:
					gcc_flags.append(extra_ld)
			py_flags = " ".join(gcc_flags) if need_cython else ""
			
			win_def = "-DMS_WIN64" if (host_os == "windows" and need_cython) else ""
			cmds.append(f"{compiler} {extra_args} {quote_arg(src_file)} {py_flags} {win_def} -o {quote_arg(out_file)}".strip())

		return cmds

	elif tool == "cx_freeze":
		return f"cxfreeze {quote_arg(f'{PROJECT}.py')} --target-dir {quote_arg(out_dir)} --target-name {quote_arg(f'{rename_file}{ext_bin}')} {' '.join(args)}"

	elif tool in ("beeware", "briefcase"):
		bw_plat = _BEEWARE_TARGET_MAP.get(target_os, "android")
		return f"{quote_arg(py_exe)} -I -m briefcase package {bw_plat} --no-input"

	else:
		return f"{tool} {' '.join(args)} {PROJECT}.py"


def run_build_step(cmd_or_list, project_name):
	cmds = cmd_or_list if isinstance(cmd_or_list, list) else [c.strip() for c in cmd_or_list.split("&&") if c.strip()]
	for idx, single_cmd in enumerate(cmds):
		subprocess.run(single_cmd, shell=True, check=True)
		if idx == 0 and len(cmds) > 1 and "--embed" in single_cmd:
			c_file = f"{project_name}.c"
			if not os.path.exists(c_file):
				print(f"Error: Cython failed to generate '{c_file}'. Stopping compile step.")
				return False
	if os.path.exists("_vs_build.bat"):
		try:
			os.remove("_vs_build.bat")
		except Exception:
			pass
	if os.path.exists(f"{project_name}.obj"):
		try:
			os.remove(f"{project_name}.obj")
		except Exception:
			pass
	return True


# ==============================================================================
# PART 1C: WINDOWS G2RT BUILDER (1 EXE + 1 g2rt.dll CYTHON + HIDDEN RUNTIME)
# ==============================================================================

def _fast_download_file(url, dest_path, workers=8):
	"""Download file concurrently using HTTP Range requests (via worker.TaskPool) for 3-6x faster dependency fetching; falls back to single-stream if Range is unsupported."""
	import urllib.request
	dest_path = Path(dest_path)
	dest_path.parent.mkdir(parents=True, exist_ok=True)
	headers = {"User-Agent": "PyAudioGaming-G2RT"}

	total_size = 0
	accept_ranges = False
	try:
		head_req = urllib.request.Request(url, method="HEAD", headers=headers)
		with urllib.request.urlopen(head_req, timeout=20) as resp:
			cl = resp.headers.get("Content-Length")
			if cl and cl.isdigit():
				total_size = int(cl)
			accept_ranges = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
	except Exception:
		pass

	if not accept_ranges or total_size < 4 * 1024 * 1024:
		req = urllib.request.Request(url, headers=headers)
		with urllib.request.urlopen(req, timeout=300) as resp, open(dest_path, "wb") as out_f:
			shutil.copyfileobj(resp, out_f, length=1024 * 1024)
		return

	chunk_size = (total_size + workers - 1) // workers
	ranges = []
	for i in range(workers):
		start = i * chunk_size
		if start >= total_size:
			break
		end = min(total_size - 1, start + chunk_size - 1)
		ranges.append((i, start, end))

	part_files = [dest_path.parent / f"{dest_path.name}.part{i}" for i, _, _ in ranges]

	def _dl_part(idx, start, end, pfile):
		h = dict(headers)
		h["Range"] = f"bytes={start}-{end}"
		req = urllib.request.Request(url, headers=h)
		with urllib.request.urlopen(req, timeout=300) as resp, open(pfile, "wb") as pf:
			shutil.copyfileobj(resp, pf, length=512 * 1024)
		return True

	try:
		try:
			from pyaudiogaming.worker import TaskPool
			pool = TaskPool(mode="thread", max_workers=len(ranges))
			handles = [pool.submit(_dl_part, i, s, e, part_files[i]) for i, s, e in ranges]
			for h in handles:
				h.result(timeout=600)
			pool.shutdown(wait=True)
		except Exception:
			with concurrent.futures.ThreadPoolExecutor(max_workers=len(ranges)) as pool:
				futs = [pool.submit(_dl_part, i, s, e, part_files[i]) for i, s, e in ranges]
				for f in futs:
					f.result()

		with open(dest_path, "wb") as out_f:
			for pf in part_files:
				with open(pf, "rb") as src_f:
					shutil.copyfileobj(src_f, out_f, length=1024 * 1024)
	finally:
		for pf in part_files:
			try:
				if pf.exists():
					pf.unlink()
			except OSError:
				pass


def _ensure_windows_gcc():
	"""Find GCC/Clang on Windows (reusing MinGW/Nuitka cache); auto-downloads portable WinLibs MinGW-w64 into GLOBAL_CACHE_HOME if missing (no VS Build Tools needed, keeps include/ slim)."""
	# 1. Check portable cache in GLOBAL_CACHE_HOME / PORTABLE_HOME
	for portable_mingw in (GLOBAL_CACHE_HOME / "mingw64", PORTABLE_HOME / "mingw64"):
		if portable_mingw.is_dir():
			for cand in sorted(portable_mingw.rglob("gcc.exe"), reverse=True):
				if cand.is_file():
					return str(cand)
	portable_mingw = GLOBAL_CACHE_HOME / "mingw64"

	# 2. Check GCC/Clang already on system PATH
	local_cc = find_local_gcc_or_clang(is_cpp=False)
	if local_cc:
		cleaned = local_cc.strip('"')
		resolved = shutil.which(cleaned) or cleaned
		if os.path.isfile(resolved):
			return resolved

	# 3. Reuse MinGW-w64 from Nuitka cache if previously installed
	local_app = os.environ.get("LOCALAPPDATA", "")
	if local_app:
		nuitka_gcc_root = Path(local_app) / "Nuitka" / "Nuitka" / "Cache" / "downloads" / "gcc"
		if nuitka_gcc_root.is_dir():
			for cand in sorted(nuitka_gcc_root.rglob("gcc.exe"), reverse=True):
				if cand.is_file() and "mingw64" in str(cand).lower():
					return str(cand)

	# 4. Auto-download portable WinLibs MinGW-w64 (.zip) into GLOBAL_CACHE_HOME/mingw64 (no VS Build Tools, no Admin required)
	print("[G2RT] No C compiler found. Downloading portable WinLibs MinGW-w64 (one-time setup, no Visual Studio required)...")
	import json
	import urllib.request
	api_url = "https://api.github.com/repos/brechtsanders/winlibs_mingw/releases/latest"
	dl_url = None
	try:
		req = urllib.request.Request(api_url, headers={"User-Agent": "PyAudioGaming-G2RT"})
		with urllib.request.urlopen(req, timeout=20) as resp:
			rel = json.loads(resp.read().decode("utf-8"))
		for asset in rel.get("assets", []):
			aname = asset.get("name", "").lower()
			if (
				aname.startswith("winlibs-x86_64-posix-seh-gcc-")
				and "mingw-w64ucrt-" in aname
				and "llvm" not in aname
				and aname.endswith(".zip")
			):
				dl_url = asset.get("browser_download_url")
				break
	except Exception as e:
		print(f"[G2RT] Notice: Could not query latest WinLibs release ({e}). Using fallback URL.")

	if not dl_url:
		dl_url = "https://github.com/brechtsanders/winlibs_mingw/releases/download/14.2.0posix-19.1.1-12.0.0-ucrt-r2/winlibs-x86_64-posix-seh-gcc-14.2.0-mingw-w64ucrt-12.0.0-r2.zip"

	portable_mingw.mkdir(parents=True, exist_ok=True)
	zip_tmp = portable_mingw / "_winlibs_tmp.zip"
	try:
		_fast_download_file(dl_url, zip_tmp, workers=8)
		print("[G2RT] Extracting portable MinGW-w64...")
		with zipfile.ZipFile(zip_tmp, "r") as zf:
			zf.extractall(portable_mingw)
	finally:
		try:
			if zip_tmp.exists():
				zip_tmp.unlink()
		except OSError:
			pass

	for cand in sorted(portable_mingw.rglob("gcc.exe"), reverse=True):
		if cand.is_file():
			return str(cand)
	raise RuntimeError("Could not find or download MinGW-w64 GCC compiler for G2RT build.")


_MSVC_ENV_CACHE = {}


def _resolve_windows_msvc(arch=None):
	"""Locate Visual Studio Build Tools (cl.exe, link.exe, rc.exe) and cache captured vcvars env."""
	arch_key = str(arch or ("x64" if struct.calcsize("P") == 8 else "x86")).strip().lower()
	if arch_key in ("amd64", "x86_64", "64"):
		arch_key = "x64"
	elif arch_key in ("win32", "i386", "i686", "32"):
		arch_key = "x86"
	if arch_key in _MSVC_ENV_CACHE:
		return _MSVC_ENV_CACHE[arch_key]

	vcvars = find_vs_vcvars(arch_key)
	if not vcvars or not os.path.isfile(vcvars):
		_MSVC_ENV_CACHE[arch_key] = None
		return None

	tmp_bat = Path(tempfile.gettempdir()) / f"_pyag_vcvars_{os.getpid()}_{arch_key}.bat"
	try:
		tmp_bat.write_text(f'@echo off\ncall "{vcvars}" >nul 2>&1\nset\n', encoding="utf-8")
		r_env = subprocess.run(["cmd", "/c", str(tmp_bat)], capture_output=True, text=True)
		if r_env.returncode != 0:
			_MSVC_ENV_CACHE[arch_key] = None
			return None
		msvc_env = {}
		for ln in r_env.stdout.splitlines():
			if "=" in ln:
				k, v = ln.split("=", 1)
				msvc_env[k] = v
		cl_exe = shutil.which("cl.exe", path=msvc_env.get("PATH", ""))
		link_exe = shutil.which("link.exe", path=msvc_env.get("PATH", ""))
		rc_exe = shutil.which("rc.exe", path=msvc_env.get("PATH", ""))
		if not cl_exe or not link_exe:
			_MSVC_ENV_CACHE[arch_key] = None
			return None
		info = {
			"kind": "msvc",
			"cc": cl_exe,
			"link": link_exe,
			"rc": rc_exe,
			"env": msvc_env,
			"bin_dir": str(Path(cl_exe).resolve().parent),
		}
		_MSVC_ENV_CACHE[arch_key] = info
		return info
	except Exception:
		_MSVC_ENV_CACHE[arch_key] = None
		return None
	finally:
		try:
			if tmp_bat.exists():
				tmp_bat.unlink()
		except OSError:
			pass


def _ensure_windows_compiler(arch=None, preferred="auto"):
	"""Select fastest available Windows C compiler: prefers MSVC (cl.exe, 6-20x faster than MinGW GCC on Cython)
	when installed, with automatic fallback to portable MinGW-w64 GCC."""
	pref = str(preferred or "auto").strip().lower()
	if pref in ("auto", "msvc", "cl"):
		msvc = _resolve_windows_msvc(arch)
		if msvc is not None:
			return msvc
		if pref in ("msvc", "cl"):
			raise RuntimeError("MSVC (Visual Studio Build Tools cl.exe) requested via --compiler=msvc but not found.")
	gcc_exe = _ensure_windows_gcc()
	gcc_dir = str(Path(gcc_exe).resolve().parent)
	run_env = os.environ.copy()
	run_env["PATH"] = gcc_dir + os.pathsep + run_env.get("PATH", "")
	windres = Path(gcc_dir) / "windres.exe"
	return {
		"kind": "gcc",
		"cc": gcc_exe,
		"link": gcc_exe,
		"rc": str(windres) if windres.is_file() else None,
		"env": run_env,
		"bin_dir": gcc_dir,
	}


def _parse_g2rt_win_flags(args):
	"""Parse short & long flags for Windows G2RT (windowed / no-console by default; pass -c/--console to show CMD)."""
	opts = {
		"windowed": True,
		"clean": False,
		"no_cython": False,
		"strict_cython": False,
		"compiler": "auto",
		"opt_profile": "fast",  # fast (/Od | -O0 -pipe), balanced (/Os /Ob1 | -Og -pipe), max (/O2 | -O2 -pipe)
		"opt_level": None,      # explicit legacy override (-O0/-O1/-O2/-O3)
		"icon": None,
		"exclude": set(),
		"include": set(),
		"smart_libs": True,
		"low_priority": False,
	}
	items = list(args or ())
	i = 0
	while i < len(items):
		raw = str(items[i]).strip()
		low = raw.lower()
		if low in ("-w", "--windowed", "--noconsole", "--windows-disable-console"):
			opts["windowed"] = True
		elif low in ("-c", "--console"):
			opts["windowed"] = False
		elif low in ("-cl", "--clean", "--no-cache"):
			opts["clean"] = True
		elif low in ("--no-cy", "--no-cython", "--vault", "--vault-only"):
			opts["no_cython"] = True
		elif low in ("--strict-cython", "--strict-cy"):
			opts["strict_cython"] = True
		elif low in ("--no-smart-libs", "--all-libs", "--full-libs"):
			opts["smart_libs"] = False
		elif low in ("--smart-libs",):
			opts["smart_libs"] = True
		elif low in ("--low-priority",):
			opts["low_priority"] = True
		elif low in ("--compiler", "--cc") and i + 1 < len(items):
			opts["compiler"] = str(items[i + 1]).strip().lower()
			i += 1
		elif low.startswith(("--compiler=", "--cc=")):
			opts["compiler"] = raw.split("=", 1)[1].strip().lower()
		elif low in ("--opt",) and i + 1 < len(items):
			opts["opt_profile"] = str(items[i + 1]).strip().lower()
			i += 1
		elif low.startswith("--opt="):
			opts["opt_profile"] = raw.split("=", 1)[1].strip().lower()
		elif raw in ("-O0", "-O1", "-O2", "-O3"):
			opts["opt_level"] = raw
		elif low in ("-i", "--icon") and i + 1 < len(items):
			opts["icon"] = str(items[i + 1]).strip().strip("'\"")
			i += 1
		elif low.startswith(("-i=", "--icon=")):
			opts["icon"] = raw.split("=", 1)[1].strip().strip("'\"")
		elif low in ("-x", "--exclude", "--exclude-module") and i + 1 < len(items):
			for p in re.split(r"[;,]", str(items[i + 1])):
				if p.strip():
					opts["exclude"].add(p.strip().lower())
			i += 1
		elif low.startswith(("-x=", "--exclude=", "--exclude-module=")):
			for p in re.split(r"[;,]", raw.split("=", 1)[1]):
				if p.strip():
					opts["exclude"].add(p.strip().lower())
		elif low in ("-h", "--include", "--hidden-import") and i + 1 < len(items):
			for p in re.split(r"[;,]", str(items[i + 1])):
				if p.strip():
					opts["include"].add(p.strip().lower())
			i += 1
		elif low.startswith(("-h=", "--include=", "--hidden-import=")):
			for p in re.split(r"[;,]", raw.split("=", 1)[1]):
				if p.strip():
					opts["include"].add(p.strip().lower())
		i += 1
	return opts


def _compile_py_to_pyc_bytes(py_path, arc_name, optimize=2):
	"""Compile a .py file to Python .pyc bytes in memory; returns None on syntax/encoding error."""
	import importlib._bootstrap_external as _bext
	try:
		src_bytes = py_path.read_bytes()
		code_obj = compile(src_bytes, arc_name, "exec", dont_inherit=True, optimize=optimize)
		st = py_path.stat()
		return _bext._code_to_timestamp_pyc(code_obj, int(st.st_mtime), st.st_size)
	except Exception:
		return None


def _compute_g2rt_runtime_fingerprint(py_dll, py_tag, site_dir, skip_site, force_inc_low, allowed_site=None):
	"""Fast fingerprint of embedded Python runtime + site-packages + pyaudiogaming for G2RT cache."""
	h = hashlib.sha256()
	h.update(f"g2rt_rt_v4_g2pz_shim_py{py_tag}_{struct.calcsize('P')}".encode("utf-8"))
	try:
		st = py_dll.stat()
		h.update(f"|{st.st_size}:{int(st.st_mtime)}".encode("utf-8"))
	except OSError:
		pass
	h.update(("|skip=" + ",".join(sorted(skip_site))).encode("utf-8"))
	h.update(("|inc=" + ",".join(sorted(force_inc_low))).encode("utf-8"))
	if allowed_site is not None:
		h.update(("|allow=" + ",".join(sorted(allowed_site))).encode("utf-8"))
	if site_dir.is_dir():
		for top_item in sorted(site_dir.iterdir(), key=lambda p: p.name.lower()):
			tlow = top_item.name.lower()
			if tlow in skip_site or tlow.endswith((".dist-info", ".egg-info", "tests", "test")):
				continue
			if allowed_site is not None and tlow not in allowed_site:
				continue
			try:
				st = top_item.stat()
				h.update(f"|s:{tlow}:{st.st_size}:{int(st.st_mtime)}".encode("utf-8"))
			except OSError:
				pass
	skip_pyag = {"__pycache__", "android", "toolchain", "projects", ".git", "lib", "docs", "include", "g2rt", "utils"}
	for root_dir, dir_names, file_names in os.walk(ROOT):
		dir_names[:] = sorted(d for d in dir_names if d not in skip_pyag)
		for fn in sorted(file_names):
			low = fn.lower()
			if low.startswith("compile") or low in EXCLUDE_BUILD_FILES or low.endswith((".pyc", ".pyo", ".pdb", ".lib", ".chm")):
				continue
			fp = Path(root_dir) / fn
			try:
				st = fp.stat()
				rel = fp.relative_to(ROOT).as_posix()
				h.update(f"|p:{rel}:{st.st_size}:{int(st.st_mtime)}".encode("utf-8"))
			except OSError:
				pass
	return h.hexdigest()[:16]


def _win_ntdll_compress(raw_bytes):
	"""Compress bytes using Windows native ntdll!RtlCompressBuffer (XPRESS_HUFF=4 with LZNT1=2 fallback).
	Returns (comp_fmt_u8, compressed_bytes) where comp_fmt_u8 == 0 means stored raw."""
	if len(raw_bytes) < 512 or os.name != "nt":
		return 0, raw_bytes
	try:
		import ctypes
		ntdll = ctypes.windll.ntdll
		for fmt in (0x0004, 0x0002):  # XPRESS_HUFF (Win8+), fallback LZNT1 (WinXP+)
			ws_buf = ctypes.c_ulong(0)
			ws_frag = ctypes.c_ulong(0)
			if ntdll.RtlGetCompressionWorkSpaceSize(fmt, ctypes.byref(ws_buf), ctypes.byref(ws_frag)) != 0:
				continue
			work = ctypes.create_string_buffer(ws_buf.value)
			out = ctypes.create_string_buffer(len(raw_bytes) + 65536)
			final_sz = ctypes.c_ulong(0)
			st = ntdll.RtlCompressBuffer(
				fmt, raw_bytes, len(raw_bytes), out, len(out), 4096, ctypes.byref(final_sz), work
			)
			if st == 0 and 0 < final_sz.value < int(len(raw_bytes) * 0.92):
				return fmt, out.raw[:final_sz.value]
	except Exception:
		pass
	return 0, raw_bytes


def _sha256_file_bytes(file_path):
	h = hashlib.sha256()
	with open(file_path, "rb") as f_in:
		while True:
			chunk = f_in.read(1024 * 1024)
			if not chunk:
				break
			h.update(chunk)
	return h.digest()


def _build_g2rt_runtime_zip(out_zip_path, app_root, arch=None, extra_exclude=(), force_include=(), clean=False, entry_path=None, smart_libs=True):
	"""Pack Python runtime + precompiled .pyc stdlib/site-packages/pyaudiogaming (incl. pygame_shim)
	into compressed cached G2PZ archive (zero duplicate DLLs, zero utils/ bloat)."""
	import json
	py_base = Path(sys.base_prefix).resolve()
	py_env = Path(sys.prefix).resolve()
	py_tag = f"{sys.version_info.major}{sys.version_info.minor}"
	py_dll_name = f"python{py_tag}.dll"
	py_dll = py_base / py_dll_name
	if not py_dll.is_file():
		py_dll = py_env / py_dll_name
	if not py_dll.is_file():
		raise RuntimeError(f"Could not locate {py_dll_name} in {py_base}")

	stdlib_dir = py_base / "Lib"
	site_dir = py_env / "Lib" / "site-packages"
	if not site_dir.is_dir():
		site_dir = py_base / "Lib" / "site-packages"

	skip_stdlib = {
		"test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip",
		"venv", "pydoc_data", "site-packages", "__pycache__", "lib2to3"
	}
	skip_site = {
		"pip", "setuptools", "wheel", "cython", "pyinstaller", "nuitka",
		"briefcase", "pkg_resources", "__pycache__", "ordered_set", "zstandard",
		"pygments", "rich", "pytest", "mypy", "black", "ruff", "flake8", "pylint",
		"sphinx", "docutils", "babel", "cookiecutter", "jinja2", "markdown_it",
		"git", "gitdb", "smmap", "httpx", "httpcore", "anyio", "click", "typer",
		"packaging", "platformdirs", "tomli", "tomli_w", "dmgbuild", "ds_store",
		"mac_alias", "biplist", "rubicon", "toga", "toga_core", "toga_winforms",
	}

	# Scan project .py files to skip huge optional packages (rhvoice_wrapper_data 227MB, wx 58MB, numpy 40MB...) when unused
	proj_text_low = ""
	try:
		chunks = []
		for pf in app_root.glob("*.py"):
			if pf.name.lower().startswith(("#", "@", "compile")):
				continue
			if pf.stat().st_size < 2 * 1024 * 1024:
				chunks.append(pf.read_text(encoding="utf-8", errors="ignore"))
		proj_text_low = "\n".join(chunks).lower()
	except Exception:
		pass

	optional_heavy = {
		"rhvoice": ("rhvoice_wrapper", "rhvoice_wrapper_data", "rhvoice_wrapper_bin"),
		"wx": ("wx",),
		"numpy": ("numpy", "numpy.libs"),
		"scipy": ("scipy", "scipy.libs"),
		"torch": ("torch", "torchvision", "torchaudio"),
		"pyqt": ("pyqt5", "pyqt6", "pyside2", "pyside6"),
		"matplotlib": ("matplotlib", "mpl_toolkits"),
		"pandas": ("pandas",),
		"cv2": ("cv2",),
	}
	force_inc_low = {str(x).strip().lower() for x in (force_include or ()) if x}
	for kw, pkgs in optional_heavy.items():
		if kw not in proj_text_low and kw not in force_inc_low and not any(p in force_inc_low for p in pkgs):
			skip_site.update(pkgs)
	# Skip upstream 21 MB pygame by default when pygame_shim is active (opt-in via -h pygame or PYAG_BACKEND=pygame)
	if not (force_inc_low & {"pygame", "pygame_ce"}) and os.environ.get("PYAG_BACKEND", "shim").strip().lower() != "pygame":
		skip_site.update({"pygame", "pygame.libs"})
	for ex in (extra_exclude or ()):
		ex_low = str(ex).strip().lower()
		if ex_low:
			skip_site.add(ex_low)
	skip_site.difference_update(force_inc_low)

	# Smart Follow Site-Packages: only bundle third-party packages transitively imported by user code + pyaudiogaming
	allowed_site = None
	if smart_libs and entry_path is not None:
		try:
			from pyaudiogaming import smart_libs as _smart_libs
			allowed_site = _smart_libs.resolve_needed_site_packages(
				entry_path=entry_path,
				site_dir=site_dir,
				pyag_root=ROOT,
				force_include=force_inc_low,
				extra_exclude=extra_exclude,
			)
		except Exception:
			allowed_site = None

	out_zip_path = Path(out_zip_path)
	out_zip_path.parent.mkdir(parents=True, exist_ok=True)

	# Check persistent runtime cache (skips full re-pack on unchanged environment!)
	rt_cache_dir = GLOBAL_CACHE_HOME / "g2rt_rt_cache"
	rt_cache_dir.mkdir(parents=True, exist_ok=True)
	rt_fp = _compute_g2rt_runtime_fingerprint(py_dll, py_tag, site_dir, skip_site, force_inc_low, allowed_site=allowed_site)
	cached_g2pk = rt_cache_dir / f"rt_py{py_tag}_{rt_fp}.g2pz"
	cached_meta = rt_cache_dir / f"rt_py{py_tag}_{rt_fp}.json"
	if not clean and cached_g2pk.is_file() and cached_meta.is_file():
		try:
			meta_obj = json.loads(cached_meta.read_text(encoding="utf-8"))
			rt_hash = str(meta_obj.get("rt_hash", ""))
			pydll_sha = bytes.fromhex(meta_obj.get("pydll_sha", ""))
			pyzip_sha = bytes.fromhex(meta_obj.get("pyzip_sha", ""))
			if len(rt_hash) == 12 and len(pydll_sha) == 32 and len(pyzip_sha) == 32:
				print(f"[G2RT] Step 1/5: Reused cached compressed runtime ({rt_hash}, {cached_g2pk.stat().st_size / (1024 * 1024):.1f} MB).")
				return py_dll, py_tag, rt_hash, cached_g2pk, {"pydll_sha": pydll_sha, "pyzip_sha": pyzip_sha}
		except Exception:
			pass

	stdlib_zip_tmp = out_zip_path.parent / f"python{py_tag}.zip"
	smart_lbl = f", smart site-packages={len(allowed_site)}" if allowed_site is not None else ""
	print(f"[G2RT] Step 1/5: Packing compressed runtime (Python {sys.version_info.major}.{sys.version_info.minor}, precompiled .pyc{smart_lbl})...")

	def _has_native_ext(folder_path):
		for _r, _ds, _fs in os.walk(folder_path):
			_ds[:] = [d for d in _ds if d != "__pycache__"]
			for _fn in _fs:
				if _fn.lower().endswith((".pyd", ".dll", ".so")):
					return True
		return False

	loose_entries = []
	pure_py_site_files = []
	dll_rel_dirs = []
	if site_dir.is_dir():
		for top_item in sorted(site_dir.iterdir(), key=lambda p: p.name.lower()):
			tname = top_item.name
			tlow = tname.lower()
			if tlow in skip_site or tlow.endswith((".dist-info", ".egg-info", "tests", "test")):
				continue
			if allowed_site is not None and tlow not in allowed_site:
				continue
			if top_item.is_file():
				if tlow.endswith((".pyc", ".pyo", ".pdb", ".lib", ".a", ".chm")):
					continue
				if tlow.startswith(("cython", "pyinstaller", "nuitka", "briefcase")):
					continue
				if tlow.endswith(".py"):
					pure_py_site_files.append((tname, top_item))
				else:
					loose_entries.append((f"site-packages/{tname}", top_item))
			elif top_item.is_dir():
				is_pure = not _has_native_ext(top_item)
				top_has_dll = tlow.endswith((".libs", "_system32"))
				for root_d, dirs, files in os.walk(top_item):
					rel_root = Path(root_d).relative_to(site_dir)
					dirs[:] = [d for d in dirs if d != "__pycache__" and not d.lower().endswith((".dist-info", ".egg-info"))]
					for fn in files:
						low = fn.lower()
						if low.endswith((".pyc", ".pyo", ".pdb", ".lib", ".a", ".chm")):
							continue
						fp = Path(root_d) / fn
						rel_posix = (rel_root / fn).as_posix()
						if low.endswith(".dll") and rel_root == Path(tname):
							top_has_dll = True
						if is_pure and low.endswith(".py"):
							pure_py_site_files.append((rel_posix, fp))
						else:
							loose_entries.append((f"site-packages/{rel_posix}", fp))
				if top_has_dll:
					dll_rel_dirs.append(tname)

	# Pack pyaudiogaming pure-Python modules (INCLUDING pygame_shim, EXCLUDING utils/docs/include/g2rt/lib/java)
	skip_pyag_dirs = {"__pycache__", "android", "toolchain", "projects", ".git", "lib", "docs", "include", "g2rt", "utils", "java"}
	for root_d, dirs, files in os.walk(ROOT):
		rel_root = Path(root_d).relative_to(ROOT)
		dirs[:] = [d for d in dirs if d not in skip_pyag_dirs]
		for fn in files:
			low = fn.lower()
			if low.startswith("compile") or low in EXCLUDE_BUILD_FILES or low.endswith((".pyc", ".pyo", ".pdb", ".lib", ".chm", ".java")):
				continue
			fp = Path(root_d) / fn
			rel_posix = f"pyaudiogaming/{(rel_root / fn).as_posix()}" if rel_root != Path(".") else f"pyaudiogaming/{fn}"
			if low.endswith(".py"):
				pure_py_site_files.append((rel_posix, fp))
			else:
				loose_entries.append((f"site-packages/{rel_posix}", fp))

	# Compile .py -> .pyc (-OO) directly into pythonXY.zip for instant zero-parse startup
	pyc_count = 0
	with zipfile.ZipFile(stdlib_zip_tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zstd:
		seen_zip = set()
		all_zip_inputs = []
		for root_d, dirs, files in os.walk(stdlib_dir):
			rel_root = Path(root_d).relative_to(stdlib_dir)
			dirs[:] = [d for d in dirs if d not in skip_stdlib and not d.endswith(".dist-info")]
			for fn in files:
				if fn.endswith((".pyc", ".pyo", ".pdb", ".lib")):
					continue
				arc = (rel_root / fn).as_posix()
				if arc not in seen_zip:
					seen_zip.add(arc)
					all_zip_inputs.append((arc, Path(root_d) / fn))
		for arc, fp in pure_py_site_files:
			if arc not in seen_zip:
				seen_zip.add(arc)
				all_zip_inputs.append((arc, fp))

		for arc, fp in all_zip_inputs:
			if arc.endswith(".py"):
				pyc_bytes = _compile_py_to_pyc_bytes(fp, arc, optimize=2)
				if pyc_bytes is not None:
					zstd.writestr(arc[:-3] + ".pyc", pyc_bytes)
					pyc_count += 1
					continue
			zstd.write(fp, arc)

	pydll_sha = _sha256_file_bytes(py_dll)
	pyzip_sha = _sha256_file_bytes(stdlib_zip_tmp)

	# Precomputed DLL directories manifest (avoids os.scandir over site-packages on every launch)
	dll_dirs_manifest = out_zip_path.parent / "_g2rt_dll_dirs.txt"
	dll_dirs_manifest.write_text("\n".join(sorted(set(dll_rel_dirs))), encoding="utf-8")

	pack_items = []
	root_dll_names = set()
	for dll_name in (py_dll_name, "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "libffi-8.dll", "libcrypto-3.dll", "libssl-3.dll", "sqlite3.dll"):
		for cand_dir in (py_base, py_env, py_base / "DLLs"):
			cand = cand_dir / dll_name
			if cand.is_file():
				pack_items.append((dll_name, cand))
				root_dll_names.add(dll_name.lower())
				break
	pack_items.append((f"python{py_tag}.zip", stdlib_zip_tmp))
	pack_items.append(("_g2rt_dll_dirs.txt", dll_dirs_manifest))

	# Deduplicate DLLs already placed at runtime root (saves ~7.3 MB: libcrypto-3, libssl-3, sqlite3, libffi-8)
	dlls_dir = py_base / "DLLs"
	if dlls_dir.is_dir():
		for item in dlls_dir.iterdir():
			if item.is_file() and item.suffix.lower() in (".pyd", ".dll"):
				low_n = item.name.lower()
				if low_n.startswith(("_tkinter", "tcl", "tk")) or low_n in root_dll_names:
					continue
				pack_items.append((f"DLLs/{item.name}", item))

	pack_items.extend(loose_entries)

	# Compress loose runtime payloads with Windows native XPRESS_HUFF/LZNT1 (skip already-compressed .zip)
	already_comp_exts = (".zip", ".png", ".jpg", ".jpeg", ".ogg", ".mp3", ".webp", ".gz", ".xz", ".7z")
	prepared_rows = []
	raw_total_bytes = 0
	comp_total_bytes = 0
	for rel_p, fp in pack_items:
		pb = rel_p.replace("\\", "/").encode("utf-8")
		raw_data = fp.read_bytes()
		orig_sz = len(raw_data)
		raw_total_bytes += orig_sz
		if rel_p.lower().endswith(already_comp_exts):
			fmt_u8, payload = 0, raw_data
		else:
			fmt_u8, payload = _win_ntdll_compress(raw_data)
		comp_total_bytes += len(payload)
		prepared_rows.append((pb, fmt_u8, payload, orig_sz))

	# G2PZ header: "G2PZ"(4) + count(u32) + entries[ plen(u16) + path + off(u64) + csz(u64) + osz(u64) + fmt(u8) ]
	hdr_size = 8
	for pb, fmt_u8, payload, orig_sz in prepared_rows:
		hdr_size += 2 + len(pb) + 25

	data_cursor = hdr_size
	hdr_buf = bytearray(b"G2PZ" + struct.pack("<I", len(prepared_rows)))
	for pb, fmt_u8, payload, orig_sz in prepared_rows:
		hdr_buf.extend(struct.pack("<H", len(pb)))
		hdr_buf.extend(pb)
		hdr_buf.extend(struct.pack("<QQQB", data_cursor, len(payload), orig_sz, fmt_u8))
		data_cursor += len(payload)

	hasher = hashlib.sha256()
	with open(out_zip_path, "wb") as f_out:
		f_out.write(hdr_buf)
		hasher.update(hdr_buf)
		for pb, fmt_u8, payload, orig_sz in prepared_rows:
			f_out.write(payload)
			hasher.update(payload)

	for tmp_p in (stdlib_zip_tmp, dll_dirs_manifest):
		try:
			if tmp_p.exists():
				tmp_p.unlink()
		except OSError:
			pass

	rt_hash = hasher.hexdigest()[:12]
	# Persist to runtime cache (evict older cache files for this Python version)
	try:
		for old_c in rt_cache_dir.glob(f"rt_py{py_tag}_*"):
			if old_c not in (cached_g2pk, cached_meta):
				try:
					old_c.unlink()
				except OSError:
					pass
		shutil.copy2(out_zip_path, cached_g2pk)
		cached_meta.write_text(
			json.dumps({"rt_hash": rt_hash, "fp": rt_fp, "pydll_sha": pydll_sha.hex(), "pyzip_sha": pyzip_sha.hex()}),
			encoding="utf-8",
		)
	except Exception:
		pass

	print(
		f"[G2RT]   Packed {pyc_count} .pyc modules + {len(prepared_rows)} files "
		f"({raw_total_bytes / (1024 * 1024):.1f} MB -> {comp_total_bytes / (1024 * 1024):.1f} MB G2PZ)."
	)
	return py_dll, py_tag, rt_hash, out_zip_path, {"pydll_sha": pydll_sha, "pyzip_sha": pyzip_sha}


def _get_or_create_g2rt_signing_key(slug):
	"""Return a persistent 32-byte per-project signing key so core-only g2rt.dll updates pass integrity checks."""
	key_dir = GLOBAL_CACHE_HOME / "g2rt_keys"
	key_dir.mkdir(parents=True, exist_ok=True)
	key_file = key_dir / f"{slug}.key"
	if key_file.is_file():
		raw = key_file.read_bytes()
		if len(raw) == 32:
			return raw
	raw = os.urandom(32)
	try:
		key_file.write_bytes(raw)
	except OSError:
		pass
	return raw


def _sign_g2rt_dll(dll_path, signing_key):
	"""Append a 36-byte RFC 2104 HMAC-SHA256 trailer ('G2SG' + 32-byte digest) to g2rt.dll."""
	import hmac
	data = Path(dll_path).read_bytes()
	digest = hmac.new(signing_key, data, hashlib.sha256).digest()
	with open(dll_path, "ab") as f_out:
		f_out.write(b"G2SG" + digest)


def _is_pure_data_py(src_bytes):
	"""Detect large pure-data modules (e.g. h.py with embedded audio byte literals & zero functions/classes)
	that are faster, smaller, and better protected inside the ChaCha20 compressed vault than Cython .rdata."""
	if len(src_bytes) < 48 * 1024:
		return False
	try:
		tree = ast.parse(src_bytes)
	except Exception:
		return False
	for node in ast.walk(tree):
		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
			return False
	return True


def _parallel_cythonize_to_c(py_exe, to_compile_pairs, work_dir, run_env, max_workers=4, creationflags=0):
	"""Transpile .py -> .c across parallel Python worker shards (LPT heaviest-first scheduling)
	with docstrings & C-line traceback hints stripped. Returns (ok_set, error_map)."""
	import json
	if not to_compile_pairs:
		return set(), {}

	# Sort largest source files first (LPT) so workers finish evenly
	sorted_pairs = sorted(
		to_compile_pairs,
		key=lambda pair: os.path.getsize(pair[0]) if os.path.isfile(pair[0]) else 0,
		reverse=True,
	)
	n_workers = max(1, min(int(max_workers or 1), len(sorted_pairs)))
	shards = [[] for idx in range(n_workers)]
	for idx, pair in enumerate(sorted_pairs):
		shards[idx % n_workers].append(pair)

	helper_code = (
		"import io, json, sys, contextlib\n"
		"from Cython.Compiler import Main, Options\n"
		"Options.docstrings = False\n"
		"Options.c_line_in_traceback = False\n"
		"pairs = json.loads(open(sys.argv[1], 'r', encoding='utf-8').read())\n"
		"ok = []\n"
		"errs = {}\n"
		"for py_p, c_p in pairs:\n"
		"    buf = io.StringIO()\n"
		"    try:\n"
		"        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):\n"
		"            opts = Main.CompilationOptions(\n"
		"                language_level=3,\n"
		"                output_file=c_p,\n"
		"                compiler_directives={'language_level': 3, 'embedsignature': False, 'binding': False, 'linetrace': False},\n"
		"            )\n"
		"            res = Main.compile_single(py_p, opts, '')\n"
		"        if getattr(res, 'num_errors', 1) == 0:\n"
		"            try:\n"
		"                _ct = open(c_p, 'r', encoding='utf-8').read()\n"
		"                _ct = _ct.replace('__Pyx_PyMODINIT_FUNC PyInit_', 'PyObject* PyInit_')\n"
		"                open(c_p, 'w', encoding='utf-8').write(_ct)\n"
		"            except Exception:\n"
		"                pass\n"
		"            ok.append(c_p)\n"
		"        else:\n"
		"            msg_lines = [ln.strip() for ln in buf.getvalue().splitlines() if ln.strip()]\n"
		"            errs[c_p] = msg_lines[-1] if msg_lines else 'Cython compile error'\n"
		"    except Exception as exc:\n"
		"        errs[c_p] = str(exc)\n"
		"open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps({'ok': ok, 'errs': errs}))\n"
	)

	def _run_shard(shard_idx, shard_pairs):
		m_in = work_dir / f"_cy_batch_in_{shard_idx}.json"
		m_out = work_dir / f"_cy_batch_out_{shard_idx}.json"
		m_in.write_text(json.dumps(shard_pairs), encoding="utf-8")
		subprocess.run(
			[py_exe, "-I", "-c", helper_code, str(m_in), str(m_out)],
			stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=run_env, creationflags=creationflags
		)
		if m_out.is_file():
			try:
				data = json.loads(m_out.read_text(encoding="utf-8"))
				return data.get("ok", []), data.get("errs", {})
			except Exception:
				pass
		return [], {}

	ok_all = set()
	err_all = {}
	if n_workers == 1:
		ok_list, errs = _run_shard(0, shards[0])
		ok_all.update(ok_list)
		err_all.update(errs)
	else:
		with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
			futs = [pool.submit(_run_shard, idx, shards[idx]) for idx in range(n_workers)]
			for fut in concurrent.futures.as_completed(futs):
				ok_list, errs = fut.result()
				ok_all.update(ok_list)
				err_all.update(errs)
	return ok_all, err_all


def build_g2rt_windows(project, name, data=(), arch=None, args=(), rename_file=None, out_dir=None, workers=None, error_mode=1, preserve_user_files=None):
	"""Build Windows: 1 file <name>.exe (compressed G2PZ runtime + integrity check + built-in updater)
	+ 1 file g2rt.dll (Cython + hidden exports + launcher HMAC handshake + bytecode boot + ChaCha20 vault)."""
	import marshal
	err_mode = _normalize_error_mode(error_mode)
	safe_title = str(name).replace("\\", "\\\\").replace('"', '\\"').replace("'", "\\'")
	t_start = time.time()
	entry = Path(str(project) + ".py").resolve()
	if not entry.is_file():
		raise ValueError(f"Entry script does not exist: {entry}")

	app_root = entry.parent
	slug = _make_app_slug(name)
	exe_base = rename_file if rename_file else str(name)
	if not exe_base.lower().endswith(".exe"):
		exe_base = f"{exe_base}.exe"

	win_opts = _parse_g2rt_win_flags(args)
	proc_flags = _LOW_PRIORITY_FLAGS if win_opts["low_priority"] else 0

	cc_info = _ensure_windows_compiler(arch=arch, preferred=win_opts.get("compiler", "auto"))
	cc_kind = cc_info["kind"]
	cc_exe = cc_info["cc"]
	link_exe = cc_info["link"]
	rc_exe = cc_info["rc"]
	run_env = cc_info["env"]

	py_exe = _find_real_python()
	cy_chk = subprocess.run(
		[py_exe, "-I", "-c", "import Cython; print(Cython.__version__)"],
		capture_output=True, text=True, env=run_env
	)
	if cy_chk.returncode != 0:
		print("[G2RT] Installing Cython...")
		subprocess.run([py_exe, "-I", "-m", "pip", "install", "cython"], env=run_env, check=True)
		cy_chk = subprocess.run(
			[py_exe, "-I", "-c", "import Cython; print(Cython.__version__)"],
			capture_output=True, text=True, env=run_env, check=True
		)
	cy_ver = cy_chk.stdout.strip() or "0"

	py_inc = sysconfig.get_path("include")
	py_tag = f"{sys.version_info.major}{sys.version_info.minor}"
	py_lib = Path(sys.base_prefix).resolve() / "libs" / f"python{py_tag}.lib"
	if cc_kind == "msvc" and not py_lib.is_file():
		# Fallback to GCC if Python libs/pythonXY.lib is missing on this Python install
		cc_info = _ensure_windows_compiler(arch=arch, preferred="gcc")
		cc_kind, cc_exe, link_exe, rc_exe, run_env = cc_info["kind"], cc_info["cc"], cc_info["link"], cc_info["rc"], cc_info["env"]

	work_dir = GLOBAL_CACHE_HOME / "g2rt_build" / slug
	if work_dir.exists():
		shutil.rmtree(work_dir, ignore_errors=True)
	work_dir.mkdir(parents=True, exist_ok=True)

	rt_zip_tmp = work_dir / "rt_payload.g2pz"
	py_dll, py_tag, rt_hash, rt_zip, rt_hashes = _build_g2rt_runtime_zip(
		rt_zip_tmp, app_root, arch=arch,
		extra_exclude=win_opts["exclude"],
		force_include=win_opts["include"],
		clean=win_opts["clean"],
		entry_path=entry,
		smart_libs=win_opts.get("smart_libs", True),
	)

	# Collect all project .py files: top-level AND subpackages / PEP 420 namespace packages (e.g. maps/)
	py_targets = []
	subpkg_entries = []
	seen_sub_mods = set()
	for item in sorted(app_root.iterdir()):
		if item.is_file() and item.suffix == ".py":
			low = item.name.lower()
			if low in EXCLUDE_BUILD_FILES or low.startswith(("compile", "#", "@")):
				continue
			mod_name = item.stem
			if not mod_name.isidentifier():
				continue
			py_targets.append((item, mod_name, item.name))
		elif item.is_dir() and item.name.isidentifier() and not _is_ignored_app_dir(item, ROOT) and _dir_has_py_modules(item):
			if item.name.lower() in ("res", "tests", "tools", "share"):
				continue
			for sub_py in sorted(item.rglob("*.py")):
				if "__pycache__" in sub_py.parts:
					continue
				rel = sub_py.relative_to(app_root)
				if any(p.startswith(".") for p in rel.parts):
					continue
				is_pkg = (sub_py.name == "__init__.py")
				mod_name = ".".join(rel.parts[:-1]) if is_pkg else ".".join(rel.with_suffix("").parts)
				if not mod_name or not all(p.isidentifier() for p in mod_name.split(".")):
					continue
				subpkg_entries.append((mod_name, is_pkg, rel.as_posix(), sub_py.read_bytes()))
				seen_sub_mods.add(mod_name)

	for mname in list(seen_sub_mods):
		parts = mname.split(".")
		for depth in range(1, len(parts)):
			pkg = ".".join(parts[:depth])
			if pkg not in seen_sub_mods:
				seen_sub_mods.add(pkg)
				subpkg_entries.append((pkg, True, "/".join(parts[:depth]) + "/__init__.py", b""))

	entry_mod = entry.stem
	if all(m != entry_mod for _p, m, _r in py_targets):
		py_targets.append((entry, entry_mod, entry.name))

	cpu_total = os.cpu_count() or 4
	if workers is not None and str(workers).strip().lower() not in ("", "none", "null", "auto"):
		max_workers = _resolve_worker_count(workers)
	else:
		max_workers = max(2, min(cpu_total, 8))

	# Resolve compiler optimization flags & cache tag
	opt_prof = win_opts.get("opt_profile", "fast")
	opt_ovr = win_opts.get("opt_level")
	if cc_kind == "msvc":
		if opt_ovr == "-O0" or (opt_ovr is None and opt_prof == "fast"):
			cc_opt_flags, opt_tag = ["/Od", "/GF", "/Gy"], "Od"
		elif opt_ovr == "-O1" or (opt_ovr is None and opt_prof == "balanced"):
			cc_opt_flags, opt_tag = ["/Os", "/Ob1", "/GF", "/Gy"], "OsOb1"
		else:
			cc_opt_flags, opt_tag = ["/O2", "/GF", "/Gy"], "O2"
		obj_ext = "obj"
	else:
		if opt_ovr == "-O0" or (opt_ovr is None and opt_prof == "fast"):
			cc_opt_flags, opt_tag = ["-O0", "-pipe"], "O0"
		elif opt_ovr == "-O1" or (opt_ovr is None and opt_prof == "balanced"):
			cc_opt_flags, opt_tag = ["-Og", "-pipe"], "Og"
		else:
			cc_opt_flags, opt_tag = ["-O2", "-pipe"], "O2"
		obj_ext = "o"

	cache_root = GLOBAL_CACHE_HOME / "cython_cache" / f"win_py{py_tag}"
	if win_opts["clean"] and cache_root.is_dir():
		print("[G2RT] Cleaning Cython object cache (--clean)...")
		shutil.rmtree(cache_root, ignore_errors=True)
	cache_root.mkdir(parents=True, exist_ok=True)

	def _store_cached_obj(src_obj_path, dst_cache_obj, mod_name):
		# Auto-evict stale cached objects for this module so cython_cache never bloats
		for stale_obj in list(cache_root.glob(f"{mod_name}.*.o")) + list(cache_root.glob(f"{mod_name}.*.obj")):
			if stale_obj != dst_cache_obj:
				try:
					stale_obj.unlink()
				except OSError:
					pass
		shutil.copy2(src_obj_path, dst_cache_obj)

	compiled_objs = {}
	fallback_entries = list(subpkg_entries)
	seen_short_names = set()
	to_compile = []

	for py_path, mod_name, rel_posix in py_targets:
		src_bytes = py_path.read_bytes()
		short_name = mod_name.rpartition(".")[2]
		if win_opts["no_cython"] or mod_name == entry_mod or short_name in seen_short_names or _is_pure_data_py(src_bytes):
			fallback_entries.append((mod_name, False, rel_posix, src_bytes))
			continue
		seen_short_names.add(short_name)
		src_hash = hashlib.sha256(src_bytes).hexdigest()[:20]
		cache_obj = cache_root / f"{mod_name}.{cy_ver}.{cc_kind}3.{opt_tag}.{src_hash}.{obj_ext}"
		if cache_obj.is_file():
			compiled_objs[mod_name] = cache_obj
		else:
			to_compile.append((py_path, mod_name, rel_posix, src_bytes, cache_obj))

	print(
		f"[G2RT] Step 2/5: Compiling Python modules with Cython + {cc_kind.upper()} ({opt_tag}) "
		f"({len(compiled_objs)} cached, {len(to_compile)} to compile across {max_workers} threads)..."
	)

	is_win64 = (struct.calcsize("P") == 8)
	win64_flag = ["-DMS_WIN64"] if is_win64 else []
	win64_msvc_flag = ["/DMS_WIN64"] if is_win64 else []

	if to_compile:
		# Parallel LPT Cython .py -> .c across worker shards
		batch_pairs = [(str(it[0]), str(work_dir / f"{it[1]}.c")) for it in to_compile]
		cy_ok_set, cy_err_map = _parallel_cythonize_to_c(
			py_exe, batch_pairs, work_dir, run_env, max_workers=max_workers, creationflags=proc_flags
		)
		cy_ready_items = []
		for item in to_compile:
			py_path, mod_name, rel_posix, src_bytes, cache_obj = item
			c_out = work_dir / f"{mod_name}.c"
			if str(c_out) in cy_ok_set and c_out.is_file():
				cy_ready_items.append(item)
			else:
				reason = cy_err_map.get(str(c_out), "Cython transpilation failed")
				print(f"[G2RT]   Warning: Cython skipped '{mod_name}' -> encrypted vault ({reason})")
				if win_opts.get("strict_cython"):
					raise RuntimeError(f"Strict Cython mode failed on '{mod_name}': {reason}")
				fallback_entries.append((mod_name, False, rel_posix, src_bytes))

		if cy_ready_items:
			if cc_kind == "msvc":
				# Single batched MSVC cl.exe /MP invocation compiles all dirty .c files in parallel!
				obj_dir = work_dir / "_objs"
				obj_dir.mkdir(parents=True, exist_ok=True)
				c_paths = [str(work_dir / f"{it[1]}.c") for it in cy_ready_items]
				mp_flag = f"/MP{max_workers}" if len(c_paths) > 1 else "/MP1"
				batch_cmd = [
					cc_exe, "/nologo", "/c", "/MD", "/W0", *cc_opt_flags, mp_flag,
					*win64_msvc_flag, "/DCYTHON_PEP489_MULTI_PHASE_INIT=0", "/DPy_EXPORTED_SYMBOL=",
					f"/I{py_inc}", f"/Fo:{obj_dir}\\", *c_paths
				]
				r_bat = subprocess.run(batch_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=run_env, creationflags=proc_flags)
				need_retry = []
				for item in cy_ready_items:
					py_path, mod_name, rel_posix, src_bytes, cache_obj = item
					o_out = obj_dir / f"{mod_name}.obj"
					if r_bat.returncode == 0 and o_out.is_file():
						_store_cached_obj(o_out, cache_obj, mod_name)
						compiled_objs[mod_name] = cache_obj
					else:
						need_retry.append(item)
				# If batch had an error on one file, compile remaining individually so valid modules still succeed
				if need_retry:
					def _cl_one(item):
						py_path, mod_name, rel_posix, src_bytes, cache_obj = item
						c_out = work_dir / f"{mod_name}.c"
						o_out = obj_dir / f"{mod_name}.obj"
						cmd = [
							cc_exe, "/nologo", "/c", "/MD", "/W0", *cc_opt_flags,
							*win64_msvc_flag, "/DCYTHON_PEP489_MULTI_PHASE_INIT=0", "/DPy_EXPORTED_SYMBOL=",
							f"/I{py_inc}", str(c_out), f"/Fo:{o_out}"
						]
						r1 = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=run_env, creationflags=proc_flags)
						if r1.returncode != 0 or not o_out.is_file():
							return item, None
						_store_cached_obj(o_out, cache_obj, mod_name)
						return item, cache_obj

					with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
						for item, obj_p in pool.map(_cl_one, need_retry):
							py_path, mod_name, rel_posix, src_bytes, _co = item
							if obj_p is not None:
								compiled_objs[mod_name] = obj_p
							else:
								print(f"[G2RT]   Warning: MSVC failed '{mod_name}' -> encrypted vault")
								if win_opts.get("strict_cython"):
									raise RuntimeError(f"Strict Cython mode: MSVC compile failed on '{mod_name}'")
								fallback_entries.append((mod_name, False, rel_posix, src_bytes))
				print(f"[G2RT]   Compiled {len(cy_ready_items)} module(s) with MSVC ({opt_tag}, /MP{max_workers}).")
			else:
				def _cc_one_obj(item):
					py_path, mod_name, rel_posix, src_bytes, cache_obj = item
					c_out = work_dir / f"{mod_name}.c"
					o_out = work_dir / f"{mod_name}.o"
					cc_cmd = [
						cc_exe, "-c", *cc_opt_flags, *win64_flag, "-DCYTHON_PEP489_MULTI_PHASE_INIT=0", "-DPy_EXPORTED_SYMBOL=",
						f"-I{py_inc}", str(c_out), "-o", str(o_out)
					]
					r2 = subprocess.run(cc_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=run_env, creationflags=proc_flags)
					if r2.returncode != 0 or not o_out.is_file():
						return item, None
					_store_cached_obj(o_out, cache_obj, mod_name)
					return item, cache_obj

				done_cnt = 0
				total_cnt = len(cy_ready_items)
				with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
					futures = [pool.submit(_cc_one_obj, it) for it in cy_ready_items]
					for fut in concurrent.futures.as_completed(futures):
						item, obj_path = fut.result()
						py_path, mod_name, rel_posix, src_bytes, _co = item
						done_cnt += 1
						if obj_path is not None:
							compiled_objs[mod_name] = obj_path
							status = "OK"
						else:
							if win_opts.get("strict_cython"):
								raise RuntimeError(f"Strict Cython mode: GCC compile failed on '{mod_name}'")
							fallback_entries.append((mod_name, False, rel_posix, src_bytes))
							status = "vault"
						if done_cnt == total_cnt or done_cnt % 5 == 0 or total_cnt <= 10:
							print(f"[G2RT]   Progress: {done_cnt}/{total_cnt} modules compiled (latest: {mod_name} -> {status})")

	# Compile fallback entries into optimized bytecode (marshal, optimize=2) — zero plaintext .py source in vault!
	pkg_buf = bytearray()
	pkg_buf.extend(struct.pack("<I", len(fallback_entries)))
	for mod_name, is_pkg, rel_posix, src_bytes in fallback_entries:
		nb = mod_name.encode("utf-8")
		rb = rel_posix.encode("utf-8")
		fmt_code = 0
		payload_bytes = src_bytes
		try:
			code_obj = compile(src_bytes, f"<{mod_name}>", "exec", dont_inherit=True, optimize=2)
			payload_bytes = marshal.dumps(code_obj)
			fmt_code = 1
		except Exception:
			fmt_code = 0
			payload_bytes = src_bytes
		pkg_buf.extend(struct.pack("<H", len(nb)))
		pkg_buf.extend(nb)
		pkg_buf.append((1 if is_pkg else 0) | (fmt_code << 1))
		pkg_buf.extend(struct.pack("<H", len(rb)))
		pkg_buf.extend(rb)
		pkg_buf.extend(struct.pack("<I", len(payload_bytes)))
		pkg_buf.extend(payload_bytes)
	pkg_comp = zlib.compress(bytes(pkg_buf), 6)

	# Persistent per-project signing_key (shared between launcher & g2rt.dll for G2SG + launch HMAC handshake)
	signing_key = _get_or_create_g2rt_signing_key(slug)

	# Derive ChaCha20 vault key from scattered seeds + signing_key (no adjacent static KA/KB pair!)
	v_seed_a = os.urandom(16)
	v_seed_b = os.urandom(16)
	v_key = hashlib.sha256(v_seed_a + signing_key + v_seed_b).digest()
	v_nonce = os.urandom(12)
	boot_nonce = os.urandom(12)
	v_enc = _chacha20_xor(v_key, v_nonce, pkg_comp, counter=1)

	def _scatter_key32(raw32):
		s1 = os.urandom(32)
		s2 = os.urandom(32)
		s3 = bytes(raw32[idx] ^ s1[idx] ^ s2[idx] ^ ((idx * 73 + 19) & 0xFF) for idx in range(32))
		return s1, s2, s3

	sk_c1, sk_c2, sk_c3 = _scatter_key32(signing_key)
	sk_l1, sk_l2, sk_l3 = _scatter_key32(signing_key)

	boot_py_src = f"""import os, sys, site, struct, zlib, marshal, runpy, traceback, ctypes, importlib.machinery, _g2rt_internal
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')
sys.frozen = True
_app_dir = os.path.dirname(os.path.abspath(sys.executable))
_rt_dir = sys.prefix
_sp_dir = os.path.join(_rt_dir, 'site-packages')
if os.path.isdir(_sp_dir):
    try:
        site.addsitedir(_sp_dir)
    except Exception:
        pass
_dll_dirs = []
for _base_d in (_rt_dir, os.path.join(_rt_dir, 'DLLs'), _app_dir, os.path.join(_app_dir, 'lib'), os.path.join(_app_dir, 'lib', 'x64'), os.path.join(_app_dir, 'lib', 'x86')):
    if os.path.isdir(_base_d):
        _dll_dirs.append(_base_d)
_dll_manifest = os.path.join(_rt_dir, '_g2rt_dll_dirs.txt')
if os.path.isfile(_dll_manifest):
    try:
        with open(_dll_manifest, 'r', encoding='utf-8') as _dmf:
            for _ln in _dmf:
                _rel = _ln.strip()
                if not _rel:
                    continue
                _p1 = os.path.join(_sp_dir, _rel)
                if os.path.isdir(_p1):
                    _dll_dirs.append(_p1)
                    if _rel.lower().endswith(('_system32', '.libs')) and _p1 not in sys.path:
                        sys.path.append(_p1)
    except Exception:
        pass
elif os.path.isdir(_sp_dir):
    try:
        for _e1 in os.scandir(_sp_dir):
            if not _e1.is_dir():
                continue
            _p1 = _e1.path
            _n1 = _e1.name.lower()
            _has_dll = False
            try:
                for _e2 in os.scandir(_p1):
                    if _e2.is_file() and _e2.name.lower().endswith('.dll'):
                        _has_dll = True
                        break
            except Exception:
                pass
            if _has_dll or _n1.endswith(('.libs', '_system32')):
                _dll_dirs.append(_p1)
            if _n1.endswith(('_system32', '.libs')) and _p1 not in sys.path:
                sys.path.append(_p1)
    except Exception:
        pass
_path_parts = []
for _dd in dict.fromkeys(_dll_dirs):
    try:
        os.add_dll_directory(_dd)
    except Exception:
        pass
    _path_parts.append(_dd)
if _path_parts:
    os.environ['PATH'] = os.pathsep.join(_path_parts) + os.pathsep + os.environ.get('PATH', '')
try:
    os.chdir(_app_dir)
except Exception:
    pass
_raw_v = _g2rt_internal.pop_vault()
sys.modules.pop('_g2rt_internal', None)
del _g2rt_internal
_plain = zlib.decompress(_raw_v) if _raw_v else b'\\x00\\x00\\x00\\x00'
del _raw_v
_off = 0
(_cnt,) = struct.unpack_from('<I', _plain, _off); _off += 4
_mods = {{}}
for _idx in range(_cnt):
    (_nl,) = struct.unpack_from('<H', _plain, _off); _off += 2
    _mn = _plain[_off:_off+_nl].decode('utf-8'); _off += _nl
    _fl = _plain[_off]; _off += 1
    _ip = bool(_fl & 1)
    _is_bc = bool(_fl & 2)
    (_rl,) = struct.unpack_from('<H', _plain, _off); _off += 2
    _rp = _plain[_off:_off+_rl].decode('utf-8'); _off += _rl
    (_sl,) = struct.unpack_from('<I', _plain, _off); _off += 4
    _sb = _plain[_off:_off+_sl]; _off += _sl
    _mods[_mn] = (_ip, _is_bc, _rp, _sb)
del _plain
class _G2Loader:
    def __init__(self, fn, ip, is_bc, rp, sb):
        self.fn, self.ip, self.is_bc, self.rp, self.sb = fn, ip, is_bc, rp, sb
    def create_module(self, spec): return None
    def get_code(self, fn):
        if self.is_bc:
            return marshal.loads(self.sb)
        return compile(self.sb, f'<{{self.fn}}>', 'exec')
    def is_package(self, fn): return self.ip
    def exec_module(self, m):
        m.__file__ = os.path.join(_app_dir, self.rp)
        if self.ip:
            m.__path__ = [os.path.dirname(m.__file__)]
            m.__package__ = self.fn
        else:
            m.__package__ = self.fn.rpartition('.')[0]
        exec(self.get_code(self.fn), m.__dict__)
class _G2Finder:
    def find_spec(self, fn, path=None, target=None):
        e = _mods.get(fn)
        if not e: return None
        spec = importlib.machinery.ModuleSpec(fn, _G2Loader(fn, *e), is_package=e[0])
        if e[0]:
            spec.submodule_search_locations = [os.path.dirname(os.path.join(_app_dir, e[2]))]
        return spec
sys.meta_path.insert(0, _G2Finder())
import threading, faulthandler
_g2_em = {err_mode}
_g2_seen = set()
_g2_lock = threading.Lock()
def _g2_report(_tb):
    if _g2_em == 2: return
    _sig = str(_tb).strip()
    with _g2_lock:
        if _sig in _g2_seen: return
        _g2_seen.add(_sig)
    try:
        with open(os.path.join(_app_dir, 'error.log'), 'w', encoding='utf-8', errors='replace') as _ef:
            _ef.write(_tb + '\\n')
    except Exception:
        pass
    try:
        sys.stderr.write(_tb + '\\n')
        sys.stderr.flush()
    except Exception:
        pass
    try:
        ctypes.windll.kernel32.OutputDebugStringW('[PyAudioGaming ERROR]\\n' + _tb)
    except Exception:
        pass
    if _g2_em == 1:
        try:
            ctypes.windll.user32.MessageBoxW(0, _tb, '{safe_title} - Error', 0x10)
        except Exception:
            pass
if _g2_em != 2:
    try:
        _g2_fh = open(os.path.join(_app_dir, 'pyag_crash.log'), 'a+', encoding='utf-8', errors='replace')
        faulthandler.enable(file=_g2_fh, all_threads=True)
    except Exception:
        pass
def _g2_sys_hook(_et, _ev, _etb):
    if issubclass(_et, (SystemExit, KeyboardInterrupt)): return
    _g2_report(''.join(traceback.format_exception(_et, _ev, _etb)))
def _g2_thr_hook(_a):
    if issubclass(_a.exc_type, (SystemExit, KeyboardInterrupt)): return
    _tn = getattr(_a.thread, 'name', 'Thread')
    _g2_report(f'[Thread: {{_tn}}]\\n' + ''.join(traceback.format_exception(_a.exc_type, _a.exc_value, _a.exc_traceback)))
sys.excepthook = _g2_sys_hook
if hasattr(threading, 'excepthook'):
    threading.excepthook = _g2_thr_hook
try:
    runpy.run_module('{entry_mod}', run_name='__main__', alter_sys=True)
except SystemExit:
    pass
except Exception:
    _g2_report(traceback.format_exc())
    sys.exit(1)
"""
	# Precompile bootstrap to optimize=2 marshaled bytecode before ChaCha20 encryption (zero plaintext Python boot!)
	boot_code_bytes = marshal.dumps(compile(boot_py_src, "<g2rt>", "exec", dont_inherit=True, optimize=2))
	boot_enc = _chacha20_xor(v_key, boot_nonce, boot_code_bytes, counter=1)

	# Embed encrypted vault & encrypted bytecode boot as PE RCDATA resources (works identically on MSVC rc.exe & MinGW windres.exe!)
	vault_bin_path = work_dir / "_g2rt_vault.bin"
	boot_bin_path = work_dir / "_g2rt_boot.bin"
	vault_bin_path.write_bytes(v_enc)
	boot_bin_path.write_bytes(boot_enc)
	blobs_rc_path = work_dir / "_g2rt_blobs.rc"
	blobs_rc_path.write_text(
		f'101 RCDATA "{vault_bin_path.resolve().as_posix()}"\n'
		f'102 RCDATA "{boot_bin_path.resolve().as_posix()}"\n',
		encoding="utf-8",
	)
	if cc_kind == "msvc":
		blobs_res_path = work_dir / "_g2rt_blobs.res"
		r_blobs = subprocess.run(
			[rc_exe, "/nologo", f"/fo{blobs_res_path}", str(blobs_rc_path)],
			capture_output=True, text=True, env=run_env
		)
	else:
		blobs_res_path = work_dir / "_g2rt_blobs.res.o"
		r_blobs = subprocess.run(
			[rc_exe, str(blobs_rc_path), "-O", "coff", "-o", str(blobs_res_path)],
			capture_output=True, text=True, env=run_env
		)
	if r_blobs.returncode != 0 or not blobs_res_path.is_file():
		raise RuntimeError(f"G2RT resource blob compile failed:\n{r_blobs.stderr or r_blobs.stdout}")

	extern_decls = "\n".join(f"extern PyObject* PyInit_{m}(void);" for m in sorted(compiled_objs))
	inittab_rows = "\n".join(f'    {{"{m}", PyInit_{m}}},' for m in sorted(compiled_objs))

	def _c_byte_array(data_bytes):
		return ", ".join(str(b) for b in data_bytes) if data_bytes else "0"

	core_c = f"""#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <marshal.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <windows.h>

{extern_decls}

static HMODULE g_hSelf = NULL;

BOOL WINAPI DllMain(HINSTANCE hinstDLL, DWORD fdwReason, LPVOID lpReserved) {{
    (void)lpReserved;
    if (fdwReason == DLL_PROCESS_ATTACH) {{
        g_hSelf = hinstDLL;
        DisableThreadLibraryCalls(hinstDLL);
    }}
    return TRUE;
}}

static const uint8_t G2_SK1[32] = {{{_c_byte_array(sk_c1)}}};

static struct _inittab g2rt_inittab[] = {{
{inittab_rows}
    {{NULL, NULL}}
}};

/* Compact self-contained SHA-256 + HMAC-SHA256 */
typedef struct {{
    uint32_t state[8];
    uint64_t bitlen;
    uint8_t data[64];
    size_t datalen;
}} G2CSha;

static const uint32_t G2C_K[64] = {{
    0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
    0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
    0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
    0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
    0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
    0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
    0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
    0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
}};
static inline uint32_t c_rotr32(uint32_t x, int n) {{ return (x >> n) | (x << (32 - n)); }}
static void c_sha_tx(G2CSha *ctx, const uint8_t d[64]) {{
    uint32_t m[64];
    for (int i = 0; i < 16; ++i)
        m[i] = ((uint32_t)d[i*4]<<24)|((uint32_t)d[i*4+1]<<16)|((uint32_t)d[i*4+2]<<8)|((uint32_t)d[i*4+3]);
    for (int i = 16; i < 64; ++i) {{
        uint32_t s0 = c_rotr32(m[i-15],7)^c_rotr32(m[i-15],18)^(m[i-15]>>3);
        uint32_t s1 = c_rotr32(m[i-2],17)^c_rotr32(m[i-2],19)^(m[i-2]>>10);
        m[i] = m[i-16] + s0 + m[i-7] + s1;
    }}
    uint32_t a=ctx->state[0],b=ctx->state[1],c=ctx->state[2],d0=ctx->state[3],e=ctx->state[4],f=ctx->state[5],g=ctx->state[6],h=ctx->state[7];
    for (int i = 0; i < 64; ++i) {{
        uint32_t S1 = c_rotr32(e,6)^c_rotr32(e,11)^c_rotr32(e,25);
        uint32_t ch = (e&f)^((~e)&g);
        uint32_t t1 = h + S1 + ch + G2C_K[i] + m[i];
        uint32_t S0 = c_rotr32(a,2)^c_rotr32(a,13)^c_rotr32(a,22);
        uint32_t maj = (a&b)^(a&c)^(b&c);
        uint32_t t2 = S0 + maj;
        h=g; g=f; f=e; e=d0+t1; d0=c; c=b; b=a; a=t1+t2;
    }}
    ctx->state[0]+=a; ctx->state[1]+=b; ctx->state[2]+=c; ctx->state[3]+=d0;
    ctx->state[4]+=e; ctx->state[5]+=f; ctx->state[6]+=g; ctx->state[7]+=h;
}}
static void c_sha_init(G2CSha *ctx) {{
    ctx->datalen = 0; ctx->bitlen = 0;
    ctx->state[0]=0x6a09e667u; ctx->state[1]=0xbb67ae85u; ctx->state[2]=0x3c6ef372u; ctx->state[3]=0xa54ff53au;
    ctx->state[4]=0x510e527fu; ctx->state[5]=0x9b05688cu; ctx->state[6]=0x1f83d9abu; ctx->state[7]=0x5be0cd19u;
}}
static void c_sha_upd(G2CSha *ctx, const uint8_t *data, size_t len) {{
    for (size_t i = 0; i < len; ++i) {{
        ctx->data[ctx->datalen++] = data[i];
        if (ctx->datalen == 64) {{ c_sha_tx(ctx, ctx->data); ctx->bitlen += 512; ctx->datalen = 0; }}
    }}
}}
static void c_sha_fin(G2CSha *ctx, uint8_t out[32]) {{
    size_t i = ctx->datalen;
    ctx->data[i++] = 0x80;
    if (i > 56) {{ while (i < 64) ctx->data[i++] = 0; c_sha_tx(ctx, ctx->data); i = 0; }}
    while (i < 56) ctx->data[i++] = 0;
    ctx->bitlen += (uint64_t)ctx->datalen * 8u;
    for (int j = 7; j >= 0; --j) ctx->data[56 + (7 - j)] = (uint8_t)(ctx->bitlen >> (j * 8));
    c_sha_tx(ctx, ctx->data);
    for (int j = 0; j < 8; ++j) {{
        out[j*4]=(uint8_t)(ctx->state[j]>>24); out[j*4+1]=(uint8_t)(ctx->state[j]>>16);
        out[j*4+2]=(uint8_t)(ctx->state[j]>>8); out[j*4+3]=(uint8_t)(ctx->state[j]);
    }}
}}
static void c_hmac_sha256(const uint8_t key[32], const uint8_t *msg, size_t len, uint8_t out[32]) {{
    uint8_t ipad[64], opad[64], inner[32];
    for (int i = 0; i < 64; ++i) {{
        uint8_t kb = (i < 32) ? key[i] : 0;
        ipad[i] = (uint8_t)(kb ^ 0x36u);
        opad[i] = (uint8_t)(kb ^ 0x5cu);
    }}
    G2CSha ctx;
    c_sha_init(&ctx); c_sha_upd(&ctx, ipad, 64); c_sha_upd(&ctx, msg, len); c_sha_fin(&ctx, inner);
    c_sha_init(&ctx); c_sha_upd(&ctx, opad, 64); c_sha_upd(&ctx, inner, 32); c_sha_fin(&ctx, out);
    SecureZeroMemory(ipad, 64); SecureZeroMemory(opad, 64); SecureZeroMemory(inner, 32);
}}

static const uint8_t G2_SK2[32] = {{{_c_byte_array(sk_c2)}}};
static const uint8_t G2_SA[16] = {{{_c_byte_array(v_seed_a)}}};

static inline uint32_t rotl32(uint32_t v, int c) {{ return (v << c) | (v >> (32 - c)); }}
static inline uint32_t load32(const uint8_t *p) {{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}}
static inline void store32(uint8_t *p, uint32_t v) {{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}}
static void qr(uint32_t *x, int a, int b, int c, int d) {{
    x[a] += x[b]; x[d] = rotl32(x[d] ^ x[a], 16);
    x[c] += x[d]; x[b] = rotl32(x[b] ^ x[c], 12);
    x[a] += x[b]; x[d] = rotl32(x[d] ^ x[a], 8);
    x[c] += x[d]; x[b] = rotl32(x[b] ^ x[c], 7);
}}

static const uint8_t G2RT_NONCE[12] = {{{_c_byte_array(v_nonce)}}};
static const uint8_t G2RT_BOOT_NONCE[12] = {{{_c_byte_array(boot_nonce)}}};
static const uint8_t G2_SB[16] = {{{_c_byte_array(v_seed_b)}}};
static const uint8_t G2_SK3[32] = {{{_c_byte_array(sk_c3)}}};
static int g2rt_vault_consumed = 0;

static void g2_reconstruct_sk(uint8_t sk[32]) {{
    for (int i = 0; i < 32; ++i) {{
        sk[i] = (uint8_t)(G2_SK1[i] ^ G2_SK2[i] ^ G2_SK3[i] ^ ((i * 73 + 19) & 0xFF));
    }}
}}

static void g2_derive_vkey(uint8_t vkey[32]) {{
    uint8_t sk[32];
    g2_reconstruct_sk(sk);
    G2CSha ctx;
    c_sha_init(&ctx);
    c_sha_upd(&ctx, G2_SA, 16);
    c_sha_upd(&ctx, sk, 32);
    c_sha_upd(&ctx, G2_SB, 16);
    c_sha_fin(&ctx, vkey);
    SecureZeroMemory(sk, 32);
}}

static int g2rt_chacha_xor(const uint8_t *nonce12, uint8_t *buf, size_t len) {{
    if (!nonce12 || !buf) return -1;
    uint8_t key[32];
    g2_derive_vkey(key);
    uint32_t st[16];
    st[0] = 0x61707865u; st[1] = 0x3320646eu; st[2] = 0x79622d32u; st[3] = 0x6b206574u;
    for (int i = 0; i < 8; i++) st[4 + i] = load32(key + i * 4);
    st[12] = 1u;
    st[13] = load32(nonce12);
    st[14] = load32(nonce12 + 4);
    st[15] = load32(nonce12 + 8);
    size_t pos = 0;
    while (pos < len) {{
        uint32_t x[16];
        for (int i = 0; i < 16; i++) x[i] = st[i];
        for (int r = 0; r < 10; r++) {{
            qr(x, 0, 4, 8, 12); qr(x, 1, 5, 9, 13); qr(x, 2, 6, 10, 14); qr(x, 3, 7, 11, 15);
            qr(x, 0, 5, 10, 15); qr(x, 1, 6, 11, 12); qr(x, 2, 7, 8, 13); qr(x, 3, 4, 9, 14);
        }}
        uint8_t ks[64];
        for (int i = 0; i < 16; i++) store32(ks + i * 4, x[i] + st[i]);
        size_t chunk = (len - pos < 64) ? (len - pos) : 64;
        for (size_t i = 0; i < chunk; i++) buf[pos + i] ^= ks[i];
        pos += chunk;
        st[12]++;
    }}
    SecureZeroMemory(key, sizeof(key));
    return 0;
}}

static const uint8_t* g2_load_rcdata(int res_id, size_t *out_len) {{
    *out_len = 0;
    if (!g_hSelf) return NULL;
    HRSRC hr = FindResourceW(g_hSelf, MAKEINTRESOURCEW(res_id), MAKEINTRESOURCEW(10));
    if (!hr) return NULL;
    DWORD sz = SizeofResource(g_hSelf, hr);
    HGLOBAL hg = LoadResource(g_hSelf, hr);
    if (!hg) return NULL;
    const uint8_t *ptr = (const uint8_t*)LockResource(hg);
    if (!ptr) return NULL;
    *out_len = (size_t)sz;
    return ptr;
}}

static PyObject* g2rt_pop_vault(PyObject *self, PyObject *args) {{
    (void)self; (void)args;
    if (g2rt_vault_consumed) {{
        Py_RETURN_NONE;
    }}
    g2rt_vault_consumed = 1;
    size_t n = 0;
    const uint8_t *vptr = g2_load_rcdata(101, &n);
    uint8_t *tmp = (uint8_t*)malloc(n ? n : 1);
    if (!tmp) return PyErr_NoMemory();
    if (n > 0 && vptr) {{
        memcpy(tmp, vptr, n);
        g2rt_chacha_xor(G2RT_NONCE, tmp, n);
    }}
    PyObject *res = PyBytes_FromStringAndSize((const char*)tmp, (Py_ssize_t)n);
    SecureZeroMemory(tmp, n ? n : 1);
    free(tmp);
    return res;
}}

static PyMethodDef g2rt_internal_methods[] = {{
    {{"pop_vault", g2rt_pop_vault, METH_NOARGS, NULL}},
    {{NULL, NULL, 0, NULL}}
}};

static struct PyModuleDef g2rt_internal_def = {{
    PyModuleDef_HEAD_INIT, "_g2rt_internal", NULL, -1, g2rt_internal_methods
}};

static PyObject* PyInit__g2rt_internal(void) {{
    return PyModule_Create(&g2rt_internal_def);
}}

static struct _inittab g2rt_sys_inittab[] = {{
    {{"_g2rt_internal", PyInit__g2rt_internal}},
    {{NULL, NULL}}
}};

__declspec(dllexport)
int g2rt_run(const wchar_t *exe_path, const wchar_t *app_dir, const wchar_t *rt_dir, int argc, wchar_t **argv, const uint8_t *nonce16, const uint8_t *token32) {{
    /* 1. Verify per-launch HMAC-SHA256 handshake from authentic launcher */
    if (!nonce16 || !token32 || !rt_dir || !rt_dir[0]) return 7;
    uint8_t sk[32], msg[20], expected[32];
    g2_reconstruct_sk(sk);
    memcpy(msg, nonce16, 16);
    uint32_t pid = (uint32_t)GetCurrentProcessId();
    store32(msg + 16, pid);
    c_hmac_sha256(sk, msg, 20, expected);
    SecureZeroMemory(sk, 32);
    uint8_t diff = 0;
    for (int i = 0; i < 32; ++i) diff |= (uint8_t)(expected[i] ^ token32[i]);
    SecureZeroMemory(expected, 32);
    if (diff != 0) return 7;

    /* 2. Verify loaded pythonXY.dll actually resides inside verified rt_dir */
    HMODULE hPyMod = GetModuleHandleW(L"python{py_tag}.dll");
    if (hPyMod) {{
        wchar_t loaded_py[1024];
        DWORD nlen = GetModuleFileNameW(hPyMod, loaded_py, 1024);
        size_t rt_len = wcslen(rt_dir);
        if (nlen == 0 || nlen <= rt_len || _wcsnicmp(loaded_py, rt_dir, rt_len) != 0) {{
            return 8;
        }}
    }}

    PyImport_ExtendInittab(g2rt_sys_inittab);
    PyImport_ExtendInittab(g2rt_inittab);

    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.parse_argv = 0;
    config.write_bytecode = 0;
    config.optimization_level = 2;
    config.site_import = 0;
    config.module_search_paths_set = 1;
    if (exe_path && exe_path[0]) {{
        PyConfig_SetString(&config, &config.executable, exe_path);
    }}
    if (rt_dir && rt_dir[0]) {{
        PyConfig_SetString(&config, &config.home, rt_dir);
    }}

    wchar_t pbuf[4096];
    swprintf(pbuf, 4096, L"%ls\\\\python{py_tag}.zip", rt_dir);
    PyWideStringList_Append(&config.module_search_paths, pbuf);
    swprintf(pbuf, 4096, L"%ls\\\\DLLs", rt_dir);
    PyWideStringList_Append(&config.module_search_paths, pbuf);
    swprintf(pbuf, 4096, L"%ls\\\\site-packages", rt_dir);
    PyWideStringList_Append(&config.module_search_paths, pbuf);
    PyWideStringList_Append(&config.module_search_paths, rt_dir);
    PyWideStringList_Append(&config.module_search_paths, app_dir);
    if (argc > 0 && argv) {{
        PyConfig_SetArgv(&config, argc, argv);
    }}

    PyStatus status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {{
        MessageBoxW(NULL, L"Failed to initialize embedded Python runtime.", L"{safe_title}", MB_ICONERROR);
        return 1;
    }}

    /* 3. Decrypt & execute precompiled bytecode bootstrap (zero plaintext Python, zero PyRun_SimpleString) */
    size_t blen = 0;
    const uint8_t *bptr = g2_load_rcdata(102, &blen);
    if (!bptr || blen == 0) {{
        Py_FinalizeEx();
        return 2;
    }}
    uint8_t *boot_buf = (uint8_t*)malloc(blen);
    if (!boot_buf) {{
        Py_FinalizeEx();
        return 2;
    }}
    memcpy(boot_buf, bptr, blen);
    g2rt_chacha_xor(G2RT_BOOT_NONCE, boot_buf, blen);

    PyObject *co = PyMarshal_ReadObjectFromString((const char*)boot_buf, (Py_ssize_t)blen);
    SecureZeroMemory(boot_buf, blen);
    free(boot_buf);

    int rc = 0;
    if (!co) {{
        PyErr_Clear();
        rc = 3;
    }} else {{
        PyObject *main_mod = PyImport_AddModule("__main__");
        PyObject *main_dict = main_mod ? PyModule_GetDict(main_mod) : NULL;
        if (main_dict) {{
            PyObject *res = PyEval_EvalCode(co, main_dict, main_dict);
            if (!res) {{
                if (PyErr_ExceptionMatches(PyExc_SystemExit)) {{
                    PyErr_Clear();
                    rc = 0;
                }} else {{
                    PyErr_Print();
                    rc = 1;
                }}
            }} else {{
                Py_DECREF(res);
            }}
        }} else {{
            rc = 3;
        }}
        Py_DECREF(co);
    }}
    Py_FinalizeEx();
    return rc;
}}
"""
	core_c_path = work_dir / "_g2rt_core.c"
	core_c_path.write_text(core_c, encoding="utf-8")

	def_path = work_dir / "_g2rt.def"
	def_path.write_text("EXPORTS\n    g2rt_run\n", encoding="utf-8")

	target_dist = Path(out_dir) if out_dir else (app_root / "dist" / str(name))
	target_dist.mkdir(parents=True, exist_ok=True)
	g2rt_dll_path = target_dist / "g2rt.dll"

	print(f"[G2RT] Step 3/5: Building hardened core module ({g2rt_dll_path.name})...")
	if cc_kind == "msvc":
		core_o_path = work_dir / "_g2rt_core.obj"
		r_core = subprocess.run(
			[cc_exe, "/nologo", "/c", "/MD", "/O2", "/W0", *win64_msvc_flag, f"/I{py_inc}", str(core_c_path), f"/Fo:{core_o_path}"],
			capture_output=True, text=True, env=run_env
		)
		if r_core.returncode != 0 or not core_o_path.is_file():
			raise RuntimeError(f"G2RT core compile failed:\n{r_core.stderr or r_core.stdout}")
		link_cmd = [
			link_exe, "/nologo", "/DLL", "/OPT:REF", "/OPT:ICF", "/DEBUG:NONE",
			f"/DEF:{def_path}", f"/OUT:{g2rt_dll_path}",
			str(core_o_path),
			str(blobs_res_path),
			*[str(compiled_objs[m]) for m in sorted(compiled_objs)],
			str(py_lib),
			"user32.lib", "kernel32.lib",
		]
	else:
		core_o_path = work_dir / "_g2rt_core.o"
		r_core = subprocess.run(
			[cc_exe, "-c", "-O2", "-pipe", *win64_flag, f"-I{py_inc}", str(core_c_path), "-o", str(core_o_path)],
			capture_output=True, text=True, env=run_env
		)
		if r_core.returncode != 0 or not core_o_path.is_file():
			raise RuntimeError(f"G2RT core compile failed:\n{r_core.stderr}")
		link_cmd = [
			cc_exe, "-shared", "-O2", "-s", "-static-libgcc", "-Wl,--exclude-all-symbols",
			str(core_o_path),
			str(blobs_res_path),
			*[str(compiled_objs[m]) for m in sorted(compiled_objs)],
			str(def_path),
			str(py_dll),
			"-luser32",
			"-o", str(g2rt_dll_path)
		]

	r_link = subprocess.run(link_cmd, capture_output=True, text=True, env=run_env)
	if r_link.returncode != 0 or not g2rt_dll_path.is_file():
		raise RuntimeError(f"G2RT DLL link failed:\n{r_link.stderr or r_link.stdout}")

	# Clean up MSVC linker sidecar .lib/.exp from dist/ (not needed at runtime)
	for sidecar in (target_dist / "g2rt.lib", target_dist / "g2rt.exp"):
		try:
			if sidecar.exists():
				sidecar.unlink()
		except OSError:
			pass

	# Sign g2rt.dll with RFC 2104 HMAC-SHA256 using persistent per-project key
	_sign_g2rt_dll(g2rt_dll_path, signing_key)

	# Lightweight C launcher (< 120 KB) with:
	# 1. Built-in --apply-update / --wait-pid / --pending-dir / --cleanup-old (BEFORE loading any DLL!)
	# 2. Compressed G2PZ multi-threaded extraction via Windows native ntdll!RtlDecompressBufferEx/RtlDecompressBuffer
	# 3. SHA-256 integrity verification of pythonXY.dll & pythonXY.zip in %LOCALAPPDATA%\G2RT\ (auto-heals if tampered!)
	# 4. RFC 2104 HMAC-SHA256 verification of g2rt.dll + auto-rollback from g2rt.dll.bak + per-launch handshake token
	launcher_c = f"""#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

typedef int (*g2rt_run_fn)(const wchar_t*, const wchar_t*, const wchar_t*, int, wchar_t**, const uint8_t*, const uint8_t*);
typedef LONG (NTAPI *RtlGetCompWS_fn)(USHORT, PULONG, PULONG);
typedef LONG (NTAPI *RtlDecompBuf_fn)(USHORT, PUCHAR, ULONG, PUCHAR, ULONG, PULONG);
typedef LONG (NTAPI *RtlDecompBufEx_fn)(USHORT, PUCHAR, ULONG, PUCHAR, ULONG, PULONG, PVOID);

static const uint8_t G2SG_S1[32] = {{{_c_byte_array(sk_l1)}}};
static const uint8_t G2_PYDLL_SHA[32] = {{{_c_byte_array(rt_hashes['pydll_sha'])}}};
static const uint8_t G2_PYZIP_SHA[32] = {{{_c_byte_array(rt_hashes['pyzip_sha'])}}};

/* --- Compact self-contained SHA-256 + HMAC-SHA256 (zero external DLL dependencies) --- */
typedef struct {{
    uint32_t state[8];
    uint64_t bitlen;
    uint8_t data[64];
    size_t datalen;
}} G2Sha256;

static const uint32_t SHA256_K[64] = {{
    0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
    0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
    0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
    0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
    0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
    0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
    0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
    0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
}};
static inline uint32_t s256_rotr(uint32_t x, uint32_t n) {{ return (x >> n) | (x << (32 - n)); }}
static void s256_transform(G2Sha256 *ctx, const uint8_t d[64]) {{
    uint32_t m[64];
    for (int i = 0; i < 16; ++i)
        m[i] = ((uint32_t)d[i*4]<<24)|((uint32_t)d[i*4+1]<<16)|((uint32_t)d[i*4+2]<<8)|((uint32_t)d[i*4+3]);
    for (int i = 16; i < 64; ++i) {{
        uint32_t s0 = s256_rotr(m[i-15],7)^s256_rotr(m[i-15],18)^(m[i-15]>>3);
        uint32_t s1 = s256_rotr(m[i-2],17)^s256_rotr(m[i-2],19)^(m[i-2]>>10);
        m[i] = m[i-16] + s0 + m[i-7] + s1;
    }}
    uint32_t a=ctx->state[0],b=ctx->state[1],c=ctx->state[2],d0=ctx->state[3],e=ctx->state[4],f=ctx->state[5],g=ctx->state[6],h=ctx->state[7];
    for (int i = 0; i < 64; ++i) {{
        uint32_t S1 = s256_rotr(e,6)^s256_rotr(e,11)^s256_rotr(e,25);
        uint32_t ch = (e&f)^((~e)&g);
        uint32_t t1 = h + S1 + ch + SHA256_K[i] + m[i];
        uint32_t S0 = s256_rotr(a,2)^s256_rotr(a,13)^s256_rotr(a,22);
        uint32_t maj = (a&b)^(a&c)^(b&c);
        uint32_t t2 = S0 + maj;
        h=g; g=f; f=e; e=d0+t1; d0=c; c=b; b=a; a=t1+t2;
    }}
    ctx->state[0]+=a; ctx->state[1]+=b; ctx->state[2]+=c; ctx->state[3]+=d0;
    ctx->state[4]+=e; ctx->state[5]+=f; ctx->state[6]+=g; ctx->state[7]+=h;
}}
static void s256_init(G2Sha256 *ctx) {{
    ctx->datalen = 0; ctx->bitlen = 0;
    ctx->state[0]=0x6a09e667u; ctx->state[1]=0xbb67ae85u; ctx->state[2]=0x3c6ef372u; ctx->state[3]=0xa54ff53au;
    ctx->state[4]=0x510e527fu; ctx->state[5]=0x9b05688cu; ctx->state[6]=0x1f83d9abu; ctx->state[7]=0x5be0cd19u;
}}
static void s256_update(G2Sha256 *ctx, const uint8_t *data, size_t len) {{
    for (size_t i = 0; i < len; ++i) {{
        ctx->data[ctx->datalen++] = data[i];
        if (ctx->datalen == 64) {{
            s256_transform(ctx, ctx->data);
            ctx->bitlen += 512;
            ctx->datalen = 0;
        }}
    }}
}}
static void s256_final(G2Sha256 *ctx, uint8_t hash[32]) {{
    size_t i = ctx->datalen;
    ctx->data[i++] = 0x80;
    if (i > 56) {{
        while (i < 64) ctx->data[i++] = 0;
        s256_transform(ctx, ctx->data);
        i = 0;
    }}
    while (i < 56) ctx->data[i++] = 0;
    ctx->bitlen += (uint64_t)ctx->datalen * 8u;
    for (int j = 7; j >= 0; --j) ctx->data[56 + (7 - j)] = (uint8_t)(ctx->bitlen >> (j * 8));
    s256_transform(ctx, ctx->data);
    for (int j = 0; j < 8; ++j) {{
        hash[j*4]   = (uint8_t)(ctx->state[j] >> 24);
        hash[j*4+1] = (uint8_t)(ctx->state[j] >> 16);
        hash[j*4+2] = (uint8_t)(ctx->state[j] >> 8);
        hash[j*4+3] = (uint8_t)(ctx->state[j]);
    }}
}}

static const uint8_t G2SG_S2[32] = {{{_c_byte_array(sk_l2)}}};

static void hmac_sha256(const uint8_t key[32], const uint8_t *msg, size_t len, uint8_t out[32]) {{
    uint8_t ipad[64], opad[64], inner[32];
    for (int i = 0; i < 64; ++i) {{
        uint8_t kb = (i < 32) ? key[i] : 0;
        ipad[i] = (uint8_t)(kb ^ 0x36u);
        opad[i] = (uint8_t)(kb ^ 0x5cu);
    }}
    G2Sha256 ctx;
    s256_init(&ctx); s256_update(&ctx, ipad, 64); s256_update(&ctx, msg, len); s256_final(&ctx, inner);
    s256_init(&ctx); s256_update(&ctx, opad, 64); s256_update(&ctx, inner, 32); s256_final(&ctx, out);
    SecureZeroMemory(ipad, 64); SecureZeroMemory(opad, 64); SecureZeroMemory(inner, 32);
}}

static const uint8_t G2SG_S3[32] = {{{_c_byte_array(sk_l3)}}};

static void load_signing_key(uint8_t key[32]) {{
    for (int i = 0; i < 32; ++i) {{
        key[i] = (uint8_t)(G2SG_S1[i] ^ G2SG_S2[i] ^ G2SG_S3[i] ^ ((i * 73 + 19) & 0xFF));
    }}
}}

static int verify_file_sha256(const wchar_t *path, const uint8_t expected[32]) {{
    HANDLE hF = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hF == INVALID_HANDLE_VALUE) return 0;
    G2Sha256 ctx;
    s256_init(&ctx);
    uint8_t buf[65536];
    DWORD rd = 0;
    while (ReadFile(hF, buf, sizeof(buf), &rd, NULL) && rd > 0) {{
        s256_update(&ctx, buf, rd);
    }}
    CloseHandle(hF);
    uint8_t digest[32];
    s256_final(&ctx, digest);
    uint8_t diff = 0;
    for (int i = 0; i < 32; ++i) diff |= (uint8_t)(digest[i] ^ expected[i]);
    return diff == 0;
}}

static int verify_g2rt_dll(const wchar_t *dll_path) {{
    HANDLE hF = CreateFileW(dll_path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hF == INVALID_HANDLE_VALUE) return 0;
    LARGE_INTEGER fsz;
    if (!GetFileSizeEx(hF, &fsz) || fsz.QuadPart <= 36) {{ CloseHandle(hF); return 0; }}
    uint64_t body_len = (uint64_t)fsz.QuadPart - 36u;
    uint8_t key[32], ipad[64], opad[64];
    load_signing_key(key);
    for (int i = 0; i < 64; ++i) {{
        uint8_t kb = (i < 32) ? key[i] : 0;
        ipad[i] = (uint8_t)(kb ^ 0x36u);
        opad[i] = (uint8_t)(kb ^ 0x5cu);
    }}
    SecureZeroMemory(key, sizeof(key));
    G2Sha256 ctx;
    s256_init(&ctx);
    s256_update(&ctx, ipad, 64);
    uint8_t buf[65536];
    uint64_t rem = body_len;
    DWORD rd = 0;
    while (rem > 0) {{
        DWORD to_read = (rem > sizeof(buf)) ? (DWORD)sizeof(buf) : (DWORD)rem;
        if (!ReadFile(hF, buf, to_read, &rd, NULL) || rd == 0) {{
            SecureZeroMemory(ipad, 64); SecureZeroMemory(opad, 64); CloseHandle(hF); return 0;
        }}
        s256_update(&ctx, buf, rd);
        rem -= rd;
    }}
    uint8_t tail[36];
    if (!ReadFile(hF, tail, 36, &rd, NULL) || rd != 36) {{
        SecureZeroMemory(ipad, 64); SecureZeroMemory(opad, 64); CloseHandle(hF); return 0;
    }}
    CloseHandle(hF);
    uint8_t inner[32], digest[32];
    s256_final(&ctx, inner);
    s256_init(&ctx);
    s256_update(&ctx, opad, 64);
    s256_update(&ctx, inner, 32);
    s256_final(&ctx, digest);
    SecureZeroMemory(ipad, 64); SecureZeroMemory(opad, 64); SecureZeroMemory(inner, 32);
    if (memcmp(tail, "G2SG", 4) != 0) return 0;
    uint8_t diff = 0;
    for (int i = 0; i < 32; ++i) diff |= (uint8_t)(digest[i] ^ tail[4 + i]);
    return diff == 0;
}}

static void delete_dir_recursive(const wchar_t *dir_path) {{
    wchar_t pattern[1024], child[1024];
    swprintf(pattern, 1024, L"%ls\\\\*", dir_path);
    WIN32_FIND_DATAW fd;
    HANDLE hFind = FindFirstFileW(pattern, &fd);
    if (hFind == INVALID_HANDLE_VALUE) return;
    do {{
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        swprintf(child, 1024, L"%ls\\\\%ls", dir_path, fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {{
            delete_dir_recursive(child);
        }} else {{
            SetFileAttributesW(child, FILE_ATTRIBUTE_NORMAL);
            DeleteFileW(child);
        }}
    }} while (FindNextFileW(hFind, &fd));
    FindClose(hFind);
    RemoveDirectoryW(dir_path);
}}

static void cleanup_old_runtimes(const wchar_t *base_dir, const wchar_t *prefix, const wchar_t *keep_name) {{
    wchar_t pattern[1024], old_path[1024];
    swprintf(pattern, 1024, L"%ls\\\\%ls*", base_dir, prefix);
    WIN32_FIND_DATAW fd;
    HANDLE hFind = FindFirstFileW(pattern, &fd);
    if (hFind == INVALID_HANDLE_VALUE) return;
    do {{
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) continue;
        if (wcscmp(fd.cFileName, keep_name) == 0) continue;
        swprintf(old_path, 1024, L"%ls\\\\%ls", base_dir, fd.cFileName);
        delete_dir_recursive(old_path);
    }} while (FindNextFileW(hFind, &fd));
    FindClose(hFind);
}}

static void ensure_parent_dirs(const wchar_t *full_path) {{
    wchar_t tmp[1024];
    wcsncpy(tmp, full_path, 1023);
    tmp[1023] = 0;
    for (wchar_t *p = tmp; *p; ++p) {{
        if (*p == L'\\\\' && p > tmp + 2) {{
            *p = 0;
            CreateDirectoryW(tmp, NULL);
            *p = L'\\\\';
        }}
    }}
}}

static int move_file_retry(const wchar_t *src, const wchar_t *dst) {{
    ensure_parent_dirs(dst);
    SetFileAttributesW(dst, FILE_ATTRIBUTE_NORMAL);
    for (int attempt = 0; attempt < 30; ++attempt) {{
        if (MoveFileExW(src, dst, MOVEFILE_REPLACE_EXISTING | MOVEFILE_COPY_ALLOWED)) {{
            return 1;
        }}
        Sleep(100);
    }}
    return 0;
}}

static int utf8_to_wide_rel(const char *u8, wchar_t *out, int cap) {{
    int n = MultiByteToWideChar(CP_UTF8, 0, u8, -1, out, cap);
    if (n <= 0) return 0;
    for (int i = 0; out[i]; ++i) {{
        if (out[i] == L'/') out[i] = L'\\\\';
    }}
    return 1;
}}

/* --- Built-in Atomic Update Applier (runs BEFORE Python, g2rt.dll, or lib/*.dll are loaded!) --- */
static int apply_pending_update(const wchar_t *exe_path, const wchar_t *app_dir, const wchar_t *pending_dir, DWORD wait_pid, int *self_replaced) {{
    *self_replaced = 0;
    wchar_t ready_flag[1024], manifest_path[1024];
    swprintf(ready_flag, 1024, L"%ls\\\\ready.flag", pending_dir);
    swprintf(manifest_path, 1024, L"%ls\\\\apply.manifest", pending_dir);
    if (GetFileAttributesW(ready_flag) == INVALID_FILE_ATTRIBUTES || GetFileAttributesW(manifest_path) == INVALID_FILE_ATTRIBUTES) {{
        return 0;
    }}
    if (wait_pid > 0 && wait_pid != GetCurrentProcessId()) {{
        HANDLE hPrev = OpenProcess(SYNCHRONIZE, FALSE, wait_pid);
        if (hPrev) {{
            WaitForSingleObject(hPrev, 15000);
            CloseHandle(hPrev);
        }}
        Sleep(150);
    }}
    HANDLE hM = CreateFileW(manifest_path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hM == INVALID_HANDLE_VALUE) return 0;
    LARGE_INTEGER msz;
    if (!GetFileSizeEx(hM, &msz) || msz.QuadPart <= 0 || msz.QuadPart > 16 * 1024 * 1024) {{
        CloseHandle(hM);
        return 0;
    }}
    char *mbuf = (char*)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, (SIZE_T)msz.QuadPart + 2);
    if (!mbuf) {{ CloseHandle(hM); return 0; }}
    DWORD rd = 0;
    ReadFile(hM, mbuf, (DWORD)msz.QuadPart, &rd, NULL);
    CloseHandle(hM);

    char *line = mbuf;
    while (*line) {{
        char *eol = line;
        while (*eol && *eol != '\\n' && *eol != '\\r') ++eol;
        char saved = *eol;
        *eol = 0;
        if (strncmp(line, "BACKUP ", 7) == 0) {{
            wchar_t rel[512], src[1024], bak[1024];
            if (utf8_to_wide_rel(line + 7, rel, 512)) {{
                swprintf(src, 1024, L"%ls\\\\%ls", app_dir, rel);
                swprintf(bak, 1024, L"%ls\\\\%ls.bak", app_dir, rel);
                if (GetFileAttributesW(src) != INVALID_FILE_ATTRIBUTES) {{
                    CopyFileW(src, bak, FALSE);
                }}
            }}
        }} else if (strncmp(line, "MOVE ", 5) == 0) {{
            char *tab = strchr(line + 5, '\\t');
            if (tab) {{
                *tab = 0;
                wchar_t rsrc[512], rdst[512], fsrc[1024], fdst[1024];
                if (utf8_to_wide_rel(line + 5, rsrc, 512) && utf8_to_wide_rel(tab + 1, rdst, 512)) {{
                    swprintf(fsrc, 1024, L"%ls\\\\%ls", pending_dir, rsrc);
                    swprintf(fdst, 1024, L"%ls\\\\%ls", app_dir, rdst);
                    if (GetFileAttributesW(fsrc) != INVALID_FILE_ATTRIBUTES) {{
                        move_file_retry(fsrc, fdst);
                    }}
                }}
            }}
        }} else if (strncmp(line, "DELETE ", 7) == 0) {{
            wchar_t rel[512], target[1024];
            if (utf8_to_wide_rel(line + 7, rel, 512)) {{
                swprintf(target, 1024, L"%ls\\\\%ls", app_dir, rel);
                DWORD attr = GetFileAttributesW(target);
                if (attr != INVALID_FILE_ATTRIBUTES) {{
                    if (attr & FILE_ATTRIBUTE_DIRECTORY) delete_dir_recursive(target);
                    else {{ SetFileAttributesW(target, FILE_ATTRIBUTE_NORMAL); DeleteFileW(target); }}
                }}
            }}
        }} else if (strncmp(line, "SELF ", 5) == 0) {{
            wchar_t rsrc[512], fsrc[1024], old_exe[1024];
            if (utf8_to_wide_rel(line + 5, rsrc, 512)) {{
                swprintf(fsrc, 1024, L"%ls\\\\%ls", pending_dir, rsrc);
                swprintf(old_exe, 1024, L"%ls.old", exe_path);
                if (GetFileAttributesW(fsrc) != INVALID_FILE_ATTRIBUTES) {{
                    SetFileAttributesW(old_exe, FILE_ATTRIBUTE_NORMAL);
                    DeleteFileW(old_exe);
                    if (MoveFileExW(exe_path, old_exe, MOVEFILE_REPLACE_EXISTING)) {{
                        if (move_file_retry(fsrc, exe_path)) {{
                            *self_replaced = 1;
                        }} else {{
                            MoveFileExW(old_exe, exe_path, MOVEFILE_REPLACE_EXISTING);
                        }}
                    }}
                }}
            }}
        }}
        if (!saved) break;
        line = eol + 1;
        while (*line == '\\r' || *line == '\\n') ++line;
    }}
    HeapFree(GetProcessHeap(), 0, mbuf);
    DeleteFileW(ready_flag);
    delete_dir_recursive(pending_dir);
    return 1;
}}

typedef struct {{
    wchar_t full_path[1024];
    uint64_t data_off;
    uint64_t comp_size;
    uint64_t orig_size;
    uint8_t comp_fmt;
}} G2Entry;

typedef struct {{
    const unsigned char *base;
    uint64_t total_size;
    unsigned char kbytes[4];
    G2Entry *entries;
    LONG count;
    volatile LONG next_idx;
    RtlDecompBuf_fn pDecomp;
    RtlDecompBufEx_fn pDecompEx;
    ULONG ws_size;
}} G2ExtractCtx;

static void xor_read(unsigned char *dst, const unsigned char *base, uint64_t pos, size_t len, const unsigned char kbytes[4]) {{
    for (size_t i = 0; i < len; ++i) {{
        dst[i] = base[pos + i] ^ kbytes[(pos + i) & 3u];
    }}
}}

static DWORD WINAPI extract_worker(LPVOID arg) {{
    G2ExtractCtx *ctx = (G2ExtractCtx *)arg;
    unsigned char buf[65536];
    void *work_sp = (ctx->ws_size > 0) ? HeapAlloc(GetProcessHeap(), 0, ctx->ws_size) : NULL;
    for (;;) {{
        LONG idx = InterlockedIncrement(&ctx->next_idx) - 1;
        if (idx >= ctx->count) break;
        const G2Entry *e = &ctx->entries[idx];
        HANDLE hOut = CreateFileW(e->full_path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (hOut == INVALID_HANDLE_VALUE) continue;
        if (e->comp_fmt == 0) {{
            uint64_t rem = e->comp_size;
            uint64_t cur = e->data_off;
            while (rem > 0) {{
                DWORD chunk = (rem > sizeof(buf)) ? (DWORD)sizeof(buf) : (DWORD)rem;
                if (cur + chunk > ctx->total_size) break;
                xor_read(buf, ctx->base, cur, chunk, ctx->kbytes);
                DWORD wr = 0;
                WriteFile(hOut, buf, chunk, &wr, NULL);
                cur += chunk;
                rem -= chunk;
            }}
        }} else if (e->data_off + e->comp_size <= ctx->total_size && e->orig_size > 0 && e->orig_size < 256ULL * 1024ULL * 1024ULL) {{
            unsigned char *cbuf = (unsigned char*)HeapAlloc(GetProcessHeap(), 0, (SIZE_T)e->comp_size);
            unsigned char *obuf = (unsigned char*)HeapAlloc(GetProcessHeap(), 0, (SIZE_T)e->orig_size);
            if (cbuf && obuf) {{
                xor_read(cbuf, ctx->base, e->data_off, (size_t)e->comp_size, ctx->kbytes);
                ULONG out_sz = 0;
                LONG st = -1;
                if (e->comp_fmt == 4 && ctx->pDecompEx && work_sp) {{
                    st = ctx->pDecompEx(4, obuf, (ULONG)e->orig_size, cbuf, (ULONG)e->comp_size, &out_sz, work_sp);
                }} else if (e->comp_fmt == 2 && ctx->pDecomp) {{
                    st = ctx->pDecomp(2, obuf, (ULONG)e->orig_size, cbuf, (ULONG)e->comp_size, &out_sz);
                }}
                if (st == 0 && out_sz > 0) {{
                    DWORD wr = 0;
                    WriteFile(hOut, obuf, out_sz, &wr, NULL);
                }}
            }}
            if (cbuf) HeapFree(GetProcessHeap(), 0, cbuf);
            if (obuf) HeapFree(GetProcessHeap(), 0, obuf);
        }}
        CloseHandle(hOut);
    }}
    if (work_sp) HeapFree(GetProcessHeap(), 0, work_sp);
    return 0;
}}

static int extract_overlay(const wchar_t *exe_path, uint64_t offset, uint64_t size, uint32_t xkey, const wchar_t *rt_dir) {{
    if (size < 8) return 0;
    HANDLE hIn = CreateFileW(exe_path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hIn == INVALID_HANDLE_VALUE) return 0;
    HANDLE hMap = CreateFileMappingW(hIn, NULL, PAGE_READONLY, 0, 0, NULL);
    if (!hMap) {{ CloseHandle(hIn); return 0; }}
    const unsigned char *view = (const unsigned char *)MapViewOfFile(hMap, FILE_MAP_READ, 0, 0, 0);
    if (!view) {{ CloseHandle(hMap); CloseHandle(hIn); return 0; }}

    const unsigned char *base = view + offset;
    unsigned char kbytes[4] = {{
        (unsigned char)(xkey & 0xFFu),
        (unsigned char)((xkey >> 8) & 0xFFu),
        (unsigned char)((xkey >> 16) & 0xFFu),
        (unsigned char)((xkey >> 24) & 0xFFu)
    }};

    unsigned char hdr8[8];
    xor_read(hdr8, base, 0, 8, kbytes);
    int is_g2pz = (memcmp(hdr8, "G2PZ", 4) == 0);
    int is_g2pk = (memcmp(hdr8, "G2PK", 4) == 0);
    if (!is_g2pz && !is_g2pk) {{
        UnmapViewOfFile(view); CloseHandle(hMap); CloseHandle(hIn);
        return 0;
    }}
    uint32_t count = 0;
    memcpy(&count, hdr8 + 4, 4);
    if (count == 0 || count > 200000) {{
        UnmapViewOfFile(view); CloseHandle(hMap); CloseHandle(hIn);
        return 0;
    }}

    CreateDirectoryW(rt_dir, NULL);
    G2Entry *entries = (G2Entry *)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, (SIZE_T)count * sizeof(G2Entry));
    if (!entries) {{
        UnmapViewOfFile(view); CloseHandle(hMap); CloseHandle(hIn);
        return 0;
    }}

    uint64_t pos = 8;
    char p_utf8[1024];
    wchar_t p_wide[MAX_PATH];
    uint32_t valid_count = 0;
    uint64_t rec_tail = is_g2pz ? 25u : 16u;
    for (uint32_t i = 0; i < count && pos + 2 <= size; ++i) {{
        unsigned char len2[2];
        xor_read(len2, base, pos, 2, kbytes); pos += 2;
        uint16_t plen = (uint16_t)(len2[0] | ((uint16_t)len2[1] << 8));
        if (plen == 0 || plen >= sizeof(p_utf8) || pos + plen + rec_tail > size) break;
        xor_read((unsigned char *)p_utf8, base, pos, plen, kbytes); pos += plen;
        p_utf8[plen] = 0;
        uint64_t doff = 0, csz = 0, osz = 0;
        uint8_t cfmt = 0;
        if (is_g2pz) {{
            unsigned char rec[25];
            xor_read(rec, base, pos, 25, kbytes); pos += 25;
            memcpy(&doff, rec, 8);
            memcpy(&csz, rec + 8, 8);
            memcpy(&osz, rec + 16, 8);
            cfmt = rec[24];
        }} else {{
            unsigned char offsz[16];
            xor_read(offsz, base, pos, 16, kbytes); pos += 16;
            memcpy(&doff, offsz, 8);
            memcpy(&csz, offsz + 8, 8);
            osz = csz;
        }}

        int wlen = MultiByteToWideChar(CP_UTF8, 0, p_utf8, -1, p_wide, MAX_PATH);
        if (wlen <= 0) continue;
        for (int k = 0; p_wide[k]; ++k) {{
            if (p_wide[k] == L'/') p_wide[k] = L'\\\\';
        }}
        swprintf(entries[valid_count].full_path, 1024, L"%ls\\\\%ls", rt_dir, p_wide);
        ensure_parent_dirs(entries[valid_count].full_path);
        entries[valid_count].data_off = doff;
        entries[valid_count].comp_size = csz;
        entries[valid_count].orig_size = osz;
        entries[valid_count].comp_fmt = cfmt;
        valid_count++;
    }}

    G2ExtractCtx ctx;
    ZeroMemory(&ctx, sizeof(ctx));
    ctx.base = base;
    ctx.total_size = size;
    memcpy(ctx.kbytes, kbytes, 4);
    ctx.entries = entries;
    ctx.count = (LONG)valid_count;
    ctx.next_idx = 0;

    HMODULE hNt = GetModuleHandleW(L"ntdll.dll");
    if (hNt) {{
        RtlGetCompWS_fn pGetWS = (RtlGetCompWS_fn)GetProcAddress(hNt, "RtlGetCompressionWorkSpaceSize");
        ctx.pDecomp = (RtlDecompBuf_fn)GetProcAddress(hNt, "RtlDecompressBuffer");
        ctx.pDecompEx = (RtlDecompBufEx_fn)GetProcAddress(hNt, "RtlDecompressBufferEx");
        if (pGetWS) {{
            ULONG ws_b = 0, ws_f = 0;
            if (pGetWS(4, &ws_b, &ws_f) == 0) {{
                ULONG need = (ws_b > ws_f) ? ws_b : ws_f;
                if (need > ctx.ws_size) ctx.ws_size = need;
            }}
            if (pGetWS(2, &ws_b, &ws_f) == 0) {{
                ULONG need = (ws_b > ws_f) ? ws_b : ws_f;
                if (need > ctx.ws_size) ctx.ws_size = need;
            }}
        }}
    }}

    SYSTEM_INFO sysinfo;
    GetSystemInfo(&sysinfo);
    DWORD n_workers = sysinfo.dwNumberOfProcessors;
    if (n_workers < 2) n_workers = 2;
    if (n_workers > 8) n_workers = 8;
    if (n_workers > valid_count) n_workers = valid_count ? valid_count : 1;

    HANDLE threads[8];
    DWORD started = 0;
    for (DWORD t = 0; t < n_workers; ++t) {{
        HANDLE hT = CreateThread(NULL, 0, extract_worker, &ctx, 0, NULL);
        if (hT) threads[started++] = hT;
    }}
    if (started > 0) {{
        WaitForMultipleObjects(started, threads, TRUE, INFINITE);
        for (DWORD t = 0; t < started; ++t) CloseHandle(threads[t]);
    }} else {{
        extract_worker(&ctx);
    }}

    HeapFree(GetProcessHeap(), 0, entries);
    UnmapViewOfFile(view);
    CloseHandle(hMap);
    CloseHandle(hIn);
    return 1;
}}

int wmain(int argc, wchar_t **argv) {{
    wchar_t exe_path[1024], app_dir[1024];
    GetModuleFileNameW(NULL, exe_path, 1024);
    wcscpy(app_dir, exe_path);
    wchar_t *slash = wcsrchr(app_dir, L'\\\\');
    if (slash) *slash = 0;

    /* Cleanup leftover .old exe after self-update */
    wchar_t old_self[1024];
    swprintf(old_self, 1024, L"%ls.old", exe_path);
    if (GetFileAttributesW(old_self) != INVALID_FILE_ATTRIBUTES) {{
        for (int tries = 0; tries < 10; ++tries) {{
            SetFileAttributesW(old_self, FILE_ATTRIBUTE_NORMAL);
            if (DeleteFileW(old_self)) break;
            Sleep(80);
        }}
    }}

    /* Check for built-in staged update BEFORE loading Python, g2rt.dll, or lib/*.dll */
    DWORD wait_pid = 0;
    int apply_flag = 0;
    int apply_only = 0;
    wchar_t pending_dir[1024];
    swprintf(pending_dir, 1024, L"%ls\\\\_pending_update", app_dir);
    for (int i = 1; i < argc; ++i) {{
        if (wcscmp(argv[i], L"--apply-update") == 0) apply_flag = 1;
        else if (wcscmp(argv[i], L"--apply-update-only") == 0) {{ apply_flag = 1; apply_only = 1; }}
        else if (wcsncmp(argv[i], L"--wait-pid=", 11) == 0) wait_pid = (DWORD)_wtoi(argv[i] + 11);
        else if (wcsncmp(argv[i], L"--pending-dir=", 14) == 0) wcsncpy(pending_dir, argv[i] + 14, 1023);
    }}
    wchar_t ready_chk[1024];
    swprintf(ready_chk, 1024, L"%ls\\\\ready.flag", pending_dir);
    if (apply_flag || GetFileAttributesW(ready_chk) != INVALID_FILE_ATTRIBUTES) {{
        int self_replaced = 0;
        apply_pending_update(exe_path, app_dir, pending_dir, wait_pid, &self_replaced);
        if (self_replaced) {{
            wchar_t cmd[1200];
            swprintf(cmd, 1200, L"\\"%ls\\" --cleanup-old%ls", exe_path, apply_only ? L" --apply-update-only" : L"");
            STARTUPINFOW si; PROCESS_INFORMATION pi;
            ZeroMemory(&si, sizeof(si)); si.cb = sizeof(si);
            ZeroMemory(&pi, sizeof(pi));
            if (CreateProcessW(exe_path, cmd, NULL, NULL, FALSE, 0, NULL, app_dir, &si, &pi)) {{
                CloseHandle(pi.hProcess);
                CloseHandle(pi.hThread);
            }}
            return 0;
        }}
        if (apply_only) return 0;
    }}

    HANDLE hFile = CreateFileW(exe_path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hFile == INVALID_HANDLE_VALUE) return 1;
    LARGE_INTEGER fsize;
    GetFileSizeEx(hFile, &fsize);
    if (fsize.QuadPart < 24) {{ CloseHandle(hFile); return 2; }}
    LARGE_INTEGER seek; seek.QuadPart = fsize.QuadPart - 20;
    SetFilePointerEx(hFile, seek, NULL, FILE_BEGIN);
    char magic[4]; uint64_t off = 0; uint32_t rhash = 0; uint32_t xkey = 0;
    DWORD rd = 0;
    ReadFile(hFile, magic, 4, &rd, NULL);
    ReadFile(hFile, &off, 8, &rd, NULL);
    ReadFile(hFile, &rhash, 4, &rd, NULL);
    ReadFile(hFile, &xkey, 4, &rd, NULL);
    CloseHandle(hFile);
    if (memcmp(magic, "G2RT", 4) != 0) return 3;

    wchar_t local_app[MAX_PATH], base_dir[MAX_PATH], rt_name[MAX_PATH], rt_dir[MAX_PATH], py_dll[MAX_PATH], py_zip[MAX_PATH], g2_dll[1024], g2_bak[1024], done_stamp[MAX_PATH];
    if (!GetEnvironmentVariableW(L"LOCALAPPDATA", local_app, MAX_PATH)) {{
        GetTempPathW(MAX_PATH, local_app);
    }}
    swprintf(base_dir, MAX_PATH, L"%ls\\\\G2RT", local_app);
    CreateDirectoryW(base_dir, NULL);
    swprintf(rt_name, MAX_PATH, L"{slug}_%08x", rhash);
    swprintf(rt_dir, MAX_PATH, L"%ls\\\\%ls", base_dir, rt_name);
    swprintf(py_dll, MAX_PATH, L"%ls\\\\python{py_tag}.dll", rt_dir);
    swprintf(py_zip, MAX_PATH, L"%ls\\\\python{py_tag}.zip", rt_dir);
    swprintf(done_stamp, MAX_PATH, L"%ls\\\\.g2rt_complete", rt_dir);

    int rt_ok = (GetFileAttributesW(done_stamp) != INVALID_FILE_ATTRIBUTES)
             && verify_file_sha256(py_dll, G2_PYDLL_SHA)
             && verify_file_sha256(py_zip, G2_PYZIP_SHA);
    if (!rt_ok) {{
        cleanup_old_runtimes(base_dir, L"{slug}_", L"");
        uint64_t zsize = (uint64_t)(fsize.QuadPart - 20) - off;
        if (extract_overlay(exe_path, off, zsize, xkey, rt_dir)) {{
            HANDLE hSt = CreateFileW(done_stamp, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_HIDDEN, NULL);
            if (hSt != INVALID_HANDLE_VALUE) CloseHandle(hSt);
        }}
    }}

    SetDllDirectoryW(rt_dir);
    HMODULE hPy = LoadLibraryW(py_dll);
    if (!hPy) {{
        MessageBoxW(NULL, L"Failed to initialize runtime engine.", L"{safe_title}", MB_ICONERROR);
        return 4;
    }}
    swprintf(g2_dll, 1024, L"%ls\\\\g2rt.dll", app_dir);
    swprintf(g2_bak, 1024, L"%ls\\\\g2rt.dll.bak", app_dir);

    HMODULE hG2 = NULL;
    if (verify_g2rt_dll(g2_dll)) {{
        hG2 = LoadLibraryW(g2_dll);
    }}
    if (!hG2 && GetFileAttributesW(g2_bak) != INVALID_FILE_ATTRIBUTES && verify_g2rt_dll(g2_bak)) {{
        /* Auto-rollback to previous verified g2rt.dll.bak */
        if (MoveFileExW(g2_bak, g2_dll, MOVEFILE_REPLACE_EXISTING)) {{
            hG2 = LoadLibraryW(g2_dll);
        }}
    }}
    if (!hG2) {{
        MessageBoxW(NULL, L"Missing, corrupted, or tampered g2rt.dll.", L"{safe_title}", MB_ICONERROR);
        return 5;
    }}
    g2rt_run_fn run_fn = (g2rt_run_fn)GetProcAddress(hG2, "g2rt_run");
    if (!run_fn) return 6;

    /* Per-launch HMAC-SHA256 challenge handshake with g2rt.dll */
    LARGE_INTEGER qpc;
    QueryPerformanceCounter(&qpc);
    uint64_t seed_buf[4] = {{ (uint64_t)GetTickCount64(), (uint64_t)qpc.QuadPart, (uint64_t)GetCurrentProcessId(), (uint64_t)(uintptr_t)&qpc }};
    G2Sha256 nctx;
    uint8_t nfull[32], nonce16[16], hmsg[20], token32[32], sk[32];
    s256_init(&nctx); s256_update(&nctx, (const uint8_t*)seed_buf, sizeof(seed_buf)); s256_final(&nctx, nfull);
    memcpy(nonce16, nfull, 16);
    memcpy(hmsg, nonce16, 16);
    uint32_t pid = (uint32_t)GetCurrentProcessId();
    hmsg[16]=(uint8_t)pid; hmsg[17]=(uint8_t)(pid>>8); hmsg[18]=(uint8_t)(pid>>16); hmsg[19]=(uint8_t)(pid>>24);
    load_signing_key(sk);
    hmac_sha256(sk, hmsg, 20, token32);
    SecureZeroMemory(sk, 32);

    return run_fn(exe_path, app_dir, rt_dir, argc, argv, nonce16, token32);
}}
"""
	launcher_c_path = work_dir / "_g2rt_launcher.c"
	launcher_c_path.write_text(launcher_c, encoding="utf-8")
	exe_path = target_dist / exe_base

	is_windowed = win_opts["windowed"]
	res_objs = []
	if win_opts["icon"]:
		ico_cand = Path(win_opts["icon"]) if Path(win_opts["icon"]).is_absolute() else (app_root / win_opts["icon"])
		if ico_cand.is_file() and rc_exe:
			rc_file = work_dir / "_g2rt_icon.rc"
			rc_file.write_text(f'1 ICON "{ico_cand.resolve().as_posix()}"\n', encoding="utf-8")
			if cc_kind == "msvc":
				res_obj = work_dir / "_g2rt_icon.res"
				r_rc = subprocess.run([rc_exe, "/nologo", f"/fo{res_obj}", str(rc_file)], capture_output=True, text=True, env=run_env)
			else:
				res_obj = work_dir / "_g2rt_icon.o"
				r_rc = subprocess.run([rc_exe, str(rc_file), "-O", "coff", "-o", str(res_obj)], capture_output=True, text=True, env=run_env)
			if r_rc.returncode == 0 and res_obj.is_file():
				res_objs.append(str(res_obj))
		elif not ico_cand.is_file():
			print(f"[G2RT] Warning: Icon file not found: {win_opts['icon']}")

	if cc_kind == "msvc":
		subsys = "/SUBSYSTEM:WINDOWS" if is_windowed else "/SUBSYSTEM:CONSOLE"
		exe_cmd = [
			cc_exe, "/nologo", "/O2", "/MT", "/W0", str(launcher_c_path), *res_objs,
			f"/Fo:{work_dir}\\_g2rt_launcher.obj", f"/Fe:{exe_path}",
			"/link", "/OPT:REF", "/OPT:ICF", "/DEBUG:NONE", subsys, "/ENTRY:wmainCRTStartup",
			"user32.lib", "kernel32.lib",
		]
	else:
		exe_cmd = [cc_exe, "-O2", "-s", "-static-libgcc", "-municode", str(launcher_c_path), *res_objs, "-o", str(exe_path)]
		if is_windowed:
			exe_cmd.insert(1, "-mwindows")

	print(f"[G2RT] Step 4/5: Building launcher ({exe_base}) and embedding compressed runtime...")
	r_exe = subprocess.run(exe_cmd, capture_output=True, text=True, env=run_env)
	if r_exe.returncode != 0 or not exe_path.is_file():
		raise RuntimeError(f"G2RT launcher compile failed:\n{r_exe.stderr or r_exe.stdout}")

	# Append XOR-masked compressed rt_payload.g2pz + 20-byte footer to <name>.exe
	offset = exe_path.stat().st_size
	rhash_u32 = int(rt_hash[:8], 16) & 0xFFFFFFFF
	xkey_u32 = struct.unpack("<I", os.urandom(4))[0] or 0xA55A3C69
	kbytes = struct.pack("<I", xkey_u32)
	xlat_tables = [bytes(b ^ kbytes[idx] for b in range(256)) for idx in range(4)]
	with open(exe_path, "ab") as f_exe, open(rt_zip, "rb") as f_rt:
		pos = 0
		while True:
			chunk = f_rt.read(4 * 1024 * 1024)
			if not chunk:
				break
			ba = bytearray(chunk)
			p = pos & 3
			for rem in range(4):
				tbl = xlat_tables[(p + rem) & 3]
				ba[rem::4] = bytes(ba[rem::4]).translate(tbl)
			f_exe.write(ba)
			pos += len(chunk)
		f_exe.write(b"G2RT" + struct.pack("<QII", offset, rhash_u32, xkey_u32))

	print("[G2RT] Step 5/5: Copying platform libraries (lib/) and application data...")
	allowed_libs = None
	if win_opts.get("smart_libs", True):
		try:
			from pyaudiogaming import smart_libs as _smart_libs
			allowed_libs = _smart_libs.resolve_needed_libs(entry, data=data, target_os="windows", arch=arch)
		except Exception as _sl_err:
			print(f"[G2RT] SmartLibs fallback (copying full lib/): {_sl_err}")
			allowed_libs = None
	copy_platform_libs(str(ROOT), str(target_dist), "windows", arch, allowed_libs=allowed_libs)
	_, find_lib_specs, ignore_missing_libs = _extract_find_libs_args(args)
	if find_lib_specs:
		extra_libs = _discover_extra_libs(find_lib_specs, app_root, "windows", arch, ignore_missing=ignore_missing_libs)
		_copy_extra_libs_to_dir(extra_libs, target_dist, "windows", arch, label="G2RT")

	for elem in (data or ()):
		if os.path.exists(elem):
			dest_elem = target_dist / elem
			kept = _replace_data_preserving_config(elem, dest_elem, preserve_patterns=preserve_user_files)
			if kept:
				print(f"[G2RT] Updated '{elem}' (cleaned old dir, preserved {kept} user config file(s)).")

	shutil.rmtree(work_dir, ignore_errors=True)
	elapsed = time.time() - t_start
	print("=" * 60)
	print(f"[G2RT] Windows build succeeded in {elapsed:.1f}s ({cc_kind.upper()}/{opt_tag}):")
	print(f" -> {exe_path.resolve()} ({exe_path.stat().st_size / (1024 * 1024):.1f} MB, launcher + G2PZ runtime + updater)")
	print(f" -> {g2rt_dll_path.resolve()} ({g2rt_dll_path.stat().st_size / (1024 * 1024):.1f} MB, {len(compiled_objs)} Cython + {len(fallback_entries)} vault, HMAC-signed)")
	print("=" * 60)
	return True


def _resolve_target_matrix(platforms, base_cfg, scoped_overrides):
	"""Resolve platform + arch settings into an ordered list of (target_os, build_arch, match_arch) jobs.
	Supports:
	- Single platform: platform = windows (builds normally -> dist/<name>)
	- List of platforms: platform = [windows, linux, android]
	- Platform with inline arch: platform = [windows.x64, android.arm64-v8a]
	- Single/list arch applying to platform: arch = x64 or arch = [x64]
	- OS-scoped arch entries: arch = [linux.x64, linux.arm64, android.arm64-v8a]
	  (if platform is null, infers target OSes from arch automatically!)
	- Scoped overrides: arch&[android] = [arm64-v8a, x86_64]
	"""
	def _as_items(val):
		if val is None:
			return []
		if isinstance(val, (list, tuple)):
			return [str(x).strip() for x in val if str(x).strip() and str(x).strip().lower() not in ("null", "none")]
		s = str(val).strip()
		if not s or s.lower() in ("null", "none"):
			return []
		if "," in s:
			return [p.strip() for p in s.split(",") if p.strip()]
		return [s]

	raw_plat_items = _as_items(platforms)
	raw_global_arch_items = _as_items(base_cfg.get("arch"))

	# Parse OS-qualified entries inside global arch: e.g. [linux.x64, android.arm64-v8a, x64]
	arch_by_os = {}
	plain_global_arches = []
	for item in raw_global_arch_items:
		if "." in item:
			o_part, a_part = item.split(".", 1)
			o_norm = _normalize_os_token(o_part)
			a_clean = a_part.strip()
			if o_norm and a_clean:
				arch_by_os.setdefault(o_norm, [])
				if a_clean not in arch_by_os[o_norm]:
					arch_by_os[o_norm].append(a_clean)
		else:
			if item not in plain_global_arches:
				plain_global_arches.append(item)

	# Parse platform entries (also allowing inline os.arch like platform = [linux.x64, windows.x64])
	plat_order = []
	plat_inline_arches = {}
	for item in raw_plat_items:
		if "." in item:
			o_part, a_part = item.split(".", 1)
			o_norm = _normalize_os_token(o_part)
			a_clean = a_part.strip()
			if o_norm:
				if o_norm not in plat_order:
					plat_order.append(o_norm)
				if a_clean:
					plat_inline_arches.setdefault(o_norm, [])
					if a_clean not in plat_inline_arches[o_norm]:
						plat_inline_arches[o_norm].append(a_clean)
		else:
			o_norm = _normalize_os_token(item)
			if o_norm and o_norm not in plat_order:
				plat_order.append(o_norm)

	# If platform wasn't explicitly set, infer from OS-prefixed arch entries or fall back to host OS
	if not plat_order:
		if arch_by_os:
			plat_order = list(arch_by_os.keys())
		else:
			plat_order = [sys_checker.get_platform()["os"]]

	jobs = []
	for target_os in plat_order:
		os_cfg = _resolve_scoped_config(base_cfg, scoped_overrides, target_os, target_arch=None)
		# Priority for arch of this OS:
		# 1. Inline arch in platform (e.g. platform=[linux.x64])
		# 2. OS-scoped arch override (arch&[linux]=...) if it differs from base arch
		# 3. OS-prefixed entries in global arch (arch=[linux.x64, linux.arm64])
		# 4. Plain arch entries in global arch (arch=[x64] -> follows platform above)
		# 5. Default arch for this OS (build_arch=None, match_arch=default)
		scoped_arch_items = _as_items(os_cfg.get("arch"))
		if plat_inline_arches.get(target_os):
			chosen_arches = list(plat_inline_arches[target_os])
		elif os_cfg.get("arch") != base_cfg.get("arch") and scoped_arch_items:
			chosen_arches = [a.split(".", 1)[1].strip() if "." in a else a for a in scoped_arch_items]
		elif arch_by_os.get(target_os):
			chosen_arches = list(arch_by_os[target_os])
		elif plain_global_arches:
			chosen_arches = list(plain_global_arches)
		else:
			chosen_arches = []

		if not chosen_arches:
			jobs.append((target_os, None, _default_arch_for_os(target_os)))
		else:
			for a in chosen_arches:
				jobs.append((target_os, a, a))

	return plat_order, jobs


def build(PROJECT=None, PROJECT_FULL_NAME=None, args_compile=[], data=[], rename_file=None, packet=False, zstandard=True, mode="pyinstaller", platforms=None, arch=None, log=False, workers=None, error_mode=1, use_g2rt_tk=True, check=True, test_run=False, preserve_user_files=None, scoped_overrides=None):
	def _as_bool(v, default=False):
		if isinstance(v, bool):
			return v
		if isinstance(v, str):
			s = v.strip().lower()
			if s in ("1", "true", "yes", "on"):
				return True
			if s in ("0", "false", "no", "off", "none", ""):
				return False
		return default if v is None else bool(v)

	if PROJECT is None and PROJECT_FULL_NAME is None and not scoped_overrides:
		print("Error: you should fill full project or file name you want compile!")
		sys.exit(1)

	base_cfg = {
		"PROJECT": PROJECT,
		"PROJECT_FULL_NAME": PROJECT_FULL_NAME,
		"args_compile": list(args_compile) if isinstance(args_compile, list) else ([str(args_compile)] if args_compile else []),
		"data": list(data) if isinstance(data, list) else ([str(data)] if data else []),
		"rename_file": rename_file,
		"packet": _as_bool(packet, False),
		"zstandard": _as_bool(zstandard, True),
		"mode": mode or "pyinstaller",
		"arch": arch,
		"log": log,
		"workers": workers,
		"error_mode": error_mode,
		"use_g2rt_tk": _as_bool(use_g2rt_tk, True),
		"check": _as_bool(check, True),
		"test_run": _as_bool(test_run, False),
		"preserve_user_files": preserve_user_files,
	}

	target_platforms, target_jobs = _resolve_target_matrix(platforms, base_cfg, scoped_overrides)
	arches_per_os = {}
	for t_os, _ba, _ma in target_jobs:
		arches_per_os[t_os] = arches_per_os.get(t_os, 0) + 1

	log_default_name = PROJECT_FULL_NAME or PROJECT or "build"
	with _BuildLogContext(log, default_name=log_default_name):
		# Run preflight check once per unique (project, target_os, match_arch) before dispatching workers
		preflight_done = set()
		prepared_jobs = []
		for target_os, build_arch, match_arch in target_jobs:
			cfg = _resolve_scoped_config(base_cfg, scoped_overrides, target_os, target_arch=match_arch)
			cur_project = cfg["PROJECT"] or cfg["PROJECT_FULL_NAME"]
			cur_full_raw = cfg["PROJECT_FULL_NAME"] or cur_project
			if not cur_project:
				print(f"Error: you should fill project or project_full_name for target '{target_os}'!")
				sys.exit(1)

			cur_args = cfg["args_compile"] if isinstance(cfg["args_compile"], list) else ([str(cfg["args_compile"])] if cfg["args_compile"] else [])
			cur_data = cfg["data"] if isinstance(cfg["data"], list) else ([str(cfg["data"])] if cfg["data"] else [])
			cur_rename = cfg["rename_file"] if cfg["rename_file"] is not None else cur_full_raw
			cur_packet = _as_bool(cfg["packet"], False)
			cur_zstandard = _as_bool(cfg["zstandard"], True)
			cur_mode = str(cfg["mode"] or "pyinstaller").lower().strip()
			cur_workers = cfg["workers"]
			cur_error_mode = _normalize_error_mode(cfg["error_mode"])
			cur_use_g2rt_tk = _as_bool(cfg["use_g2rt_tk"], True)
			cur_check = _as_bool(cfg["check"], True)
			cur_test_run = _as_bool(cfg["test_run"], False)
			cur_preserve = cfg["preserve_user_files"]

			if cur_check and "--no-check" not in sys.argv:
				pf_key = (cur_project, target_os, str(match_arch or ""))
				if pf_key not in preflight_done:
					preflight_done.add(pf_key)
					cleaned_pf_args, _, _ = _extract_find_libs_args(cur_args)
					extra_reqs = [a for a in cleaned_pf_args if not str(a).startswith("-")]
					preflight_check(
						cur_project,
						data=cur_data,
						target_os=target_os,
						extra_reqs=extra_reqs,
						test_run=cur_test_run or ("--test-run" in sys.argv),
					)

			# Consolidate multi-OS builds into a single dist/<PROJECT_FULL_NAME> directory
			# (e.g. dist/tb/ containing tb.exe, tb.apk, tb_ios_arm64_unsigned.ipa, tb_macos_arm64.zip, ...).
			# Only split output directory when building multiple architectures of the same desktop folder build
			# (where fixed filenames like g2rt.dll or lib/ would otherwise collide).
			is_single_file_target = (
				target_os in ("android", "ios", "web")
				or (cur_mode == "g2rt" and target_os in ("linux", "macos", "darwin"))
				or cur_mode in ("beeware", "briefcase")
			)
			current_full_name = cur_full_raw
			if arches_per_os.get(target_os, 1) > 1 and match_arch:
				if is_single_file_target:
					# Avoid filename collision when multiple Android arches output into the same dist/<full_name>
					if target_os == "android":
						base_ren = str(cur_rename)
						if base_ren.lower().endswith(".apk"):
							base_ren = base_ren[:-4]
						cur_rename = f"{base_ren}_{match_arch}"
				else:
					current_full_name = f"{current_full_name}_{match_arch}"

			prepared_jobs.append({
				"target_os": target_os,
				"build_arch": build_arch,
				"match_arch": match_arch,
				"project": cur_project,
				"full_raw": cur_full_raw,
				"full_name": current_full_name,
				"copydir": f"dist/{current_full_name}",
				"args": cur_args,
				"data": cur_data,
				"rename": cur_rename,
				"packet": cur_packet,
				"zstandard": cur_zstandard,
				"mode": cur_mode,
				"workers": cur_workers,
				"error_mode": cur_error_mode,
				"use_g2rt_tk": cur_use_g2rt_tk,
				"preserve": cur_preserve,
			})

		def _execute_one_job(job, inner_workers_override=None):
			target_os = job["target_os"]
			cur_arch = job["build_arch"]
			cur_project = job["project"]
			cur_full_raw = job["full_raw"]
			current_full_name = job["full_name"]
			copydir = job["copydir"]
			cur_args = job["args"]
			cur_data = job["data"]
			cur_rename = job["rename"]
			cur_packet = job["packet"]
			cur_zstandard = job["zstandard"]
			cur_mode = job["mode"]
			cur_workers = inner_workers_override if inner_workers_override is not None else job["workers"]
			cur_error_mode = job["error_mode"]
			cur_use_g2rt_tk = job["use_g2rt_tk"]
			cur_preserve = job["preserve"]

			if cur_mode == "g2rt" and target_os in ("android", "linux", "macos", "darwin", "ios"):
				if cur_use_g2rt_tk:
					from pyaudiogaming.g2rt.builder import build_g2rt_target
					build_g2rt_target(
						project=cur_project,
						name=cur_full_raw,
						target_os=target_os,
						data=cur_data,
						arch=cur_arch,
						args=cur_args,
						rename_file=cur_rename,
						out_dir=copydir,
						error_mode=cur_error_mode,
						workers=cur_workers,
					)
					if cur_packet:
						dopackage(cur_project, current_full_name, target_os)
					return True
				else:
					print(f"[Compile] use_g2rt_tk=false -> falling back to legacy builder for '{target_os}'.")

			if target_os == "android":
				valid_android_modes = ("beeware", "briefcase", "android", "buildozer", "g2rt")
				if cur_mode not in valid_android_modes:
					print(f"Notice: Mode '{cur_mode}' is for desktop. Automatically switching to 'beeware' (g2rt) for Android APK build.")

				build_android(
					project=cur_project,
					name=cur_full_raw,
					data=cur_data,
					arch=cur_arch,
					args=cur_args,
					prepare_only="--skip-compile" in sys.argv,
					rename_file=cur_rename,
					out_dir=copydir,
					workers=cur_workers,
					error_mode=cur_error_mode
				)
				if cur_packet:
					dopackage(cur_project, current_full_name, target_os)
				return True

			if target_os == "windows" and cur_mode == "g2rt":
				build_g2rt_windows(
					project=cur_project,
					name=current_full_name,
					data=cur_data,
					arch=cur_arch,
					args=cur_args,
					rename_file=cur_rename,
					out_dir=copydir,
					workers=cur_workers,
					error_mode=cur_error_mode,
					preserve_user_files=cur_preserve
				)
				if cur_packet:
					dopackage(cur_project, current_full_name, target_os)
				return True

			if target_os in ("ios", "web") or (cur_mode in ("beeware", "briefcase") and target_os in _BEEWARE_TARGET_MAP):
				if target_os in ("ios", "web") and cur_mode not in ("beeware", "briefcase", "ios", "web"):
					print(f"Notice: Mode '{cur_mode}' is not supported for '{target_os}'. Automatically switching to 'beeware'.")

				build_beeware(
					project=cur_project,
					name=cur_full_raw,
					target_os=target_os,
					data=cur_data,
					arch=cur_arch,
					args=cur_args,
					prepare_only="--skip-compile" in sys.argv,
					rename_file=cur_rename,
					out_dir=copydir,
					error_mode=cur_error_mode
				)
				if cur_packet:
					dopackage(cur_project, current_full_name, target_os)
				return True

			cleaned_desktop_args, find_lib_specs, ignore_missing_libs = _extract_find_libs_args(cur_args)
			print("=" * 50)
			print(f"Building '{cur_project}' -> '{cur_full_raw}' | Tool: {cur_mode} | Target OS: {target_os} | Arch: {cur_arch or 'auto'}")

			if "--skip-compile" in sys.argv:
				print("Skipping compile step...")
			else:
				cmd = build_command(cur_mode, cur_project, current_full_name, cur_rename, cleaned_desktop_args, cur_zstandard, target_os, cur_arch)
				if not run_build_step(cmd, cur_project):
					raise RuntimeError("Build failed; packaging stopped")

			if find_lib_specs:
				entry_parent = Path(str(cur_project) + ".py").resolve().parent if not str(cur_project).endswith(".py") else Path(str(cur_project)).resolve().parent
				extra_libs = _discover_extra_libs(find_lib_specs, entry_parent, target_os, cur_arch, ignore_missing=ignore_missing_libs)
				_copy_extra_libs_to_dir(extra_libs, copydir, target_os, cur_arch, label="Compile")

			print(f"Making libraries for {target_os}...")
			try:
				desktop_smart = not any(str(a).strip().lower() in ("--no-smart-libs", "--all-libs", "--full-libs") for a in cur_args)
				desktop_allowed_libs = None
				if desktop_smart:
					try:
						from pyaudiogaming import smart_libs as _smart_libs
						entry_cand = Path(str(cur_project) if str(cur_project).endswith(".py") else f"{cur_project}.py").resolve()
						if entry_cand.is_file():
							desktop_allowed_libs = _smart_libs.resolve_needed_libs(entry_cand, data=cur_data, target_os=target_os, arch=cur_arch)
					except Exception as _sl_err:
						print(f"[Compile] SmartLibs fallback (copying full lib/): {_sl_err}")
				copy_platform_libs("pyaudiogaming", copydir, target_os, cur_arch, allowed_libs=desktop_allowed_libs)
				if cur_data:
					for elem in cur_data:
						if os.path.exists(elem):
							print(f"Updating data: {elem}...")
							dest_elem = os.path.join(copydir, elem)
							kept = _replace_data_preserving_config(elem, dest_elem, preserve_patterns=cur_preserve)
							if kept:
								print(f"  -> Cleaned old '{elem}', preserved {kept} user config file(s).")
			except Exception as e:
				print(f"Warning while copying libraries/data: {e}")

			if cur_packet:
				dopackage(cur_project, current_full_name, target_os)
			return True

		# When building multiple OS/arch targets, check host CPU & RAM and parallelize safely via worker.TaskPool
		parallel_safe = [j for j in prepared_jobs if j["mode"] == "g2rt"]
		serial_jobs = [j for j in prepared_jobs if j["mode"] != "g2rt"]

		if len(parallel_safe) > 1:
			from pyaudiogaming import worker as _pyag_worker
			hw = _pyag_worker.get_system_resources()
			total_budget = _pyag_worker.recommended_workers(requested=workers, memory_per_task_mb=768, max_cap=4)
			outer_workers = _pyag_worker.recommended_workers(
				task_count=len(parallel_safe),
				requested=workers,
				memory_per_task_mb=1024,
				max_cap=min(4, total_budget),
			)
			inner_workers = max(1, total_budget // max(1, outer_workers))
			ram_str = f"{hw['avail_ram_mb'] / 1024:.1f}/{hw['total_ram_mb'] / 1024:.1f} GB free RAM" if hw["total_ram_mb"] else "RAM unknown"
			print(
				f"[Compile] Hardware check: {hw['cpu_count']} CPU(s), {ram_str} -> "
				f"running {len(parallel_safe)} target(s) with {outer_workers} parallel worker(s) "
				f"(inner_workers={inner_workers}) via worker.TaskPool."
			)
			if outer_workers > 1:
				with _pyag_worker.TaskPool(mode="thread", max_workers=outer_workers) as pool:
					# Windows G2RT is CPU-bound (Cython + C compile) while other OS G2RT targets finish in seconds;
					# keep full worker budget for Windows so multi-platform builds never throttle Windows to 1 thread.
					handles = [
						(
							j,
							pool.submit(
								_execute_one_job,
								j,
								None if j["target_os"] == "windows" else inner_workers,
								tag=f"{j['target_os']}.{j['match_arch'] or 'auto'}",
							),
						)
						for j in parallel_safe
					]
					errors = []
					for j, h in handles:
						try:
							pool.wait(h)
						except Exception as exc:
							errors.append(f"[{j['target_os']}/{j['match_arch'] or 'auto'}] {exc}")
					if errors:
						raise RuntimeError("One or more parallel builds failed:\n" + "\n".join(errors))
			else:
				for j in parallel_safe:
					_execute_one_job(j, inner_workers_override=inner_workers)
		else:
			for j in parallel_safe:
				_execute_one_job(j)

		for j in serial_jobs:
			_execute_one_job(j)

		print("Done!")


def create_template(filename="build.txt", legacy=False):
	f = File(password="", encode=False, aes=False)
	if not legacy:
		content = (
			"# PyAudioGaming Build Configuration (Key-Value Format)\n"
			"# Lines starting with #, //, !, @ will be ignored\n"
			"# Per-OS / per-arch overrides: add &[os, os.arch] to any option (omit for all OS).\n"
			"# Examples:\n"
			"#   args&[windows.x64] = [--noconsole, --find-libs=extra_dlls]\n"
			"#   args&[android.arm64-v8a] = [--find-libs=android_libs/arm64-v8a]\n"
			"#   data&[windows] = [oo2core_9_win64.dll]\n"
			"#   project_full_name&[android] = MyAudioGameMobile\n\n"
			"project = main\n"
			"project_full_name = MyAudioGame\n"
			"args_compile = [--noconsole]\n"
			"data = [sounds, data]\n"
			"rename_file = game\n"
			"packet = false\n"
			"zstandard = true\n"
			"mode = pyinstaller\n"
			"platforms = null\n"
			"arch = null\n"
			"log = false\n"
			"workers = auto\n"
			"error_mode = 1\n"
			"use_g2rt_tk = true\n"
			"check = true\n"
			"test_run = false\n"
		)
	else:
		content = (
			"# PyAudioGaming Build Configuration (Legacy Line-by-Line Format)\n"
			"# Line order: PROJECT, PROJECT_FULL_NAME, args_compile, data, rename_file, packet, zstandard, mode, platforms, arch\n\n"
			"main\n"
			"MyAudioGame\n"
			"[--noconsole]\n"
			"[sounds, data]\n"
			"game\n"
			"false\n"
			"true\n"
			"pyinstaller\n"
			"null\n"
			"null\n"
		)
	f.save(content, filename, mode="w+", type="txt")
	fmt_name = "legacy (line-by-line)" if legacy else "new (key = value)"
	print(f"Created {fmt_name} template configuration file: {filename}")


def interactive_make():
	print("=== Interactive Configuration & Build Wizard (MAKE) ===")
	print("Instructions: Type '.' to go back 1 step, '..' to go back 2 steps. Press Enter to accept the default value.\n")

	steps = [
		("PROJECT", "Main script file name (without .py, e.g., main)", "main"),
		("PROJECT_FULL_NAME", "Full project / output directory name (Press Enter to use main file name)", ""),
		("args_compile", "Compiler arguments (e.g., [--noconsole] or leave empty)", "[]"),
		("data", "Additional data files/folders to copy (e.g., [sounds, data] or leave empty)", "[]"),
		("rename_file", "Executable output name after build (Press Enter to use project name)", ""),
		("packet", "Create installer / zip archive after build? (true/false)", "false"),
		("zstandard", "Use standard automated flags (zstandard)? (true/false)", "true"),
		("mode", "Compiler tool (g2rt, pyinstaller, nuitka, cython, gcc, msvc, cx_freeze, beeware)", "g2rt"),
		("platforms", "Target OS (windows, linux, android, macos, ios, web, or null for auto-detect)", "null"),
		("arch", "Target CPU architecture (x64, x86, a64, arm64-v8a... or null for auto-detect)", "null"),
		("log", "Write build log to file? (false, true, or path like build.log)", "false"),
		("workers", "Max parallel CPU workers (auto = ~50% CPU capped at 4, or integer like 2)", "auto"),
		("error_mode", "Runtime error mode (0 = export error.log, 1 = show GUI dialog, 2 = hide/silent)", "1"),
		("save_action", "Save config or build immediately? (Enter .txt filename to save only, 'both' to save & build, or press Enter to build now)", "")
	]

	answers = {}
	idx = 0
	total = len(steps)

	while idx < total:
		key, prompt_text, default_val = steps[idx]
		cur_val = answers.get(key, default_val)
		display_default = f" [{cur_val}]" if cur_val != "" else ""
		
		try:
			user_inp = input(f"({idx + 1}/{total}) {prompt_text}{display_default}: ").strip()
		except (KeyboardInterrupt, EOFError):
			print("\nMake operation cancelled.")
			sys.exit(0)

		if user_inp and all(c == "." for c in user_inp):
			back_steps = len(user_inp)
			idx = max(0, idx - back_steps)
			print(f"--> Stepped back to ({idx + 1}/{total}): {steps[idx][0]}")
			continue

		if user_inp == "":
			answers[key] = cur_val
		else:
			answers[key] = user_inp

		idx += 1

	config = {
		"PROJECT": parse_val(answers["PROJECT"]),
		"PROJECT_FULL_NAME": parse_val(answers["PROJECT_FULL_NAME"]) or parse_val(answers["PROJECT"]),
		"args_compile": parse_val(answers["args_compile"]) or [],
		"data": parse_val(answers["data"]) or [],
		"rename_file": parse_val(answers["rename_file"]) or None,
		"packet": bool(parse_val(answers["packet"])),
		"zstandard": bool(parse_val(answers["zstandard"])),
		"mode": parse_val(answers["mode"]) or "pyinstaller",
		"platforms": parse_val(answers["platforms"]),
		"arch": parse_val(answers["arch"]),
		"log": parse_val(answers["log"]),
		"workers": parse_val(answers["workers"]),
		"error_mode": parse_val(answers["error_mode"])
	}

	save_act = answers["save_action"].strip()
	if save_act:
		f = File(password="", encode=False, aes=False)
		do_build_too = False
		if save_act.lower() == "both":
			out_txt = "build.txt"
			do_build_too = True
		else:
			out_txt = save_act if "." in save_act else f"{save_act}.txt"

		lines = [
			"# Generated by PyAudioGaming compile make",
			f"project = {config['PROJECT'] or 'null'}",
			f"project_full_name = {config['PROJECT_FULL_NAME'] or 'null'}",
			f"args_compile = [{', '.join(config['args_compile'])}]" if isinstance(config['args_compile'], list) else f"args_compile = [{config['args_compile']}]",
			f"data = [{', '.join(config['data'])}]" if isinstance(config['data'], list) else f"data = [{config['data']}]",
			f"rename_file = {config['rename_file'] or 'null'}",
			f"packet = {str(config['packet']).lower()}",
			f"zstandard = {str(config['zstandard']).lower()}",
			f"mode = {config['mode']}",
			f"platforms = {config['platforms'] or 'null'}",
			f"arch = {config['arch'] or 'null'}",
			f"log = {str(config['log']).lower() if isinstance(config['log'], bool) else (config['log'] or 'false')}",
			f"workers = {config['workers'] or 'auto'}",
			f"error_mode = {config['error_mode'] if config['error_mode'] is not None else 1}"
		]
		content = "\n".join(lines) + "\n"
		f.save(content, out_txt, mode="w+", type="txt")
		print(f"\nConfiguration saved to: {out_txt}")
		if not do_build_too:
			return

	print("\nStarting build process...")
	build(**config)


def _parse_config_file(config_file):
	f = File(password="", encode=False, aes=False)
	if not f.check(config_file):
		return None, None
	text = f.load(config_file, mode="r+", type="txt")
	if not text:
		return None, None
	lines = []
	for line in text.splitlines():
		s = line.strip()
		if not s or s.startswith(("#", "//", "!", "@")):
			continue
		lines.append(s)
	if not lines:
		return None, None
	is_kv = any("=" in line and not line.startswith("[") for line in lines)
	if is_kv:
		config = {
			"PROJECT": None, "PROJECT_FULL_NAME": None, "args_compile": [], "data": [],
			"rename_file": None, "packet": False, "zstandard": True, "mode": "pyinstaller",
			"platforms": None, "arch": None, "log": False, "workers": None,
			"error_mode": 1, "use_g2rt_tk": True, "check": True, "test_run": False,
			"preserve_user_files": None, "scoped_overrides": []
		}
		key_map = {
			"project": "PROJECT", "file": "PROJECT",
			"project_full_name": "PROJECT_FULL_NAME", "full_name": "PROJECT_FULL_NAME",
			"args_compile": "args_compile", "args": "args_compile",
			"data": "data", "rename_file": "rename_file", "rename": "rename_file",
			"packet": "packet", "zstandard": "zstandard",
			"mode": "mode", "tool": "mode", "tools": "mode",
			"platform": "platforms", "platforms": "platforms", "os": "platforms",
			"arch": "arch", "log": "log", "logfile": "log", "log_file": "log",
			"workers": "workers", "jobs": "workers", "cpu": "workers", "cpu_limit": "workers", "threads": "workers",
			"error_mode": "error_mode", "error": "error_mode", "errors": "error_mode", "traceback": "error_mode", "show_error": "error_mode",
			"use_g2rt_tk": "use_g2rt_tk", "g2rt_tk": "use_g2rt_tk", "use_g2rt_toolkit": "use_g2rt_tk",
			"check": "check", "preflight": "check", "verify": "check",
			"test_run": "test_run", "smoke_test": "test_run", "dry_run": "test_run",
			"preserve_user_files": "preserve_user_files", "preserve_config": "preserve_user_files", "keep_files": "preserve_user_files"
		}
		for line in lines:
			if "=" not in line:
				continue
			k_raw, v = line.split("=", 1)
			if "#" in v and not ("'" in v or '"' in v):
				v = v.split("#", 1)[0]
			k_clean = k_raw.strip()
			val = parse_val(v)
			scoped_m = _SCOPED_KEY_RE.match(k_clean)
			if scoped_m:
				base_k = scoped_m.group(1).strip().lower()
				sel_str = scoped_m.group(2).strip()
				selectors = [s.strip().strip("'\"").lower() for s in sel_str.split(",") if s.strip()]
				if base_k in key_map and selectors:
					config["scoped_overrides"].append((key_map[base_k], selectors, val))
				continue
			k = k_clean.lower()
			if k in key_map:
				canonical = key_map[k]
				if canonical in _ADDITIVE_CONFIG_KEYS and config.get(canonical):
					config[canonical] = _merge_list_unique(config[canonical], val)
				else:
					config[canonical] = val
		return "kv", config
	if len(lines) < 6:
		return "invalid", None
	return "legacy", [parse_val(line) for line in lines]


def work(config_file):
	# Exit silently without complaining about build.txt when inside a BeeWare/Android child process
	if os.environ.get("PYAG_BUILDING_ANDROID") == "1" or os.environ.get("PYAG_BUILDING_BEEWARE") == "1" or "briefcase" in " ".join(sys.argv).lower():
		return

	kind, parsed = _parse_config_file(config_file)
	if kind is None:
		cwd_lower = os.getcwd().lower()
		if "android" in cwd_lower or "beeware" in cwd_lower or "projects" in cwd_lower:
			return
		print(f"Error: Config file '{config_file}' not found or empty!")
		return
	if kind == "invalid":
		print("Error: not true type of compile building config pyaudiogaming needs!")
		return
	if kind == "kv":
		build(**parsed)
	else:
		build(*parsed)


def _run_preflight_cli(target, test_run=False):
	cand = target
	if not cand.endswith(".txt") and os.path.exists(cand + ".txt"):
		cand += ".txt"
	if os.path.isfile(cand) and cand.endswith(".txt"):
		kind, parsed = _parse_config_file(os.path.abspath(cand))
		if kind == "kv":
			plats = parsed.get("platforms")
			t_os = _normalize_os_token(plats[0] if isinstance(plats, list) and plats else (plats or sys_checker.get_platform()["os"]))
			os_cfg = _resolve_scoped_config(parsed, parsed.get("scoped_overrides"), t_os, target_arch=None)
			raw_arch = os_cfg.get("arch")
			eff_arch = raw_arch[0] if isinstance(raw_arch, list) and raw_arch else (raw_arch or _default_arch_for_os(t_os))
			cfg = _resolve_scoped_config(parsed, parsed.get("scoped_overrides"), t_os, target_arch=eff_arch)
			proj = cfg["PROJECT"] or cfg["PROJECT_FULL_NAME"]
			data = cfg.get("data") or []
			cleaned_args, _, _ = _extract_find_libs_args(cfg.get("args_compile") or [])
			reqs = [a for a in cleaned_args if not str(a).startswith("-")]
			preflight_check(proj, data=data, target_os=t_os, extra_reqs=reqs, test_run=test_run)
			return
		elif kind == "legacy" and parsed:
			preflight_check(parsed[0], data=parsed[3] if len(parsed) > 3 else [], test_run=test_run)
			return
	preflight_check(target, test_run=test_run)


if __name__ == "__main__":
	if len(sys.argv) < 2:
		sys.exit(0)

	user_input = sys.argv[1].strip()

	# Intercept Briefcase subcommands if mistakenly routed into compile.py
	briefcase_subcommands = {"new", "dev", "upgrade", "update", "open", "build", "run", "package", "publish", "log", "--version", "-V", "--help", "-h"}
	if user_input.lower() in briefcase_subcommands:
		sys.exit(0)
	if user_input.lower() == "create" and len(sys.argv) > 2 and sys.argv[2].lower() in ("android", "ios", "windows", "linux", "macos", "web"):
		sys.exit(0)

	if user_input.lower() == "make":
		interactive_make()
	elif user_input.lower() in ("check", "test"):
		target_arg = sys.argv[2] if len(sys.argv) > 2 else "build.txt"
		_run_preflight_cli(target_arg, test_run=(user_input.lower() == "test"))
	elif user_input.lower() == "create":
		target_file = sys.argv[2] if len(sys.argv) > 2 else "build.txt"
		if "." not in target_file:
			target_file += ".txt"
		create_template(target_file, legacy=False)
	elif user_input.lower() == "create2":
		target_file = sys.argv[2] if len(sys.argv) > 2 else "build.txt"
		if "." not in target_file:
			target_file += ".txt"
		create_template(target_file, legacy=True)
	else:
		config_file = user_input
		if not config_file.endswith(".txt") and os.path.exists(config_file + ".txt"):
			config_file += ".txt"
		
		config_file = os.path.abspath(config_file)
		if os.path.isfile(config_file):
			work(config_file)
		else:
			sys.exit(0)
