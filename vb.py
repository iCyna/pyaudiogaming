# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Accessible virtual form, input, and dialog controls over SDL/audio.
# Supports Windows, Linux, macOS, Android, and iOS.

import locale, math, os, re, sys, time, unicodedata, webbrowser, pygame
from copy import deepcopy
from .sound_pool import playsingle
from .utils import get_window, open_url as _open_url
from . import system
try:
	from . import haptics as _haptics
except Exception:
	_haptics = None

_HAPTICS_ENABLED = False


def _haptic_preset(name):
	if _HAPTICS_ENABLED and _haptics is not None:
		try: _haptics.preset(name)
		except Exception: pass


# ---------------------------------------------------------------------------
# Neutral OS-Aware Virtual Keyboard, Unicode NFC Composer, Multi-Granularity Navigator & Clipboard History
# ---------------------------------------------------------------------------

LANG_LABELS = {
	"en": "English", "fr": "French", "de": "German", "es": "Spanish",
	"pt": "Portuguese", "it": "Italian", "ru": "Russian", "uk": "Ukrainian",
	"pl": "Polish", "tr": "Turkish", "el": "Greek", "vi": "Vietnamese",
}

_WIN_LANG_ID_MAP = {
	0x09: "en", 0x0C: "fr", 0x07: "de", 0x0A: "es", 0x16: "pt",
	0x10: "it", 0x19: "ru", 0x22: "uk", 0x15: "pl", 0x1F: "tr", 0x08: "el", 0x2A: "vi",
}

KEYBOARD_LAYOUTS = {
	"en": [list("qwertyuiop"), list("asdfghjkl"), ["SHIFT"] + list("zxcvbnm") + ["BKSP"], ["MODE_NUM", "LANG", "SPACE", ".", "DONE"]],
	"fr": [list("azertyuiop"), list("qsdfghjklm"), ["SHIFT"] + list("wxcvbn") + ["'", "BKSP"], ["MODE_NUM", "LANG", "SPACE", ".", "DONE"]],
	"de": [list("qwertzuiopü"), list("asdfghjklöä"), ["SHIFT"] + list("yxcvbnmß") + ["BKSP"], ["MODE_NUM", "LANG", "SPACE", ".", "DONE"]],
	"es": [list("qwertyuiop"), list("asdfghjklñ"), ["SHIFT"] + list("zxcvbnm") + ["BKSP"], ["MODE_NUM", "LANG", "SPACE", ".", "DONE"]],
	"ru": [list("йцукенгшщзх"), list("фывапролджэ"), ["SHIFT"] + list("ячсмитьбю") + ["BKSP"], ["MODE_NUM", "LANG", "SPACE", ".", "DONE"]],
	"el": [list("ςερτυθιοπ"), list("ασδφγηξκλ"), ["SHIFT"] + list("ζχψωβνμ") + ["BKSP"], ["MODE_NUM", "LANG", "SPACE", ".", "DONE"]],
}

_VKB_PAGE_LAYOUTS = {
	"numeric": [list("1234567890"), ["-", "/", ":", ";", "(", ")", "$", "&", "@", "\""], ["MODE_SYM", ".", ",", "?", "!", "'", "_", "BKSP"], ["MODE_ABC", "LANG", "SPACE", "MODE_ACC", "DONE"]],
	"symbols": [["[", "]", "{", "}", "#", "%", "^", "*", "+", "="], ["_", "\\", "|", "~", "<", ">", "€", "£", "¥", "•"], ["MODE_NUM", ".", ",", "?", "!", "'", "/", "BKSP"], ["MODE_ABC", "LANG", "SPACE", "MODE_EMOJI", "DONE"]],
	"diacritics": [
		["\u0301", "\u0300", "\u0309", "\u0303", "\u0323", "\u0302", "\u0306", "\u031B", "\u0308", "\u030A"],
		["\u0304", "\u030C", "\u0327", "\u0307", "\u0328", "\u030B", "\u030F", "đ", "ß", "ñ"],
		["MODE_NUM", "ç", "æ", "ø", "ł", "œ", "þ", "BKSP"],
		["MODE_ABC", "LANG", "SPACE", "MODE_EMOJI", "DONE"],
	],
	"emoji": [["😀", "😄", "😊", "😉", "😍", "🤔", "😢", "😡", "😎", "🙏"], ["👍", "👎", "👏", "🙌", "🤝", "✌️", "👌", "❤️", "🔥", "⭐"], ["MODE_NUM", "✨", "💯", "✅", "❌", "⚠️", "🎉", "BKSP"], ["MODE_ABC", "LANG", "SPACE", "MODE_SYM", "DONE"]],
}

_VKB_KEY_WEIGHTS = {"SHIFT": 1.5, "BKSP": 1.5, "DONE": 1.5, "ENTER": 1.4, "SPACE": 3.6, "MODE_NUM": 1.3, "MODE_SYM": 1.3, "MODE_ABC": 1.3, "MODE_EMOJI": 1.2, "MODE_ACC": 1.2, "LANG": 1.3}
_VKB_SPECIAL_SPEECH = {"SHIFT": "shift", "BKSP": "backspace", "SPACE": "space", "DONE": "done", "ENTER": "new line", "MODE_NUM": "numbers", "MODE_SYM": "symbols", "MODE_ABC": "letters", "MODE_EMOJI": "emoji", "MODE_ACC": "accents", "LANG": "language"}
_VKB_COMPOSERS = {}
GRANULARITIES = ("character", "word", "line", "sentence", "paragraph")
_DEFAULT_WORD_PUNCT = ".,!?;:()[]{}\"'/-\\|@#$%^&*+=<>~`"


def _parse_access_key(label):
	"""Parse Windows/Qt/GTK '&Label' mnemonic into (clean_label, hotkey_char_or_None)."""
	s = str(label or "")
	if "&" not in s:
		return s, None
	s_esc = s.replace("&&", "\x00")
	m = re.search(r"&([^\s&])", s_esc)
	if not m:
		return s_esc.replace("\x00", "&"), None
	hk = m.group(1).lower()
	clean = (s_esc[:m.start()] + m.group(1) + s_esc[m.end():]).replace("\x00", "&")
	return clean, hk


def _char_class(ch, punct=_DEFAULT_WORD_PUNCT):
	if ch.isspace():
		return 0
	if ch in punct:
		return 2
	return 1


def _word_span_left(line, x, punct=_DEFAULT_WORD_PUNCT):
	"""Return (new_x, word_text) moving left by one word boundary (NVDA/Windows standard)."""
	if x <= 0:
		return 0, ""
	nx = x
	while nx > 0 and line[nx - 1].isspace():
		nx -= 1
	if nx == 0:
		return 0, line[0:x]
	cls = _char_class(line[nx - 1], punct)
	while nx > 0 and _char_class(line[nx - 1], punct) == cls:
		nx -= 1
	return nx, line[nx:x].strip() or line[nx:x]


def _word_span_right(line, x, punct=_DEFAULT_WORD_PUNCT):
	"""Return (new_x, word_text) moving right by one word boundary (NVDA/Windows standard)."""
	n = len(line)
	if x >= n:
		return n, ""
	nx = x
	if not line[nx].isspace():
		cls = _char_class(line[nx], punct)
		while nx < n and _char_class(line[nx], punct) == cls:
			nx += 1
	while nx < n and line[nx].isspace():
		nx += 1
	return nx, line[x:nx].strip() or line[x:nx]


def _current_word_at(line, x, punct=_DEFAULT_WORD_PUNCT):
	"""Return the word under or immediately before cursor x on a line."""
	if not line:
		return ""
	n = len(line)
	idx = min(max(0, x), n - 1)
	if line[idx].isspace() and idx > 0 and not line[idx - 1].isspace():
		idx -= 1
	if line[idx].isspace():
		return ""
	cls = _char_class(line[idx], punct)
	s = idx
	while s > 0 and _char_class(line[s - 1], punct) == cls:
		s -= 1
	e = idx + 1
	while e < n and _char_class(line[e], punct) == cls:
		e += 1
	return line[s:e]


def register_keyboard_layout(lang_code, rows, label=None):
	"""Register or override a language keyboard layout (4 rows of key tokens)."""
	code = str(lang_code).strip().lower()
	if code and rows:
		KEYBOARD_LAYOUTS[code] = [list(r) for r in rows]
		if label:
			LANG_LABELS[code] = str(label)


def register_composer(lang_code, composer_fn):
	"""Register an optional input composer fn(prefix, ch) -> (new_prefix, composed_bool) for any language."""
	code = str(lang_code).strip().lower()
	if code and callable(composer_fn):
		_VKB_COMPOSERS[code] = composer_fn


def compose_unicode_nfc(prefix, ch):
	"""Universal Unicode NFC combining-mark composer (works for all scripts with zero language bias)."""
	if not prefix or not ch or len(ch) != 1:
		return prefix + ch, False
	if unicodedata.combining(ch):
		combined = unicodedata.normalize("NFC", prefix[-1] + ch)
		return prefix[:-1] + combined, True
	return prefix + ch, False


def detect_os_keyboard_languages():
	"""Auto-detect enabled keyboard languages from OS (Android / iOS / Windows / locale)."""
	langs = []
	def _add(raw):
		if not raw: return
		c = re.split(r"[-_.\s@]", str(raw).strip().lower())[0]
		if len(c) in (2, 3) and c.isalpha() and c not in langs:
			langs.append(c)

	if "ANDROID_ARGUMENT" in os.environ or hasattr(sys, "getandroidapilevel"):
		try:
			from java import jclass
			app = jclass("android.app.ActivityThread").currentApplication()
			if app is not None:
				imm = app.getSystemService("input_method")
				if imm is not None:
					cur_sub = imm.getCurrentInputMethodSubtype()
					if cur_sub is not None: _add(str(cur_sub.getLanguageTag() or cur_sub.getLocale() or ""))
					im_list = imm.getEnabledInputMethodList()
					if im_list is not None:
						for idx in range(im_list.size()):
							subs = imm.getEnabledInputMethodSubtypeList(im_list.get(idx), True)
							if subs is not None:
								for sidx in range(subs.size()):
									st = subs.get(sidx)
									if str(st.getMode() or "") == "keyboard":
										_add(str(st.getLanguageTag() or st.getLocale() or ""))
		except Exception:
			pass
		try:
			from java import jclass
			_add(str(jclass("java.util.Locale").getDefault().getLanguage()))
		except Exception:
			pass
	elif sys.platform == "ios":
		try:
			from rubicon.objc import ObjCClass
			for m in (ObjCClass("UITextInputMode").activeInputModes or ()):
				_add(str(getattr(m, "primaryLanguage", "") or ""))
			for item in (ObjCClass("NSLocale").preferredLanguages or ()):
				_add(str(item))
		except Exception:
			pass
	elif sys.platform == "win32":
		try:
			import ctypes
			u32 = ctypes.windll.user32
			cnt = u32.GetKeyboardLayoutList(0, None)
			if cnt > 0:
				buf = (ctypes.c_void_p * cnt)()
				u32.GetKeyboardLayoutList(cnt, buf)
				for hkl in buf:
					if hkl and (int(hkl) & 0x3FF) in _WIN_LANG_ID_MAP:
						_add(_WIN_LANG_ID_MAP[int(hkl) & 0x3FF])
		except Exception:
			pass
	try:
		_add(locale.getlocale()[0] or "")
	except Exception:
		pass
	if "en" not in langs:
		langs.append("en")
	return langs or ["en"]


def _lines_to_offset(lines, x, y):
	off = sum(len(lines[r]) + 1 for r in range(min(y, len(lines))))
	return off + min(x, len(lines[y])) if 0 <= y < len(lines) else off


def _offset_to_xy(lines, off):
	rem = max(0, int(off))
	for r, ln in enumerate(lines):
		if rem <= len(ln): return rem, r
		rem -= len(ln) + 1
	return len(lines[-1]), len(lines) - 1


def navigate_text(lines, x, y, direction, granularity="character"):
	"""Move cursor by direction (-1/+1) at granularity (character/word/line/sentence/paragraph)."""
	full_text, cur_off = "\n".join(lines), _lines_to_offset(lines, x, y)
	n_len = len(full_text)
	if granularity == "character":
		if direction < 0:
			if cur_off <= 0: return 0, 0, "", True
			nxt = cur_off - 1; nx, ny = _offset_to_xy(lines, nxt); ch = full_text[nxt]
			return nx, ny, ("new line" if ch == "\n" else ("space" if ch == " " else ch)), False
		if cur_off >= n_len:
			nx, ny = _offset_to_xy(lines, n_len); return nx, ny, "", True
		nxt = cur_off + 1; nx, ny = _offset_to_xy(lines, nxt); ch = full_text[nxt] if nxt < n_len else "end"
		return nx, ny, ("new line" if ch == "\n" else ("space" if ch == " " else ch)), False

	if granularity == "word": spans = [(m.start(), m.end()) for m in re.finditer(r"\S+", full_text)]
	elif granularity == "line":
		spans, pos = [], 0
		for part in full_text.split("\n"):
			spans.append((pos, pos + len(part))); pos += len(part) + 1
	elif granularity == "sentence":
		spans = [(m.start(), m.end()) for m in re.finditer(r"[^.!?\n]+[.!?]?", full_text) if m.group(0).strip()]
	elif granularity == "paragraph":
		spans = [(m.start(), m.end()) for m in re.finditer(r"(?:[^\n]+(?:\n(?!\s*\n)[^\n]+)*)", full_text) if m.group(0).strip()]
	else:
		spans = []
	if not spans: return x, y, "", True

	cur_idx = 0
	for idx, (s, e) in enumerate(spans):
		if cur_off < s: cur_idx = max(0, idx - 1) if direction > 0 else idx; break
		if s <= cur_off <= e: cur_idx = idx; break
		cur_idx = idx
	if direction > 0:
		if cur_off >= spans[-1][0] and cur_idx == len(spans) - 1:
			nx, ny = _offset_to_xy(lines, spans[-1][1])
			return nx, ny, full_text[spans[-1][0]:spans[-1][1]].strip(), cur_off >= spans[-1][1]
		target_idx = cur_idx + 1 if cur_off >= spans[cur_idx][0] and (cur_idx + 1 < len(spans)) else cur_idx
	else:
		if cur_off <= spans[0][0] and cur_idx == 0:
			return 0, 0, full_text[spans[0][0]:spans[0][1]].strip(), True
		target_idx = cur_idx - 1 if cur_off <= spans[cur_idx][0] and cur_idx > 0 else cur_idx
	s, e = spans[target_idx]; nx, ny = _offset_to_xy(lines, s)
	return nx, ny, full_text[s:e].strip(), False


class ClipboardHistory:
	def __init__(self, max_items=15):
		self.max_items, self.items = max(1, int(max_items)), []

	def push(self, text):
		s = str(text or "")
		if not s: return
		if s in self.items: self.items.remove(s)
		self.items.insert(0, s)
		if len(self.items) > self.max_items: self.items = self.items[:self.max_items]

	def list_items(self):
		return list(self.items)


CLIPBOARD_HISTORY = ClipboardHistory()


class VirtualKeyboard:
	"""Language-neutral OS-aware 4-row touch virtual keyboard with 3-state Shift,
	1-tap lift / 2-tap double-tap modes, Unicode NFC diacritics, and pluggable composers."""

	def __init__(self, number_only=False, single_tap_type=True, langs=None, composers=None, top_ratio=0.42, multiline=False, labels=None):
		self.langs = list(langs) if langs else detect_os_keyboard_languages()
		self.lang_idx, self.page = 0, ("numeric" if number_only else "letters")
		self.shift_state = 0  # 0 = off, 1 = on (1 char), 2 = caps lock
		self.single_tap_type = bool(single_tap_type)
		self.multiline = bool(multiline)
		self.labels = dict(labels or {})
		self.composers = {**_VKB_COMPOSERS, **(composers or {})}
		self.top_ratio = float(top_ratio)
		self.active_finger = self.split_finger = self.hover_key = self.focused_key = None
		self._down_pos = None
		self._down_ts = 0.0
		self._moved = False
		self._pending_tap_key = None
		self._pending_tap_pos = None
		self._pending_tap_ts = 0.0

	@property
	def current_lang(self):
		return self.langs[self.lang_idx % len(self.langs)] if self.langs else "en"

	def current_rows(self):
		base = _VKB_PAGE_LAYOUTS[self.page] if self.page in _VKB_PAGE_LAYOUTS else KEYBOARD_LAYOUTS.get(self.current_lang, KEYBOARD_LAYOUTS["en"])
		if not self.multiline:
			return base
		rows = [list(r) for r in base]
		if rows and "ENTER" not in rows[-1]:
			if "DONE" in rows[-1]:
				idx = rows[-1].index("DONE")
				rows[-1].insert(idx, "ENTER")
			else:
				rows[-1].append("ENTER")
		return rows

	def display_label(self, tok):
		lbl_map = {"LANG": self.current_lang.upper(), "BKSP": "Del", "SPACE": "Space", "DONE": "Done", "ENTER": "↵", "MODE_NUM": "123", "MODE_SYM": "#+=", "MODE_ABC": "ABC", "MODE_EMOJI": "Emoji", "MODE_ACC": "Acc"}
		if tok == "SHIFT": return "CAPS" if self.shift_state == 2 else ("SHIFT*" if self.shift_state == 1 else "Shift")
		if tok in lbl_map: return lbl_map[tok]
		if len(tok) == 1 and unicodedata.combining(tok): return "\u25CC" + tok
		if self.page in ("letters", "diacritics") and self.shift_state > 0 and len(tok) == 1 and tok.isalpha(): return tok.upper()
		return tok

	def spoken_label(self, tok):
		sp_map = {**_VKB_SPECIAL_SPEECH, **(self.labels.get("vkb-special-labels") or {})}
		if tok == "LANG":
			return (self.labels.get("vkb-lang-text") or "language %s") % LANG_LABELS.get(self.current_lang, self.current_lang)
		if tok == "SHIFT":
			if self.shift_state == 2: return self.labels.get("vkb-caps-on-text") or "caps lock on"
			if self.shift_state == 1: return self.labels.get("vkb-shift-on-text") or "shift on"
			return self.labels.get("vkb-shift-off-text") or "shift off"
		if tok in sp_map: return sp_map[tok]
		if len(tok) == 1 and unicodedata.combining(tok): return _unicode_label(tok)
		if self.page in ("letters", "diacritics") and self.shift_state > 0 and len(tok) == 1 and tok.isalpha():
			return (self.labels.get("vkb-capital-text") or "capital %s") % tok.upper()
		return tok

	def key_at(self, nx, ny):
		if ny < self.top_ratio or ny > 1.0 or nx < 0.0 or nx > 1.0: return None
		rows = self.current_rows()
		r_idx = min(len(rows) - 1, max(0, int(((ny - self.top_ratio) / max(0.01, 1.0 - self.top_ratio)) * len(rows))))
		row = rows[r_idx]
		weights = [_VKB_KEY_WEIGHTS.get(k, 1.0) for k in row]
		target_x, acc = nx * sum(weights), 0.0
		for k, w in zip(row, weights):
			acc += w
			if target_x <= acc: return k
		return row[-1]

	def cycle_shift(self):
		self.shift_state = (self.shift_state + 1) % 3
		return "shift on" if self.shift_state == 1 else ("caps lock on" if self.shift_state == 2 else "shift off")

	def cycle_lang(self):
		if len(self.langs) > 1: self.lang_idx = (self.lang_idx + 1) % len(self.langs)
		return LANG_LABELS.get(self.current_lang, self.current_lang)

	def compose_char(self, prefix, ch):
		fn = self.composers.get(self.current_lang) or self.composers.get("*")
		if callable(fn):
			return fn(prefix, ch)
		return compose_unicode_nfc(prefix, ch)

	def activate_key(self, tok):
		if tok == "SHIFT": return "state", None, self.cycle_shift()
		if tok == "LANG": self.page = "letters"; return "state", None, self.cycle_lang()
		page_map = {"MODE_NUM": ("numeric", "numbers"), "MODE_SYM": ("symbols", "symbols"), "MODE_ACC": ("diacritics", "accents"), "MODE_EMOJI": ("emoji", "emoji")}
		if tok in page_map:
			self.page, msg = page_map[tok]; return "state", None, msg
		if tok == "MODE_ABC":
			self.page = "letters"; return "state", None, f"letters, {LANG_LABELS.get(self.current_lang, self.current_lang)}"
		if tok == "BKSP": return "backspace", None, ""
		if tok == "ENTER": return "newline", "\n", ""
		if tok == "DONE": return "done", None, ""
		if tok == "SPACE": return "char", " ", ""
		ch = tok.upper() if (self.page in ("letters", "diacritics") and self.shift_state > 0 and len(tok) == 1 and tok.isalpha()) else tok
		if self.page in ("letters", "diacritics") and self.shift_state == 1 and len(ch) == 1 and ch.isalpha():
			self.shift_state = 0
		return "char", ch, ""

	def flush_pending(self, say_fn=None):
		"""Commit pending 1-tap focus after double-tap timeout (TalkBack TouchExplorer model)."""
		if self._pending_tap_key is not None and self.active_finger is None:
			if (time.monotonic() - self._pending_tap_ts) >= 0.28:
				k = self._pending_tap_key
				self._pending_tap_key = self._pending_tap_pos = None
				if k:
					self.focused_key = k
					if say_fn: say_fn(self.spoken_label(k))

	def handle_touch(self, ev_type, finger_id, nx, ny, say_fn=None, fdown=1792, fup=1793, fmotion=1794):
		# Split-tap: while primary finger explores/holds a key, tapping with a 2nd finger activates immediately
		if self.active_finger is not None and finger_id != self.active_finger:
			if ev_type == fdown:
				self.split_finger = finger_id
			elif ev_type == fup and finger_id == self.split_finger:
				self.split_finger = None
				target_k = self.hover_key or self.focused_key
				if target_k:
					self.focused_key = target_k
					return self.activate_key(target_k)
			return None

		if ev_type == fdown:
			if ny < self.top_ratio: return None
			self.active_finger = finger_id
			self._down_pos = (nx, ny)
			self._down_ts = time.monotonic()
			self._moved = False
			k = self.key_at(nx, ny)
			self.hover_key = k
			if self.single_tap_type:
				if k:
					self.focused_key = k
					if say_fn: say_fn(self.spoken_label(k))
				return None
			# 2-tap mode: if Tap 2 arrives within timeout & double-tap slop, do NOT change focused_key or speak!
			if self._pending_tap_key is not None:
				p_dist = math.hypot(nx - self._pending_tap_pos[0], ny - self._pending_tap_pos[1]) if self._pending_tap_pos else 0.0
				if (self._down_ts - self._pending_tap_ts) > 0.28 or p_dist > 0.14:
					old_k = self._pending_tap_key
					self._pending_tap_key = self._pending_tap_pos = None
					if old_k:
						self.focused_key = old_k
						if say_fn: say_fn(self.spoken_label(old_k))
			return None

		if ev_type == fmotion and finger_id == self.active_finger:
			dist = math.hypot(nx - self._down_pos[0], ny - self._down_pos[1]) if self._down_pos else 0.0
			if dist > 0.025:
				was_moved = self._moved
				self._moved = True
				self._pending_tap_key = self._pending_tap_pos = None
				k = self.key_at(nx, ny)
				if (not was_moved) or (k != self.hover_key):
					self.hover_key = k
					if k:
						self.focused_key = k
						if say_fn: say_fn(self.spoken_label(k))
			return None

		if ev_type == fup and finger_id == self.active_finger:
			k = self.key_at(nx, ny) or self.hover_key
			was_moved = self._moved
			self.active_finger = self.hover_key = self._down_pos = None
			self._moved = False
			if self.single_tap_type:
				if not k: return None
				self.focused_key = k
				return self.activate_key(k)
			# 2-tap mode (Google TalkBack / VoiceOver standard):
			# - Slide/explore onto a key -> focuses & speaks that key in real time
			# - Single tap on a key -> after 280ms, focuses & speaks that exact key
			# - Double-tap ANYWHERE on the keyboard -> activates current focused_key without switching focus!
			if was_moved:
				if k: self.focused_key = k
				self._pending_tap_key = self._pending_tap_pos = None
				return None
			now = time.monotonic()
			if self._pending_tap_key is not None and (now - self._pending_tap_ts) <= 0.28:
				pending_k = self._pending_tap_key
				self._pending_tap_key = self._pending_tap_pos = None
				target_k = self.focused_key if self.focused_key is not None else (pending_k or k)
				if target_k:
					self.focused_key = target_k
					return self.activate_key(target_k)
				return None
			self._pending_tap_key = k
			self._pending_tap_pos = (nx, ny)
			self._pending_tap_ts = now
		return None


def _unicode_label(ch):
	"""Return a neutral, language-unbiased descriptive name for any symbol/emoji."""
	if not ch: return ""
	if len(ch) == 1:
		try: return unicodedata.name(ch).lower()
		except ValueError: return ch
	names = []
	for c in ch:
		if ord(c) in (0xFE0F, 0x200D): continue
		try: names.append(unicodedata.name(c).lower())
		except ValueError: names.append(c)
	return " ".join(names) if names else ch


# Neutral, general-purpose virtual keyboard layouts (zero language or genre bias).
# Applications may override or extend via INPUT_CONFIG["custom_keyboards"].
VIRTUAL_KEYBOARDS = {
	"numeric": {
		"Digits & Math": ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", ".", ",", "+", "-", "*", "/", "=", "%", "(", ")", ":", "#"],
	},
	"symbols": {
		"Punctuation": ["!", "?", "@", "#", "&", "_", "~", "^", "|", "\\", "/", ":", ";", "'", "\"", "`", "(", ")", "[", "]", "{", "}", "<", ">", "…", "•", "·", "«", "»", "—", "–"],
		"Currency & Legal": ["$", "€", "£", "¥", "¢", "₹", "₩", "₫", "©", "®", "™", "§", "¶", "°", "‰"],
		"Math & Arrows": ["±", "×", "÷", "≠", "≈", "≤", "≥", "∞", "√", "π", "∑", "∆", "µ", "←", "→", "↑", "↓", "↔", "↕", "✓", "✗", "★", "☆"],
	},
	"emoji": {
		"Smileys": ["😀", "😄", "😊", "😉", "😍", "🤔", "😮", "😢", "😡", "😴", "😎", "🥳", "😅", "🙏"],
		"Gestures": ["👍", "👎", "👏", "🙌", "🤝", "✌️", "👌", "☝️", "👉", "👈", "✋", "👋"],
		"Hearts & Mood": ["❤️", "🧡", "💛", "💚", "💙", "💜", "🤍", "💔", "✨", "⭐", "🔥", "💯"],
		"Nature": ["☀️", "🌙", "☁️", "🌧️", "⚡", "❄️", "🌈", "🌸", "🌿", "🌳", "🌊", "🌍"],
		"Objects & Signs": ["📌", "📎", "📝", "📁", "🔍", "🔔", "🔒", "🔓", "🔑", "⚙️", "💡", "⏰", "✅", "❌", "⚠️", "ℹ️"],
	},
}

INPUT_CONFIG = {
	"callback-default": None, "read char": True, "read word": True, "readonly": False,
	"read_word_on_punct": True, "read_word_on_newline": True, "speech_with_sound": True,
	"word_boundary_punct": _DEFAULT_WORD_PUNCT, "page_step": 10,
	"multiline": True, "number_only": False, "max_length": 0, "placeholder": "",
	"announce_type": False, "suggestions": [], "autocomplete": True,
	"keyboard_modes": ["standard", "numeric", "symbols", "emoji"],
	"custom_keyboards": {},
	"keyboard-mode-text": "keyboard mode: %s",
	"use_os_keyboard": False, "haptics": False, "release_fullscreen": False, "auto_unfullkeyboard": True,
	"vkb_enabled": None, "vkb_single_tap_type": False, "vkb_composers": {},
	"edit-text": "edit", "readonly-text": "read only", "multiline-text": "multi line",
	"password-text": "password", "number-text": "number only",
	"suggestion-text": "%d suggestions, %s",
	"permissions": [-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14],
	"blank-sound": None, "write-sound": None, "capital write-sound": None, "delete-sound": None,
	"space-sound": None, "new line-sound": None, "open-sound": None, "confirm-sound": None,
	"exit-sound": None, "edge text-sound": None, "move text-sound": None, "move line-sound": None,
	"move word-sound": None, "page-sound": None, "home-end-sound": None,
	"find-sound": None, "not-found-sound": None,
	"undo-sound": None, "redo-sound": None, "cut-sound": None, "copy-sound": None, "paste-sound": None,
	"suggest-sound": None, "cannot write-sound": None, "cannot capital write-sound": None,
	"cannot read-sound": None, "cannot delete-sound": None, "cannot undo-sound": None,
	"cannot redo-sound": None, "cannot cut-sound": None, "cannot copy-sound": None, "cannot paste-sound": None,
	"blank-text": "blank", "space-text": "%s space", "space-only-text": "space", "new line-text": "line feed",
	"capital-text": "CAPITAL %s", "delete-text": "%s deleting", "unselected-text": "Unselected",
	"select all-text": "%s selected", "select max-text": "%d characters", "select max all-text": "all",
	"select max all": -1, "select all-sound": None, "cannot write-text": "read only",
	"cannot capital write-text": "", "cannot read-text": "star", "cannot delete-text": "read only",
	"cannot newline-text": "single line",
	"cannot undo-text": "", "cannot redo-text": "", "cannot cut-text": "No cutting allowed here",
	"cannot copy-text": "No copying allowed here", "cannot paste-text": "No pasting allowed here",
	"copied-text": "copied", "cut-text": "cut", "pasted-text": "pasted",
	"clipboard-empty-text": "clipboard empty", "clipboard-history-text": "clipboard history",
	"clipboard-history-empty-text": "clipboard history empty",
	"undo-text": "undo", "redo-text": "redo",
	"end-of-line-text": "end of line", "start-of-text-text": "start of text", "end-of-text-text": "end of text",
	"selected-to-start-text": "selected to start", "selected-to-end-text": "selected to end",
	"selection-started-text": "selection started", "selection-stopped-text": "selection stopped",
	"no-selection-text": "no selection",
	"password-visible-text": "password visible", "password-hidden-text": "password hidden",
	"os-keyboard-on-text": "OS keyboard on", "vkb-on-text": "virtual keyboard on",
	"vkb-1tap-text": "1-tap lift typing", "vkb-2tap-text": "2-tap typing",
	"edit-actions-text": "edit actions", "cancelled-text": "cancelled", "closed-text": "closed",
	"done-text": "done", "cancel-text": "cancel",
	"find-prompt-text": "Find", "not-found-text": "not found",
	"goto-line-prompt-text": "Go to line", "invalid-line-text": "invalid line",
	"cursor-info-text": "line %d of %d, column %d, %d characters",
	"remaining-chars-text": "%d remaining",
	"font-info-text": "font %s, size %d, keyboard %s",
	"granularity-labels": {"character": "character", "word": "word", "line": "line", "sentence": "sentence", "paragraph": "paragraph"},
	"vkb-special-labels": dict(_VKB_SPECIAL_SPEECH),
	"vkb-shift-off-text": "shift off", "vkb-shift-on-text": "shift on", "vkb-caps-on-text": "caps lock on",
	"vkb-lang-text": "language %s", "vkb-capital-text": "capital %s",
}

DIALOG_CONFIG = {
	"dialog-text": "dialog", "button-text": "button", "copied-text": "copied", "blank-text": "blank",
	"space-text": "space", "new line-text": "line feed", "sep-text": ", ",
	"line-info-text": "line %d of %d", "end-of-line-text": "end of line",
	"start-of-text-text": "start of text", "end-of-text-text": "end of text",
	"find-prompt-text": "Find", "not-found-text": "not found",
	"progress-text": "%d%%", "cancelled-text": "cancelled", "completed-text": "completed",
	"open-file-text": "Open File", "save-file-text": "Save File", "select-folder-text": "Select Folder",
	"filename-text": "File name", "ok-text": "OK", "cancel-text": "Cancel",
	"page_step": 10, "speech_with_sound": True,
	"granularity-labels": {"character": "character", "word": "word", "line": "line", "sentence": "sentence", "paragraph": "paragraph"},
	"open-sound": None, "move-sound": None, "close-sound": None,
	"confirm-sound": None, "cancel-sound": None, "edge-sound": None,
	"copy-sound": None, "progress-sound": None, "find-sound": None, "not-found-sound": None,
}

FORM_CONFIG = {
	"permissions": ["read", "move", "enter", "edit", "check", "cancel", "context", "copy", "quick_nav"],
	"release_fullscreen": False, "auto_unfullkeyboard": False,
	"button-text": "button", "check-text": "check box", "switch-text": "switch",
	"on-text": "on", "off-text": "off", "link-text": "link", "group-text": "grouping",
	"out-of-group-text": "out of %s", "page-text": "page", "unavailable-text": "unavailable",
	"required-text": "required", "list-text": "list", "multi_list-text": "multi select list",
	"input-text": "edit", "readonly-text": "read only", "multiline-text": "multi line",
	"number-text": "number only", "radio-text": "radio button", "combo-text": "combo box",
	"editable_combo-text": "editable combo box", "tree-text": "tree view",
	"dir_tree-text": "folder tree view", "slider-text": "slider", "spin-text": "spin box",
	"tab-text": "tab", "progress-text": "progress bar", "meter-text": "meter",
	"table-text": "table", "dialog-text": "dialog", "accordion-text": "section",
	"menu_bar-text": "menu bar", "menu-text": "menu", "submenu-text": "submenu",
	"menu_item-text": "menu item", "toolbar-text": "tool bar", "status_bar-text": "status bar",
	"date-text": "date picker", "time-text": "time picker", "hotkey-text": "shortcut",
	"heading-text": "heading level %d", "quote-text": "block quote", "note-text": "note",
	"emphasis-text": "emphasis", "frame-text": "grouping", "live-text": "alert",
	"selected-text": "selected", "unselected-text": "not selected",
	"context-text": "context menu", "checked-text": "checked",
	"unchecked-text": "not checked", "collapsed-text": "collapsed", "expanded-text": "expanded",
	"checked-count-text": "%d of %d selected", "all-selected-text": "all selected",
	"all-unselected-text": "all unselected", "items-count-text": "%d items",
	"no-match-text": "no match", "filtered-count-text": "%d matches",
	"press-hotkey-text": "press shortcut key", "hotkey-cleared-text": "none",
	"date-parts": ("year", "month", "day"), "time-parts": ("hour", "minute", "second"),
	"copied-text": "copied", "cannot-copy-text": "copying not allowed",
	"refreshed-text": "refreshed", "invalid-text": "invalid value",
	"access-key-text": "Alt+%s", "region-text": "%s", "row-summary-text": "row %d: %s",
	"level-text": "level %d", "row-text": "row %d", "col-text": "column %d",
	"table-size-text": "with %d rows and %d columns", "out-of-table-text": "out of table",
	"edge-table-text": "edge of table", "edge-text": "edge", "blank-text": "blank", "star-text": "star",
	"sep-text": ", ", "np-text": "%d of %d", "readNP": False, "password-text": "password",
	"readonly": False, "multiline": False, "number_only": False, "max_length": 0, "placeholder": "",
	"tab_page": None, "group": None, "accordion": None, "disabled": False, "hidden": False, "required": False,
	"auto_submit": True, "adjacent_submit": True, "auto_enter_input": True,
	"auto_validate": False, "quick_nav_enabled": True, "up_down_simple_nav": True,
	"page_step": 5, "typeahead": True, "typeahead_timeout": 700,
	"read_access_key": True, "wrap_focus": True,
	"table_read_header": True, "table_read_row_header": True, "table_read_coords": True, "table_cell_border": True,
	"color": None, "bg_color": None, "border_color": None, "font": None, "font_size": 17,
	"pos": None, "size": None, "border": 1, "margin": 6, "padding": 10, "level": 1,
	"focus-sound": None, "enter-sound": None, "check-sound": None, "edit-sound": None,
	"cancel-sound": None, "open-sound": None, "expand-sound": None, "collapse-sound": None,
	"context-sound": None, "slider-sound": None, "spin-sound": None, "tab-sound": None,
	"progress-sound": None, "meter-sound": None, "table-sound": None, "live-sound": None,
	"dialog-sound": None, "link-sound": None, "edge-sound": None, "wrap-sound": None,
	"copy-sound": None, "error-sound": None, "accordion-sound": None, "menu_bar-sound": None,
	"toolbar-sound": None, "date-sound": None, "time-sound": None, "hotkey-sound": None,
	"multi_list-sound": None, "quick_nav-sound": None,
	"label": "", "hint": "", "input": {}, "menu": {}, "context": [],
}


class _TouchEngine:
	"""Android TalkBack touch & double-tap-hold detector."""
	def __init__(self):
		self.taps, self.down_t, self.down_pos, self.holding, self.double_hold = [], 0.0, (0, 0), False, False

	def update(self, events):
		now, acts, self.double_hold = time.time(), [], False
		for e in events:
			if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and not getattr(e, "touch", False):
				self.down_t, self.down_pos, self.holding = now, e.pos, True
				self.taps = [t for t in self.taps if now - t[0] < 0.45] + [(now, e.pos)]
			elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and not getattr(e, "touch", False):
				if self.holding and now - self.down_t < 0.4:
					acts.append(("double_tap" if len(self.taps) >= 2 else "tap", e.pos))
					if len(self.taps) >= 2: self.taps.clear()
				self.holding = False
			elif e.type == pygame.MOUSEWHEEL:
				acts.append(("scroll", -e.y))
		# Double-tap and hold (>0.45s on 2nd tap) triggers context menu like Android/iOS
		if self.holding and len(self.taps) >= 2 and (now - self.down_t >= 0.45):
			self.double_hold, self.holding = True, False
			self.taps.clear()
			acts.append(("context_hold", self.down_pos))
		return acts


class _Renderer:
	"""Android Material Dark GUI renderer for Input, Message, Dialog, Table and Form."""
	_fonts, _rects = {}, {}
	_last_render_sig = None
	_last_render_rects = {}

	@classmethod
	def get_font(cls, size=17, bold=False, italic=False, name=None):
		if not pygame.font.get_init(): pygame.font.init()
		k = (name, size, bold, italic)
		if k not in cls._fonts:
			f_list = [name] if name else ["segoeui", "roboto", "arial", "tahoma", "consolas", "sans"]
			cls._fonts[k] = pygame.font.SysFont(f_list, size, bold=bold, italic=italic)
		return cls._fonts[k]

	@classmethod
	def get_surface(cls, wnd):
		for a in ("screen", "surface", "display", "surf", "window"):
			v = getattr(wnd, a, None)
			if isinstance(v, pygame.Surface): return v
		return pygame.display.get_surface()

	@classmethod
	def draw_message(cls, wnd, text, title="Dialog", buttons=("OK",), btn_idx=0):
		surf = cls.get_surface(wnd)
		if not surf: return {}
		w, h = surf.get_size()
		surf.fill((16, 18, 24))
		bw, bh = min(640, w - 40), min(300, h - 40)
		bx, by = (w - bw) // 2, (h - bh) // 2
		pygame.draw.rect(surf, (28, 31, 42), (bx, by, bw, bh), border_radius=12)
		pygame.draw.rect(surf, (95, 160, 255), (bx, by, bw, bh), 2, border_radius=12)
		surf.blit(cls.get_font(19, True).render(str(title), True, (120, 185, 255)), (bx + 22, by + 16))
		fnt, words, lines, cur = cls.get_font(17), str(text).split(" "), [], ""
		for wd in words:
			t = (cur + " " + wd).strip()
			if fnt.size(t)[0] <= bw - 44: cur = t
			else: lines.append(cur); cur = wd
		if cur: lines.append(cur)
		ty = by + 54
		for ln in lines[:6]:
			surf.blit(fnt.render(ln, True, (235, 238, 245)), (bx + 22, ty)); ty += 26
		btn_rects = {}
		total_w = len(buttons) * 108 - 12
		sx = bx + (bw - total_w) // 2
		for i, btxt in enumerate(buttons):
			r = pygame.Rect(sx + i * 108, by + bh - 50, 96, 36)
			foc = (i == btn_idx)
			pygame.draw.rect(surf, (65, 130, 230) if foc else (42, 46, 60), r, border_radius=8)
			pygame.draw.rect(surf, (255, 220, 90) if foc else (90, 100, 125), r, 2 if foc else 1, border_radius=8)
			ts = cls.get_font(16, True).render(str(btxt), True, (255, 255, 255))
			surf.blit(ts, (r.centerx - ts.get_width() // 2, r.centery - ts.get_height() // 2))
			btn_rects[i] = r
		pygame.display.flip()
		return btn_rects

	@classmethod
	def draw_input(cls, wnd, title, lines, x, y, norm_sel_fn, has_sel, password, config, suggs=None, s_idx=-1, vkb_obj=None):
		surf = cls.get_surface(wnd)
		if not surf: return {}
		sel_sig = norm_sel_fn() if has_sel else None
		vkb_sig = (vkb_obj.page, vkb_obj.current_lang, vkb_obj.shift_state, vkb_obj.hover_key, vkb_obj.focused_key) if vkb_obj is not None else None
		render_sig = ("input", id(surf), surf.get_size(), title, tuple(lines), x, y, sel_sig, bool(password), tuple(suggs or ()), s_idx, vkb_sig)
		if cls._last_render_sig == render_sig:
			return cls._last_render_rects
		w, h = surf.get_size()
		surf.fill(config.get("bg_color") or (16, 18, 24))
		pad, f_title, f_meta, f_txt = 24, cls.get_font(19, True), cls.get_font(14), cls.get_font(config.get("font_size", 18), name=config.get("font"))
		badges = [config.get("edit-text", "edit")]
		if config.get("readonly") or (0 not in config["permissions"] and -1 not in config["permissions"]): badges.append(config.get("readonly-text", "read only"))
		if password or config.get("password") or (isinstance(config.get("permissions"), (list, tuple, set)) and any(isinstance(x, int) for x in config["permissions"]) and 2 not in config["permissions"] and -1 not in config["permissions"] and not config.get("readonly")): badges.append(config.get("password-text", "password"))
		if config.get("multiline") and (6 in config["permissions"] or -1 not in config["permissions"]): badges.append(config.get("multiline-text", "multi line"))
		if config.get("number_only"): badges.append(config.get("number-text", "number only"))
		surf.blit(f_title.render(f"{title or 'Input'}  [{' | '.join(badges)}]", True, (110, 180, 255)), (pad, pad))

		# Android-style action bar (Copy, Paste, Clear, Done)
		ui_rects = {}
		act_names = [("Copy", "copy"), ("Paste", "paste"), ("All", "all"), ("Done", "done")]
		ax = w - pad - len(act_names) * 74
		for lbl, key in act_names:
			ar = pygame.Rect(ax, pad - 2, 68, 28)
			pygame.draw.rect(surf, (45, 95, 175) if key == "done" else (36, 40, 54), ar, border_radius=6)
			pygame.draw.rect(surf, (100, 150, 230), ar, 1, border_radius=6)
			ts = f_meta.render(lbl, True, (255, 255, 255))
			surf.blit(ts, (ar.centerx - ts.get_width() // 2, ar.centery - ts.get_height() // 2))
			ui_rects[key] = ar; ax += 74

		vkb_top = int(h * vkb_obj.top_ratio) if vkb_obj is not None else h
		by = pad + 36
		bh = (vkb_top - by - 10) if vkb_obj is not None else (h - pad * 2 - 78)
		brect = pygame.Rect(pad, by, w - pad * 2, max(60, bh))
		pygame.draw.rect(surf, (26, 29, 38), brect, border_radius=8)
		pygame.draw.rect(surf, (220, 160, 60) if config.get("readonly") else (90, 160, 250), brect, 2, border_radius=8)
		ui_rects["box"] = brect

		lh = f_txt.get_height() + 6
		max_vis = max(1, (brect.height - 20) // lh)
		s_line = max(0, y - max_vis + 1)
		sy, sx, ey, ex = norm_sel_fn() if has_sel else (-1, -1, -1, -1)

		if len(lines) == 1 and lines[0] == "" and config.get("placeholder"):
			surf.blit(f_txt.render(str(config["placeholder"]), True, (110, 115, 130)), (brect.x + 12, brect.y + 10))

		for idx in range(s_line, min(len(lines), s_line + max_vis)):
			raw = lines[idx]
			disp = ("*" * len(raw)) if (password or config.get("password") or (isinstance(config.get("permissions"), (list, tuple, set)) and any(isinstance(x, int) for x in config["permissions"]) and 2 not in config["permissions"] and -1 not in config["permissions"] and not config.get("readonly"))) else raw
			ly = brect.y + 10 + (idx - s_line) * lh
			if has_sel and sy <= idx <= ey:
				ss, se = (sx if idx == sy else 0), (ex if idx == ey else len(disp))
				px1, px2 = brect.x + 12 + f_txt.size(disp[:ss])[0], brect.x + 12 + f_txt.size(disp[:se])[0]
				pygame.draw.rect(surf, (55, 105, 185), (px1, ly, max(4, px2 - px1), lh - 2))
			surf.blit(f_txt.render(disp, True, config.get("color") or (235, 238, 245)), (brect.x + 12, ly))
			if idx == y:
				cx = brect.x + 12 + f_txt.size(disp[:x])[0]
				pygame.draw.line(surf, (255, 215, 70), (cx, ly + 2), (cx, ly + lh - 4), 2)
				# Android teardrop cursor handle
				pygame.draw.circle(surf, (90, 175, 255), (cx, ly + lh), 5)

		# Autocomplete suggestion chips bar (Android Gboard style)
		if suggs:
			sx_chip = pad
			sy_chip = brect.bottom + 8
			for i, sg in enumerate(suggs[:5]):
				cw = f_meta.size(str(sg))[0] + 24
				crect = pygame.Rect(sx_chip, sy_chip, cw, 26)
				active = (i == s_idx)
				pygame.draw.rect(surf, (60, 120, 215) if active else (34, 38, 50), crect, border_radius=13)
				pygame.draw.rect(surf, (255, 220, 80) if active else (75, 85, 110), crect, 1, border_radius=13)
				surf.blit(f_meta.render(str(sg), True, (255, 255, 255)), (sx_chip + 12, sy_chip + 4))
				ui_rects[f"sug_{i}"] = crect; sx_chip += cw + 8

		if vkb_obj is not None:
			kb_y0 = int(h * vkb_obj.top_ratio)
			kb_h = max(40, h - kb_y0)
			rows = vkb_obj.current_rows()
			row_h = max(24, kb_h // max(1, len(rows)))
			f_kb = cls.get_font(16, True)
			for r_idx, row in enumerate(rows):
				weights = [_VKB_KEY_WEIGHTS.get(k, 1.0) for k in row]
				tw, cur_x = sum(weights), 4.0
				ry = kb_y0 + r_idx * row_h + 3
				for k, kw in zip(row, weights):
					cell_w = ((w - 8.0) * kw / tw)
					kr = pygame.Rect(int(cur_x), ry, max(16, int(cell_w) - 4), row_h - 6)
					is_hov = (k == vkb_obj.hover_key or k == vkb_obj.focused_key)
					bg = (65, 130, 230) if is_hov else ((48, 56, 76) if k in _VKB_SPECIAL_SPEECH else (32, 36, 48))
					pygame.draw.rect(surf, bg, kr, border_radius=6)
					pygame.draw.rect(surf, (255, 220, 90) if is_hov else (75, 85, 110), kr, 2 if is_hov else 1, border_radius=6)
					lbl = f_kb.render(vkb_obj.display_label(k), True, (255, 255, 255))
					surf.blit(lbl, (kr.centerx - lbl.get_width() // 2, kr.centery - lbl.get_height() // 2))
					cur_x += cell_w
		else:
			st = f"Ln {y + 1}/{len(lines)}, Col {x + 1} | Tab/Down: Suggestions | Enter: Confirm | Esc: Cancel"
			surf.blit(f_meta.render(st, True, (145, 150, 165)), (pad, h - 24))
		pygame.display.flip()
		cls._last_render_sig = render_sig
		cls._last_render_rects = ui_rects
		return ui_rects

	@classmethod
	def draw_form(cls, f):
		surf = cls.get_surface(f.wnd)
		if not surf: return {}
		vis_sig = tuple((
			it["name"], str(it.get("value")), bool(it.get("expanded")),
			it.get("tab_cursor"), it.get("tree_cursor"), it.get("row"), it.get("col"),
			it.get("ml_cursor"), tuple(sorted(it.get("selected_indices", ()))) if it.get("kind") == "multi_list" else None,
			it.get("filter_text"), it.get("tb_cursor"), it.get("mb_open"), it.get("mb_menu"), it.get("mb_item"),
			it.get("dt_seg"), it.get("capturing"), it.get("spin_buf"),
			bool(it["config"].get("password")), bool(it["config"].get("hidden")), bool(it["config"].get("disabled")),
		) for it in f.items)
		render_sig = ("form", id(surf), surf.get_size(), id(f), f.cursor, vis_sig)
		if cls._last_render_sig == render_sig:
			return cls._last_render_rects
		w, h = surf.get_size()
		surf.fill(f.config.get("bg_color") or (16, 18, 24))
		cls._rects = {"items": {}, "tabs": {}, "combos": {}, "trees": {}, "cells": {}, "multi": {}, "toolbar": {}, "menubar": {}}
		f_title, f_small = cls.get_font(20, True), cls.get_font(14)
		pad = f.config.get("padding", 20)
		ty = pad
		cur_it = f.items[f.cursor] if f.items else None

		# Draw Menu Bar at very top if present
		menu_bars = [it for it in f.items if it["kind"] == "menu_bar" and not it["config"].get("hidden")]
		for mb in menu_bars:
			mb_r = pygame.Rect(0, 0, w, 30)
			pygame.draw.rect(surf, (24, 28, 38), mb_r)
			pygame.draw.line(surf, (60, 70, 95), (0, 29), (w, 29), 1)
			mx = pad
			for mi, mdef in enumerate(mb["menus"]):
				m_lbl, _ = _parse_access_key(mdef["label"])
				act = (mb is cur_it and mb["mb_menu"] == mi)
				mw = f_small.size(m_lbl)[0] + 20
				mr = pygame.Rect(mx, 3, mw, 24)
				if act:
					pygame.draw.rect(surf, (60, 120, 215), mr, border_radius=4)
				surf.blit(f_small.render(m_lbl, True, (255, 255, 255) if act else (200, 205, 220)), (mx + 10, 6))
				cls._rects["menubar"][(mb["name"], mi, -1)] = mr
				mx += mw + 4
			ty = max(ty, 38)

		surf.blit(f_title.render(f.config.get("label") or "Form", True, (120, 185, 255)), (pad, ty))
		ty += 32

		vis = [it for it in f._visible_items() if it["kind"] not in ("menu_bar", "status_bar")]
		status_bars = [it for it in f.items if it["kind"] == "status_bar" and not it["config"].get("hidden")]
		bottom_reserve = 30 + (26 if status_bars else 0)

		# Draw Tab Bar
		for it in vis:
			if it["kind"] == "tab":
				tx, f_b, f_n = pad, cls.get_font(16, True), cls.get_font(16)
				for tidx, tname in enumerate(it["tabs"]):
					act, foc = (tidx == it["tab_cursor"]), (it is cur_it)
					tw = f_b.size(tname)[0] + 26
					tr = pygame.Rect(tx, ty, tw, 32)
					pygame.draw.rect(surf, (55, 115, 210) if act else (30, 34, 45), tr, border_radius=8)
					pygame.draw.rect(surf, (255, 215, 70) if (act and foc) else ((110, 165, 245) if act else (65, 70, 85)), tr, 2 if act else 1, border_radius=8)
					surf.blit((f_b if act else f_n).render(tname, True, (255, 255, 255) if act else (175, 180, 195)), (tx + 13, ty + 5))
					cls._rects["tabs"][(it["name"], tidx)] = tr; tx += tw + 8
				ty += 40

		avail_h = h - ty - pad - bottom_reserve
		def _item_h(item):
			if item["config"].get("size"): return item["config"]["size"][1]
			k = item["kind"]
			if k == "table": return min(180, 32 + len(item["rows"]) * 28)
			if k in ("tree", "dir_tree"): return min(160, 32 + min(5, max(1, len(item["flat"]))) * 24)
			if k == "multi_list": return min(160, 34 + min(5, max(1, len(item["choices"]))) * 24)
			if k in ("combo", "editable_combo") and item.get("expanded"):
				n_c = len(item["filtered"]) if k == "editable_combo" else item["menu"].Len()
				return 44 + min(4, max(1, n_c)) * 26
			return 44

		cur_v_idx = vis.index(cur_it) if cur_it in vis else 0
		s_idx, acc_h = cur_v_idx, 0
		while s_idx > 0 and acc_h + _item_h(vis[s_idx - 1]) <= avail_h:
			s_idx -= 1; acc_h += _item_h(vis[s_idx])

		idx = s_idx
		while idx < len(vis) and ty < h - pad - bottom_reserve:
			it = vis[idx]
			if it["kind"] == "tab":
				idx += 1; continue
			foc = (it is cur_it)
			cfg, k = it["config"], it["kind"]
			disabled = bool(cfg.get("disabled"))
			ih = _item_h(it)
			margin = cfg.get("margin", 6)
			pos, sz = cfg.get("pos"), cfg.get("size")

			nxt = vis[idx + 1] if idx + 1 < len(vis) else None
			inline_btn = (k in ("input", "combo", "editable_combo") and nxt and nxt["kind"] == "button" and cfg.get("adjacent_submit", True) and not pos)
			rw = (w - pad * 2 - 116) if inline_btn else (sz[0] if sz else w - pad * 2)
			rx, ry = (pos[0] if pos else pad), (pos[1] if pos else ty)
			rect = pygame.Rect(rx, ry, rw, ih - margin)
			cls._rects["items"][it["name"]] = rect

			bg = cfg.get("bg_color") or ((22, 24, 30) if disabled else ((36, 48, 72) if foc else (25, 28, 37)))
			b_col = cfg.get("border_color") or ((55, 58, 68) if disabled else ((95, 175, 255) if foc else (52, 58, 74)))
			b_w = cfg.get("border", 2 if foc else 1)
			if b_w >= 0:
				pygame.draw.rect(surf, bg, rect, border_radius=8)
				if b_w > 0: pygame.draw.rect(surf, b_col, rect, b_w, border_radius=8)

			fsz = cfg.get("font_size", 19 if k == "heading" else 17)
			fnt = cls.get_font(fsz, bold=(foc or k in ("heading", "emphasis", "button", "accordion")), italic=(k in ("quote", "note")), name=cfg.get("font"))
			col = cfg.get("color") or ((120, 125, 140) if disabled else ((255, 255, 255) if foc else (215, 220, 230)))
			lbl, _ = _parse_access_key(cfg.get("label") or it["name"])

			if k == "button":
				ts = fnt.render(f"[ {lbl} ]", True, cfg.get("color") or ((125, 130, 145) if disabled else ((255, 230, 105) if foc else (150, 200, 255))))
				surf.blit(ts, (rect.centerx - ts.get_width() // 2, rect.centery - ts.get_height() // 2))
			elif k == "check":
				br = pygame.Rect(rect.x + 14, rect.centery - 10, 20, 20)
				pygame.draw.rect(surf, (45, 50, 65), br, border_radius=4)
				pygame.draw.rect(surf, (130, 185, 255), br, 2, border_radius=4)
				if it["value"]:
					pygame.draw.lines(surf, (90, 240, 130), False, [(br.x + 4, br.centery), (br.centerx - 1, br.bottom - 4), (br.right - 4, br.y + 4)], 3)
				surf.blit(fnt.render(lbl, True, col), (br.right + 12, rect.y + 7))
			elif k == "switch":
				sw_r = pygame.Rect(rect.right - 64, rect.centery - 11, 48, 22)
				pygame.draw.rect(surf, (60, 190, 120) if it["value"] else (62, 68, 86), sw_r, border_radius=11)
				knob_x = sw_r.right - 12 if it["value"] else sw_r.x + 12
				pygame.draw.circle(surf, (255, 255, 255), (knob_x, sw_r.centery), 8)
				surf.blit(fnt.render(lbl, True, col), (rect.x + 14, rect.y + 7))
			elif k == "link":
				l_col = cfg.get("color") or ((130, 205, 255) if foc else (95, 165, 245))
				ts = fnt.render(lbl, True, l_col)
				surf.blit(ts, (rect.x + 14, rect.y + 7))
				pygame.draw.line(surf, l_col, (rect.x + 14, rect.y + 7 + ts.get_height()), (rect.x + 14 + ts.get_width(), rect.y + 7 + ts.get_height()), 1)
			elif k in ("slider", "progress", "meter"):
				surf.blit(fnt.render(f"{lbl}:", True, col), (rect.x + 14, rect.y + 7))
				bx, bw = rect.x + 200, max(100, rect.width - 310)
				br = pygame.Rect(bx, rect.centery - 5, bw, 10)
				pygame.draw.rect(surf, (50, 56, 72), br, border_radius=5)
				span = (it["max"] - it["min"]) or 1
				ratio = max(0.0, min(1.0, (it["value"] - it["min"]) / span))
				if k == "meter":
					bar_col = (230, 85, 85) if ratio >= 0.85 else ((240, 185, 65) if ratio >= 0.6 else (75, 215, 135))
				elif k == "progress":
					bar_col = (75, 215, 135)
				else:
					bar_col = (80, 175, 255)
				pygame.draw.rect(surf, bar_col, (bx, br.y, int(bw * ratio), 10), border_radius=5)
				if k == "slider": pygame.draw.circle(surf, (255, 225, 90) if foc else (220, 225, 235), (bx + int(bw * ratio), rect.centery), 8)
				v_txt = f"{int(ratio * 100)}%" if (k in ("progress", "meter") and not it.get("unit")) else f"{it['value']}{it.get('unit', '')}"
				surf.blit(fnt.render(v_txt, True, (130, 220, 255)), (br.right + 12, rect.y + 7))
			elif k == "spin":
				surf.blit(fnt.render(f"{lbl}:", True, col), (rect.x + 14, rect.y + 7))
				sb = pygame.Rect(rect.x + 200, rect.y + 5, 120, rect.height - 10)
				pygame.draw.rect(surf, (16, 18, 26), sb, border_radius=6)
				pygame.draw.rect(surf, (255, 220, 80) if foc else (80, 125, 185), sb, 1, border_radius=6)
				v_disp = it.get("spin_buf") or f"{it['value']}{it.get('unit', '')}"
				surf.blit(cls.get_font(16, True).render(v_disp, True, (240, 244, 255)), (sb.x + 10, sb.y + 4))
				surf.blit(f_small.render("▲ ▼", True, (150, 195, 255)), (sb.right + 10, rect.y + 9))
			elif k == "input":
				rv = str(it["value"] if it["value"] is not None else "")
				dv = (cfg.get("placeholder") or f"<{cfg['blank-text']}>") if rv == "" else ("*" * len(rv) if cfg.get("password") else rv.replace("\n", " ¶ "))
				vc = (130, 135, 150) if rv == "" else (240, 240, 245)
				ls = fnt.render(f"{lbl}: ", True, col)
				surf.blit(ls, (rect.x + 14, rect.y + 7))
				ib = pygame.Rect(rect.x + 16 + ls.get_width(), rect.y + 5, max(60, rect.width - ls.get_width() - 28), rect.height - 10)
				pygame.draw.rect(surf, (16, 18, 26), ib, border_radius=6)
				pygame.draw.rect(surf, (80, 125, 185), ib, 1, border_radius=6)
				surf.blit(cls.get_font(16).render(dv[:38], True, vc), (ib.x + 8, ib.y + 4))
			elif k in ("list", "radio", "combo"):
				cs = it["menu"].getReadStr() if it["menu"].items else cfg["blank-text"]
				pf = "(o)" if k == "radio" else (("▲" if it.get("expanded") else "▼") if k == "combo" else "☰")
				surf.blit(fnt.render(f"{lbl}:  {pf} {cs}", True, col), (rect.x + 14, rect.y + 7))
				if k == "combo" and it.get("expanded") and it["menu"].items:
					m_items = it["menu"].items
					c_cur = it["menu"].cursor
					st_c = max(0, min(c_cur - 1, max(0, len(m_items) - 4)))
					for ci in range(st_c, min(len(m_items), st_c + 4)):
						cr = pygame.Rect(rect.x + 24, rect.y + 36 + (ci - st_c) * 25, rect.width - 36, 23)
						is_c = (ci == c_cur)
						pygame.draw.rect(surf, (60, 115, 200) if is_c else (32, 36, 48), cr, border_radius=4)
						surf.blit(f_small.render(str(m_items[ci][0]), True, (255, 255, 255) if is_c else (195, 200, 215)), (cr.x + 8, cr.y + 2))
						cls._rects["combos"][(it["name"], ci)] = cr
			elif k == "editable_combo":
				pf = "▲" if it.get("expanded") else "▼"
				ftxt = it.get("filter_text") or str(it.get("value") or "")
				surf.blit(fnt.render(f"{lbl}: {pf} {ftxt or cfg['blank-text']}", True, col), (rect.x + 14, rect.y + 7))
				if it.get("expanded") and it["filtered"]:
					fl_c = it["filtered"]
					c_cur = it["ec_cursor"]
					st_c = max(0, min(c_cur - 1, max(0, len(fl_c) - 4)))
					for ci in range(st_c, min(len(fl_c), st_c + 4)):
						cr = pygame.Rect(rect.x + 24, rect.y + 36 + (ci - st_c) * 25, rect.width - 36, 23)
						is_c = (ci == c_cur)
						pygame.draw.rect(surf, (60, 115, 200) if is_c else (32, 36, 48), cr, border_radius=4)
						surf.blit(f_small.render(str(fl_c[ci]), True, (255, 255, 255) if is_c else (195, 200, 215)), (cr.x + 8, cr.y + 2))
						cls._rects["combos"][(it["name"], ci)] = cr
			elif k == "multi_list":
				sel_n = len(it["selected_indices"])
				surf.blit(fnt.render(f"{lbl} ({sel_n}/{len(it['choices'])}):", True, col), (rect.x + 14, rect.y + 5))
				mc = it["ml_cursor"]
				st_m = max(0, min(mc - 2, max(0, len(it["choices"]) - 5)))
				for mi in range(st_m, min(len(it["choices"]), st_m + 5)):
					mr = pygame.Rect(rect.x + 14, rect.y + 30 + (mi - st_m) * 23, rect.width - 28, 22)
					if mi == mc: pygame.draw.rect(surf, (55, 110, 195), mr, border_radius=4)
					chk = "[x] " if mi in it["selected_indices"] else "[ ] "
					surf.blit(f_small.render(f"{chk}{it['choices'][mi]}", True, (255, 255, 255) if mi == mc else (200, 205, 220)), (mr.x + 6, mr.y + 2))
					cls._rects["multi"][(it["name"], mi)] = mr
			elif k == "accordion":
				ico = "▾" if it.get("expanded") else "▸"
				surf.blit(fnt.render(f"{ico}  {lbl}", True, (130, 205, 255) if foc else col), (rect.x + 14, rect.y + 7))
			elif k == "toolbar":
				bx = rect.x + 10
				for bi, bdef in enumerate(it["buttons"]):
					blbl, _ = _parse_access_key(bdef["label"])
					is_b = (foc and bi == it["tb_cursor"])
					bw = f_small.size(blbl)[0] + 22
					br = pygame.Rect(bx, rect.y + 5, bw, rect.height - 10)
					pygame.draw.rect(surf, (60, 125, 220) if is_b else (38, 43, 58), br, border_radius=6)
					pygame.draw.rect(surf, (255, 220, 80) if is_b else (75, 85, 110), br, 2 if is_b else 1, border_radius=6)
					surf.blit(f_small.render(blbl, True, (255, 255, 255)), (br.x + 11, br.y + 4))
					cls._rects["toolbar"][(it["name"], bi)] = br
					bx += bw + 8
			elif k in ("date", "time"):
				surf.blit(fnt.render(f"{lbl}:", True, col), (rect.x + 14, rect.y + 7))
				segs = it["dt_values"]
				sep_c = "-" if k == "date" else ":"
				sx = rect.x + 200
				for si, sv in enumerate(segs):
					stxt = f"{sv:04d}" if (k == "date" and si == 0) else f"{sv:02d}"
					sw = fnt.size(stxt)[0] + 16
					sr = pygame.Rect(sx, rect.y + 5, sw, rect.height - 10)
					is_s = (foc and si == it["dt_seg"])
					pygame.draw.rect(surf, (60, 120, 215) if is_s else (16, 18, 26), sr, border_radius=5)
					pygame.draw.rect(surf, (255, 220, 80) if is_s else (75, 85, 110), sr, 1, border_radius=5)
					surf.blit(fnt.render(stxt, True, (255, 255, 255)), (sr.x + 8, sr.y + 2))
					sx += sw + 4
					if si < len(segs) - 1:
						surf.blit(fnt.render(sep_c, True, col), (sx, rect.y + 7)); sx += 14
			elif k == "hotkey":
				surf.blit(fnt.render(f"{lbl}:", True, col), (rect.x + 14, rect.y + 7))
				hk_txt = cfg["press-hotkey-text"] if it.get("capturing") else (str(it["value"]) if it.get("value") else cfg["hotkey-cleared-text"])
				hr = pygame.Rect(rect.x + 200, rect.y + 5, max(120, f_small.size(hk_txt)[0] + 24), rect.height - 10)
				pygame.draw.rect(surf, (80, 55, 125) if it.get("capturing") else (20, 24, 34), hr, border_radius=6)
				pygame.draw.rect(surf, (255, 215, 70) if (foc or it.get("capturing")) else (85, 110, 160), hr, 1, border_radius=6)
				surf.blit(f_small.render(hk_txt, True, (255, 255, 255)), (hr.x + 10, hr.y + 5))
			elif k in ("tree", "dir_tree"):
				surf.blit(fnt.render(f"{lbl}:", True, col), (rect.x + 14, rect.y + 5))
				fl, tc = it["flat"], it["tree_cursor"]
				st_t = max(0, min(tc - 2, max(0, len(fl) - 5)))
				for ti in range(st_t, min(len(fl), st_t + 5)):
					ent = fl[ti]
					nd = ent["node"]
					tr = pygame.Rect(rect.x + 14 + (ent["level"] - 1) * 18, rect.y + 30 + (ti - st_t) * 23, rect.width - 28 - (ent["level"] - 1) * 18, 22)
					if ti == tc: pygame.draw.rect(surf, (55, 110, 195), tr, border_radius=4)
					has_c = bool(nd.get("children")) or (k == "dir_tree" and nd.get("is_dir") and not nd.get("loaded"))
					ico = ("[-] " if nd.get("expanded") else "[+] ") if has_c else " •  "
					surf.blit(f_small.render(f"{ico}{nd['label']}", True, (255, 255, 255) if ti == tc else (200, 205, 220)), (tr.x + 6, tr.y + 2))
					cls._rects["trees"][(it["name"], ti)] = tr
			elif k == "table":
				surf.blit(fnt.render(f"{lbl} ({len(it['rows'])}x{len(it['headers'])}):", True, col), (rect.x + 12, rect.y + 4))
				cols_n = max(1, len(it["headers"]) or (len(it["rows"][0]) if it["rows"] else 1))
				cw = (rect.width - 24) // cols_n
				all_r = ([it["headers"]] if it["headers"] else []) + it["rows"]
				sr = max(0, min(it["row"] - 2, max(0, len(all_r) - 5)))
				for ri in range(sr, min(len(all_r), sr + 5)):
					ry_c = rect.y + 28 + (ri - sr) * 26
					for ci, cell_v in enumerate(all_r[ri][:cols_n]):
						cr = pygame.Rect(rect.x + 12 + ci * cw, ry_c, cw - 2, 24)
						is_sel = (ri == (it["row"] + (1 if it["headers"] else 0)) and ci == it["col"])
						is_hdr = (ri == 0 and bool(it["headers"]))
						pygame.draw.rect(surf, (65, 125, 215) if is_sel else ((42, 48, 66) if is_hdr else (20, 23, 32)), cr, border_radius=3)
						if cfg.get("table_cell_border", True):
							pygame.draw.rect(surf, (255, 220, 80) if is_sel else (70, 80, 105), cr, 2 if is_sel else 1, border_radius=3)
						surf.blit(cls.get_font(14, bold=is_hdr).render(str(cell_v)[:18], True, (255, 255, 255)), (cr.x + 6, cr.y + 3))
						cls._rects["cells"][(it["name"], ri - (1 if it["headers"] else 0), ci)] = cr
			elif k in ("heading", "quote", "note", "emphasis", "frame", "live"):
				if k == "quote": pygame.draw.line(surf, (100, 180, 255), (rect.x + 8, rect.y + 6), (rect.x + 8, rect.bottom - 6), 4)
				prefix = f"H{cfg.get('level', 1)}: " if k == "heading" else ("❝ " if k == "quote" else ("📝 " if k == "note" else ("★ " if k == "emphasis" else "")))
				txt_v = f"{prefix}{lbl}" + (f" - {it['value']}" if it["value"] else "")
				surf.blit(fnt.render(txt_v, True, col), (rect.x + (18 if k == "quote" else 12), rect.y + 7))
			else:
				surf.blit(fnt.render(f"{lbl} ({k})", True, col), (rect.x + 14, rect.y + 7))

			# Render adjacent button inline on right side
			if inline_btn:
				b_it = nxt
				b_foc = (b_it is cur_it)
				brect = pygame.Rect(rect.right + 8, ry, 108, ih - margin)
				cls._rects["items"][b_it["name"]] = brect
				pygame.draw.rect(surf, (55, 120, 215) if b_foc else (38, 68, 120), brect, border_radius=8)
				pygame.draw.rect(surf, (255, 225, 90) if b_foc else (95, 155, 245), brect, 2 if b_foc else 1, border_radius=8)
				blbl, _ = _parse_access_key(b_it["config"].get("label") or b_it["name"])
				bts = cls.get_font(16, True).render(blbl, True, (255, 255, 255))
				surf.blit(bts, (brect.centerx - bts.get_width() // 2, brect.centery - bts.get_height() // 2))
				idx += 1

			ty += ih; idx += 1

		# Draw open Menu Bar dropdown overlay on top
		for mb in menu_bars:
			if mb.get("mb_open") and 0 <= mb["mb_menu"] < len(mb["menus"]):
				m_anchor = cls._rects["menubar"].get((mb["name"], mb["mb_menu"], -1))
				dx = m_anchor.x if m_anchor else pad
				m_items = mb["menus"][mb["mb_menu"]]["items"]
				dw = max([160] + [f_small.size(str(x["label"]))[0] + 32 for x in m_items])
				dh = max(28, len(m_items) * 26 + 8)
				dr = pygame.Rect(dx, 30, dw, dh)
				pygame.draw.rect(surf, (28, 32, 44), dr, border_radius=6)
				pygame.draw.rect(surf, (100, 165, 250), dr, 1, border_radius=6)
				for ii, sub in enumerate(m_items):
					sr = pygame.Rect(dx + 4, 34 + ii * 26, dw - 8, 24)
					is_sel = (ii == mb["mb_item"])
					if is_sel: pygame.draw.rect(surf, (60, 120, 215), sr, border_radius=4)
					slbl, _ = _parse_access_key(sub["label"])
					if sub.get("children"): slbl += " ▸"
					surf.blit(f_small.render(slbl, True, (255, 255, 255) if is_sel else (210, 215, 228)), (sr.x + 8, sr.y + 3))
					cls._rects["menubar"][(mb["name"], mb["mb_menu"], ii)] = sr

		# Draw Status Bar at bottom if present
		if status_bars:
			sb = status_bars[-1]
			sb_r = pygame.Rect(0, h - 48, w, 24)
			pygame.draw.rect(surf, (24, 28, 38), sb_r)
			pygame.draw.line(surf, (55, 65, 85), (0, h - 48), (w, h - 48), 1)
			sb_txt = str(sb.get("value") if sb.get("value") is not None else sb["config"].get("label", ""))
			surf.blit(f_small.render(sb_txt, True, (185, 200, 225)), (pad, h - 45))

		footer = f"Item {cur_v_idx + 1}/{max(1, len(vis))} | Tab/Arrows: Navigate | Alt+Key: Access Key | F6: Regions"
		surf.blit(f_small.render(footer, True, (140, 145, 165)), (pad, h - 22))
		pygame.display.flip()
		cls._last_render_sig = render_sig
		cls._last_render_rects = cls._rects
		return cls._rects

	@classmethod
	def draw_text_viewer(cls, wnd, title, lines, y, x=0, ok_label="OK"):
		surf = cls.get_surface(wnd)
		if not surf: return {}
		render_sig = ("viewer", id(surf), surf.get_size(), title, tuple(lines), y, x, ok_label)
		if cls._last_render_sig == render_sig:
			return cls._last_render_rects
		w, h = surf.get_size()
		surf.fill((16, 18, 24))
		pad = 22
		f_title, f_txt, f_meta = cls.get_font(19, True), cls.get_font(17), cls.get_font(14)
		surf.blit(f_title.render(str(title or "Message"), True, (120, 185, 255)), (pad, pad))
		box = pygame.Rect(pad, pad + 36, w - pad * 2, max(80, h - pad * 2 - 96))
		pygame.draw.rect(surf, (24, 27, 36), box, border_radius=10)
		pygame.draw.rect(surf, (80, 145, 235), box, 2, border_radius=10)
		lh = f_txt.get_height() + 6
		max_vis = max(1, (box.height - 20) // lh)
		s_line = max(0, min(y - max_vis // 2, max(0, len(lines) - max_vis)))
		for idx in range(s_line, min(len(lines), s_line + max_vis)):
			ly = box.y + 10 + (idx - s_line) * lh
			if idx == y:
				pygame.draw.rect(surf, (42, 68, 118), (box.x + 6, ly - 2, box.width - 18, lh), border_radius=4)
			surf.blit(f_txt.render(lines[idx], True, (255, 255, 255) if idx == y else (210, 215, 228)), (box.x + 12, ly))
		if len(lines) > max_vis:
			sb_h = max(20, int((box.height - 16) * (max_vis / len(lines))))
			sb_y = box.y + 8 + int((box.height - 16 - sb_h) * (s_line / max(1, len(lines) - max_vis)))
			pygame.draw.rect(surf, (75, 130, 220), (box.right - 9, sb_y, 5, sb_h), border_radius=3)
		ok_r = pygame.Rect((w - 110) // 2, box.bottom + 14, 110, 34)
		pygame.draw.rect(surf, (60, 125, 225), ok_r, border_radius=8)
		pygame.draw.rect(surf, (255, 220, 90), ok_r, 2, border_radius=8)
		ts = cls.get_font(16, True).render(str(ok_label), True, (255, 255, 255))
		surf.blit(ts, (ok_r.centerx - ts.get_width() // 2, ok_r.centery - ts.get_height() // 2))
		st = f"Ln {y + 1}/{len(lines)}, Col {x + 1} | Arrows/PgUp/PgDn: Read | Ctrl+C: Copy | Ctrl+F: Find | Enter/Esc: Close"
		surf.blit(f_meta.render(st, True, (145, 150, 165)), (pad, h - 22))
		pygame.display.flip()
		ui_rects = {0: ok_r, "box": box}
		cls._last_render_sig = render_sig
		cls._last_render_rects = ui_rects
		return ui_rects


def _copy(text):
	CLIPBOARD_HISTORY.push(text)
	if system.get_platform()["os"] == "windows":
		try:
			import win32clipboard as clip
			clip.OpenClipboard(); clip.EmptyClipboard(); clip.SetClipboardText(text, clip.CF_UNICODETEXT); clip.CloseClipboard(); return
		except Exception: pass
	try:
		if not pygame.scrap.get_init(): pygame.scrap.init()
		pygame.scrap.put(pygame.SCRAP_TEXT, text.encode("utf-8") + b"\x00")
	except Exception:
		pass


def _paste():
	if system.get_platform()["os"] == "windows":
		try:
			import win32clipboard as clip
			clip.OpenClipboard()
			res = clip.GetClipboardData(clip.CF_UNICODETEXT) if clip.IsClipboardFormatAvailable(clip.CF_UNICODETEXT) else ""
			clip.CloseClipboard(); return res
		except Exception: pass
	try:
		if not pygame.scrap.get_init(): pygame.scrap.init()
		raw = pygame.scrap.get(pygame.SCRAP_TEXT)
		return raw.decode("utf-8").rstrip("\x00") if raw else ""
	except Exception:
		return ""


def get_dialog_config(key="", fallback=None):
	"""Get DIALOG_CONFIG key or copy of full config."""
	return deepcopy(DIALOG_CONFIG) if key == "" else DIALOG_CONFIG.get(key, fallback)


def set_dialog_config(data, fallback=None):
	"""Update global DIALOG_CONFIG dictionary in-place."""
	try: DIALOG_CONFIG.update(data); return DIALOG_CONFIG
	except Exception: return fallback if fallback is not None else {}


def dialog(title="Dialog", text="", buttons=("OK", "Cancel"), default=0, cancel=1, callback=None, window=None, config=None):
	"""Interactive modal dialog with multi-button navigation, access keys, re-read, copy, and touch support."""
	wnd = window or get_window()
	cfg = {**deepcopy(DIALOG_CONFIG), **(config or {})}
	raw_btns = list(buttons or (cfg["ok-text"],))
	parsed_btns = [_parse_access_key(b) for b in raw_btns]
	disp_btns = [lbl for lbl, _ in parsed_btns]
	idx, touch = max(0, min(default, len(raw_btns) - 1)), _TouchEngine()
	sep = cfg.get("sep-text", ", ")

	def _snd(k):
		if cfg.get(k): playsingle(cfg[k])

	def _btn_speech(i):
		return f"{disp_btns[i]} {cfg['button-text']}"

	def _read_body():
		pts = []
		if title: pts.append(f"{title} {cfg['dialog-text']}")
		if text: pts.append(str(text))
		wnd.say(sep.join(pts) if pts else cfg["blank-text"])

	_snd("open-sound")
	init_pts = []
	if title: init_pts.append(f"{title} {cfg['dialog-text']}")
	if text: init_pts.append(str(text))
	init_pts.append(_btn_speech(idx))
	wnd.say(sep.join(init_pts))

	while True:
		wnd.frameUpdate()
		rects = _Renderer.draw_message(wnd, text, title=title, buttons=disp_btns, btn_idx=idx)
		if callback: callback()
		evs = wnd.events if hasattr(wnd, "events") else pygame.event.get()
		ctrl = wnd.keyPressing("lcontrol") or wnd.keyPressing("rcontrol")
		shift = wnd.keyPressing("lshift") or wnd.keyPressing("rshift")

		for act, pos in touch.update(evs):
			for bi, r in rects.items():
				if r.collidepoint(pos):
					if act == "tap" and idx != bi:
						idx = bi; _snd("move-sound"); wnd.say(_btn_speech(idx))
					elif act in ("double_tap", "tap") and idx == bi:
						_snd("confirm-sound"); return raw_btns[idx]

		if ctrl and wnd.keyPressed("c"):
			_copy(f"{title}\n{text}".strip() if title else str(text))
			_snd("copy-sound"); wnd.say(cfg["copied-text"])
		elif (ctrl and wnd.keyPressed("r")) or wnd.keyPressed("up") or wnd.keyPressed("down") or (hasattr(wnd, "keySlide") and (wnd.keySlide("up", fingers=1) or wnd.keySlide("down", fingers=1))):
			_snd("move-sound"); _read_body()
		elif wnd.keyPressed("home"):
			if idx != 0: idx = 0; _snd("move-sound")
			else: _snd("edge-sound")
			wnd.say(_btn_speech(idx))
		elif wnd.keyPressed("end"):
			last_i = len(raw_btns) - 1
			if idx != last_i: idx = last_i; _snd("move-sound")
			else: _snd("edge-sound")
			wnd.say(_btn_speech(idx))
		elif wnd.keyPressed("left") or (wnd.keyPressed("tab") and shift) or (hasattr(wnd, "keySlide") and wnd.keySlide("left", fingers=1)):
			idx = (idx - 1) % len(raw_btns); _snd("move-sound"); wnd.say(_btn_speech(idx))
		elif wnd.keyPressed("right") or wnd.keyPressed("tab") or (hasattr(wnd, "keySlide") and wnd.keySlide("right", fingers=1)):
			idx = (idx + 1) % len(raw_btns); _snd("move-sound"); wnd.say(_btn_speech(idx))
		elif wnd.keyPressed("enter") or wnd.keyPressed("space") or (hasattr(wnd, "tap") and wnd.tap(fingers=1, count=2)):
			_snd("confirm-sound"); return raw_btns[idx]
		elif hasattr(wnd, "tap") and wnd.tap(fingers=1, count=1) == 1:
			wnd.say(_btn_speech(idx))
		elif wnd.keyPressed("exit") or wnd.keyPressed("esc") or (hasattr(wnd, "keySlide") and wnd.keySlide("left", fingers=2)):
			_snd("cancel-sound")
			return raw_btns[cancel] if 0 <= cancel < len(raw_btns) else None
		elif not ctrl:
			# Access key (&X) or first-letter shortcut for buttons
			for ev in evs:
				if ev.type == pygame.TEXTINPUT and ev.text and len(ev.text) == 1 and ev.text.isalnum():
					ch = ev.text.lower()
					hit = next((i for i, (_, hk) in enumerate(parsed_btns) if hk == ch), None)
					if hit is None:
						hit = next((i for i, lbl in enumerate(disp_btns) if lbl.lower().startswith(ch)), None)
					if hit is not None:
						idx = hit; _snd("confirm-sound"); return raw_btns[idx]


def text_viewer(text, title="", callback=None, open=None, move=None, close=None, window=None, config=None):
	"""Accessible read-only text viewer with line/word/char navigation, Home/End, PageUp/Down, Find, Copy & touch."""
	wnd = window or get_window()
	cfg = {**deepcopy(DIALOG_CONFIG), **(config or {})}
	raw_text = str(text if text is not None else "")
	lines = raw_text.split("\n") if raw_text else [""]
	y, x = 0, 0
	gran_idx = 2  # default to 'line' for mobile flicks
	last_query = ""
	touch = _TouchEngine()
	page_step = max(1, int(cfg.get("page_step", 10)))

	def _snd(k, override=None):
		s = override or cfg.get(k)
		if s: playsingle(s)

	def _say_line(idx):
		ln = lines[idx] if 0 <= idx < len(lines) else ""
		wnd.say(ln if ln != "" else cfg["blank-text"])

	def _say_char(ch):
		if not ch: wnd.say(cfg["blank-text"])
		elif ch == " ": wnd.say(cfg["space-text"])
		elif ch == "\n": wnd.say(cfg["new line-text"])
		else: wnd.say(ch)

	def _find_next(query, reverse=False):
		nonlocal y, x
		if not query: return False
		q = query.lower()
		full = "\n".join(lines).lower()
		cur_off = _lines_to_offset(lines, x, y)
		if reverse:
			pos = full.rfind(q, 0, max(0, cur_off))
			if pos == -1: pos = full.rfind(q)
		else:
			pos = full.find(q, cur_off + 1)
			if pos == -1: pos = full.find(q)
		if pos == -1:
			_snd("not-found-sound"); wnd.say(cfg["not-found-text"]); return False
		x, y = _offset_to_xy(lines, pos)
		_snd("find-sound"); _say_line(y); return True

	_snd("open-sound", open)
	if title and len(lines) > 1:
		wnd.say(f"{title}{cfg['sep-text']}{lines[0] or cfg['blank-text']}")
	elif title:
		wnd.say(f"{title}{cfg['sep-text']}{raw_text or cfg['blank-text']}")
	else:
		wnd.say(raw_text if len(lines) == 1 else (lines[0] or cfg["blank-text"]))

	while True:
		wnd.frameUpdate()
		rects = _Renderer.draw_text_viewer(wnd, title, lines, y, x, ok_label=cfg["ok-text"])
		if callback: callback()
		evs = wnd.events if hasattr(wnd, "events") else pygame.event.get()
		ctrl = wnd.keyPressing("lcontrol") or wnd.keyPressing("rcontrol")
		shift = wnd.keyPressing("lshift") or wnd.keyPressing("rshift")

		for act, pos in touch.update(evs):
			if act in ("tap", "double_tap") and rects.get(0) and rects[0].collidepoint(pos):
				_snd("close-sound", close); _Renderer._last_render_sig = None; return
			if act == "scroll":
				ny = max(0, min(len(lines) - 1, y + (1 if pos > 0 else -1)))
				if ny != y: y, x = ny, 0; _snd("move-sound", move); _say_line(y)

		# Mobile touch gestures
		if hasattr(wnd, "keySlide"):
			if wnd.keySlide("left", fingers=2):
				_snd("close-sound", close); _Renderer._last_render_sig = None; return
			if wnd.keySlide("up", fingers=2):
				y, x = 0, 0; _snd("move-sound", move); _say_line(0); continue
			if wnd.keySlide("down", fingers=2):
				y, x = len(lines) - 1, 0; _snd("move-sound", move); _say_line(y); continue
			if wnd.keySlide("up", fingers=1):
				gran_idx = (gran_idx - 1) % len(GRANULARITIES)
				g = GRANULARITIES[gran_idx]
				wnd.say((cfg.get("granularity-labels") or {}).get(g, g)); continue
			if wnd.keySlide("down", fingers=1):
				gran_idx = (gran_idx + 1) % len(GRANULARITIES)
				g = GRANULARITIES[gran_idx]
				wnd.say((cfg.get("granularity-labels") or {}).get(g, g)); continue
			if wnd.keySlide("left", fingers=1) or wnd.keySlide("right", fingers=1):
				nav_dir = -1 if wnd.keySlide("left", fingers=1) else 1
				g = GRANULARITIES[gran_idx]
				nx, ny, spoken, at_edge = navigate_text(lines, x, y, nav_dir, g)
				x, y = nx, ny
				if at_edge: _snd("edge-sound")
				else: _snd("move-sound", move)
				wnd.say(spoken if spoken else cfg["blank-text"]); continue

		if ctrl and wnd.keyPressed("c"):
			_copy(lines[y] if shift else raw_text)
			_snd("copy-sound"); wnd.say(cfg["copied-text"])
		elif ctrl and wnd.keyPressed("a"):
			wnd.say(raw_text if raw_text else cfg["blank-text"])
		elif ctrl and wnd.keyPressed("f"):
			q = input(cfg["find-prompt-text"], last_query, new_config={"multiline": False}, window=wnd)
			_Renderer._last_render_sig = None
			if q: last_query = q; _find_next(last_query, reverse=False)
		elif wnd.keyPressed("f3") and last_query:
			_find_next(last_query, reverse=shift)
		elif wnd.keyPressing("up", 180):
			if y > 0: y -= 1; x = min(x, len(lines[y])); _snd("move-sound", move); _say_line(y)
			else: _snd("edge-sound", move); _say_line(y)
		elif wnd.keyPressing("down", 180):
			if y < len(lines) - 1: y += 1; x = min(x, len(lines[y])); _snd("move-sound", move); _say_line(y)
			else: _snd("edge-sound", move); _say_line(y)
		elif wnd.keyPressed("page_up"):
			ny = max(0, y - page_step)
			if ny != y: y, x = ny, 0; _snd("move-sound", move)
			else: _snd("edge-sound")
			_say_line(y)
		elif wnd.keyPressed("page_down"):
			ny = min(len(lines) - 1, y + page_step)
			if ny != y: y, x = ny, 0; _snd("move-sound", move)
			else: _snd("edge-sound")
			_say_line(y)
		elif wnd.keyPressed("home"):
			if ctrl:
				y, x = 0, 0; _snd("move-sound", move); _say_line(0)
			else:
				x = 0; _snd("move-sound", move); _say_char(lines[y][0] if lines[y] else "")
		elif wnd.keyPressed("end"):
			if ctrl:
				y = len(lines) - 1; x = len(lines[y]); _snd("move-sound", move); _say_line(y)
			else:
				x = len(lines[y]); _snd("move-sound", move); wnd.say(cfg["end-of-line-text"])
		elif wnd.keyPressing("left", 180):
			if ctrl:
				if x > 0:
					x, wd = _word_span_left(lines[y], x); _snd("move-sound", move); wnd.say(wd or cfg["blank-text"])
				elif y > 0:
					y -= 1; x = len(lines[y]); _snd("move-sound", move); wnd.say(cfg["new line-text"])
				else: _snd("edge-sound")
			else:
				if x > 0: x -= 1; _snd("move-sound", move); _say_char(lines[y][x])
				elif y > 0: y -= 1; x = len(lines[y]); _snd("move-sound", move); wnd.say(cfg["new line-text"])
				else: _snd("edge-sound"); _say_char(lines[y][0] if lines[y] else "")
		elif wnd.keyPressing("right", 180):
			if ctrl:
				if x < len(lines[y]):
					x, wd = _word_span_right(lines[y], x); _snd("move-sound", move); wnd.say(wd or cfg["blank-text"])
				elif y < len(lines) - 1:
					y += 1; x = 0; _snd("move-sound", move); wnd.say(cfg["new line-text"])
				else: _snd("edge-sound")
			else:
				if x < len(lines[y]): ch = lines[y][x]; x += 1; _snd("move-sound", move); _say_char(ch)
				elif y < len(lines) - 1: y += 1; x = 0; _snd("move-sound", move); wnd.say(cfg["new line-text"])
				else: _snd("edge-sound"); wnd.say(cfg["end-of-line-text"])
		elif hasattr(wnd, "tap") and wnd.tap(fingers=1, count=1) == 1:
			_say_line(y)
		elif wnd.keyPressed("enter") or wnd.keyPressed("space") or wnd.keyPressed("exit") or wnd.keyPressed("esc") or (hasattr(wnd, "tap") and wnd.tap(fingers=1, count=2)):
			_snd("close-sound", close); _Renderer._last_render_sig = None; break


def message(m, callback=None, open=None, move=None, close=None, window=None, title="", config=None):
	"""Accessible modal message box with line/word/char reading, copy, find, and touch support."""
	return text_viewer(m, title=title, callback=callback, open=open, move=move, close=close, window=window, config=config)


def get_conput(name, key, fallback=None):
	try: return INPUT_CONFIG.get(f"{key}-{name}", fallback) if key != "" else {k: v for k, v in INPUT_CONFIG.items() if f"-{name}" in k}
	except Exception: return fallback


def set_conput(data, fallback={}):
	try: INPUT_CONFIG.update(data); return INPUT_CONFIG
	except Exception: return fallback


def _build_input_announcement(title, text, password, config):
	parts = [str(title)] if title else []
	if config.get("announce_type"):
		pms = config["permissions"]
		if password or config.get("password") or (isinstance(pms, (list, tuple, set)) and any(isinstance(x, int) for x in pms) and 2 not in pms and -1 not in pms and not config.get("readonly")): parts.append(config.get("password-text", "password"))
		parts.append(config.get("edit-text", "edit"))
		if config.get("readonly") or (0 not in pms and -1 not in pms): parts.append(config.get("readonly-text", "read only"))
		if config.get("number_only"): parts.append(config.get("number-text", "number only"))
		if config.get("multiline") and (6 in pms or -1 in pms): parts.append(config.get("multiline-text", "multi line"))
		val = str(text if text is not None else "")
		if val == "":
			if config.get("placeholder"): parts.append(str(config["placeholder"]))
			parts.append(config.get("blank-text", "blank"))
		elif password or config.get("password") or (isinstance(pms, (list, tuple, set)) and any(isinstance(x, int) for x in pms) and 2 not in pms and -1 not in pms and not config.get("readonly")):
			parts.append(" ".join([config.get("cannot read-text", "star")] * len(val)))
		else: parts.append(val)
	return ", ".join(p for p in parts if p != "")


def _input(title="", text="", callback=None, password=False, get_data=True, new_config=None, window=None):
	bf = window or get_window()
	if bf is None: raise RuntimeError("Create a window before text input")
	config = {**deepcopy(INPUT_CONFIG), **(new_config or {})}
	callback = callback or config.get("callback-default")

	# Filter permissions based on flags
	pms = list(range(15)) if -1 in config["permissions"] else list(config["permissions"])
	for cond, rem in ((password, (-1, 2, 12, 13)), (config.get("readonly"), (-1, 0, 1, 10, 11, 12, 14)), (not config.get("multiline", True), (-1, 6)), (config.get("number_only"), (-1, 3, 4, 5, 7, 8))):
		if cond: pms = [p for p in pms if p not in rem]
	config["permissions"] = pms
	has_perm = lambda p: -1 in pms or p in pms

	def play(snd_k, txt_k=None, *args):
		played = False
		if snd_k and config.get(snd_k):
			playsingle(config[snd_k])
			played = True
		if (not played or config.get("speech_with_sound", True)) and txt_k and config.get(txt_k):
			t = config[txt_k]
			if args:
				try: t = t % args
				except TypeError: pass
			if t != "": bf.say(t)

	def say_content(txt, is_char=False):
		if not txt: play("blank-sound", "blank-text"); return
		if not has_perm(2):
			if config.get("cannot read-sound"): playsingle(config["cannot read-sound"])
			m = config.get("cannot read-text", "star")
			bf.say(m if (is_char or len(txt) == 1) else " ".join([m] * len(txt))); return
		if is_char and len(txt) == 1:
			if txt == " ":
				bf.say(config.get("space-only-text") or (config.get("space-text", "%s space") % "").strip())
			elif txt.isupper():
				bf.say(config.get("capital-text", "CAPITAL %s") % txt)
			else:
				bf.say(txt)
		else: bf.say(txt)

	punct_chars = str(config.get("word_boundary_punct", _DEFAULT_WORD_PUNCT))
	page_step = max(1, int(config.get("page_step", 10)))
	last_find_query = ""

	try:
		if not pygame.scrap.get_init(): pygame.scrap.init()
	except Exception: pass

	lines = text.split("\n") if text else [""]
	y, x = len(lines) - 1, len(lines[-1])
	startx = endx = starty = endy = -1
	editing, undo_stack, redo_stack = "", [], []
	suggs, s_idx, touch = [], -1, _TouchEngine()

	def update_suggestions():
		nonlocal suggs, s_idx
		pool = config.get("suggestions") or []
		if not pool or not config.get("autocomplete", True): suggs, s_idx = [], -1; return
		cur_w = lines[y][:x].split(" ")[-1].lower()
		full_l = lines[y].strip().lower()
		suggs = [str(s) for s in pool if (cur_w and str(s).lower().startswith(cur_w)) or (full_l and str(s).lower().startswith(full_l))][:6]
		s_idx = -1
		if suggs:
			play("suggest-sound", None)
			bf.say(config.get("suggestion-text", "%d suggestions, %s") % (len(suggs), suggs[0]))

	def apply_suggestion(idx):
		nonlocal x
		if 0 <= idx < len(suggs):
			chosen = suggs[idx]
			save_state()
			prefix = lines[y][:x]
			sp = prefix.rfind(" ")
			lines[y] = (prefix[:sp + 1] if sp != -1 else "") + chosen + lines[y][x:]
			x = (sp + 1 if sp != -1 else 0) + len(chosen)
			bf.say(chosen); suggs.clear(); return True
		return False

	def save_state():
		undo_stack.append((lines.copy(), x, y))
		if len(undo_stack) > 100: undo_stack.pop(0)
		redo_stack.clear()

	has_sel = lambda: startx != -1 and (startx != endx or starty != endy)
	norm_sel = lambda: (starty, startx, endy, endx) if (starty < endy or (starty == endy and startx <= endx)) else (endy, endx, starty, startx)

	def clear_sel(announce=False):
		nonlocal startx, endx, starty, endy
		if has_sel() and announce: play(None, "unselected-text")
		startx = endx = starty = endy = -1

	def get_sel():
		if not has_sel(): return ""
		sy, sx, ey, ex = norm_sel()
		return lines[sy][sx:ex] if sy == ey else "\n".join([lines[sy][sx:]] + lines[sy + 1:ey] + [lines[ey][:ex]])

	def announce_sel():
		s = get_sel()
		if not s: return
		if config.get("select all-sound"): playsingle(config["select all-sound"])
		mc, n, ft = config.get("select max all", -1), len(s), "\n".join(lines)
		if mc == 0 or (s == ft and mc == -1 and n <= 500):
			lbl = config.get("select max all-text", "all") if mc == 0 else (s if has_perm(2) else config.get("select max-text", "%d characters") % n)
		elif (mc == -1 and n > 500) or (mc > 0 and n >= mc) or not has_perm(2): lbl = config.get("select max-text", "%d characters") % n
		else: lbl = s
		bf.say(config.get("select all-text", "%s selected") % lbl)

	def del_sel():
		nonlocal x, y
		if not has_sel(): return False
		sy, sx, ey, ex = norm_sel()
		d = get_sel()
		if sy == ey: lines[sy] = lines[sy][:sx] + lines[sy][ex:]
		else: lines[sy] = lines[sy][:sx] + lines[ey][ex:]; del lines[sy + 1:ey + 1]
		y, x = sy, sx; clear_sel(); return d

	def check_perm(ch):
		if has_perm(-1): return True, False
		if not has_perm(0): return False, False
		if ch == "\n": return has_perm(6), False
		if ch == " ": return has_perm(5), False
		if ch.isdigit(): return has_perm(9), False
		if ch.isalpha():
			if not has_perm(8): return False, False
			if ch.isupper() and not has_perm(3): return False, True
			if not ch.isascii() and not has_perm(4): return False, False
			return True, False
		return has_perm(7), False

	def insert_text(txt, is_paste=False):
		nonlocal x, y
		v_chars = []
		for ch in txt:
			if ch == "\r": continue
			ok, cap_d = check_perm(ch)
			if ok: v_chars.append(ch)
			else: play("cannot capital write-sound" if cap_d else "cannot write-sound", "cannot capital write-text" if cap_d else "cannot write-text")
		if has_sel() and not has_perm(1): play("cannot delete-sound", "cannot delete-text"); return False
		ml = int(config.get("max_length") or 0)
		if ml > 0:
			rem = max(0, ml - (len("\n".join(lines)) - len(get_sel())))
			if rem == 0: play("edge text-sound", None); return False
			v_chars = v_chars[:rem]
		vs = "".join(v_chars)
		if not vs: return False
		save_state(); del_sel()
		pts = vs.split("\n")
		if len(pts) == 1: lines[y] = lines[y][:x] + vs + lines[y][x:]; x += len(vs)
		else:
			rp = lines[y][x:]; lines[y] = lines[y][:x] + pts[0]
			for i, p in enumerate(pts[1:], 1): lines.insert(y + i, p)
			y += len(pts) - 1; x = len(pts[-1]); lines[y] += rp
		if not is_paste:
			if vs.isupper() and len(vs) == 1:
				if config.get("capital write-sound"): playsingle(config["capital write-sound"])
				if config.get("read char"):
					bf.say(config.get("capital-text", "CAPITAL %s") % (vs if has_perm(2) else config.get("cannot read-text", "star")))
			elif vs == " ":
				_, prev_w = _word_span_left(lines[y], x - 1, punct_chars) if config.get("read word") else (0, "")
				if config.get("space-sound"): playsingle(config["space-sound"])
				if prev_w:
					wd_txt = prev_w if has_perm(2) else config.get("cannot read-text", "star")
					bf.say(config.get("space-text", "%s space") % wd_txt)
				elif config.get("read char"):
					bf.say(config.get("space-only-text", "space"))
			elif len(vs) == 1 and vs in punct_chars and config.get("read word") and config.get("read_word_on_punct", True):
				_, prev_w = _word_span_left(lines[y], x - 1, punct_chars)
				play("write-sound", None)
				if prev_w and prev_w not in punct_chars:
					wd_txt = prev_w if has_perm(2) else config.get("cannot read-text", "star")
					bf.say(f"{wd_txt} {vs}" if config.get("read char") else wd_txt)
				elif config.get("read char"):
					say_content(vs, is_char=True)
			else:
				play("write-sound", None)
				if config.get("read char"): say_content(vs, is_char=(len(vs) == 1))
		update_suggestions()
		return True

	# Universal Keyboard Mode Switcher (Ctrl + Shift + Alt + Backspace)
	kb_palettes = {k: deepcopy(v) for k, v in VIRTUAL_KEYBOARDS.items()}
	for ck_name, ck_cats in (config.get("custom_keyboards") or {}).items():
		if isinstance(ck_cats, dict):
			kb_palettes[str(ck_name)] = ck_cats
		elif isinstance(ck_cats, (list, tuple)):
			kb_palettes[str(ck_name)] = {str(ck_name): list(ck_cats)}
	kb_modes = list(config.get("keyboard_modes") or ["standard", "numeric", "symbols", "emoji"])
	for ck_name in (config.get("custom_keyboards") or {}):
		if str(ck_name) not in kb_modes:
			kb_modes.append(str(ck_name))
	if not kb_modes:
		kb_modes = ["standard"]
	kb_mode_idx = 0
	kb_cat_idx = 0
	kb_item_idx = 0
	reveal_pw = False

	def _kb_current_data():
		mode_name = kb_modes[kb_mode_idx]
		if mode_name == "standard" or mode_name not in kb_palettes:
			return mode_name, None, []
		cats = list(kb_palettes[mode_name].keys())
		if not cats:
			return mode_name, None, []
		c_idx = kb_cat_idx % len(cats)
		cat_name = cats[c_idx]
		return mode_name, cat_name, kb_palettes[mode_name][cat_name]

	def _kb_announce_item():
		mode_name, cat_name, items_list = _kb_current_data()
		if not items_list:
			return
		ch = items_list[kb_item_idx % len(items_list)]
		lbl = _unicode_label(ch)
		bf.say(f"{ch}, {lbl}" if lbl and lbl != ch else str(ch))

	def _kb_cycle_mode(step=1):
		nonlocal kb_mode_idx, kb_cat_idx, kb_item_idx
		kb_mode_idx = (kb_mode_idx + step) % len(kb_modes)
		kb_cat_idx = 0
		kb_item_idx = 0
		mode_name, cat_name, items_list = _kb_current_data()
		_haptic_preset("click")
		msg = config.get("keyboard-mode-text", "keyboard mode: %s") % mode_name
		if cat_name and items_list:
			ch = items_list[0]
			lbl = _unicode_label(ch)
			bf.say(f"{msg}, {cat_name}, {ch}, {lbl}")
		else:
			bf.say(msg)

	# Self-voicing Virtual Keyboard (auto-enabled on mobile unless use_os_keyboard=True)
	is_mob = system.get_platform()["os"] in ("android", "ios") or getattr(bf, "platform", "") == "mobile"
	vkb_flag = config.get("vkb_enabled")
	use_vkb = (is_mob if vkb_flag is None else bool(vkb_flag)) and not config.get("use_os_keyboard", False) and not config.get("readonly", False)
	vkb_obj = VirtualKeyboard(
		number_only=bool(config.get("number_only")),
		single_tap_type=bool(config.get("vkb_single_tap_type", False)),
		composers=config.get("vkb_composers"),
		multiline=bool(config.get("multiline", True) and has_perm(6)),
		labels=config,
	) if use_vkb else None
	gran_idx, sel_mode, use_os_kb_live = 0, False, bool(config.get("use_os_keyboard", False))

	def _do_vkb_backspace():
		nonlocal x, y
		if not has_perm(1):
			play("cannot delete-sound", "cannot delete-text"); return
		if has_sel():
			save_state(); d = del_sel()
			play("delete-sound", "delete-text", d if has_perm(2) else config.get("cannot read-text", "star"))
		elif x > 0:
			save_state(); ch = lines[y][x - 1]
			lines[y] = lines[y][:x - 1] + lines[y][x:]; x -= 1
			play("delete-sound", "delete-text", ch if has_perm(2) else config.get("cannot read-text", "star"))
		elif y > 0:
			save_state(); x = len(lines[y - 1]); lines[y - 1] += lines[y]; lines.pop(y); y -= 1
			play("delete-sound", "delete-text", config.get("new line-text", "line feed"))
		else:
			play("edge text-sound", None)
		update_suggestions()

	def _set_os_kb_visible(show_flag):
		nonlocal vkb_obj, use_os_kb_live
		use_os_kb_live = bool(show_flag)
		bf._vkb_os_kb_shown = use_os_kb_live
		if show_flag:
			vkb_obj = None
			pygame.key.start_text_input()
			try:
				from .pygame_shim import _android_bridge, _ios_bridge
				if _android_bridge.is_android_java_available(): _android_bridge.show_keyboard()
				elif _ios_bridge.is_ios_available(): _ios_bridge.show_keyboard()
			except Exception:
				pass
			bf.say(config.get("os-keyboard-on-text", "OS keyboard on"))
		else:
			pygame.key.stop_text_input()
			try:
				from .pygame_shim import _android_bridge, _ios_bridge
				if _android_bridge.is_android_java_available(): _android_bridge.hide_keyboard()
				elif _ios_bridge.is_ios_available(): _ios_bridge.hide_keyboard()
			except Exception:
				pass
			vkb_obj = VirtualKeyboard(
				number_only=bool(config.get("number_only")),
				single_tap_type=bool(config.get("vkb_single_tap_type", False)),
				composers=config.get("vkb_composers"),
				multiline=bool(config.get("multiline", True) and has_perm(6)),
				labels=config,
			)
			bf.say(config.get("vkb-on-text", "virtual keyboard on"))

	def _open_clipboard_history_menu():
		items = CLIPBOARD_HISTORY.list_items()
		if not items:
			bf.say(config.get("clipboard-history-empty-text", "clipboard history empty")); return
		from .menu import menu as _Menu
		cm = _Menu()
		cm.initialize(bf, config.get("clipboard-history-text", "clipboard history"), [it[:80] for it in items] + [config.get("cancel-text", "cancel")])
		cm.open()
		while True:
			bf.frameUpdate()
			res = cm.frameUpdate()
			if res is None: continue
			if res == -1 or res == len(items): bf.say(config.get("cancelled-text", "cancelled")); return
			if has_perm(14) and has_perm(0):
				if insert_text(items[res], True):
					play("paste-sound", None); say_content(items[res])
			else:
				play("cannot paste-sound", "cannot paste-text")
			return

	def _find_in_input(query, reverse=False):
		nonlocal x, y
		if not query: return False
		q = query.lower()
		full = "\n".join(lines).lower()
		cur_off = _lines_to_offset(lines, x, y)
		if reverse:
			pos = full.rfind(q, 0, max(0, cur_off))
			if pos == -1: pos = full.rfind(q)
		else:
			pos = full.find(q, cur_off + 1)
			if pos == -1: pos = full.find(q)
		if pos == -1:
			play("not-found-sound", "not-found-text"); return False
		clear_sel()
		x, y = _offset_to_xy(lines, pos)
		play("find-sound", None)
		say_content(lines[y])
		return True

	def _open_edit_actions_menu():
		nonlocal x, y, startx, starty, endx, endy, sel_mode
		from .menu import menu as _Menu
		act_list = [
			("sel_toggle", config.get("selection-stopped-text", "Stop selection") if sel_mode else config.get("selection-started-text", "Start selection")),
			("sel_all", config.get("select max all-text", "Select all")),
			("sel_start", config.get("selected-to-start-text", "Select to start")),
			("sel_end", config.get("selected-to-end-text", "Select to end")),
			("cut", config.get("cut-text", "Cut")),
			("copy", config.get("copied-text", "Copy")),
			("paste", config.get("pasted-text", "Paste")),
			("clip_hist", config.get("clipboard-history-text", "Clipboard history")),
			("undo", config.get("undo-text", "Undo")),
			("redo", config.get("redo-text", "Redo")),
			("read_all", config.get("edit-text", "Read all")),
		]
		if vkb_obj is not None:
			mode_lbl = config.get("vkb-2tap-text", "Switch to 2-tap typing") if vkb_obj.single_tap_type else config.get("vkb-1tap-text", "Switch to 1-tap typing")
			act_list.append(("toggle_tap", mode_lbl))
		act_list.append(("toggle_oskb", config.get("vkb-on-text", "Switch to virtual keyboard") if use_os_kb_live else config.get("os-keyboard-on-text", "Switch to OS keyboard")))
		act_list.append(("done", config.get("done-text", "Done")))
		act_list.append(("cancel", config.get("cancel-text", "Cancel")))
		em = _Menu()
		em.initialize(bf, config.get("edit-actions-text", "Edit actions"), [lbl for code, lbl in act_list])
		em.open()
		while True:
			bf.frameUpdate()
			res = em.frameUpdate()
			if res is None: continue
			if res == -1: bf.say(config.get("closed-text", "Closed")); return None
			code = act_list[res][0]
			if code == "sel_toggle":
				sel_mode = not sel_mode
				if sel_mode: startx, starty, endx, endy = x, y, x, y; bf.say(config.get("selection-started-text", "selection started"))
				else: clear_sel(); bf.say(config.get("selection-stopped-text", "selection stopped"))
			elif code == "sel_all":
				starty, startx, endy, endx = 0, 0, len(lines) - 1, len(lines[-1]); y, x = endy, endx; announce_sel()
			elif code == "sel_start":
				starty, startx, endy, endx = y, x, 0, 0; y, x = 0, 0; announce_sel()
			elif code == "sel_end":
				ey_i, ex_i = len(lines) - 1, len(lines[-1])
				starty, startx, endy, endx = y, x, ey_i, ex_i; y, x = ey_i, ex_i; announce_sel()
			elif code == "cut":
				if not all(has_perm(p) for p in (1, 2, 12, 13)): play("cannot cut-sound", "cannot cut-text")
				else:
					txt_c = get_sel() or "\n".join(lines)
					if txt_c:
						save_state(); _copy(txt_c)
						if has_sel(): del_sel()
						else: lines[:] = [""]; x = y = 0
						sel_mode = False; play("cut-sound", "cut-text")
			elif code == "copy":
				if not (has_perm(13) and has_perm(2)): play("cannot copy-sound", "cannot copy-text")
				else:
					txt_c = get_sel() or "\n".join(lines)
					if txt_c: _copy(txt_c); play("copy-sound", "copied-text")
			elif code == "paste":
				if not (has_perm(14) and has_perm(0)): play("cannot paste-sound", "cannot paste-text")
				else:
					c_txt = _paste()
					if c_txt and insert_text(c_txt, True): play("paste-sound", None); say_content(c_txt)
					else: bf.say(config.get("clipboard-empty-text", "clipboard empty"))
			elif code == "clip_hist":
				_open_clipboard_history_menu()
			elif code == "undo":
				if undo_stack and has_perm(10):
					redo_stack.append((list(lines), x, y)); lines[:], x, y = undo_stack.pop(); clear_sel(); play("undo-sound", None); say_content(lines[y])
				else: play("cannot undo-sound", "cannot undo-text")
			elif code == "redo":
				if redo_stack and has_perm(11):
					undo_stack.append((list(lines), x, y)); lines[:], x, y = redo_stack.pop(); clear_sel(); play("redo-sound", None); say_content(lines[y])
				else: play("cannot redo-sound", "cannot redo-text")
			elif code == "read_all":
				say_content("\n".join(lines))
			elif code == "toggle_tap" and vkb_obj is not None:
				vkb_obj.single_tap_type = not vkb_obj.single_tap_type
				bf.say(config.get("vkb-1tap-text", "1-tap lift typing") if vkb_obj.single_tap_type else config.get("vkb-2tap-text", "2-tap typing"))
			elif code == "toggle_oskb":
				_set_os_kb_visible(not use_os_kb_live)
			elif code == "done":
				return "DONE"
			elif code == "cancel":
				return "CANCEL"
			return None

	play("open-sound", None)
	init_sp = _build_input_announcement(title, text, password, config)
	if init_sp: bf.say(init_sp)

	while True:
		bf.frameUpdate()
		eff_password = bool(password) and not reveal_pw
		ui_rects = config["draw_callback"](lines, x, y, norm_sel, has_sel(), eff_password, config) if config.get("draw_callback") else _Renderer.draw_input(bf, title, lines, x, y, norm_sel, has_sel(), eff_password, config, suggs, s_idx, vkb_obj=vkb_obj)
		if callback: callback()
		ctrl = bf.keyPressing("lcontrol") or bf.keyPressing("rcontrol")
		shift = bf.keyPressing("lshift") or bf.keyPressing("rshift")
		alt = bf.keyPressing("lalt") or bf.keyPressing("ralt")

		# Mobile touch navigation (top text area + 2-finger shortcuts + bottom virtual keyboard)
		if hasattr(bf, "keySlide"):
			if bf.keySlide("left", fingers=2):
				play("exit-sound", None); return None
			if bf.keySlide("right", fingers=2):
				play("confirm-sound", None); return "\n".join(lines)
			top_zone = (0.0, 0.0, 1.0, vkb_obj.top_ratio if vkb_obj is not None else 1.0)
			if bf.keySlide("up", fingers=2, zone=top_zone):
				if sel_mode: starty, startx, endy, endx = y, x, 0, 0
				else: clear_sel()
				x, y = 0, 0
				bf.say(config.get("selected-to-start-text", "selected to start") if sel_mode else config.get("start-of-text-text", "start of text"))
				continue
			if bf.keySlide("down", fingers=2, zone=top_zone):
				ey_i, ex_i = len(lines) - 1, len(lines[-1])
				if sel_mode: starty, startx, endy, endx = y, x, ey_i, ex_i
				else: clear_sel()
				x, y = ex_i, ey_i
				bf.say(config.get("selected-to-end-text", "selected to end") if sel_mode else config.get("end-of-text-text", "end of text"))
				continue
			if bf.keySlide("up", fingers=1, zone=top_zone):
				gran_idx = (gran_idx - 1) % len(GRANULARITIES)
				g = GRANULARITIES[gran_idx]
				bf.say((config.get("granularity-labels") or {}).get(g, g)); continue
			if bf.keySlide("down", fingers=1, zone=top_zone):
				gran_idx = (gran_idx + 1) % len(GRANULARITIES)
				g = GRANULARITIES[gran_idx]
				bf.say((config.get("granularity-labels") or {}).get(g, g)); continue
			if bf.keySlide("left", fingers=1, zone=top_zone) or bf.keySlide("right", fingers=1, zone=top_zone):
				nav_dir = -1 if bf.keySlide("left", fingers=1, zone=top_zone) else 1
				gran_name = GRANULARITIES[gran_idx]
				nx, ny, spoken, at_edge = navigate_text(lines, x, y, nav_dir, gran_name)
				if sel_mode:
					if startx == -1: startx, starty = x, y
					endx, endy = nx, ny
				else:
					clear_sel()
				x, y = nx, ny
				if at_edge and not spoken: play("edge text-sound", None)
				elif spoken: say_content(spoken, is_char=(gran_name == "character" and len(spoken) == 1))
				continue
			if bf.tap(fingers=1, count=2, zone=top_zone):
				act_res = _open_edit_actions_menu()
				if act_res == "DONE": play("confirm-sound", None); return "\n".join(lines)
				if act_res == "CANCEL": play("exit-sound", None); return None
				continue
			if bf.tap(fingers=1, count=1, zone=top_zone) == 1:
				say_content("\n".join(lines)); continue

		evs = bf.events if hasattr(bf, "events") else pygame.event.get()
		if vkb_obj is not None:
			vkb_obj.flush_pending(say_fn=bf.say)
			for ev_t in evs:
				if ev_t.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
					v_res = vkb_obj.handle_touch(ev_t.type, ev_t.finger_id, ev_t.x, ev_t.y, say_fn=bf.say, fdown=pygame.FINGERDOWN, fup=pygame.FINGERUP, fmotion=pygame.FINGERMOTION)
					if v_res is not None:
						v_act, v_pay, v_msg = v_res
						if v_act == "state" and v_msg: bf.say(v_msg)
						elif v_act == "backspace": _do_vkb_backspace()
						elif v_act == "newline":
							if has_perm(0) and has_perm(6):
								save_state(); del_sel()
								_, prev_w = _word_span_left(lines[y], x, punct_chars) if (config.get("read word") and config.get("read_word_on_newline", True)) else (0, "")
								rp = lines[y][x:]; lines[y] = lines[y][:x]; lines.insert(y + 1, rp); y += 1; x = 0
								play("new line-sound", None)
								if prev_w: say_content(prev_w)
								else: bf.say(config.get("new line-text", "line feed"))
								update_suggestions()
							else:
								play("cannot write-sound", "cannot newline-text" if not config.get("multiline", True) else "cannot write-text")
						elif v_act == "done": play("confirm-sound", None); return "\n".join(lines)
						elif v_act == "char" and v_pay:
							if not has_sel() and has_perm(0):
								new_pref, composed = vkb_obj.compose_char(lines[y][:x], v_pay)
								if composed:
									save_state()
									lines[y] = new_pref + lines[y][x:]
									x = len(new_pref)
									update_suggestions()
									say_content(new_pref[-1] if new_pref else "", is_char=True)
									continue
							insert_text(v_pay)

		# Ctrl + Shift + Alt + Backspace -> Cycle universal keyboard modes (standard / numeric / symbols / emoji / custom)
		if ctrl and shift and alt and bf.keyPressed("backspace"):
			_kb_cycle_mode(1)
			continue

		# Ctrl + Shift + P -> Toggle password visibility
		if ctrl and shift and not alt and bf.keyPressed("p") and password:
			reveal_pw = not reveal_pw
			_haptic_preset("tick")
			bf.say(config.get("password-visible-text", "password visible") if reveal_pw else config.get("password-hidden-text", "password hidden"))
			continue

		# Ctrl + Shift + F -> Announce text style/formatting (NVDA+F style)
		if ctrl and shift and not alt and bf.keyPressed("f"):
			st_parts = [
				config.get("font-info-text", "font %s, size %d, keyboard %s") % (config.get("font") or "default", config.get("font_size", 18), kb_modes[kb_mode_idx]),
			]
			if config.get("color"): st_parts.append(f"color {config['color']}")
			if config.get("readonly"): st_parts.append(config.get("readonly-text", "read only"))
			bf.say(", ".join(st_parts))
			continue

		# Ctrl + Shift + V -> Open Clipboard History on PC
		if ctrl and shift and not alt and bf.keyPressed("v"):
			_open_clipboard_history_menu()
			continue

		# Ctrl + Shift + L -> Read current line
		if ctrl and shift and not alt and bf.keyPressed("l"):
			say_content(lines[y])
			continue

		# Ctrl + Shift + W -> Read current word at cursor
		if ctrl and shift and not alt and bf.keyPressed("w"):
			say_content(_current_word_at(lines[y], x, punct_chars))
			continue

		# Ctrl + Shift + S -> Read current selection
		if ctrl and shift and not alt and bf.keyPressed("s"):
			if has_sel(): announce_sel()
			else: bf.say(config.get("no-selection-text", "no selection"))
			continue

		# Ctrl + Shift + R -> Read all text
		if ctrl and shift and not alt and bf.keyPressed("r"):
			say_content("\n".join(lines))
			continue

		# Ctrl + I -> Announce cursor position & text stats
		if ctrl and not shift and not alt and bf.keyPressed("i"):
			total_chars = len("\n".join(lines))
			info_msg = config.get("cursor-info-text", "line %d of %d, column %d, %d characters") % (y + 1, len(lines), x + 1, total_chars)
			ml = int(config.get("max_length") or 0)
			if ml > 0:
				info_msg += ", " + (config.get("remaining-chars-text", "%d remaining") % max(0, ml - total_chars))
			bf.say(info_msg)
			continue

		# Ctrl + F / F3 -> Find text in input
		if ctrl and not shift and not alt and bf.keyPressed("f"):
			q = input(config.get("find-prompt-text", "Find"), last_find_query, new_config={"multiline": False}, window=bf)
			_Renderer._last_render_sig = None
			if q:
				last_find_query = q
				_find_in_input(last_find_query, reverse=False)
			continue
		if bf.keyPressed("f3") and last_find_query:
			_find_in_input(last_find_query, reverse=shift)
			continue

		# Ctrl + G -> Go to line (multiline)
		if ctrl and not shift and not alt and bf.keyPressed("g") and len(lines) > 1:
			g_str = input(config.get("goto-line-prompt-text", "Go to line"), str(y + 1), new_config={"multiline": False, "number_only": True}, window=bf)
			_Renderer._last_render_sig = None
			if g_str is not None and g_str.strip().isdigit():
				target_ln = int(g_str.strip()) - 1
				if 0 <= target_ln < len(lines):
					clear_sel(); y, x = target_ln, 0; play("move line-sound", None); say_content(lines[y])
				else:
					play("edge text-sound", "invalid-line-text")
			continue

		# Palette keyboard mode navigation (numeric / symbols / emoji / custom)
		cur_kb_mode, cur_kb_cat, cur_kb_items = _kb_current_data()
		if cur_kb_mode != "standard" and cur_kb_items:
			if bf.keyPressed("esc") or bf.keyPressed("exit"):
				kb_mode_idx = 0
				_haptic_preset("tick")
				bf.say(config.get("keyboard-mode-text", "keyboard mode: %s") % kb_modes[0])
				continue
			if bf.keyPressed("tab") or bf.keyPressed("page_down") or bf.keyPressed("page_up"):
				cats = list(kb_palettes[cur_kb_mode].keys())
				if len(cats) > 1:
					step = -1 if (shift or bf.keyPressed("page_up")) else 1
					kb_cat_idx = (kb_cat_idx + step) % len(cats)
					kb_item_idx = 0
					_, new_cat, new_items = _kb_current_data()
					_haptic_preset("tick")
					ch0 = new_items[0] if new_items else ""
					bf.say(f"{new_cat}, {ch0}, {_unicode_label(ch0)}")
				continue
			if bf.keyPressing("right", 160):
				kb_item_idx = (kb_item_idx + 1) % len(cur_kb_items); _haptic_preset("tick"); _kb_announce_item(); continue
			if bf.keyPressing("left", 160):
				kb_item_idx = (kb_item_idx - 1) % len(cur_kb_items); _haptic_preset("tick"); _kb_announce_item(); continue
			if bf.keyPressing("down", 160):
				kb_item_idx = (kb_item_idx + 6) % len(cur_kb_items); _haptic_preset("tick"); _kb_announce_item(); continue
			if bf.keyPressing("up", 160):
				kb_item_idx = (kb_item_idx - 6) % len(cur_kb_items); _haptic_preset("tick"); _kb_announce_item(); continue
			if bf.keyPressed("enter") or bf.keyPressed("space"):
				ch_sel = cur_kb_items[kb_item_idx % len(cur_kb_items)]
				if insert_text(ch_sel):
					_haptic_preset("click")
				continue

		evs = bf.events if hasattr(bf, "events") else pygame.event.get()
		for act, pos in (touch.update(evs) if not is_mob else ()):
			if act in ("tap", "double_tap") and ui_rects:
				if ui_rects.get("done") and ui_rects["done"].collidepoint(pos): play("confirm-sound", None); return "\n".join(lines)
				if ui_rects.get("copy") and ui_rects["copy"].collidepoint(pos) and has_perm(13): _copy(get_sel() or lines[y]); play("copy-sound", "copied-text")
				if ui_rects.get("paste") and ui_rects["paste"].collidepoint(pos) and has_perm(14):
					c = _paste()
					if c and insert_text(c, True): play("paste-sound", None); say_content(c)
				if ui_rects.get("all") and ui_rects["all"].collidepoint(pos):
					starty, startx, endy, endx = 0, 0, len(lines) - 1, len(lines[-1]); y, x = endy, endx; announce_sel()
				for i in range(len(suggs)):
					if ui_rects.get(f"sug_{i}") and ui_rects[f"sug_{i}"].collidepoint(pos): apply_suggestion(i); break
				if ui_rects.get("box") and ui_rects["box"].collidepoint(pos):
					f_txt = _Renderer.get_font(config.get("font_size", 18), name=config.get("font"))
					lh = f_txt.get_height() + 6
					ny = max(0, min(len(lines) - 1, (pos[1] - ui_rects["box"].y - 10) // lh))
					rel_x, best_x = pos[0] - ui_rects["box"].x - 12, 0
					for ci in range(len(lines[ny]) + 1):
						if f_txt.size(lines[ny][:ci])[0] <= rel_x: best_x = ci
					y, x = ny, best_x; clear_sel(); say_content(lines[y][x] if x < len(lines[y]) else lines[y], is_char=(x < len(lines[y])))

		for event in evs:
			if event.type == pygame.QUIT: return None
			if event.type == pygame.KEYDOWN and event.key == pygame.K_TAB:
				if suggs and not (getattr(event, "mod", 0) & pygame.KMOD_SHIFT):
					s_idx = (s_idx + 1) % len(suggs); bf.say(suggs[s_idx]); continue
				if config.get("tab exit"):
					config["tab exit"](-1 if getattr(event, "mod", 0) & pygame.KMOD_SHIFT else 1)
					return "\n".join(lines)
			if event.type == pygame.TEXTEDITING: editing = event.text
			elif event.type == pygame.TEXTINPUT and not ctrl: editing = ""; insert_text(event.text)
			elif event.type == pygame.KEYDOWN:
				if event.key == pygame.K_BACKSPACE and not (ctrl and shift and alt):
					if not has_perm(1):
						play("cannot delete-sound", "cannot delete-text")
					elif has_sel():
						save_state(); d = del_sel()
						play("delete-sound", "delete-text", d if has_perm(2) else config.get("cannot read-text", "star"))
					elif x > 0:
						save_state()
						if (getattr(event, "mod", 0) & pygame.KMOD_CTRL) or ctrl:
							nx, del_txt = _word_span_left(lines[y], x, punct_chars)
						else:
							nx, del_txt = x - 1, lines[y][x - 1]
						lines[y] = lines[y][:nx] + lines[y][x:]; x = nx
						play("delete-sound", "delete-text", del_txt if has_perm(2) else config.get("cannot read-text", "star"))
					elif y > 0:
						save_state(); x = len(lines[y - 1]); lines[y - 1] += lines[y]; lines.pop(y); y -= 1
						play("delete-sound", "delete-text", config.get("new line-text", "line feed"))
					else:
						play("edge text-sound", None)
					update_suggestions()
				elif event.key == pygame.K_DELETE:
					if not has_perm(1): play("cannot delete-sound", "cannot delete-text")
					elif has_sel():
						save_state(); d = del_sel(); play("delete-sound", "delete-text", d if has_perm(2) else config.get("cannot read-text", "star"))
					elif x < len(lines[y]):
						save_state()
						if (getattr(event, "mod", 0) & pygame.KMOD_CTRL) or ctrl:
							nx, del_txt = _word_span_right(lines[y], x, punct_chars)
						else:
							nx, del_txt = x + 1, lines[y][x]
						lines[y] = lines[y][:x] + lines[y][nx:]
						play("delete-sound", "delete-text", del_txt if has_perm(2) else config.get("cannot read-text", "star"))
					elif y < len(lines) - 1:
						save_state(); lines[y] += lines[y + 1]; lines.pop(y + 1); play("delete-sound", "delete-text", config.get("new line-text", "line feed"))
					else: play("edge text-sound", None)
					update_suggestions()

		if ctrl and bf.keyPressed("a"):
			starty, startx, endy = 0, 0, len(lines) - 1; endx = len(lines[endy]); y, x = endy, endx; announce_sel(); continue
		if ctrl and bf.keyPressed("z") and not shift:
			if has_perm(10):
				if undo_stack: redo_stack.append((lines.copy(), x, y)); lines, x, y = undo_stack.pop(); clear_sel(); play("undo-sound", None); say_content(lines[y])
				else: play("edge text-sound", None)
			else: play("cannot undo-sound", "cannot undo-text")
			continue
		if ctrl and (bf.keyPressed("y") or (shift and bf.keyPressed("z"))):
			if has_perm(11):
				if redo_stack: undo_stack.append((lines.copy(), x, y)); lines, x, y = redo_stack.pop(); clear_sel(); play("redo-sound", None); say_content(lines[y])
				else: play("edge text-sound", None)
			else: play("cannot redo-sound", "cannot redo-text")
			continue
		if ctrl and bf.keyPressed("c"):
			if has_perm(13) and has_perm(2):
				try: _copy(get_sel() or lines[y])
				except Exception: pass
				play("copy-sound", "copied-text")
			else: play("cannot copy-sound", "cannot copy-text")
			continue
		if ctrl and bf.keyPressed("x"):
			if all(has_perm(p) for p in (1, 2, 12, 13)):
				if not has_sel(): starty = endy = y; startx, endx = 0, len(lines[y])
				s = get_sel()
				if s:
					save_state()
					try: _copy(s)
					except Exception: pass
					del_sel(); play("cut-sound", "cut-text")
			else: play("cannot cut-sound", "cannot cut-text")
			continue
		if ctrl and not shift and bf.keyPressed("v"):
			if has_perm(14) and has_perm(0):
				c = _paste()
				if c and insert_text(c, True): play("paste-sound", None); say_content(c)
				elif not c: bf.say(config.get("clipboard-empty-text", "clipboard empty"))
			else: play("cannot paste-sound", "cannot paste-text")
			continue

		if bf.keyPressed("enter") and not editing:
			if suggs and s_idx >= 0: apply_suggestion(s_idx); continue
			if shift and get_data:
				if has_perm(0) and has_perm(6):
					save_state(); del_sel()
					_, prev_w = _word_span_left(lines[y], x, punct_chars) if (config.get("read word") and config.get("read_word_on_newline", True)) else (0, "")
					rp = lines[y][x:]; lines[y] = lines[y][:x]; lines.insert(y + 1, rp); y += 1; x = 0
					play("new line-sound", None)
					if prev_w: say_content(prev_w)
					else: say_content(lines[y])
				else:
					play("cannot write-sound", "cannot newline-text" if not config.get("multiline", True) else "cannot write-text")
			elif get_data:
				play("confirm-sound", None)
				if config.get("enter_submit"): config["enter_submit"]()
				return "\n".join(lines)

		def move_c(ny, nx, snd="move text-sound"):
			nonlocal x, y, startx, starty, endx, endy
			if shift:
				if startx == -1: starty, startx = y, x
				y, x = ny, nx; endy, endx = y, x; play(snd, None); announce_sel()
			else: clear_sel(True); y, x = ny, nx; play(snd, None)

		if bf.keyPressing("left", 200):
			if ctrl:
				if x > 0:
					nx, w_s = _word_span_left(lines[y], x, punct_chars)
					move_c(y, nx, "move word-sound" if config.get("move word-sound") else "move text-sound")
					if not shift: say_content(w_s)
				elif y > 0: move_c(y - 1, len(lines[y - 1])); (not shift and bf.say(config.get("new line-text", "line feed")))
				else: play("edge text-sound", None)
			elif x > 0: move_c(y, x - 1); (not shift and say_content(lines[y][x], True))
			elif y > 0: move_c(y - 1, len(lines[y - 1])); (not shift and bf.say(config.get("new line-text", "line feed")))
			else: clear_sel(True); play("edge text-sound", None); say_content(lines[y][x] if lines[y] and x < len(lines[y]) else "", True)

		if bf.keyPressing("right", 200):
			if ctrl:
				if x < len(lines[y]):
					nx, w_s = _word_span_right(lines[y], x, punct_chars)
					move_c(y, nx, "move word-sound" if config.get("move word-sound") else "move text-sound")
					if not shift: say_content(w_s)
				elif y < len(lines) - 1: move_c(y + 1, 0); (not shift and bf.say(config.get("new line-text", "line feed")))
				else: play("edge text-sound", None)
			elif x < len(lines[y]): ch = lines[y][x]; move_c(y, x + 1); (not shift and say_content(ch, True))
			elif y < len(lines) - 1: move_c(y + 1, 0); (not shift and bf.say(config.get("new line-text", "line feed")))
			else: clear_sel(True); play("edge text-sound", None); (not shift and bf.say(config.get("end-of-line-text", "end of line")))

		if bf.keyPressing("up", 200):
			if suggs and s_idx >= 0: s_idx = (s_idx - 1) % len(suggs); bf.say(suggs[s_idx])
			elif ctrl:
				nx, ny, spoken, at_edge = navigate_text(lines, x, y, -1, "paragraph")
				if (ny, nx) != (y, x): move_c(ny, nx, "move line-sound"); (not shift and say_content(spoken))
				else: play("edge text-sound", None); (not shift and say_content(lines[y]))
			elif y > 0: move_c(y - 1, min(x, len(lines[y - 1])), "move line-sound"); (not shift and say_content(lines[y]))
			else: clear_sel(True); play("edge text-sound", None); say_content(lines[y])

		if bf.keyPressing("down", 200):
			if suggs and y == len(lines) - 1: s_idx = (s_idx + 1) % len(suggs); bf.say(suggs[s_idx])
			elif ctrl:
				nx, ny, spoken, at_edge = navigate_text(lines, x, y, 1, "paragraph")
				if (ny, nx) != (y, x): move_c(ny, nx, "move line-sound"); (not shift and say_content(spoken))
				else: play("edge text-sound", None); (not shift and say_content(lines[y]))
			elif y < len(lines) - 1: move_c(y + 1, min(x, len(lines[y + 1])), "move line-sound"); (not shift and say_content(lines[y]))
			else: clear_sel(True); play("edge text-sound", None); say_content(lines[y])

		if bf.keyPressed("page_up"):
			ny = max(0, y - page_step)
			if ny != y or x > 0:
				move_c(ny, min(x, len(lines[ny])), "page-sound" if config.get("page-sound") else "move line-sound")
			else:
				play("edge text-sound", None)
			if not shift: say_content(lines[y])

		if bf.keyPressed("page_down"):
			ny = min(len(lines) - 1, y + page_step)
			if ny != y or x < len(lines[ny]):
				move_c(ny, min(x, len(lines[ny])), "page-sound" if config.get("page-sound") else "move line-sound")
			else:
				play("edge text-sound", None)
			if not shift: say_content(lines[y])

		if bf.keyPressed("home"):
			ny = 0 if ctrl else y
			move_c(ny, 0, "home-end-sound" if config.get("home-end-sound") else "move text-sound")
			if not shift:
				if ctrl: say_content(lines[ny])
				else: say_content(lines[ny][0] if lines[ny] else "", True)

		if bf.keyPressed("end"):
			ny = len(lines) - 1 if ctrl else y
			move_c(ny, len(lines[ny]), "home-end-sound" if config.get("home-end-sound") else "move text-sound")
			if not shift:
				if ctrl: say_content(lines[ny])
				else: bf.say(config.get("end-of-line-text", "end of line") if lines[ny] else config.get("blank-text", "blank"))

		if bf.keyPressed("exit") or bf.keyPressed("esc"):
			if suggs: suggs.clear(); s_idx = -1; continue
			play("exit-sound", None); return None
		if bf.keyPressed("lalt") and not ctrl and not shift and not password:
			say_content("\n".join(lines))


def input(title="", text="", callback=None, password=False, get_data=True, new_config=None, window=None):
	target = window or get_window()
	if target is not None and hasattr(target, "clear_input"): target.clear_input()
	else: pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP, pygame.TEXTINPUT, pygame.TEXTEDITING])
	eff_cfg = {**INPUT_CONFIG, **(new_config or {})}
	is_mob = system.get_platform()["os"] in ("android", "ios") or getattr(target, "platform", "") == "mobile"
	use_os_kb = bool(eff_cfg.get("use_os_keyboard", False)) or not is_mob
	if use_os_kb:
		pygame.key.start_text_input()
		pygame.key.set_text_input_rect(pygame.Rect(0, 0, 320, 32))
		if is_mob:
			try:
				from .pygame_shim import _android_bridge, _ios_bridge
				if _android_bridge.is_android_java_available(): _android_bridge.show_keyboard()
				elif _ios_bridge.is_ios_available(): _ios_bridge.show_keyboard()
			except Exception:
				pass
	prev_gm = getattr(target, "gesture_mode", "game") if target is not None else "game"
	prev_fs = target.get_fullscreen() if (target is not None and hasattr(target, "get_fullscreen")) else True
	rel_fs = bool(eff_cfg.get("release_fullscreen", True))
	prev_fkb = target.is_fullkeyboard() if (target is not None and hasattr(target, "is_fullkeyboard")) else False
	auto_unfkb = bool(eff_cfg.get("auto_unfullkeyboard", True))
	if target is not None:
		if hasattr(target, "set_gesture_mode"): target.set_gesture_mode("ui")
		if rel_fs and prev_fs and hasattr(target, "set_fullscreen"): target.set_fullscreen(False)
		if auto_unfkb and prev_fkb and hasattr(target, "set_fullkeyboard"): target.set_fullkeyboard(False)
		target._vkb_os_kb_shown = bool(use_os_kb)
	try: return _input(title, text, callback, password, get_data, new_config, window)
	finally:
		if use_os_kb or getattr(target, "_vkb_os_kb_shown", False):
			if target is not None: target._vkb_os_kb_shown = False
			pygame.key.stop_text_input()
			if is_mob:
				try:
					from .pygame_shim import _android_bridge, _ios_bridge
					if _android_bridge.is_android_java_available(): _android_bridge.hide_keyboard()
					elif _ios_bridge.is_ios_available(): _ios_bridge.hide_keyboard()
				except Exception:
					pass
		if target is not None:
			if hasattr(target, "set_gesture_mode"): target.set_gesture_mode(prev_gm)
			if rel_fs and hasattr(target, "set_fullscreen"): target.set_fullscreen(prev_fs)
			if auto_unfkb and prev_fkb and hasattr(target, "set_fullkeyboard"): target.set_fullkeyboard(True)
		if target is not None and hasattr(target, "clear_input"):
			target.clear_input()
		else:
			pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP, pygame.TEXTINPUT, pygame.TEXTEDITING, pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP])


class form:
	"""NVDA, VoiceOver & Android TalkBack accessible form with Standard GUI Controls, Table, Tree, MenuBar, Toolbar, Dialog & Auto-Submit."""
	def __init__(self, window=None, config=None):
		self.wnd = window or get_window()
		if self.wnd is None: raise RuntimeError("Create a window before a form")
		self.config = {**deepcopy(FORM_CONFIG), **deepcopy(config or {})}
		self.items, self.cursor, self._touch, self._pending_btn, self._active_group, self._active_accordion = [], 0, _TouchEngine(), None, None, None
		self._prev_cursor_before_menubar = None

	def add(self, name, kind="button", value=None, choices=None, callback=None, config=None, **kwargs):
		valid = (
			"button", "check", "switch", "link", "separator", "input", "list", "multi_list",
			"radio", "combo", "editable_combo", "tree", "dir_tree", "slider", "spin", "tab",
			"context", "progress", "meter", "table", "dialog", "heading", "quote", "note",
			"emphasis", "frame", "live", "accordion", "menu_bar", "toolbar", "status_bar",
			"date", "time", "hotkey",
		)
		if kind not in valid: raise ValueError(f"Unknown control: {kind}")
		if any(it["name"] == name for it in self.items): raise ValueError(f"Duplicate control: {name}")

		cfg = {**deepcopy(self.config), **deepcopy(config or {})}
		for k in (
			"readonly", "multiline", "number_only", "password", "max_length", "placeholder",
			"tab_page", "group", "accordion", "disabled", "hidden", "required", "validator",
			"url", "hint", "label", "color", "bg_color", "border_color", "font", "font_size",
			"pos", "size", "border", "margin", "padding", "level", "auto_submit", "adjacent_submit",
			"auto_submit_combo", "auto_submit_tree", "auto_submit_list", "default_submit", "cancel_button",
			"validate", "suggestions", "table_read_header", "table_read_row_header", "table_read_coords",
			"table_cell_border", "page_step", "typeahead", "typeahead_timeout",
		):
			if k in kwargs: cfg[k] = kwargs[k]
		if cfg.get("group") is None and self._active_group is not None:
			cfg["group"] = self._active_group
		if cfg.get("accordion") is None and self._active_accordion is not None and kind != "accordion":
			cfg["accordion"] = self._active_accordion
		if not (config and "label" in config) and "label" not in kwargs and not cfg["label"]: cfg["label"] = name
		if "suggestions" in kwargs: cfg["input"]["suggestions"] = kwargs["suggestions"]

		clean_lbl, acc_key = _parse_access_key(cfg.get("label", ""))
		item = {"name": name, "kind": kind, "value": value, "callback": callback, "config": cfg, "access_key": acc_key, "clean_label": clean_lbl}
		if kind == "link":
			item["url"] = kwargs.get("url") or (str(value) if value else "")
			if not cfg.get("context"):
				cfg["context"] = ["Open link", "Copy URL"]
				def _link_ctx(frm, it, idx, sel):
					if idx == 0: _open_url(it.get("url"))
					elif idx == 1:
						try: _copy(it.get("url", ""))
						except Exception: pass
				cfg["context_callback"] = _link_ctx
		elif kind in ("check", "switch"):
			item["value"] = bool(value)

		if kind in ("list", "radio", "combo", "context"):
			from .menu import menu
			mcfg = {**cfg["menu"]}
			if "page_step" not in mcfg and cfg.get("page_step"): mcfg["page_step"] = cfg["page_step"]
			if "typeahead" not in mcfg: mcfg["typeahead"] = cfg.get("typeahead", True)
			if "typeahead_timeout" not in mcfg: mcfg["typeahead_timeout"] = cfg.get("typeahead_timeout", 700)
			if "edge-sound" not in mcfg and cfg.get("edge-sound"): mcfg["edge-sound"] = cfg["edge-sound"]
			item["menu"] = menu()
			item["menu"].init(self.wnd, items=choices or [], config=mcfg)
			item["menu"].handle_touch = False
			item["menu"].cursor = max(0, min(int(value or 0), item["menu"].Len() - 1)) if item["menu"].items else 0
			item["value"] = item["menu"].cursor if item["menu"].items else 0
			if kind == "combo":
				item["expanded"] = False
				item["_ta_buf"] = ""
				item["_ta_ts"] = 0.0

		elif kind == "multi_list":
			ch_list = [str(c) for c in (choices or [])]
			sel_set = set()
			if isinstance(value, (list, tuple, set)):
				for v in value:
					if isinstance(v, int) and 0 <= v < len(ch_list): sel_set.add(v)
					elif isinstance(v, str) and v in ch_list: sel_set.add(ch_list.index(v))
			item.update({"choices": ch_list, "selected_indices": sel_set, "ml_cursor": 0, "_ta_buf": "", "_ta_ts": 0.0})
			item["value"] = sorted(sel_set)

		elif kind == "editable_combo":
			ch_list = [str(c) for c in (choices or [])]
			init_v = str(value) if value is not None else (ch_list[0] if ch_list else "")
			item.update({"choices": ch_list, "filtered": list(ch_list), "filter_text": init_v, "ec_cursor": 0, "expanded": False})
			item["value"] = init_v

		elif kind == "tree":
			item["nodes"] = self._normalize_tree(choices or [])
			item["flat"] = self._flatten_tree(item["nodes"])
			item["tree_cursor"] = max(0, min(int(value or 0), len(item["flat"]) - 1)) if item["flat"] else 0
			item["value"] = item["flat"][item["tree_cursor"]]["node"]["label"] if item["flat"] else None
			item["_ta_buf"], item["_ta_ts"] = "", 0.0

		elif kind == "dir_tree":
			rp = str(kwargs.get("path") or value or choices or os.getcwd())
			inc = bool(kwargs.get("include_files", cfg.get("include_files", True)))
			exts = kwargs.get("extensions", cfg.get("extensions"))
			item["include_files"] = inc
			item["extensions"] = [e.lower().lstrip(".") for e in exts] if exts else None
			item["root_path"] = rp
			item["nodes"] = self._build_dir_nodes(rp, include_files=inc, expand_root=True, extensions=item["extensions"])
			item["flat"] = self._flatten_tree(item["nodes"])
			item["tree_cursor"] = 0
			item["value"] = item["flat"][0]["node"]["path"] if item["flat"] else rp
			item["_ta_buf"], item["_ta_ts"] = "", 0.0

		elif kind in ("slider", "progress", "meter", "spin"):
			s_min = kwargs.get("min", kwargs.get("min_val", cfg.get("min", 0)))
			s_max = kwargs.get("max", kwargs.get("max_val", cfg.get("max", 100)))
			s_step = kwargs.get("step", cfg.get("step", 1))
			def_unit = "%" if kind in ("progress", "meter") else ""
			item.update({
				"min": s_min, "max": s_max, "step": s_step,
				"page_step": kwargs.get("page_step", cfg.get("page_step", s_step * 10)),
				"unit": kwargs.get("unit", cfg.get("unit", def_unit)),
			})
			item["value"] = max(s_min, min(s_max, s_min if value is None else value))
			item["_last_pct"] = -1
			if kind == "spin":
				item["spin_buf"] = ""
				item["_spin_ts"] = 0.0

		elif kind == "tab":
			tabs = list(choices or ["Tab 1"])
			idx = max(0, min(value, len(tabs) - 1)) if isinstance(value, int) else (tabs.index(value) if isinstance(value, str) and value in tabs else 0)
			item.update({"tabs": tabs, "tab_cursor": idx, "value": tabs[idx] if tabs else None})

		elif kind == "table":
			hdrs = list(kwargs.get("headers", choices or []))
			raw_rows = kwargs.get("rows", value)
			rows = [list(r) for r in (raw_rows if isinstance(raw_rows, (list, tuple)) else [])]
			cols_n = max([len(hdrs)] + [len(r) for r in rows] + [1])
			for r in rows:
				while len(r) < cols_n: r.append("")
			row_hdrs = list(kwargs.get("row_headers", []))
			item.update({"headers": hdrs, "row_headers": row_hdrs, "rows": rows or [[""] * cols_n], "row": 0, "col": 0})
			item["value"] = (0, 0, item["rows"][0][0] if item["rows"] else "")

		elif kind == "accordion":
			item["expanded"] = bool(value if value is not None else kwargs.get("expanded", False))
			item["value"] = item["expanded"]

		elif kind == "menu_bar":
			# choices = [{"label": "&File", "items": [{"label": "&Open", "callback": fn, "children": [...]}]}]
			menus = []
			for m in (choices or []):
				if isinstance(m, dict):
					sub_items = []
					for si in (m.get("items") or []):
						if isinstance(si, str): sub_items.append({"label": si, "callback": None, "children": [], "enabled": True})
						elif isinstance(si, dict): sub_items.append({"label": str(si.get("label", "")), "callback": si.get("callback"), "children": si.get("children") or [], "enabled": si.get("enabled", True), "value": si.get("value")})
					menus.append({"label": str(m.get("label", "Menu")), "items": sub_items})
			item.update({"menus": menus, "mb_menu": 0, "mb_item": 0, "mb_open": False, "value": None})

		elif kind == "toolbar":
			btns = []
			for b in (choices or []):
				if isinstance(b, str): btns.append({"label": b, "callback": None, "enabled": True})
				elif isinstance(b, dict): btns.append({"label": str(b.get("label", "")), "callback": b.get("callback"), "enabled": b.get("enabled", True), "name": b.get("name", b.get("label", ""))})
			item.update({"buttons": btns, "tb_cursor": 0, "value": btns[0]["label"] if btns else None})

		elif kind == "status_bar":
			item["value"] = "" if value is None else str(value)

		elif kind == "date":
			if isinstance(value, (list, tuple)) and len(value) == 3:
				dt_v = [int(value[0]), max(1, min(12, int(value[1]))), max(1, min(31, int(value[2])))]
			else:
				tm = time.localtime()
				dt_v = [tm.tm_year, tm.tm_mon, tm.tm_mday]
			item.update({"dt_values": dt_v, "dt_seg": 0, "dt_buf": "", "_dt_ts": 0.0, "value": f"{dt_v[0]:04d}-{dt_v[1]:02d}-{dt_v[2]:02d}"})

		elif kind == "time":
			if isinstance(value, (list, tuple)) and len(value) == 3:
				tm_v = [max(0, min(23, int(value[0]))), max(0, min(59, int(value[1]))), max(0, min(59, int(value[2])))]
			else:
				tm = time.localtime()
				tm_v = [tm.tm_hour, tm.tm_min, tm.tm_sec]
			item.update({"dt_values": tm_v, "dt_seg": 0, "dt_buf": "", "_dt_ts": 0.0, "value": f"{tm_v[0]:02d}:{tm_v[1]:02d}:{tm_v[2]:02d}"})

		elif kind == "hotkey":
			item.update({"capturing": False, "value": str(value) if value else ""})

		elif kind == "dialog":
			item["buttons"] = list(choices or ("OK", "Cancel"))
			item["text"] = str(value or kwargs.get("text", ""))

		elif kind == "live":
			item["_last_val"] = item["value"]

		self.items.append(item)
		return item

	def begin_accordion(self, name, label=None, expanded=False, config=None, **kwargs):
		"""Add an accordion header and assign subsequent ``add()`` calls to it until ``end_accordion()``."""
		self.add(name, "accordion", value=bool(expanded), label=label or name, config=config, **kwargs)
		self._active_accordion = name
		return self

	def end_accordion(self):
		self._active_accordion = None
		return self

	def notify_live(self, name_or_text, new_value=None, interrupt=True):
		"""Dynamic live region announcement (NVDA/ARIA aria-live style)."""
		for it in self.items:
			if it["name"] == name_or_text:
				if new_value is not None: it["value"] = new_value
				it["_last_val"] = it["value"]
				self._sound("live", it)
				self.wnd.say(f"{it['clean_label']}: {it['value']}" if it["clean_label"] else str(it["value"]), i=bool(interrupt))
				return
		self._sound("live")
		self.wnd.say(str(name_or_text), i=bool(interrupt))

	def update_progress(self, name, value, announce_step=10):
		"""Update progress/meter dynamically and announce milestone percentages."""
		for it in self.items:
			if it["name"] == name and it["kind"] in ("progress", "meter"):
				it["value"] = max(it["min"], min(it["max"], value))
				pct = int(((it["value"] - it["min"]) / ((it["max"] - it["min"]) or 1)) * 100)
				if announce_step and pct // announce_step != it.get("_last_pct", -1) // announce_step:
					it["_last_pct"] = pct
					self._sound(it["kind"], it)
					self.wnd.say(f"{pct}%")
				return

	def _find_adjacent_button(self, item):
		"""Find button immediately next to input/combo or fallback submit button."""
		if not item["config"].get("adjacent_submit", True): return None
		vis = self._visible_items()
		if item in vis:
			idx = vis.index(item)
			if idx + 1 < len(vis) and vis[idx + 1]["kind"] == "button":
				return vis[idx + 1]
		if item["config"].get("auto_submit"):
			return next((it for it in vis if it["kind"] == "button" and it["config"].get("default_submit")), None)
		return None

	def _trigger_button(self, btn_item):
		if btn_item["config"].get("disabled"):
			_haptic_preset("blocked")
			self.wnd.say(btn_item["config"].get("unavailable-text", "unavailable"))
			return None
		if btn_item["config"].get("validate") or (self.config.get("auto_validate") and not btn_item["config"].get("cancel_button")):
			ok, _ = self.validate(announce=True)
			if not ok:
				return None
		self.cursor = self.items.index(btn_item)
		self._sound("enter", btn_item)
		self.wnd.say(f"{btn_item['clean_label']} {btn_item['config']['button-text']}")
		if btn_item["callback"]: btn_item["callback"](self, btn_item)
		self._pending_btn = btn_item["name"]
		return btn_item["name"]

	def _active_tab_pages(self):
		active = {v for it in self.items if it["kind"] == "tab" and it["value"] is not None for v in (it["value"], it["tab_cursor"])}
		return active if any(it["kind"] == "tab" for it in self.items) else None

	def _visible_items(self, include_bars=False):
		act = self._active_tab_pages()
		acc_state = {it["name"]: bool(it.get("expanded")) for it in self.items if it["kind"] == "accordion"}
		out = []
		for it in self.items:
			if it["config"].get("hidden") or it["kind"] == "separator":
				continue
			if not include_bars and it["kind"] in ("menu_bar", "status_bar"):
				continue
			acc_owner = it["config"].get("accordion")
			if acc_owner and acc_owner in acc_state and not acc_state[acc_owner]:
				continue
			if act is None or it["kind"] == "tab" or it["config"].get("tab_page") is None or it["config"].get("tab_page") in act:
				out.append(it)
		return out

	def begin_group(self, label):
		"""Start a logical NVDA/ARIA grouping container; subsequent ``add()`` calls inherit it until ``end_group()``."""
		self._active_group = str(label)
		return self

	def end_group(self):
		self._active_group = None
		return self

	def validate(self, announce=True):
		"""Validate all visible controls with ``required=True`` or ``validator=fn``. Returns ``(ok, errors)``."""
		errors = []
		for idx, it in enumerate(self.items):
			cfg = it["config"]
			if cfg.get("hidden") or cfg.get("disabled"):
				continue
			val = it.get("value")
			lbl = it.get("clean_label") or cfg.get("label") or it["name"]
			is_empty = (val is None or (isinstance(val, (list, tuple, set)) and len(val) == 0) or (isinstance(val, str) and val.strip() == ""))
			if cfg.get("required") and is_empty:
				errors.append((idx, it["name"], f"{lbl}: {cfg.get('required-text', 'required')}"))
				continue
			vfn = cfg.get("validator")
			if callable(vfn):
				res = vfn(val, it)
				if res is False:
					errors.append((idx, it["name"], f"{lbl}: {cfg.get('invalid-text', 'invalid value')}"))
				elif isinstance(res, str) and res:
					errors.append((idx, it["name"], f"{lbl}: {res}"))
		if errors and announce:
			first_idx, _, msg = errors[0]
			self.cursor = first_idx
			self._sound("error", self.items[first_idx])
			_haptic_preset("error")
			self.wnd.say(msg)
		return (len(errors) == 0), errors

	def _build_dir_nodes(self, path, include_files=True, expand_root=False, extensions=None):
		path = os.path.abspath(path)
		nd = {"label": os.path.basename(path) or path, "path": path, "is_dir": os.path.isdir(path), "expanded": False, "loaded": False, "children": []}
		if nd["is_dir"] and expand_root: self._load_dir_node(nd, include_files, extensions=extensions); nd["expanded"] = True
		return [nd]

	def _load_dir_node(self, node, include_files=True, extensions=None):
		if not node.get("is_dir") or node.get("loaded"): return
		dirs, files = [], []
		try:
			with os.scandir(node["path"]) as entries:
				for e in entries:
					if not e.name.startswith("."):
						if e.is_dir(follow_symlinks=False):
							dirs.append(e)
						elif include_files:
							if not extensions or any(e.name.lower().endswith("." + ext) for ext in extensions):
								files.append(e)
			dirs.sort(key=lambda x: x.name.lower()); files.sort(key=lambda x: x.name.lower())
			node["children"] = [{"label": d.name, "path": d.path, "is_dir": True, "expanded": False, "loaded": False, "children": []} for d in dirs] + ([{"label": f.name, "path": f.path, "is_dir": False, "expanded": False, "loaded": True, "children": []} for f in files] if include_files else [])
		except PermissionError: node["children"] = []
		node["loaded"] = True

	def _normalize_tree(self, nodes):
		res = []
		for n in nodes:
			if isinstance(n, str): res.append({"label": n, "children": [], "expanded": False})
			elif isinstance(n, dict): res.append({"label": str(n.get("label", n.get("name", "item"))), "children": self._normalize_tree(n.get("children", [])), "expanded": bool(n.get("expanded", False)), "checked": n.get("checked"), "data": n.get("data")})
		return res

	def _flatten_tree(self, nodes, level=1, parent=None):
		flat, total = [], len(nodes)
		for idx, nd in enumerate(nodes):
			ent = {"node": nd, "level": level, "index": idx + 1, "total": total, "parent": parent}
			flat.append(ent)
			if nd.get("children") and nd.get("expanded", False): flat.extend(self._flatten_tree(nd["children"], level + 1, ent))
		return flat

	def allowed(self, action, item=None):
		scopes = [self.config["permissions"]] + ([item["config"]["permissions"]] if item else [])
		return all(-1 in s or action in s for s in scopes)

	def _sound(self, action, item=None):
		snd = (item["config"] if item else self.config).get(action + "-sound")
		if snd: playsingle(snd)

	def _format_tree_entry(self, item):
		if not item["flat"]: return item["config"]["blank-text"]
		ent = item["flat"][item["tree_cursor"]]
		nd, cfg = ent["node"], item["config"]
		pts = [nd["label"]]
		if nd.get("checked") is not None: pts.append(cfg["checked-text"] if nd["checked"] else cfg["unchecked-text"])
		has_sub = bool(nd.get("children")) or (item["kind"] == "dir_tree" and nd.get("is_dir") and not nd.get("loaded"))
		if has_sub:
			pts.append(cfg["expanded-text"] if nd.get("expanded", False) else cfg["collapsed-text"])
			if nd.get("loaded", True): pts.append(cfg.get("items-count-text", "%d items") % len(nd["children"]))
		pts.extend([cfg["level-text"] % ent["level"], cfg["np-text"] % (ent["index"], ent["total"])])
		return cfg["sep-text"].join(str(p) for p in pts if p != "")

	def _format_table_cell(self, item, read_table_meta=False):
		"""Cross-platform screen-reader table cell announcement: [Table Title, RxC], [Row/Col Header], Row X, Col Y, Content."""
		cfg = item["config"]
		r, c = item["row"], item["col"]
		rows, hdrs, rhdrs = item["rows"], item["headers"], item.get("row_headers") or []
		pts = []
		if read_table_meta:
			if item["clean_label"]: pts.append(item["clean_label"])
			pts.append(cfg["table-text"])
			pts.append(cfg["table-size-text"] % (len(rows), len(hdrs) or (len(rows[0]) if rows else 0)))
		if cfg.get("table_read_row_header", True) and rhdrs and r < len(rhdrs): pts.append(str(rhdrs[r]))
		if cfg.get("table_read_header", True) and hdrs and c < len(hdrs): pts.append(str(hdrs[c]))
		if cfg.get("table_read_coords", True): pts.extend([cfg["row-text"] % (r + 1), cfg["col-text"] % (c + 1)])
		val = str(rows[r][c]) if (r < len(rows) and c < len(rows[r])) else ""
		pts.append(val if val != "" else cfg["blank-text"])
		return cfg["sep-text"].join(pts)

	def _format_multi_list_entry(self, item):
		cfg = item["config"]
		ch = item["choices"]
		if not ch: return cfg["blank-text"]
		mc = item["ml_cursor"]
		st = cfg["selected-text"] if mc in item["selected_indices"] else cfg["unselected-text"]
		pts = [ch[mc], st, cfg["np-text"] % (mc + 1, len(ch))]
		return cfg["sep-text"].join(pts)

	def _get_input_type_tags(self, item):
		cfg, icfg = item["config"], item["config"].get("input", {})
		pms = icfg.get("permissions", INPUT_CONFIG["permissions"])
		ro = cfg.get("readonly") or icfg.get("readonly") or not self.allowed("edit", item) or (0 not in pms and -1 not in pms)
		pw = cfg.get("password") or icfg.get("password") or (not self.allowed("read", item) and not cfg.get("readonly")) or (isinstance(pms, (list, tuple, set)) and any(isinstance(x, int) for x in pms) and 2 not in pms and -1 not in pms and not cfg.get("readonly") and not icfg.get("readonly"))
		tags = ([cfg["password-text"]] if pw else []) + [cfg["input-text"]]
		if ro: tags.append(cfg["readonly-text"])
		if cfg.get("number_only") or icfg.get("number_only"): tags.append(cfg["number-text"])
		if cfg.get("multiline") or icfg.get("multiline"): tags.append(cfg["multiline-text"])
		return tags

	def read(self):
		if not self.items: return ""
		item = self.items[self.cursor]
		if not self.allowed("read", item): return ""
		cfg, k, lbl, pts = item["config"], item["kind"], item.get("clean_label", item["config"]["label"]), []

		if k == "input":
			if lbl: pts.append(lbl)
			pts.extend(self._get_input_type_tags(item))
			vs = str(item["value"] if item["value"] is not None else "")
			pts.append(((str(cfg["placeholder"]) + cfg["sep-text"]) if cfg.get("placeholder") else "") + cfg["blank-text"] if vs == "" else (" ".join([cfg["star-text"]] * len(vs)) if cfg.get("password") else vs))
		elif k == "check": pts.extend([p for p in (lbl, cfg["check-text"], cfg["checked-text"] if item["value"] else cfg["unchecked-text"]) if p])
		elif k == "switch": pts.extend([p for p in (lbl, cfg.get("switch-text", "switch"), cfg.get("on-text", "on") if item["value"] else cfg.get("off-text", "off")) if p])
		elif k == "link": pts.extend([p for p in (lbl, cfg.get("link-text", "link")) if p])
		elif k == "button": pts.extend([p for p in (lbl, cfg["button-text"]) if p])
		elif k in ("slider", "progress", "meter", "spin"):
			pts.extend([p for p in (lbl, cfg[f"{k}-text"], f"{item['value']}{item.get('unit', '')}") if p])
		elif k == "tab":
			ct = item["tabs"][item["tab_cursor"]] if item["tabs"] else cfg["blank-text"]
			pts.append(f"{ct} {cfg['tab-text']} {cfg['selected-text']}")
			if item["tabs"]: pts.append(cfg["np-text"] % (item["tab_cursor"] + 1, len(item["tabs"])))
		elif k == "list":
			pts.extend([p for p in (lbl, cfg["list-text"], item["menu"].getReadStr() if item["menu"].items else cfg["blank-text"]) if p])
		elif k == "multi_list":
			pts.extend([p for p in (lbl, cfg["multi_list-text"], cfg["checked-count-text"] % (len(item["selected_indices"]), len(item["choices"])), self._format_multi_list_entry(item)) if p])
		elif k == "radio":
			ct = item["menu"].getReadStr() if item["menu"].items else cfg["blank-text"]
			pts.extend([f"{lbl}: {ct}" if lbl else ct, cfg["radio-text"], cfg["checked-text"]])
			if item["menu"].items: pts.append(cfg["np-text"] % (item["menu"].cursor + 1, item["menu"].Len()))
		elif k == "combo":
			ct = item["menu"].getReadStr() if item["menu"].items else cfg["blank-text"]
			pts.extend([p for p in (lbl, cfg["combo-text"], ct, cfg["expanded-text"] if item.get("expanded") else cfg["collapsed-text"]) if p])
		elif k == "editable_combo":
			ct = item.get("filter_text") or str(item.get("value") or "") or cfg["blank-text"]
			pts.extend([p for p in (lbl, cfg["editable_combo-text"], ct, cfg["expanded-text"] if item.get("expanded") else cfg["collapsed-text"]) if p])
		elif k in ("tree", "dir_tree"):
			pts.extend([p for p in (lbl, cfg[f"{k}-text"], self._format_tree_entry(item)) if p])
		elif k == "table":
			pts.append(self._format_table_cell(item, read_table_meta=True))
		elif k == "accordion":
			pts.extend([p for p in (lbl, cfg["accordion-text"], cfg["expanded-text"] if item.get("expanded") else cfg["collapsed-text"]) if p])
		elif k == "menu_bar":
			if item["menus"]:
				mdef = item["menus"][item["mb_menu"]]
				mlbl, _ = _parse_access_key(mdef["label"])
				if item["mb_open"] and mdef["items"]:
					slbl, _ = _parse_access_key(mdef["items"][item["mb_item"]]["label"])
					role_t = cfg["submenu-text"] if mdef["items"][item["mb_item"]].get("children") else cfg["menu_item-text"]
					pts.extend([slbl, role_t, cfg["np-text"] % (item["mb_item"] + 1, len(mdef["items"]))])
				else:
					pts.extend([cfg["menu_bar-text"], mlbl, cfg["submenu-text"], cfg["np-text"] % (item["mb_menu"] + 1, len(item["menus"]))])
		elif k == "toolbar":
			if item["buttons"]:
				blbl, _ = _parse_access_key(item["buttons"][item["tb_cursor"]]["label"])
				pts.extend([lbl, cfg["toolbar-text"], blbl, cfg["button-text"], cfg["np-text"] % (item["tb_cursor"] + 1, len(item["buttons"]))])
			else:
				pts.extend([lbl, cfg["toolbar-text"], cfg["blank-text"]])
		elif k == "status_bar":
			pts.extend([p for p in (cfg["status_bar-text"], str(item["value"] or lbl or cfg["blank-text"])) if p])
		elif k in ("date", "time"):
			part_names = cfg["date-parts"] if k == "date" else cfg["time-parts"]
			si = item["dt_seg"]
			pts.extend([p for p in (lbl, cfg[f"{k}-text"], str(item["value"]), f"{part_names[si]} {item['dt_values'][si]}") if p])
		elif k == "hotkey":
			hv = cfg["press-hotkey-text"] if item.get("capturing") else (str(item["value"]) if item["value"] else cfg["hotkey-cleared-text"])
			pts.extend([p for p in (lbl, cfg["hotkey-text"], hv) if p])
		elif k == "dialog":
			pts.extend([p for p in (lbl, cfg["dialog-text"], item.get("text", "")) if p])
		elif k == "heading":
			pts.extend([cfg["heading-text"] % cfg.get("level", 1), lbl, str(item["value"] or "")])
		elif k in ("quote", "note", "emphasis", "frame", "live"):
			pts.extend([cfg[f"{k}-text"], lbl, str(item["value"] or "")])
		elif k == "context":
			pts.extend([p for p in (lbl, cfg["context-text"]) if p])

		if item.get("access_key") and cfg.get("read_access_key", True):
			pts.append(cfg["access-key-text"] % item["access_key"].upper())
		if cfg.get("disabled"): pts.append(cfg.get("unavailable-text", "unavailable"))
		if cfg.get("required"): pts.append(cfg.get("required-text", "required"))
		if cfg["hint"]: pts.append(cfg["hint"])
		if cfg["readNP"]:
			vis = self._visible_items()
			if item in vis:
				pts.append(cfg["np-text"] % (vis.index(item) + 1, len(vis)))

		text = cfg["sep-text"].join(str(p) for p in pts if p != "")
		self.wnd.say(text)
		return text

	def move(self, step):
		vis = self._visible_items()
		if vis and self.allowed("move"):
			cur_it = self.items[self.cursor]
			prev_group = cur_it["config"].get("group")
			if cur_it["kind"] in ("combo", "editable_combo") and cur_it.get("expanded"): cur_it["expanded"] = False
			if cur_it["kind"] == "menu_bar" and cur_it.get("mb_open"): cur_it["mb_open"] = False
			if cur_it["kind"] == "table": self.wnd.say(cur_it["config"]["out-of-table-text"])
			cur_v = vis.index(cur_it) if cur_it in vis else 0
			raw_next = cur_v + step
			wrapped = False
			if not self.config.get("wrap_focus", True):
				if raw_next < 0 or raw_next >= len(vis):
					self._sound("edge", cur_it); self.read(); return
				nxt = vis[raw_next]
			else:
				if raw_next < 0 or raw_next >= len(vis): wrapped = True
				nxt = vis[raw_next % len(vis)]
			next_group = nxt["config"].get("group")
			self.cursor = self.items.index(nxt)
			self._sound("wrap" if wrapped and self.config.get("wrap-sound") else "focus", nxt)
			_haptic_preset("tick")
			if prev_group != next_group:
				if prev_group:
					self.wnd.say(self.config.get("out-of-group-text", "out of %s") % prev_group)
				if next_group:
					self.wnd.say(f"{next_group}{self.config['sep-text']}{self.config.get('group-text', 'grouping')}")
			if nxt["kind"] == "input" and nxt["config"].get("auto_enter_input", True) and not nxt["config"].get("disabled") and getattr(self.wnd, "platform", "pc") != "mobile":
				self.enter()
			else:
				self.read()

	def _restore_window_modes(self):
		if getattr(self, "_ui_mode_active", False):
			self._ui_mode_active = False
			if hasattr(self.wnd, "set_gesture_mode"):
				self.wnd.set_gesture_mode(getattr(self, "_prev_gm", "game"))
			if self.config.get("release_fullscreen", True) and hasattr(self.wnd, "set_fullscreen"):
				self.wnd.set_fullscreen(getattr(self, "_prev_fs", True))
			if self.config.get("auto_unfullkeyboard", False) and getattr(self, "_prev_fkb", False) and hasattr(self.wnd, "set_fullkeyboard"):
				self.wnd.set_fullkeyboard(True)

	def mainloop(self):
		self._prev_gm = getattr(self.wnd, "gesture_mode", "game")
		self._prev_fs = self.wnd.get_fullscreen() if hasattr(self.wnd, "get_fullscreen") else True
		self._prev_fkb = self.wnd.is_fullkeyboard() if hasattr(self.wnd, "is_fullkeyboard") else False
		self._ui_mode_active = True
		if hasattr(self.wnd, "set_gesture_mode"):
			self.wnd.set_gesture_mode("ui")
		if self.config.get("release_fullscreen", True) and self._prev_fs and hasattr(self.wnd, "set_fullscreen"):
			self.wnd.set_fullscreen(False)
		if self.config.get("auto_unfullkeyboard", False) and self._prev_fkb and hasattr(self.wnd, "set_fullkeyboard"):
			self.wnd.set_fullkeyboard(False)
		vis = self._visible_items()
		if vis and (not self.items or self.items[self.cursor] not in vis):
			self.cursor = self.items.index(vis[0])
		self._sound("open")
		if self.config["label"] and self.allowed("read"): self.wnd.say(self.config["label"])
		if self.items and self.items[self.cursor]["kind"] == "input" and self.items[self.cursor]["config"].get("auto_enter_input", True) and not self.items[self.cursor]["config"].get("disabled") and getattr(self.wnd, "platform", "pc") != "mobile":
			self.enter()
		else:
			self.read()

	def open_context_menu(self, choices=None, item=None):
		target = item or (self.items[self.cursor] if self.items else None)
		if not self.allowed("context", target): return None
		ctx_c = choices if choices is not None else (target["config"].get("context") if target else self.config.get("context"))
		if not ctx_c: return None
		from .menu import menu
		ctx = menu()
		ctx.init(self.wnd, ttl=self.config["context-text"], items=ctx_c, config=target["config"]["menu"] if target else self.config["menu"])
		self._sound("context", target)
		ctx.open()
		while True:
			self.wnd.frameUpdate()
			res = ctx.frameUpdate()
			if res == -1: self.read(); return None
			elif res is not None and res >= 0:
				sel = ctx.getString(res)
				if target and target["config"].get("context_callback"): target["config"]["context_callback"](self, target, res, sel)
				self.read(); return sel

	def enter(self):
		if not self.items: return None
		item = self.items[self.cursor]
		if item["config"].get("disabled"):
			_haptic_preset("blocked")
			self.wnd.say(item["config"].get("unavailable-text", "unavailable"))
			return None
		if not self.allowed("enter", item): return None
		k, cfg = item["kind"], item["config"]

		if k == "button":
			if cfg.get("validate") or (self.config.get("auto_validate") and not cfg.get("cancel_button")):
				ok, _ = self.validate(announce=True)
				if not ok:
					return None
			self._sound("enter", item)
			_haptic_preset("click")
			if item["callback"]: item["callback"](self, item)
			self._restore_window_modes()
			return item["name"]

		if k == "check":
			if not self.allowed("check", item): return None
			item["value"] = not item["value"]
			self._sound("check", item)
			_haptic_preset("click")
			self.wnd.say(cfg["checked-text"] if item["value"] else cfg["unchecked-text"])

		elif k == "switch":
			if not self.allowed("check", item): return None
			item["value"] = not item["value"]
			self._sound("check", item)
			_haptic_preset("click")
			self.wnd.say(cfg.get("on-text", "on") if item["value"] else cfg.get("off-text", "off"))

		elif k == "link":
			url = item.get("url") or cfg.get("url") or str(item.get("value") or "")
			self._sound("link", item)
			_haptic_preset("click")
			if url: _open_url(url)
			if item["callback"]: item["callback"](self, item)
			return item["name"]

		elif k == "accordion":
			item["expanded"] = not item.get("expanded", False)
			item["value"] = item["expanded"]
			self._sound("expand" if item["expanded"] else "collapse", item)
			self._sound("accordion", item)
			_haptic_preset("click")
			self.wnd.say(cfg["expanded-text"] if item["expanded"] else cfg["collapsed-text"])

		elif k == "toolbar":
			if item["buttons"]:
				bdef = item["buttons"][item["tb_cursor"]]
				if not bdef.get("enabled", True):
					_haptic_preset("blocked"); self.wnd.say(cfg["unavailable-text"]); return None
				item["value"] = bdef.get("name") or bdef["label"]
				self._sound("toolbar", item); self._sound("enter", item)
				_haptic_preset("click")
				if callable(bdef.get("callback")): bdef["callback"](self, item, bdef)

		elif k == "menu_bar":
			if item["menus"]:
				if not item["mb_open"]:
					item["mb_open"] = True; item["mb_item"] = 0
					self._sound("expand", item); self.read()
				else:
					mdef = item["menus"][item["mb_menu"]]
					if mdef["items"] and 0 <= item["mb_item"] < len(mdef["items"]):
						sub = mdef["items"][item["mb_item"]]
						if not sub.get("enabled", True):
							_haptic_preset("blocked"); self.wnd.say(cfg["unavailable-text"]); return None
						if sub.get("children"):
							res_sub = self.open_context_menu(choices=[c["label"] if isinstance(c, dict) else str(c) for c in sub["children"]], item=item)
							if res_sub is not None:
								item["value"] = res_sub
								item["mb_open"] = False
								if item["callback"]: item["callback"](self, item)
								if self._prev_cursor_before_menubar is not None:
									self.cursor = self._prev_cursor_before_menubar; self._prev_cursor_before_menubar = None
							return item["name"]
						item["value"] = sub.get("value") if sub.get("value") is not None else sub["label"]
						item["mb_open"] = False
						self._sound("menu_bar", item); self._sound("enter", item)
						if callable(sub.get("callback")): sub["callback"](self, item, sub)
						if item["callback"]: item["callback"](self, item)
						if self._prev_cursor_before_menubar is not None:
							self.cursor = self._prev_cursor_before_menubar; self._prev_cursor_before_menubar = None; self.read()
						return item["name"]

		elif k == "hotkey":
			if not self.allowed("edit", item) or cfg.get("readonly"):
				self.wnd.say(cfg["readonly-text"]); return None
			item["capturing"] = True
			self._sound("hotkey", item)
			self.wnd.say(cfg["press-hotkey-text"])
			return item["name"]

		elif k == "multi_list":
			if item["choices"] and self.allowed("check", item):
				mc = item["ml_cursor"]
				if mc in item["selected_indices"]:
					item["selected_indices"].remove(mc)
					st_txt = cfg["unselected-text"]
				else:
					item["selected_indices"].add(mc)
					st_txt = cfg["selected-text"]
				item["value"] = sorted(item["selected_indices"])
				self._sound("check", item); self._sound("multi_list", item)
				_haptic_preset("click")
				self.wnd.say(f"{item['choices'][mc]}{cfg['sep-text']}{st_txt}")

		elif k == "list":
			self._sound("enter", item)
			if item["callback"]: item["callback"](self, item)
			if cfg.get("auto_submit_list", False):
				adj_btn = self._find_adjacent_button(item)
				if adj_btn: return self._trigger_button(adj_btn)
			return item["name"]

		elif k == "input":
			ro = cfg.get("readonly") or not self.allowed("edit", item)
			step, entered = [], []
			self._sound("edit", item)
			edit = {
				**deepcopy(cfg["input"]), "tab exit": step.append, "enter_submit": lambda: entered.append(True),
				"announce_type": True, "readonly": ro, "multiline": cfg.get("multiline", False),
				"number_only": cfg.get("number_only", False), "max_length": cfg.get("max_length", 0),
				"placeholder": cfg.get("placeholder", ""), "edit-text": cfg.get("input-text", "edit"),
				"readonly-text": cfg.get("readonly-text", "read only"), "multiline-text": cfg.get("multiline-text", "multi line"),
				"password-text": cfg.get("password-text", "password"), "number-text": cfg.get("number-text", "number only"),
				"blank-text": cfg.get("blank-text", "blank"),
			}
			if not self.allowed("read", item):
				pms = edit.get("permissions", INPUT_CONFIG["permissions"])
				edit["permissions"] = [p for p in (range(15) if -1 in pms else pms) if p != 2]
			res = input(item["clean_label"] if self.allowed("read", item) else "", str(item["value"] if item["value"] is not None else ""), password=cfg.get("password", False), new_config=edit, window=self.wnd)
			_Renderer._last_render_sig = None
			if hasattr(self.wnd, "clear_input"): self.wnd.clear_input()
			if res is not None and not ro: item["value"] = res
			if item["callback"]: item["callback"](self, item)
			if step: self.move(step[0]); return item["name"]
			if entered and res is not None:
				adj_btn = self._find_adjacent_button(item)
				if adj_btn: return self._trigger_button(adj_btn)
			self.read()

		elif k in ("combo", "editable_combo"):
			was_exp = item.get("expanded", False)
			item["expanded"] = not was_exp
			self._sound("expand" if item["expanded"] else "collapse", item)
			if k == "editable_combo" and not item["expanded"] and item["filtered"]:
				item["value"] = item["filtered"][item["ec_cursor"]]
				item["filter_text"] = item["value"]
			self.read()
			if was_exp and not item["expanded"]:
				adj_btn = self._find_adjacent_button(item)
				if adj_btn and cfg.get("auto_submit_combo", False): return self._trigger_button(adj_btn)

		elif k in ("tree", "dir_tree"):
			if item["flat"]:
				nd = item["flat"][item["tree_cursor"]]["node"]
				if k == "dir_tree" and nd.get("is_dir") and not nd.get("loaded"):
					self._load_dir_node(nd, item.get("include_files", True), extensions=item.get("extensions"))
				if nd.get("children"):
					nd["expanded"] = not nd.get("expanded", False)
					item["flat"] = self._flatten_tree(item["nodes"])
					item["tree_cursor"] = min(item["tree_cursor"], len(item["flat"]) - 1)
					self._sound("expand" if nd["expanded"] else "collapse", item)
					self.wnd.say(self._format_tree_entry(item))
				elif nd.get("checked") is not None:
					nd["checked"] = not nd["checked"]
					self._sound("check", item)
					self.wnd.say(self._format_tree_entry(item))
				else:
					self._sound("enter", item)
					adj_btn = self._find_adjacent_button(item)
					if adj_btn and cfg.get("auto_submit_tree", False): return self._trigger_button(adj_btn)

		elif k == "dialog":
			self._sound("dialog", item)
			ans = dialog(title=item["clean_label"], text=item.get("text", ""), buttons=item["buttons"], window=self.wnd)
			item["value"] = ans
			self.read()

		elif k == "table":
			if not cfg.get("readonly", True) and self.allowed("edit", item):
				r, c = item["row"], item["col"]
				new_v = input(f"{cfg['row-text'] % (r + 1)}{cfg['sep-text']}{cfg['col-text'] % (c + 1)}", str(item["rows"][r][c]), window=self.wnd)
				if new_v is not None:
					item["rows"][r][c] = new_v
					item["value"] = (r, c, new_v)
				self.wnd.say(self._format_table_cell(item))
			else:
				self._sound("enter", item)
				self.wnd.say(self._format_table_cell(item))

		elif k == "context":
			res = self.open_context_menu(choices=[x[0] for x in item["menu"].items], item=item)
			if res is not None: item["value"] = res
		else:
			self._sound("enter", item)

		if item["callback"]: item["callback"](self, item)
		return item["name"]

	def _copy_current_item(self, item):
		if not self.allowed("copy", item) or not self.allowed("read", item):
			self._sound("error", item); self.wnd.say(item["config"]["cannot-copy-text"]); return
		k = item["kind"]
		if k == "input" and item["config"].get("password"):
			self._sound("error", item); self.wnd.say(item["config"]["cannot-copy-text"]); return
		txt = ""
		if k == "table":
			r, c = item["row"], item["col"]
			txt = str(item["rows"][r][c]) if (r < len(item["rows"]) and c < len(item["rows"][r])) else ""
		elif k in ("list", "radio", "combo"):
			txt = item["menu"].getString() if item["menu"].items else ""
		elif k == "multi_list":
			txt = item["choices"][item["ml_cursor"]] if item["choices"] else ""
		elif k == "editable_combo":
			txt = str(item.get("filter_text") or item.get("value") or "")
		elif k in ("tree", "dir_tree"):
			txt = str(item["flat"][item["tree_cursor"]]["node"].get("path", item["flat"][item["tree_cursor"]]["node"]["label"])) if item["flat"] else ""
		elif k == "link":
			txt = str(item.get("url") or item["clean_label"])
		elif k in ("note", "quote", "heading", "emphasis", "frame", "live", "status_bar"):
			txt = str(item["value"] if item["value"] not in (None, "") else item["clean_label"])
		else:
			txt = str(item.get("value") if item.get("value") is not None else item["clean_label"])
		if txt:
			_copy(txt)
			self._sound("copy", item)
			self.wnd.say(item["config"]["copied-text"])

	def _update_slider(self, item):
		if not self.allowed("move", item): return None
		d = item["step"] if (self.wnd.keyPressing("right", 160) or self.wnd.keyPressing("up", 160) or self.wnd.keySlide("up", fingers=1)) else (-item["step"] if (self.wnd.keyPressing("left", 160) or self.wnd.keyPressing("down", 160) or self.wnd.keySlide("down", fingers=1)) else (item["page_step"] if self.wnd.keyPressed("page_up") else (-item["page_step"] if self.wnd.keyPressed("page_down") else (item["min"] - item["value"] if self.wnd.keyPressed("home") else (item["max"] - item["value"] if self.wnd.keyPressed("end") else 0)))))
		if d != 0:
			nv = max(item["min"], min(item["max"], item["value"] + d))
			nv = int(nv) if isinstance(item["step"], int) and isinstance(item["min"], int) else round(nv, 4)
			if nv != item["value"]:
				item["value"] = nv; self._sound("slider", item); self.wnd.say(f"{item['value']}{item.get('unit', '')}")
				if item["callback"]: item["callback"](self, item)
			else:
				self._sound("edge", item); self.wnd.say(f"{item['value']}{item.get('unit', '')}")
		return None

	def _update_spin(self, item):
		if not self.allowed("move", item): return None
		cfg = item["config"]
		d = 0
		if self.wnd.keyPressing("up", 160) or self.wnd.keySlide("up", fingers=1): d = item["step"]
		elif self.wnd.keyPressing("down", 160) or self.wnd.keySlide("down", fingers=1): d = -item["step"]
		elif self.wnd.keyPressed("page_up"): d = item["page_step"]
		elif self.wnd.keyPressed("page_down"): d = -item["page_step"]
		elif self.wnd.keyPressed("home"): d = item["min"] - item["value"]
		elif self.wnd.keyPressed("end"): d = item["max"] - item["value"]
		if d != 0:
			item["spin_buf"] = ""
			nv = max(item["min"], min(item["max"], item["value"] + d))
			nv = int(nv) if isinstance(item["step"], int) and isinstance(item["min"], int) else round(nv, 4)
			if nv != item["value"]:
				item["value"] = nv; self._sound("spin", item); self.wnd.say(f"{item['value']}{item.get('unit', '')}")
				if item["callback"]: item["callback"](self, item)
			else:
				self._sound("edge", item); self.wnd.say(f"{item['value']}{item.get('unit', '')}")
			return None
		if not cfg.get("readonly") and self.allowed("edit", item):
			now = time.monotonic()
			if self.wnd.keyPressed("backspace") and item["spin_buf"]:
				item["spin_buf"] = item["spin_buf"][:-1]
				self.wnd.say(item["spin_buf"] or str(item["value"]))
				return None
			for ev in (self.wnd.events if hasattr(self.wnd, "events") else []):
				if ev.type == pygame.TEXTINPUT and ev.text and all(c in "0123456789.-" for c in ev.text):
					if now - item.get("_spin_ts", 0.0) > 1.2: item["spin_buf"] = ""
					item["spin_buf"] += ev.text
					item["_spin_ts"] = now
					try:
						parsed = float(item["spin_buf"]) if ("." in item["spin_buf"] or isinstance(item["step"], float)) else int(item["spin_buf"])
						nv = max(item["min"], min(item["max"], parsed))
						item["value"] = nv; self._sound("spin", item); self.wnd.say(f"{item['value']}{item.get('unit', '')}")
						if item["callback"]: item["callback"](self, item)
					except ValueError:
						self.wnd.say(item["spin_buf"])
					return None
		if self.wnd.keyPressed("enter") or self.wnd.tap(fingers=1, count=2): return self.enter()
		return None

	def _update_tab(self, item):
		if not item["tabs"] or not self.allowed("move", item): return None
		new_c = item["tab_cursor"]
		if self.wnd.keyPressed("right") or self.wnd.keySlide("down", fingers=1): new_c = (new_c + 1) % len(item["tabs"])
		elif self.wnd.keyPressed("left") or self.wnd.keySlide("up", fingers=1): new_c = (new_c - 1) % len(item["tabs"])
		elif self.wnd.keyPressed("home"): new_c = 0
		elif self.wnd.keyPressed("end"): new_c = len(item["tabs"]) - 1
		if new_c != item["tab_cursor"]:
			item["tab_cursor"] = new_c
			item["value"] = item["tabs"][new_c]
			self._sound("tab", item); self.read()
			if item["callback"]: item["callback"](self, item)
		return None

	def _update_combo(self, item):
		if not self.allowed("move", item): return None
		cfg = item["config"]
		alt = self.wnd.keyPressing("lalt") or self.wnd.keyPressing("ralt")
		if (alt and (self.wnd.keyPressed("down") or self.wnd.keyPressed("up"))) or self.wnd.keyPressed("f4"):
			return self.enter()
		m = item["menu"]
		n = m.Len()
		if n > 0:
			ps = max(1, int(cfg.get("page_step", 5)))
			nc = None
			if self.wnd.keyPressing("down", 180) or self.wnd.keyPressing("right", 180) or self.wnd.keySlide("down", fingers=1):
				nc = min(n - 1, m.cursor + 1) if not m.match_cursor else (m.cursor + 1) % n
			elif self.wnd.keyPressing("up", 180) or self.wnd.keyPressing("left", 180) or self.wnd.keySlide("up", fingers=1):
				nc = max(0, m.cursor - 1) if not m.match_cursor else (m.cursor - 1) % n
			elif self.wnd.keyPressed("home") or self.wnd.keySlide("up", fingers=2): nc = 0
			elif self.wnd.keyPressed("end") or self.wnd.keySlide("down", fingers=2): nc = n - 1
			elif self.wnd.keyPressed("page_up"): nc = max(0, m.cursor - ps)
			elif self.wnd.keyPressed("page_down"): nc = min(n - 1, m.cursor + ps)
			if nc is not None:
				if nc == m.cursor: self._sound("edge", item); self.wnd.say(m.getReadStr())
				else:
					m.jumpCursor(nc, wrap=False)
					item["value"] = m.cursor
					if item["callback"]: item["callback"](self, item)
				return None
			# Multi-char type-ahead search
			if cfg.get("typeahead", True) and not alt:
				now = time.monotonic()
				timeout_s = cfg.get("typeahead_timeout", 700) / 1000.0
				for ev in (self.wnd.events if hasattr(self.wnd, "events") else []):
					if ev.type == pygame.TEXTINPUT and ev.text and ev.text.strip():
						ch = ev.text.lower()
						if now - item.get("_ta_ts", 0.0) > timeout_s: item["_ta_buf"] = ""
						if item["_ta_buf"] and len(item["_ta_buf"]) == 1 and item["_ta_buf"] == ch:
							q, start_off = ch, 1
						else:
							item["_ta_buf"] += ch; q, start_off = item["_ta_buf"], (0 if len(item["_ta_buf"]) > 1 else 1)
						item["_ta_ts"] = now
						for off in range(start_off, n + start_off):
							idx = (m.cursor + off) % n
							if m.items[idx][0].lower().startswith(q):
								m.jumpCursor(idx, wrap=False); item["value"] = m.cursor
								if item["callback"]: item["callback"](self, item)
								return None
						break
		if self.wnd.keyPressed("enter") or self.wnd.keyPressed("space") or self.wnd.tap(fingers=1, count=2):
			return self.enter()
		elif self.wnd.tap(fingers=1, count=1) == 1:
			self.read()
		return None

	def _update_editable_combo(self, item):
		if not self.allowed("move", item): return None
		cfg = item["config"]
		alt = self.wnd.keyPressing("lalt") or self.wnd.keyPressing("ralt")
		ctrl = self.wnd.keyPressing("lcontrol") or self.wnd.keyPressing("rcontrol")
		if (alt and (self.wnd.keyPressed("down") or self.wnd.keyPressed("up"))) or self.wnd.keyPressed("f4"):
			return self.enter()
		fl = item["filtered"]
		ps = max(1, int(cfg.get("page_step", 5)))
		if fl:
			nc = None
			if self.wnd.keyPressing("down", 180) or self.wnd.keySlide("down", fingers=1): nc = min(len(fl) - 1, item["ec_cursor"] + 1)
			elif self.wnd.keyPressing("up", 180) or self.wnd.keySlide("up", fingers=1): nc = max(0, item["ec_cursor"] - 1)
			elif self.wnd.keyPressed("home"): nc = 0
			elif self.wnd.keyPressed("end"): nc = len(fl) - 1
			elif self.wnd.keyPressed("page_up"): nc = max(0, item["ec_cursor"] - ps)
			elif self.wnd.keyPressed("page_down"): nc = min(len(fl) - 1, item["ec_cursor"] + ps)
			if nc is not None:
				item["expanded"] = True
				if nc == item["ec_cursor"]: self._sound("edge", item)
				else: item["ec_cursor"] = nc; self._sound("focus", item)
				item["value"] = fl[item["ec_cursor"]]
				item["filter_text"] = item["value"]
				self.wnd.say(f"{item['value']}{cfg['sep-text']}{cfg['np-text'] % (item['ec_cursor'] + 1, len(fl))}")
				if item["callback"]: item["callback"](self, item)
				return None
		if not cfg.get("readonly") and self.allowed("edit", item) and not ctrl and not alt:
			changed = False
			if self.wnd.keyPressed("backspace") and item["filter_text"]:
				item["filter_text"] = item["filter_text"][:-1]; changed = True
			else:
				for ev in (self.wnd.events if hasattr(self.wnd, "events") else []):
					if ev.type == pygame.TEXTINPUT and ev.text:
						item["filter_text"] += ev.text; changed = True; break
			if changed:
				ft = item["filter_text"].lower()
				item["filtered"] = [c for c in item["choices"] if ft in c.lower()] if ft else list(item["choices"])
				item["ec_cursor"] = 0
				item["expanded"] = bool(item["filtered"])
				item["value"] = item["filter_text"]
				if item["filtered"]:
					self.wnd.say(f"{item['filter_text']}{cfg['sep-text']}{cfg['filtered-count-text'] % len(item['filtered'])}{cfg['sep-text']}{item['filtered'][0]}")
				else:
					self.wnd.say(f"{item['filter_text']}{cfg['sep-text']}{cfg['no-match-text']}")
				if item["callback"]: item["callback"](self, item)
				return None
		if self.wnd.keyPressed("enter") or self.wnd.tap(fingers=1, count=2): return self.enter()
		elif self.wnd.tap(fingers=1, count=1) == 1: self.read()
		return None

	def _update_multi_list(self, item):
		"""Standard multi-select ListBox: Up/Down, Home/End, PageUp/Down, Space toggle, Shift+Up/Down, Ctrl+A, Ctrl+Shift+A, type-ahead."""
		ch = item["choices"]
		if not ch or not self.allowed("move", item): return None
		cfg = item["config"]
		n = len(ch)
		ps = max(1, int(cfg.get("page_step", 5)))
		ctrl = self.wnd.keyPressing("lcontrol") or self.wnd.keyPressing("rcontrol")
		shift = self.wnd.keyPressing("lshift") or self.wnd.keyPressing("rshift")

		if ctrl and self.wnd.keyPressed("a") and self.allowed("check", item):
			if shift:
				item["selected_indices"].clear()
				item["value"] = []
				self._sound("check", item); self.wnd.say(cfg["all-unselected-text"])
			else:
				item["selected_indices"] = set(range(n))
				item["value"] = list(range(n))
				self._sound("check", item); self.wnd.say(cfg["all-selected-text"])
			if item["callback"]: item["callback"](self, item)
			return None

		old_c = item["ml_cursor"]
		nc = None
		if self.wnd.keyPressing("up", 180) or self.wnd.keySlide("up", fingers=1): nc = max(0, old_c - 1)
		elif self.wnd.keyPressing("down", 180) or self.wnd.keySlide("down", fingers=1): nc = min(n - 1, old_c + 1)
		elif self.wnd.keyPressed("home") or self.wnd.keySlide("up", fingers=2): nc = 0
		elif self.wnd.keyPressed("end") or self.wnd.keySlide("down", fingers=2): nc = n - 1
		elif self.wnd.keyPressed("page_up"): nc = max(0, old_c - ps)
		elif self.wnd.keyPressed("page_down"): nc = min(n - 1, old_c + ps)

		if nc is not None:
			item["ml_cursor"] = nc
			if shift and self.allowed("check", item):
				item["selected_indices"].add(nc)
				item["value"] = sorted(item["selected_indices"])
				self._sound("check", item)
				if item["callback"]: item["callback"](self, item)
			elif nc == old_c:
				self._sound("edge", item)
			else:
				self._sound("multi_list", item); self._sound("focus", item)
			self.wnd.say(self._format_multi_list_entry(item))
			return None

		if self.wnd.keyPressed("space") or self.wnd.tap(fingers=1, count=2):
			return self.enter()
		if self.wnd.keyPressed("enter"):
			adj_btn = self._find_adjacent_button(item)
			if adj_btn: return self._trigger_button(adj_btn)
			return self.enter()
		if self.wnd.tap(fingers=1, count=1) == 1:
			self.wnd.say(self._format_multi_list_entry(item)); return None

		if cfg.get("typeahead", True) and not ctrl:
			now = time.monotonic()
			timeout_s = cfg.get("typeahead_timeout", 700) / 1000.0
			for ev in (self.wnd.events if hasattr(self.wnd, "events") else []):
				if ev.type == pygame.TEXTINPUT and ev.text and ev.text.strip():
					c_in = ev.text.lower()
					if now - item.get("_ta_ts", 0.0) > timeout_s: item["_ta_buf"] = ""
					if item["_ta_buf"] and len(item["_ta_buf"]) == 1 and item["_ta_buf"] == c_in:
						q, start_off = c_in, 1
					else:
						item["_ta_buf"] += c_in; q, start_off = item["_ta_buf"], (0 if len(item["_ta_buf"]) > 1 else 1)
					item["_ta_ts"] = now
					for off in range(start_off, n + start_off):
						idx = (old_c + off) % n
						if ch[idx].lower().startswith(q):
							item["ml_cursor"] = idx; self._sound("focus", item)
							self.wnd.say(self._format_multi_list_entry(item)); return None
					break
		return None

	def _update_tree(self, item):
		"""Full screen-reader tree navigation: Up/Down, Left/Right, Home/End, PageUp/Down, * (expand all), Backspace (parent), F5 refresh (dir_tree), multi-char Type-ahead."""
		if not item["flat"] or not self.allowed("move", item): return None
		cfg = item["config"]
		moved = False
		old_c = item["tree_cursor"]
		n_fl = len(item["flat"])
		ps = max(1, int(cfg.get("page_step", 5)))
		up = self.wnd.keyPressing("up", 190) or self.wnd.keySlide("up", fingers=1)
		dn = self.wnd.keyPressing("down", 190) or self.wnd.keySlide("down", fingers=1)
		right = self.wnd.keyPressed("right")
		left = self.wnd.keyPressed("left")

		if item["kind"] == "dir_tree" and self.wnd.keyPressed("f5"):
			item["nodes"] = self._build_dir_nodes(item["root_path"], include_files=item["include_files"], expand_root=True, extensions=item.get("extensions"))
			item["flat"] = self._flatten_tree(item["nodes"])
			item["tree_cursor"] = min(item["tree_cursor"], max(0, len(item["flat"]) - 1))
			self.wnd.say(f"{cfg['refreshed-text']}{cfg['sep-text']}{self._format_tree_entry(item)}")
			return None

		if up:
			if item["tree_cursor"] > 0: item["tree_cursor"] -= 1; moved = True
			else: self._sound("edge", item); self.wnd.say(self._format_tree_entry(item))
		elif dn:
			if item["tree_cursor"] < n_fl - 1: item["tree_cursor"] += 1; moved = True
			else: self._sound("edge", item); self.wnd.say(self._format_tree_entry(item))
		elif self.wnd.keyPressed("home") or self.wnd.keySlide("up", fingers=2):
			item["tree_cursor"] = 0; moved = True
		elif self.wnd.keyPressed("end") or self.wnd.keySlide("down", fingers=2):
			item["tree_cursor"] = n_fl - 1; moved = True
		elif self.wnd.keyPressed("page_up"):
			item["tree_cursor"] = max(0, old_c - ps); moved = True
		elif self.wnd.keyPressed("page_down"):
			item["tree_cursor"] = min(n_fl - 1, old_c + ps); moved = True
		elif self.wnd.keyPressed("backspace"):
			ent = item["flat"][item["tree_cursor"]]
			if ent["parent"]:
				for i, e in enumerate(item["flat"]):
					if e["node"] is ent["parent"]["node"]: item["tree_cursor"] = i; moved = True; break
		elif right:
			ent = item["flat"][item["tree_cursor"]]
			nd = ent["node"]
			if item["kind"] == "dir_tree" and nd.get("is_dir") and not nd.get("loaded"):
				self._load_dir_node(nd, item.get("include_files", True), extensions=item.get("extensions"))
			if nd.get("children"):
				if not nd.get("expanded", False):
					nd["expanded"] = True; item["flat"] = self._flatten_tree(item["nodes"])
					self._sound("expand", item); self.wnd.say(f"{cfg['expanded-text']}{cfg['sep-text']}{cfg['items-count-text'] % len(nd['children'])}")
				elif item["tree_cursor"] + 1 < len(item["flat"]): item["tree_cursor"] += 1; moved = True
		elif left:
			ent = item["flat"][item["tree_cursor"]]
			nd = ent["node"]
			if nd.get("children") and nd.get("expanded", False):
				nd["expanded"] = False; item["flat"] = self._flatten_tree(item["nodes"])
				self._sound("collapse", item); self.wnd.say(cfg["collapsed-text"])
			elif ent["parent"] is not None:
				for i, e in enumerate(item["flat"]):
					if e["node"] is ent["parent"]["node"]: item["tree_cursor"] = i; moved = True; break

		# Multi-char type-ahead navigation & '*' expand branch
		ctrl = self.wnd.keyPressing("lcontrol") or self.wnd.keyPressing("rcontrol")
		if not ctrl:
			now = time.monotonic()
			timeout_s = cfg.get("typeahead_timeout", 700) / 1000.0
			for ev in (self.wnd.events if hasattr(self.wnd, "events") else []):
				if ev.type == pygame.TEXTINPUT and ev.text:
					ch = ev.text.lower()
					if ch == "*":
						def _exp_all(n):
							if item["kind"] == "dir_tree" and n.get("is_dir") and not n.get("loaded"):
								self._load_dir_node(n, item.get("include_files", True), extensions=item.get("extensions"))
							if n.get("children"):
								n["expanded"] = True
								for c in n["children"]: _exp_all(c)
						_exp_all(item["flat"][item["tree_cursor"]]["node"])
						item["flat"] = self._flatten_tree(item["nodes"])
						self._sound("expand", item); self.wnd.say(cfg["expanded-text"])
					elif ch.isalnum() and cfg.get("typeahead", True):
						if now - item.get("_ta_ts", 0.0) > timeout_s: item["_ta_buf"] = ""
						if item["_ta_buf"] and len(item["_ta_buf"]) == 1 and item["_ta_buf"] == ch:
							q, start_off = ch, 1
						else:
							item["_ta_buf"] += ch; q, start_off = item["_ta_buf"], (0 if len(item["_ta_buf"]) > 1 else 1)
						item["_ta_ts"] = now
						n_len = len(item["flat"])
						for off in range(start_off, n_len + start_off):
							idx = (item["tree_cursor"] + off) % n_len
							if item["flat"][idx]["node"]["label"].lower().startswith(q):
								item["tree_cursor"] = idx; moved = True; break

		if moved:
			cn = item["flat"][item["tree_cursor"]]["node"]
			item["value"] = cn.get("path", cn["label"])
			self._sound("focus", item); self.wnd.say(self._format_tree_entry(item))

		if self.wnd.keyPressed("enter") or self.wnd.keyPressed("space") or self.wnd.tap(fingers=1, count=2): return self.enter()
		return None

	def _update_table(self, item):
		"""Cross-platform screen-reader table navigation: Arrows, Ctrl+Up/Down, Home/End, Ctrl+Home/End, PageUp/Down, Ctrl+Shift+R (row), Ctrl+Shift+H (header)."""
		if not item["rows"] or not self.allowed("move", item): return None
		cfg = item["config"]
		r, c = item["row"], item["col"]
		max_r, max_c = len(item["rows"]) - 1, len(item["rows"][0]) - 1
		ps = max(1, int(cfg.get("page_step", 5)))
		ctrl = self.wnd.keyPressing("lcontrol") or self.wnd.keyPressing("rcontrol")
		shift = self.wnd.keyPressing("lshift") or self.wnd.keyPressing("rshift")

		if ctrl and shift and self.wnd.keyPressed("r"):
			row_txt = cfg["sep-text"].join(str(x) if x != "" else cfg["blank-text"] for x in item["rows"][r])
			self.wnd.say(cfg["row-summary-text"] % (r + 1, row_txt)); return None
		if ctrl and shift and self.wnd.keyPressed("h"):
			hdr = item["headers"][c] if (item["headers"] and c < len(item["headers"])) else cfg["blank-text"]
			self.wnd.say(f"{hdr}{cfg['sep-text']}{cfg['col-text'] % (c + 1)}"); return None

		nr, nc = r, c
		if self.wnd.keyPressing("up", 180) or self.wnd.keySlide("up", fingers=1): nr = 0 if ctrl else max(0, r - 1)
		elif self.wnd.keyPressing("down", 180) or self.wnd.keySlide("down", fingers=1): nr = max_r if ctrl else min(max_r, r + 1)
		elif self.wnd.keyPressing("left", 180) or self.wnd.keySlide("left", fingers=2): nc = max(0, c - 1)
		elif self.wnd.keyPressing("right", 180) or self.wnd.keySlide("right", fingers=2): nc = min(max_c, c + 1)
		elif self.wnd.keyPressed("page_up"): nr = max(0, r - ps)
		elif self.wnd.keyPressed("page_down"): nr = min(max_r, r + ps)
		elif self.wnd.keyPressed("home") or self.wnd.keySlide("up", fingers=2):
			if ctrl or self.wnd.keySlide("up", fingers=2): nr, nc = 0, 0
			else: nc = 0
		elif self.wnd.keyPressed("end") or self.wnd.keySlide("down", fingers=2):
			if ctrl or self.wnd.keySlide("down", fingers=2): nr, nc = max_r, max_c
			else: nc = max_c

		if (nr, nc) != (r, c):
			item["row"], item["col"] = nr, nc
			item["value"] = (nr, nc, item["rows"][nr][nc])
			self._sound("table", item); self._sound("focus", item)
			self.wnd.say(self._format_table_cell(item))
		elif any(self.wnd.keyPressed(k) for k in ("up", "down", "left", "right", "page_up", "page_down")):
			self._sound("edge", item)
			self.wnd.say(cfg["edge-table-text"])

		if self.wnd.keyPressed("enter") or self.wnd.tap(fingers=1, count=2): return self.enter()
		return None

	def _update_menu_bar(self, item):
		if not item["menus"] or not self.allowed("move", item): return None
		if self.wnd.keyPressed("right"):
			item["mb_menu"] = (item["mb_menu"] + 1) % len(item["menus"])
			item["mb_item"] = 0; self._sound("menu_bar", item); self.read(); return None
		if self.wnd.keyPressed("left"):
			item["mb_menu"] = (item["mb_menu"] - 1) % len(item["menus"])
			item["mb_item"] = 0; self._sound("menu_bar", item); self.read(); return None
		mdef = item["menus"][item["mb_menu"]]
		if self.wnd.keyPressed("down"):
			if not item["mb_open"]: item["mb_open"] = True; item["mb_item"] = 0; self._sound("expand", item)
			elif mdef["items"]: item["mb_item"] = (item["mb_item"] + 1) % len(mdef["items"]); self._sound("focus", item)
			self.read(); return None
		if self.wnd.keyPressed("up") and item["mb_open"] and mdef["items"]:
			item["mb_item"] = (item["mb_item"] - 1) % len(mdef["items"]); self._sound("focus", item); self.read(); return None
		if self.wnd.keyPressed("home"):
			if item["mb_open"]: item["mb_item"] = 0
			else: item["mb_menu"] = 0
			self._sound("focus", item); self.read(); return None
		if self.wnd.keyPressed("end"):
			if item["mb_open"] and mdef["items"]: item["mb_item"] = len(mdef["items"]) - 1
			else: item["mb_menu"] = len(item["menus"]) - 1
			self._sound("focus", item); self.read(); return None
		if self.wnd.keyPressed("enter") or self.wnd.keyPressed("space") or self.wnd.tap(fingers=1, count=2):
			return self.enter()
		return None

	def _update_toolbar(self, item):
		btns = item["buttons"]
		if not btns or not self.allowed("move", item): return None
		old_c = item["tb_cursor"]
		nc = old_c
		if self.wnd.keyPressed("right") or self.wnd.keySlide("down", fingers=1): nc = (old_c + 1) % len(btns)
		elif self.wnd.keyPressed("left") or self.wnd.keySlide("up", fingers=1): nc = (old_c - 1) % len(btns)
		elif self.wnd.keyPressed("home"): nc = 0
		elif self.wnd.keyPressed("end"): nc = len(btns) - 1
		if nc != old_c:
			item["tb_cursor"] = nc
			item["value"] = btns[nc].get("name") or btns[nc]["label"]
			self._sound("toolbar", item); self.read(); return None
		if self.wnd.keyPressed("enter") or self.wnd.keyPressed("space") or self.wnd.tap(fingers=1, count=2):
			return self.enter()
		return None

	def _update_date_time(self, item):
		if not self.allowed("move", item): return None
		k, cfg = item["kind"], item["config"]
		part_names = cfg["date-parts"] if k == "date" else cfg["time-parts"]
		bounds = ((1900, 2100), (1, 12), (1, 31)) if k == "date" else ((0, 23), (0, 59), (0, 59))
		si = item["dt_seg"]

		def _sync_val():
			v = item["dt_values"]
			if k == "date": item["value"] = f"{v[0]:04d}-{v[1]:02d}-{v[2]:02d}"
			else: item["value"] = f"{v[0]:02d}:{v[1]:02d}:{v[2]:02d}"

		if self.wnd.keyPressed("right"):
			item["dt_seg"] = (si + 1) % 3; item["dt_buf"] = ""
			self._sound(k, item); self.wnd.say(f"{part_names[item['dt_seg']]} {item['dt_values'][item['dt_seg']]}")
			return None
		if self.wnd.keyPressed("left"):
			item["dt_seg"] = (si - 1) % 3; item["dt_buf"] = ""
			self._sound(k, item); self.wnd.say(f"{part_names[item['dt_seg']]} {item['dt_values'][item['dt_seg']]}")
			return None
		lo, hi = bounds[si]
		delta = 0
		if self.wnd.keyPressing("up", 160) or self.wnd.keySlide("up", fingers=1): delta = 1
		elif self.wnd.keyPressing("down", 160) or self.wnd.keySlide("down", fingers=1): delta = -1
		elif self.wnd.keyPressed("page_up"): delta = 10 if (k == "date" and si == 0) else 5
		elif self.wnd.keyPressed("page_down"): delta = -10 if (k == "date" and si == 0) else -5
		elif self.wnd.keyPressed("home"): delta = lo - item["dt_values"][si]
		elif self.wnd.keyPressed("end"): delta = hi - item["dt_values"][si]
		if delta != 0:
			item["dt_buf"] = ""
			nv = max(lo, min(hi, item["dt_values"][si] + delta))
			item["dt_values"][si] = nv; _sync_val()
			self._sound(k, item); self.wnd.say(f"{part_names[si]} {nv}")
			if item["callback"]: item["callback"](self, item)
			return None
		if not cfg.get("readonly") and self.allowed("edit", item):
			now = time.monotonic()
			for ev in (self.wnd.events if hasattr(self.wnd, "events") else []):
				if ev.type == pygame.TEXTINPUT and ev.text and ev.text.isdigit():
					if now - item.get("_dt_ts", 0.0) > 1.2: item["dt_buf"] = ""
					max_d = 4 if (k == "date" and si == 0) else 2
					item["dt_buf"] = (item["dt_buf"] + ev.text)[-max_d:]
					item["_dt_ts"] = now
					val_i = max(lo, min(hi, int(item["dt_buf"])))
					item["dt_values"][si] = val_i; _sync_val()
					self._sound(k, item); self.wnd.say(f"{part_names[si]} {val_i}")
					if item["callback"]: item["callback"](self, item)
					return None
		return None

	def _update_hotkey(self, item):
		cfg = item["config"]
		if item.get("capturing"):
			mod_keys = {pygame.K_LCTRL, pygame.K_RCTRL, pygame.K_LSHIFT, pygame.K_RSHIFT, pygame.K_LALT, pygame.K_RALT, pygame.K_LGUI, pygame.K_RGUI}
			for ev in (self.wnd.events if hasattr(self.wnd, "events") else []):
				if ev.type == pygame.KEYDOWN and ev.key not in mod_keys:
					if ev.key == pygame.K_ESCAPE:
						item["capturing"] = False; self.read(); return None
					parts = []
					mod = getattr(ev, "mod", 0)
					if mod & pygame.KMOD_CTRL: parts.append("Ctrl")
					if mod & pygame.KMOD_ALT: parts.append("Alt")
					if mod & pygame.KMOD_SHIFT: parts.append("Shift")
					if mod & pygame.KMOD_GUI: parts.append("Meta")
					kname = pygame.key.name(ev.key).upper() if len(pygame.key.name(ev.key)) == 1 else pygame.key.name(ev.key).capitalize()
					parts.append(kname)
					item["value"] = "+".join(parts)
					item["capturing"] = False
					self._sound("hotkey", item)
					self.wnd.say(item["value"])
					if item["callback"]: item["callback"](self, item)
					return None
			return None
		if (self.wnd.keyPressed("backspace") or self.wnd.keyPressed("delete")) and self.allowed("edit", item) and not cfg.get("readonly"):
			item["value"] = ""
			self._sound("hotkey", item); self.wnd.say(cfg["hotkey-cleared-text"])
			if item["callback"]: item["callback"](self, item)
			return None
		if self.wnd.keyPressed("enter") or self.wnd.keyPressed("space") or self.wnd.tap(fingers=1, count=2):
			return self.enter()
		return None

	def _focus_at_norm_pos(self, nx, ny, rects, announce_same=True):
		"""TalkBack Explore-by-Touch / 1-tap hit-test: focus and read the control at normalized (nx, ny)."""
		if not rects:
			if announce_same: self.read()
			return False
		surf = _Renderer.get_surface(self.wnd)
		w, h = surf.get_size() if surf is not None else (800, 600)
		pos = (int(nx * w), int(ny * h))
		for (t_name, tidx), tr in rects.get("tabs", {}).items():
			if tr.collidepoint(pos):
				t_it = next(x for x in self.items if x["name"] == t_name)
				t_idx = self.items.index(t_it)
				if self.cursor != t_idx or t_it["tab_cursor"] != tidx:
					t_it["tab_cursor"] = tidx; t_it["value"] = t_it["tabs"][tidx]
					self.cursor = t_idx; self._sound("tab", t_it); self.read()
				elif announce_same:
					self.read()
				return True
		for (c_name, ci), cr in rects.get("combos", {}).items():
			if cr.collidepoint(pos):
				c_it = next(x for x in self.items if x["name"] == c_name)
				t_idx = self.items.index(c_it)
				if self.cursor != t_idx or c_it["menu"].cursor != ci:
					self.cursor = t_idx; c_it["menu"].cursor = ci; c_it["value"] = ci
					self._sound("focus", c_it); self.wnd.say(c_it["menu"].getReadStr())
				elif announce_same:
					self.wnd.say(c_it["menu"].getReadStr())
				return True
		for (tr_name, ti), tr_r in rects.get("trees", {}).items():
			if tr_r.collidepoint(pos):
				tr_it = next(x for x in self.items if x["name"] == tr_name)
				t_idx = self.items.index(tr_it)
				if self.cursor != t_idx or tr_it["tree_cursor"] != ti:
					self.cursor = t_idx; tr_it["tree_cursor"] = ti
					tr_it["value"] = tr_it["flat"][ti]["node"].get("path", tr_it["flat"][ti]["node"]["label"])
					self._sound("focus", tr_it); self.wnd.say(self._format_tree_entry(tr_it))
				elif announce_same:
					self.wnd.say(self._format_tree_entry(tr_it))
				return True
		for (tb_name, ri, ci), cr in rects.get("cells", {}).items():
			if cr.collidepoint(pos) and ri >= 0:
				tb_it = next(x for x in self.items if x["name"] == tb_name)
				t_idx = self.items.index(tb_it)
				if self.cursor != t_idx or tb_it["row"] != ri or tb_it["col"] != ci:
					self.cursor = t_idx; tb_it["row"], tb_it["col"] = ri, ci
					tb_it["value"] = (ri, ci, tb_it["rows"][ri][ci])
					self._sound("table", tb_it); self.wnd.say(self._format_table_cell(tb_it))
				elif announce_same:
					self.wnd.say(self._format_table_cell(tb_it))
				return True
		for (mb_name, mi, ii), mr in rects.get("menubar", {}).items():
			if mr.collidepoint(pos):
				mb_it = next(x for x in self.items if x["name"] == mb_name)
				t_idx = self.items.index(mb_it)
				self.cursor = t_idx; mb_it["mb_menu"] = mi
				if ii >= 0: mb_it["mb_item"] = ii; mb_it["mb_open"] = True
				self._sound("menu_bar", mb_it); self.read()
				return True
		for (tb_name, bi), br in rects.get("toolbar", {}).items():
			if br.collidepoint(pos):
				tb_it = next(x for x in self.items if x["name"] == tb_name)
				t_idx = self.items.index(tb_it)
				if self.cursor != t_idx or tb_it["tb_cursor"] != bi:
					self.cursor = t_idx; tb_it["tb_cursor"] = bi
					tb_it["value"] = tb_it["buttons"][bi].get("name") or tb_it["buttons"][bi]["label"]
					self._sound("toolbar", tb_it); self.read()
				elif announce_same: self.read()
				return True
		for (ml_name, mi), mr in rects.get("multi", {}).items():
			if mr.collidepoint(pos):
				ml_it = next(x for x in self.items if x["name"] == ml_name)
				t_idx = self.items.index(ml_it)
				if self.cursor != t_idx or ml_it["ml_cursor"] != mi:
					self.cursor = t_idx; ml_it["ml_cursor"] = mi
					self._sound("focus", ml_it); self.wnd.say(self._format_multi_list_entry(ml_it))
				elif announce_same: self.wnd.say(self._format_multi_list_entry(ml_it))
				return True
		for i_name, ir in rects.get("items", {}).items():
			if ir.collidepoint(pos):
				target = next(x for x in self.items if x["name"] == i_name)
				t_idx = self.items.index(target)
				if self.cursor != t_idx:
					self.cursor = t_idx; self._sound("focus", target); self.read()
				elif announce_same:
					self.read()
				return True
		if announce_same:
			self.read()
		return False

	def _cycle_region(self, reverse=False):
		"""Cycle focus between major GUI regions (F6 / Shift+F6): menu_bar, toolbar, tabs, groups/main, status_bar."""
		regions = []
		for it in self.items:
			if it["config"].get("hidden") or it["kind"] == "separator": continue
			if it["kind"] in ("menu_bar", "toolbar", "tab", "status_bar"):
				regions.append(it)
		vis = self._visible_items()
		seen_groups = set()
		for it in vis:
			g = it["config"].get("group")
			if g and g not in seen_groups:
				seen_groups.add(g); regions.append(it)
		if not any(it in regions for it in vis) and vis:
			regions.append(vis[0])
		if not regions: return False
		cur_it = self.items[self.cursor] if self.items else None
		cur_r = next((i for i, r in enumerate(regions) if r is cur_it), -1)
		nxt = regions[(cur_r + (-1 if reverse else 1)) % len(regions)]
		self.cursor = self.items.index(nxt)
		self._sound("focus", nxt)
		self.read()
		return True

	def frameUpdate(self):
		if self._pending_btn:
			res, self._pending_btn = self._pending_btn, None
			return res

		# Auto-announce live regions if their value changed externally
		for it in self.items:
			if it["kind"] == "live" and it["value"] != it.get("_last_val"):
				it["_last_val"] = it["value"]
				self._sound("live", it)
				self.wnd.say(f"{it['clean_label']}: {it['value']}" if it["clean_label"] else str(it["value"]))

		rects = _Renderer.draw_form(self)
		shift = self.wnd.keyPressing("lshift") or self.wnd.keyPressing("rshift") or self.wnd.keyPressing("shift")
		ctrl = self.wnd.keyPressing("lcontrol") or self.wnd.keyPressing("rcontrol")
		alt = self.wnd.keyPressing("lalt") or self.wnd.keyPressing("ralt")
		is_mob = getattr(self.wnd, "platform", "pc") == "mobile"
		evs = self.wnd.events if hasattr(self.wnd, "events") else []

		cur_it = self.items[self.cursor] if self.items else None
		# If hotkey control is actively capturing, delegate immediately so chords are not intercepted
		if cur_it and cur_it["kind"] == "hotkey" and cur_it.get("capturing"):
			return self._update_hotkey(cur_it)

		# Mobile TalkBack Explore-by-Touch
		if is_mob and hasattr(self.wnd, "explore_pos"):
			exp_p = self.wnd.explore_pos()
			if exp_p is not None:
				self._focus_at_norm_pos(exp_p[0], exp_p[1], rects, announce_same=False)
				return None

		# Desktop mouse gestures
		touch_acts = self._touch.update(evs) if not is_mob else []
		for act, pos in touch_acts:
			if act == "context_hold":
				self.open_context_menu(); return None
			if act == "scroll":
				self.move(1 if pos > 0 else -1); return None
			if act in ("tap", "double_tap") and rects:
				for (mb_name, mi, ii), mr in rects.get("menubar", {}).items():
					if mr.collidepoint(pos):
						mb_it = next(x for x in self.items if x["name"] == mb_name)
						self.cursor = self.items.index(mb_it); mb_it["mb_menu"] = mi
						if ii >= 0: mb_it["mb_item"] = ii; mb_it["mb_open"] = True; return self.enter()
						mb_it["mb_open"] = not mb_it["mb_open"]; mb_it["mb_item"] = 0; self.read(); return None
				for (tb_name, bi), br in rects.get("toolbar", {}).items():
					if br.collidepoint(pos):
						tb_it = next(x for x in self.items if x["name"] == tb_name)
						self.cursor = self.items.index(tb_it); tb_it["tb_cursor"] = bi
						return self.enter()
				for (ml_name, mi), mr in rects.get("multi", {}).items():
					if mr.collidepoint(pos):
						ml_it = next(x for x in self.items if x["name"] == ml_name)
						self.cursor = self.items.index(ml_it); ml_it["ml_cursor"] = mi
						return self.enter()
				for (t_name, tidx), tr in rects.get("tabs", {}).items():
					if tr.collidepoint(pos):
						t_it = next(x for x in self.items if x["name"] == t_name)
						t_it["tab_cursor"] = tidx; t_it["value"] = t_it["tabs"][tidx]
						self.cursor = self.items.index(t_it); self._sound("tab", t_it); self.read(); return None
				for (c_name, ci), cr in rects.get("combos", {}).items():
					if cr.collidepoint(pos):
						c_it = next(x for x in self.items if x["name"] == c_name)
						if c_it["kind"] == "editable_combo":
							c_it["ec_cursor"] = ci; c_it["value"] = c_it["filtered"][ci]; c_it["filter_text"] = c_it["value"]; c_it["expanded"] = False
						else:
							c_it["menu"].cursor = ci; c_it["value"] = ci; c_it["expanded"] = False
						self._sound("collapse", c_it); self.read()
						if c_it["callback"]: c_it["callback"](self, c_it)
						return None
				for (tr_name, ti), tr_r in rects.get("trees", {}).items():
					if tr_r.collidepoint(pos):
						tr_it = next(x for x in self.items if x["name"] == tr_name)
						self.cursor = self.items.index(tr_it)
						if tr_it["tree_cursor"] == ti or act == "double_tap": return self.enter()
						tr_it["tree_cursor"] = ti; tr_it["value"] = tr_it["flat"][ti]["node"].get("path", tr_it["flat"][ti]["node"]["label"])
						self._sound("focus", tr_it); self.wnd.say(self._format_tree_entry(tr_it)); return None
				for (tb_name, ri, ci), cr in rects.get("cells", {}).items():
					if cr.collidepoint(pos) and ri >= 0:
						tb_it = next(x for x in self.items if x["name"] == tb_name)
						self.cursor = self.items.index(tb_it); tb_it["row"], tb_it["col"] = ri, ci
						tb_it["value"] = (ri, ci, tb_it["rows"][ri][ci])
						self._sound("table", tb_it); self.wnd.say(self._format_table_cell(tb_it)); return None
				for i_name, ir in rects.get("items", {}).items():
					if ir.collidepoint(pos):
						target = next(x for x in self.items if x["name"] == i_name)
						t_idx = self.items.index(target)
						if self.cursor != t_idx:
							self.cursor = t_idx; self._sound("focus", target); self.read()
							if target["kind"] in ("button", "check", "switch", "accordion", "input"): return self.enter()
						else:
							return self.enter()
						return None

		# Context menu: Application key, Menu key, Shift+F10, mobile long-press / 2-finger double-tap
		app_key_pressed = self.wnd.keyPressed("application") or self.wnd.keyPressed("menu") or any(
			e.type == pygame.KEYDOWN and (e.key == getattr(pygame, "K_APPLICATION", 1073741925) or getattr(e, "scancode", 0) == 101)
			for e in evs
		)
		if app_key_pressed or (shift and self.wnd.keyPressed("f10")) or (hasattr(self.wnd, "long_press") and self.wnd.long_press(fingers=1)) or self.wnd.tap(fingers=2, count=2):
			self.open_context_menu(); return None

		# F10 (without Shift) -> Focus/toggle Menu Bar
		if not shift and not ctrl and not alt and self.wnd.keyPressed("f10"):
			mb = next((it for it in self.items if it["kind"] == "menu_bar" and not it["config"].get("hidden")), None)
			if mb is not None:
				mb_idx = self.items.index(mb)
				if self.cursor == mb_idx:
					mb["mb_open"] = False
					if self._prev_cursor_before_menubar is not None:
						self.cursor = self._prev_cursor_before_menubar; self._prev_cursor_before_menubar = None
					self.read()
				else:
					self._prev_cursor_before_menubar = self.cursor
					self.cursor = mb_idx; mb["mb_open"] = False
					self._sound("menu_bar", mb); self.read()
				return None

		# F6 / Shift+F6 -> Cycle GUI regions
		if not ctrl and not alt and self.wnd.keyPressed("f6"):
			self._cycle_region(reverse=shift); return None

		# Ctrl+Shift+B -> Read Status Bar without moving focus
		if ctrl and shift and not alt and self.wnd.keyPressed("b"):
			sb = next((it for it in reversed(self.items) if it["kind"] == "status_bar" and not it["config"].get("hidden")), None)
			if sb is not None:
				self.wnd.say(f"{sb['config']['status_bar-text']}{sb['config']['sep-text']}{sb['value'] or sb['clean_label'] or sb['config']['blank-text']}")
			return None

		# Ctrl+C -> Copy current item text/value (permission-checked)
		if ctrl and not shift and not alt and self.wnd.keyPressed("c") and cur_it is not None:
			self._copy_current_item(cur_it); return None

		# Alt + Shift + <key> -> Cross-platform NVDA-style Quick Navigation without conflicting with typing/type-ahead
		if alt and shift and not ctrl and self.config.get("quick_nav_enabled", True) and self.allowed("quick_nav"):
			qn_map = {
				"h": "heading", "b": "button", "e": ("input", "editable_combo", "spin"),
				"c": ("combo", "editable_combo"), "t": "table", "l": ("list", "multi_list"),
				"r": "radio", "x": ("check", "switch"), "k": "link", "q": "quote",
				"f": ("frame", "accordion"), "d": ("tree", "dir_tree"),
			}
			for qk, qkind in qn_map.items():
				if self.wnd.keyPressed(qk):
					self.quick_nav(qkind, reverse=False); return None

		# Alt + Access Key (&Label) -> Jump to or activate control (standard Windows/Qt/GTK GUI)
		if alt and not ctrl and not shift:
			for ev in evs:
				if ev.type == pygame.KEYDOWN and 32 <= ev.key <= 126:
					ch = chr(ev.key).lower()
					vis = self._visible_items(include_bars=True)
					hit = next((it for it in vis if it.get("access_key") == ch and not it["config"].get("disabled")), None)
					if hit is not None:
						self.cursor = self.items.index(hit)
						self._sound("focus", hit)
						if hit["kind"] in ("button", "check", "switch", "link", "accordion"):
							return self.enter()
						self.read(); return None

		# Ctrl+Tab / Ctrl+PageUp / Ctrl+PageDown -> Switch Tab page
		if ctrl and (self.wnd.keyPressed("tab") or self.wnd.keyPressed("page_down") or self.wnd.keyPressed("page_up")):
			step_tab = -1 if (shift or self.wnd.keyPressed("page_up")) else 1
			for it in self.items:
				if it["kind"] == "tab" and it["tabs"]:
					it["tab_cursor"] = (it["tab_cursor"] + step_tab) % len(it["tabs"])
					it["value"] = it["tabs"][it["tab_cursor"]]
					self._sound("tab", it)
					_haptic_preset("click")
					self.wnd.say(f"{it['value']} {it['config']['tab-text']} {it['config']['selected-text']}")
					vis = self._visible_items()
					if self.items[self.cursor] not in vis and vis: self.cursor = self.items.index(vis[0])
					return None

		# Cancel / Escape / 2-finger swipe left
		if (self.wnd.keyPressed("esc") or self.wnd.keySlide("left", fingers=2)) and self.allowed("cancel"):
			if cur_it and cur_it["kind"] in ("combo", "editable_combo") and cur_it.get("expanded"):
				cur_it["expanded"] = False; self._sound("collapse", cur_it); self.read(); return None
			if cur_it and cur_it["kind"] == "menu_bar":
				if cur_it.get("mb_open"):
					cur_it["mb_open"] = False; self._sound("collapse", cur_it); self.read(); return None
				if self._prev_cursor_before_menubar is not None:
					self.cursor = self._prev_cursor_before_menubar; self._prev_cursor_before_menubar = None; self.read(); return None
			cancel_btn = next((it for it in self._visible_items() if it["kind"] == "button" and it["config"].get("cancel_button")), None)
			if cancel_btn is not None:
				return self._trigger_button(cancel_btn)
			self._sound("cancel"); self._restore_window_modes(); return -1
		elif self.wnd.keyPressed("tab"): self.move(-1 if shift else 1)
		elif self.wnd.keySlide("left", fingers=1): self.move(-1)
		elif self.wnd.keySlide("right", fingers=1): self.move(1)
		elif is_mob and hasattr(self.wnd, "tap_pos") and self.wnd.tap_pos(fingers=1, count=1) is not None:
			t_pos = self.wnd.tap_pos(fingers=1, count=1)
			self._focus_at_norm_pos(t_pos[0], t_pos[1], rects, announce_same=True)
			return None

		elif cur_it:
			k = cur_it["kind"]
			# Ctrl+Home / Ctrl+End -> Jump to first/last control in form (except table which uses Ctrl+Home/End for cells)
			if ctrl and k != "table" and (self.wnd.keyPressed("home") or self.wnd.keyPressed("end")):
				vis = self._visible_items()
				if vis and self.allowed("move"):
					tgt = vis[0] if self.wnd.keyPressed("home") else vis[-1]
					self.cursor = self.items.index(tgt); self._sound("focus", tgt); self.read(); return None

			if k == "combo": return self._update_combo(cur_it)
			elif k == "editable_combo": return self._update_editable_combo(cur_it)
			elif k == "multi_list": return self._update_multi_list(cur_it)
			elif k in ("list", "radio"):
				if self.allowed("move", cur_it):
					pms = cur_it["config"]["menu"].get("permissions", ["read", "move", "enter", "cancel", "hotkey"])
					cur_it["menu"].config["permissions"] = [a for a in ("read", "move", "enter", "cancel", "hotkey") if (-1 in pms or a in pms) and self.allowed("enter" if a == "hotkey" else a, cur_it)]
					if self.wnd.keySlide("up", fingers=2) and cur_it["menu"].items:
						cur_it["menu"].jumpCursor(0, wrap=False)
						cur_it["value"] = cur_it["menu"].cursor
						if k == "radio": self._sound("check", cur_it); self.read()
						return None
					if self.wnd.keySlide("down", fingers=2) and cur_it["menu"].items:
						cur_it["menu"].jumpCursor(cur_it["menu"].Len() - 1, wrap=False)
						cur_it["value"] = cur_it["menu"].cursor
						if k == "radio": self._sound("check", cur_it); self.read()
						return None
					if any(self.wnd.keyPressed(d) for d in ("left", "right")) or self.wnd.keySlide("up", fingers=1) or self.wnd.keySlide("down", fingers=1):
						st = 1 if (self.wnd.keyPressed("right") or self.wnd.keySlide("down", fingers=1)) else -1
						cur_it["menu"].jumpCursor(cur_it["menu"].cursor + st)
						if k == "radio":
							cur_it["value"] = cur_it["menu"].cursor; self._sound("check", cur_it); self.read(); return None
						cur_it["value"] = cur_it["menu"].cursor if cur_it["menu"].items else None
						return None
					if self.wnd.tap(fingers=1, count=2): return self.enter()
					if self.wnd.tap(fingers=1, count=1) == 1: self.read(); return None
					res = cur_it["menu"].frameUpdate()
					if k == "radio" and cur_it["value"] != cur_it["menu"].cursor:
						cur_it["value"] = cur_it["menu"].cursor; self._sound("check", cur_it); self.read()
					else: cur_it["value"] = cur_it["menu"].cursor if cur_it["menu"].items else None
					if res is not None and res >= 0: return self.enter()

			elif k in ("tree", "dir_tree"): return self._update_tree(cur_it)
			elif k == "table": return self._update_table(cur_it)
			elif k == "slider": return self._update_slider(cur_it)
			elif k == "spin": return self._update_spin(cur_it)
			elif k == "tab": return self._update_tab(cur_it)
			elif k == "menu_bar": return self._update_menu_bar(cur_it)
			elif k == "toolbar": return self._update_toolbar(cur_it)
			elif k in ("date", "time"): return self._update_date_time(cur_it)
			elif k == "hotkey": return self._update_hotkey(cur_it)
			else:
				# Simple controls: accordion left/right, Home/End, optional Up/Down navigation
				if k == "accordion":
					if self.wnd.keyPressed("right") and not cur_it.get("expanded"): return self.enter()
					if self.wnd.keyPressed("left") and cur_it.get("expanded"): return self.enter()
				if self.config.get("up_down_simple_nav", True):
					if self.wnd.keyPressed("down"): self.move(1); return None
					if self.wnd.keyPressed("up"): self.move(-1); return None
				if self.wnd.keyPressed("home"):
					vis = self._visible_items()
					if vis and self.allowed("move"): self.cursor = self.items.index(vis[0]); self._sound("focus", vis[0]); self.read(); return None
				if self.wnd.keyPressed("end"):
					vis = self._visible_items()
					if vis and self.allowed("move"): self.cursor = self.items.index(vis[-1]); self._sound("focus", vis[-1]); self.read(); return None
				if self.wnd.keyPressed("enter") or self.wnd.keyPressed("space") or self.wnd.tap(fingers=1, count=2):
					return self.enter()
				elif self.wnd.tap(fingers=1, count=1) == 1:
					self.read()

		return None

	def values(self):
		return {it["name"]: it["value"] for it in self.items}

	def open(self):
		"""Run modal form loop; return clicked button name or -1 on cancel."""
		self.mainloop()
		try:
			while True:
				self.wnd.frameUpdate()
				res = self.frameUpdate()
				if res == -1 or (res is not None and any(it["name"] == res and it["kind"] == "button" for it in self.items)):
					self.wnd.wait(5)
					return res
		finally:
			self._restore_window_modes()

	run = open

	# --- Extended Form API & NVDA Quick-Nav / Dynamic Helpers ---

	def get(self, name, fallback=None):
		"""Get control value by name."""
		return next((it["value"] for it in self.items if it["name"] == name), fallback)

	def set(self, name, value, announce=False):
		"""Set control value dynamically; auto-triggers live/progress logic if applicable."""
		for it in self.items:
			if it["name"] == name:
				if it["kind"] in ("progress", "meter"): self.update_progress(name, value, announce_step=10 if announce else 0); return True
				if it["kind"] == "live": self.notify_live(name, value); return True
				it["value"] = value
				if it["kind"] in ("list", "radio", "combo") and it["menu"].items:
					it["menu"].cursor = max(0, min(int(value or 0), it["menu"].Len() - 1))
				elif it["kind"] == "multi_list" and isinstance(value, (list, tuple, set)):
					it["selected_indices"] = {int(i) for i in value if isinstance(i, int) and 0 <= i < len(it["choices"])}
					it["value"] = sorted(it["selected_indices"])
				elif it["kind"] == "editable_combo":
					it["filter_text"] = str(value or "")
				elif it["kind"] == "accordion":
					it["expanded"] = bool(value); it["value"] = it["expanded"]
				if announce: self.wnd.say(f"{it['clean_label']}: {value}")
				return True
		return False

	def set_style(self, name, **kwargs):
		"""Update visual style (color, bg_color, border_color, font, font_size, pos, size, border, margin, padding)."""
		for it in self.items:
			if it["name"] == name:
				for k in ("color", "bg_color", "border_color", "font", "font_size", "pos", "size", "border", "margin", "padding", "level"):
					if k in kwargs: it["config"][k] = kwargs[k]
				return True
		return False

	def quick_nav(self, kind_filter, reverse=False):
		"""NVDA-style quick navigation (H=heading, B=button, E=input, C=combo, T=table, L=list, Q=quote, F=frame/accordion)."""
		vis = self._visible_items()
		if not vis or not self.allowed("move") or not self.allowed("quick_nav"): return False
		cur_it = self.items[self.cursor]
		start = vis.index(cur_it) if cur_it in vis else 0
		step, n = (-1 if reverse else 1), len(vis)
		for i in range(1, n + 1):
			cand = vis[(start + i * step) % n]
			if cand["kind"] in (kind_filter if isinstance(kind_filter, (tuple, list)) else (kind_filter,)):
				if cur_it["kind"] in ("combo", "editable_combo") and cur_it.get("expanded"): cur_it["expanded"] = False
				self.cursor = self.items.index(cand)
				self._sound("quick_nav", cand); self._sound("focus", cand); self.read(); return True
		self._sound("edge", cur_it); self._sound("cancel"); return False

	def set_cell(self, table_name, row, col, val, announce=False):
		"""Update a specific cell in a table control."""
		for it in self.items:
			if it["name"] == table_name and it["kind"] == "table":
				if 0 <= row < len(it["rows"]) and 0 <= col < len(it["rows"][row]):
					it["rows"][row][col] = val
					if it["row"] == row and it["col"] == col: it["value"] = (row, col, val)
					if announce: self.wnd.say(self._format_table_cell(it))
					return True
		return False

	def add_row(self, table_name, row_data, announce=False):
		"""Append a row to a table control dynamically."""
		for it in self.items:
			if it["name"] == table_name and it["kind"] == "table":
				cols_n = max(len(it["headers"]), len(it["rows"][0]) if it["rows"] else 1)
				r = list(row_data)[:cols_n] + [""] * max(0, cols_n - len(row_data))
				it["rows"].append(r)
				if announce: self.wnd.say(it["config"]["row-text"] % len(it["rows"]))
				return True
		return False

	def save_values(self, filepath):
		"""Save form values using pyaudiogaming.file if available."""
		try:
			from . import file as pfile
			return pfile.save(filepath, self.values())
		except Exception:
			return False

	def load_values(self, filepath):
		"""Load form values using pyaudiogaming.file if available."""
		try:
			from . import file as pfile
			data = pfile.load(filepath)
			if isinstance(data, dict):
				for k, v in data.items(): self.set(k, v)
				return True
		except Exception:
			pass
		return False


# --- Standalone Module-Level Shorthand Helpers ---

def get_form_config(key="", fallback=None):
	"""Get FORM_CONFIG key or copy of full config."""
	return deepcopy(FORM_CONFIG) if key == "" else FORM_CONFIG.get(key, fallback)


def set_form_config(data, fallback=None):
	"""Update global FORM_CONFIG dictionary in-place."""
	try: FORM_CONFIG.update(data); return FORM_CONFIG
	except Exception: return fallback if fallback is not None else {}


def confirm(title="Confirm", text="Are you sure?", yes_text="Yes", no_text="No", window=None):
	"""Quick Yes/No modal dialog returning True if Yes is chosen."""
	return dialog(title=title, text=text, buttons=(yes_text, no_text), default=0, cancel=1, window=window) == yes_text


def prompt_chat(title="Message", placeholder="Type a message...", send_label="Send", suggestions=None, window=None):
	"""Android-style inline Input + adjacent Send button form; pressing Enter in input auto-clicks Send."""
	f = form(window=window, config={"label": title})
	f.add("msg", "input", value="", placeholder=placeholder, suggestions=suggestions or [], adjacent_submit=True)
	f.add("send", "button", label=send_label)
	return f.get("msg") if f.open() == "send" else None


def info_box(title="Information", text="", ok_text="OK", window=None):
	"""Accessible information dialog with subtle haptic feedback."""
	_haptic_preset("click")
	return dialog(title=title, text=text, buttons=(ok_text,), default=0, cancel=0, window=window)


def warning_box(title="Warning", text="", ok_text="OK", window=None):
	"""Accessible warning dialog with warning haptic feedback."""
	_haptic_preset("warning")
	return dialog(title=title, text=text, buttons=(ok_text,), default=0, cancel=0, window=window)


def success_box(title="Success", text="", ok_text="OK", window=None):
	"""Accessible success dialog with success haptic feedback."""
	_haptic_preset("success")
	return dialog(title=title, text=text, buttons=(ok_text,), default=0, cancel=0, window=window)


def error_box(title="Error", text="", details=None, ok_text="OK", copy_text="Copy Details", window=None, config=None):
	"""Accessible error dialog with optional Copy Details button for tracebacks/error logs."""
	_haptic_preset("error")
	cfg = {**deepcopy(DIALOG_CONFIG), **(config or {})}
	if details:
		res = dialog(title=title, text=text, buttons=(ok_text, copy_text), default=0, cancel=0, window=window, config=cfg)
		if res == copy_text:
			try: _copy(str(details))
			except Exception: pass
			if cfg.get("copy-sound"): playsingle(cfg["copy-sound"])
			wnd = window or get_window()
			if wnd: wnd.say(cfg["copied-text"])
		return res
	return dialog(title=title, text=text, buttons=(ok_text,), default=0, cancel=0, window=window, config=cfg)


def choice_box(title="Select", text="", choices=(), ok_text="OK", cancel_text="Cancel", multi=False, window=None, config=None):
	"""Accessible single- or multi-choice selection box returning selected string(s) or None."""
	f = form(window=window, config={**(config or {}), "label": title})
	if text:
		f.add("_desc", "note", value=text, label=title)
	if multi:
		f.add("choice", "multi_list", choices=list(choices), label=title)
	else:
		f.add("choice", "list", choices=list(choices), label=title, auto_submit_list=True)
	f.add("ok", "button", label=ok_text, default_submit=True)
	f.add("cancel", "button", label=cancel_text)
	res = f.open()
	if res == "ok":
		val = f.get("choice")
		if multi:
			return [choices[i] for i in (val or []) if 0 <= i < len(choices)]
		if isinstance(val, int) and 0 <= val < len(choices):
			return choices[val]
	return None


def file_dialog(title=None, path=None, save=False, extensions=None, include_files=True, window=None, config=None):
	"""Pure vb accessible open/save file dialog using dir_tree (+ filename input when save=True)."""
	cfg = {**deepcopy(DIALOG_CONFIG), **(config or {})}
	ttl = title or (cfg["save-file-text"] if save else cfg["open-file-text"])
	start_path = os.path.abspath(str(path or os.getcwd()))
	f = form(window=window, config={"label": ttl})
	f.add("tree", "dir_tree", value=start_path, include_files=include_files, extensions=extensions, label=ttl)
	if save:
		f.add("filename", "input", value="", label=cfg["filename-text"], multiline=False)
	f.add("ok", "button", label=cfg["ok-text"], default_submit=True)
	f.add("cancel", "button", label=cfg["cancel-text"])
	if f.open() != "ok":
		return None
	chosen = f.get("tree")
	if save:
		fn = str(f.get("filename") or "").strip()
		base_dir = chosen if (chosen and os.path.isdir(chosen)) else (os.path.dirname(chosen) if chosen else start_path)
		return os.path.join(base_dir, fn) if fn else chosen
	return chosen


def folder_dialog(title=None, path=None, window=None, config=None):
	"""Pure vb accessible folder selection dialog using dir_tree."""
	cfg = {**deepcopy(DIALOG_CONFIG), **(config or {})}
	return file_dialog(title=title or cfg["select-folder-text"], path=path, save=False, include_files=False, window=window, config=cfg)


def toast(text, sound=None, interrupt=False, window=None):
	"""Non-blocking accessible notification announcement."""
	wnd = window or get_window()
	if sound: playsingle(sound)
	_haptic_preset("tick")
	if wnd is not None and text:
		wnd.say(str(text), i=bool(interrupt))
	return text


def progress_box(title="Working", text="", step_fn=None, cancelable=True, announce_step=10, cancel_text=None, window=None, config=None):
	"""Accessible modal progress dialog with on-demand status announcement and mobile cancel gesture."""
	wnd = window or get_window()
	if wnd is None: raise RuntimeError("Create a window before progress_box")
	cfg = {**deepcopy(DIALOG_CONFIG), **(config or {})}
	c_lbl = cancel_text or cfg["cancel-text"]
	pct = 0
	last_spoken = -announce_step
	state = {"percent": 0, "text": text, "cancelled": False}
	if cfg.get("open-sound"): playsingle(cfg["open-sound"])
	sep = cfg.get("sep-text", ", ")
	wnd.say(sep.join(p for p in (str(title), str(text), cfg["progress-text"] % 0) if p))
	touch = _TouchEngine()
	buttons = (c_lbl,) if cancelable else ()

	while True:
		wnd.frameUpdate()
		msg = f"{state['text']} ({int(pct)}%)" if state["text"] else f"{int(pct)}%"
		rects = _Renderer.draw_message(wnd, msg, title=title, buttons=buttons or ("...",), btn_idx=0)
		evs = wnd.events if hasattr(wnd, "events") else pygame.event.get()

		if wnd.keyPressed("space") or wnd.keyPressed("up") or wnd.keyPressed("down") or (hasattr(wnd, "tap") and wnd.tap(fingers=1, count=1) == 1):
			wnd.say(sep.join(p for p in (str(state["text"]), cfg["progress-text"] % int(pct)) if p))

		if cancelable:
			clicked_cancel = any(a in ("tap", "double_tap") and rects.get(0) and rects[0].collidepoint(p) for a, p in touch.update(evs))
			mob_cancel = hasattr(wnd, "keySlide") and wnd.keySlide("left", fingers=2)
			if clicked_cancel or mob_cancel or wnd.keyPressed("esc") or wnd.keyPressed("exit"):
				state["cancelled"] = True
				_haptic_preset("blocked")
				if cfg.get("cancel-sound"): playsingle(cfg["cancel-sound"])
				wnd.say(cfg["cancelled-text"])
				return False

		if callable(step_fn):
			out = step_fn(state)
			if out is True:
				pct = 100
			elif isinstance(out, (int, float)):
				pct = max(0, min(100, int(out)))
			else:
				pct = max(0, min(100, int(state.get("percent", pct))))
			state["percent"] = pct

		if announce_step > 0 and (pct - last_spoken >= announce_step or pct >= 100):
			last_spoken = pct
			if cfg.get("progress-sound"): playsingle(cfg["progress-sound"])
			wnd.say(cfg["progress-text"] % int(pct))

		if pct >= 100:
			_haptic_preset("success")
			if cfg.get("confirm-sound"): playsingle(cfg["confirm-sound"])
			return True
		wnd.wait(10)
