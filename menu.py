# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Audio-accessible menu navigation with keyboard, touch, and speech output.
# Supports Windows, Linux, macOS, Android, and iOS.

from . import key
from .sound_pool import *
from .timer import *
import re

CONFIG = {"permissions": ["read", "move", "enter", "cancel", "hotkey"],
          "hotkey-text": "%s", "np-text": "%d of %d", "readNP": False,
          "sep-text": ", ", "disabled-text": "unavailable",
          "page_step": 0, "typeahead": True, "typeahead_timeout": 700,
          "cursor-sound": None, "enter-sound": None, "cancel-sound": None, "open-sound": None,
          "edge-sound": None, "between-sound": None}


class menu:
	"""A simple nonblocking menu class."""
	def __init__(self):
		self.init = self.initialize

	def __del__(self):
		pass

	def initialize(self, wnd, ttl="no title", items=None, cursorSound=None, enterSound=None, cancelSound=None, openSound=None, keyRead=False, readNP=False, config=None):
		self.config = {**CONFIG, **(config or {})}
		self.readNP = readNP or self.config["readNP"]
		self.wnd = wnd
		self.title = ttl
		self.items = [] # Stores tuple: (display_text, shortcut_str, shortcut_key)
		self.find_key = "&"
		self.auto_hotkey = True
		self.auto_enter_fMatched = False
		self.use_shortcut = True
		self.match_cursor = True # True to wrap around edges
		self.handle_touch = True # Set False when embedded inside vb.form so form owns TalkBack gestures
		
		# Cursor & Navigation
		self.cursor = 0
		self.keyRead = keyRead
		self.holdTimer = Timer()
		self.lastHold = 0
		self.up_key = "up"
		self.down_key = "down"
		self.lshift = None
		self.rshift = None
		
		# Sounds
		self.cursorSound = cursorSound or self.config["cursor-sound"]
		self.enterSound = enterSound or self.config["enter-sound"]
		self.cancelSound = cancelSound or self.config["cancel-sound"]
		self.openSound = openSound or self.config["open-sound"]
		self.edgeSound = self.config.get("edge-sound")
		self.betweenSound = self.config.get("between-sound") # Played when wrapping around (end to start / start to end)
		self.removeSound = None
		self.modifySound = None
		self.insertSound = None
		self.previousCursorSound = None
		self.nextCursorSound = None
		self._ta_buf = ""
		self._ta_timer = Timer()

		if items:
			if isinstance(items, str): self.append(items)
			elif isinstance(items, list):
				for i in items: self.append(i)

	def allowed(self, name):
		return -1 in self.config["permissions"] or name in self.config["permissions"]

	def parseShortcut(self, elem):
		"""Accept &x, &{ctrl+x}, a tab suffix, or a label/hotkey dict."""
		meta = elem.copy() if isinstance(elem, dict) else {}
		text = str(meta.get("label", elem))
		text, sep, suffix = text.partition("\t")
		shortcut = meta.get("hotkey", suffix if sep else None)
		text = text.replace("&&", "\x00")
		pattern = re.escape(self.find_key) + r"(?:\{([^}]+)\}|(.))"
		match = re.search(pattern, text)
		if match:
			shortcut = shortcut or match.group(1) or match.group(2)
			text = text[:match.start()] + (match.group(2) or "") + text[match.end():]
		text = text.replace("\x00", "&")
		if not self.use_shortcut: shortcut = None
		if not shortcut and self.use_shortcut and self.auto_hotkey:
			shortcut = next((char for char in text.lower() if char.isascii() and char.isalnum()), None)
		code = None
		if shortcut:
			try: code = key.chord(shortcut)[0]
			except Exception: code = None
		return text, shortcut.lower() if shortcut else None, code, meta

	def append(self, elem):
		"""Adds a menu item."""
		self.items.append(self.parseShortcut(elem))

	def insert(self, index, elem):
		"""Inserts an item at the specified position."""
		self.items.insert(index, self.parseShortcut(elem))
		if self.insertSound: playsingle(self.insertSound)

	def remove(self, index):
		"""Deletes the item at the specified index."""
		if 0 <= index < len(self.items):
			self.items.pop(index)
			if index <= self.cursor and self.cursor > 0:
				self.cursor -= 1
			if self.removeSound: playsingle(self.removeSound)

	def modify(self, index, new_elem):
		"""Modifies an existing menu item."""
		if 0 <= index < len(self.items):
			self.items[index] = self.parseShortcut(new_elem)
			if self.modifySound: playsingle(self.modifySound)

	def open(self):
		"""Starts the menu."""
		if not self.items: return
		if self.handle_touch and hasattr(self.wnd, "set_gesture_mode"):
			self._prev_gm = getattr(self.wnd, "gesture_mode", "game")
			self._gm_active = True
			self.wnd.set_gesture_mode("ui")
		say_str = f"{self.title}, {self.getReadStr()}" if self.title else self.getReadStr()
		if self.allowed("read"): self.wnd.say(say_str)
		if self.openSound: playsingle(self.openSound)

	def _restore_gesture_mode(self):
		if getattr(self, "_gm_active", False):
			self._gm_active = False
			if hasattr(self.wnd, "set_gesture_mode"):
				self.wnd.set_gesture_mode(getattr(self, "_prev_gm", "game"))

	def jumpCursor(self, c, wrap=None):
		"""Jumps to a specific cursor position, handling sounds, edge hits, and wrap-arounds."""
		if not self.items or not self.allowed("move"): return
		wrap = self.match_cursor if wrap is None else wrap
		old_c = self.cursor
		max_idx = len(self.items) - 1
		is_wrap = False

		if c < 0:
			c = max_idx if wrap else 0
			is_wrap = wrap and max_idx > 0
		elif c > max_idx:
			c = 0 if wrap else max_idx
			is_wrap = wrap and max_idx > 0

		self.cursor = c
		self.holdTimer.restart()

		# Determine the correct sound to play
		sound = None
		if is_wrap:
			sound = self.betweenSound or self.edgeSound or self.cursorSound
		elif (c == 0 and old_c == 0) or (c == max_idx and old_c == max_idx):
			sound = self.edgeSound or self.cursorSound
		elif c < old_c:
			sound = self.previousCursorSound or self.cursorSound
		elif c > old_c:
			sound = self.nextCursorSound or self.cursorSound
		else:
			sound = self.cursorSound # Default fallback

		if sound: playsingle(sound)
		if self.allowed("read"): self.wnd.say(self.getReadStr())

	def moveTo(self, c):
		"""Alias for jumpCursor to maintain backward compatibility."""
		if self.lastHold < 2: self.lastHold += 1
		self.jumpCursor(c)

	def frameUpdate(self):
		"""The frame updating function for this menu. Call your window's frameUpdate prior to this."""
		if not self.items: return None
		
		up = self.wnd.keyPressing(self.up_key)
		dn = self.wnd.keyPressing(self.down_key)
		
		processArrows = False
		if not up and not dn: 
			self.lastHold = 0
		if self.lastHold == 0: 
			processArrows = True
		elif self.lastHold == 1 and self.holdTimer.elapsed >= 600:
			processArrows = True
		elif self.lastHold == 2 and self.holdTimer.elapsed >= 50:
			processArrows = True

		# Process Navigation
		if processArrows:
			if up: self.moveTo(self.cursor - 1)
			elif dn: self.moveTo(self.cursor + 1)
		if self.handle_touch and hasattr(self.wnd, "keySlide"):
			if self.wnd.keySlide("left", fingers=2) and self.allowed("cancel"):
				self.cancel()
				return -1
			if self.wnd.keySlide("right", fingers=1):
				self.jumpCursor(self.cursor + 1)
			elif self.wnd.keySlide("left", fingers=1):
				self.jumpCursor(self.cursor - 1)
			elif self.wnd.tap(fingers=1, count=2) and self.allowed("enter") and self.items[self.cursor][3].get("enabled", True):
				self.enter()
				return self.cursor
			elif self.wnd.tap(fingers=1, count=1) == 1 and self.allowed("read"):
				self.wnd.say(self.getReadStr())

		if self.wnd.keyPressed("home"):
			if self.cursor != 0:
				self.jumpCursor(0, wrap=False)
			else:
				if self.edgeSound: playsingle(self.edgeSound)
				if self.allowed("read"): self.wnd.say(self.getReadStr())
		if self.wnd.keyPressed("end"):
			last_i = len(self.items) - 1
			if self.cursor != last_i:
				self.jumpCursor(last_i, wrap=False)
			else:
				if self.edgeSound: playsingle(self.edgeSound)
				if self.allowed("read"): self.wnd.say(self.getReadStr())

		cfg_ps = int(self.config.get("page_step") or 0)
		page_step = cfg_ps if cfg_ps > 0 else max(5, int(len(self.items) / 10))
		if self.wnd.keyPressed("page_up"):
			self.jumpCursor(max(0, self.cursor - page_step), wrap=False)
		if self.wnd.keyPressed("page_down"):
			self.jumpCursor(min(len(self.items) - 1, self.cursor + page_step), wrap=False)

		if self.wnd.keyPressed("esc") and self.allowed("cancel"):
			self.cancel()
			return -1
			
		if self.wnd.keyPressed("enter") and self.allowed("enter") and self.items[self.cursor][3].get("enabled", True):
			self.enter()
			return self.cursor

		# Multi-character type-ahead search (NVDA / Windows ListBox standard:
		# repeating the same letter cycles matches; different letters within timeout refine prefix)
		ta_handled = False
		if self.config.get("typeahead", True) and self.allowed("move"):
			import pygame as _pg
			mods = getattr(self.wnd, "mods", 0)
			if not (mods & (_pg.KMOD_CTRL | _pg.KMOD_ALT | _pg.KMOD_GUI)):
				for ev in (getattr(self.wnd, "events", None) or ()):
					if ev.type == _pg.TEXTINPUT and ev.text and ev.text.strip():
						ch = ev.text.lower()
						timeout = int(self.config.get("typeahead_timeout", 700))
						if self._ta_timer.elapsed > timeout:
							self._ta_buf = ""
						if self._ta_buf and len(self._ta_buf) == 1 and self._ta_buf == ch:
							# Repeated same char -> cycle to next item starting with ch
							query = ch
							start_off = 1
						else:
							self._ta_buf += ch
							query = self._ta_buf
							start_off = 0 if len(query) > 1 else 1
						self._ta_timer.restart()
						n = len(self.items)
						for off in range(start_off, n + start_off):
							idx = (self.cursor + off) % n
							if self.items[idx][3].get("enabled", True) and self.items[idx][0].lower().startswith(query):
								if idx != self.cursor or len(query) == 1:
									self.jumpCursor(idx, wrap=False)
								ta_handled = True
								break
						if not ta_handled and len(query) > 1:
							self._ta_buf = ch
							for off in range(1, n + 1):
								idx = (self.cursor + off) % n
								if self.items[idx][3].get("enabled", True) and self.items[idx][0].lower().startswith(ch):
									self.jumpCursor(idx, wrap=False)
									ta_handled = True
									break
						break

		# Test declared chords once; aliases cannot consume unrelated keys.
		if not ta_handled and self.use_shortcut and self.allowed("hotkey"):
			for shortcut in dict.fromkeys(item[1] for item in self.items if item[1]):
				if self.wnd.keyPressed(shortcut) and key.match(getattr(self.wnd, "mods", key.chord(shortcut)[1]), key.chord(shortcut)[1]):
					return self.processShortcut(key.chord(shortcut)[0], shortcut)

		return None

	def processShortcut(self, code, shortcut=None):
		"""Search for shortcut matches dynamically in self.items (avoids maintaining a 2nd list)."""
		matched_indices = [i for i, item in enumerate(self.items) if item[2] == code and (shortcut is None or item[1] == shortcut) and item[3].get("enabled", True)]
		if not matched_indices: return None

		if len(matched_indices) == 1:
			self.jumpCursor(matched_indices[0])
			if self.auto_enter_fMatched: self.enter()
			return self.cursor

		# Cycle through matched shortcuts downward
		for idx in matched_indices:
			if idx > self.cursor:
				self.jumpCursor(idx)
				return None
				
		# If at the end, cycle back to the first matched item
		self.jumpCursor(matched_indices[0])
		return None

	def cancel(self):
		self._restore_gesture_mode()
		if self.cancelSound: playsingle(self.cancelSound)

	def enter(self):
		self._restore_gesture_mode()
		if self.enterSound and self.cursor >= 0: playsingle(self.enterSound)

	def getCursorPos(self):
		return self.cursor

	def getString(self, index=None, hotkey=False):
		index = self.cursor if index is None else index
		if 0 <= index < len(self.items): return self.items[index][1 if hotkey else 0] or ""
		return ""

	def getReadStr(self):
		if not self.items or not self.allowed("read"): return ""
		parts = [self.getString()]
		if self.keyRead and self.getString(hotkey=True):
			parts.append(self.config["hotkey-text"] % self.getString(hotkey=True))
		if not self.items[self.cursor][3].get("enabled", True): parts.append(self.config["disabled-text"])
		if self.items[self.cursor][3].get("hint"): parts.append(self.items[self.cursor][3]["hint"])
		if self.readNP: parts.append(self.config["np-text"] % (self.cursor + 1, len(self.items)))
		return self.config["sep-text"].join(parts)

	def hotkey(self, line):
		return line[0].upper() if line else ""

	def Len(self):
		return len(self.items)

	def exit(self):
		return self.wnd.keyPressed("exit")

	def isLast(self, index):
		return index == len(self.items) - 1

	# Getters & Setters
	def getTitle(self): return self.title
	def setTitle(self, newTitle): self.title = newTitle
	
	def getOpenSound(self): return self.openSound
	def setOpenSound(self, newSound): self.openSound = newSound
	
	def getCancelSound(self): return self.cancelSound
	def setCancelSound(self, newSound): self.cancelSound = newSound
	
	def getEnterSound(self): return self.enterSound
	def setEnterSound(self, newSound): self.enterSound = newSound

# end class menu