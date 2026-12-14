# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# File loader, saver, and encrypted JSON/pickle storage helpers.
# Supports Windows, Linux, macOS, Android, and iOS.

import json
import hashlib
import hmac
import pickle
import os
import shutil
import struct
import time
import base64
import io


class _CompatFernet:
	"""Pure pycryptodome Fernet (AES-128-CBC + HMAC-SHA256) 100% wire-compatible with cryptography.fernet."""

	def __init__(self, key):
		raw = base64.urlsafe_b64decode(key.encode("ascii") if isinstance(key, str) else key)
		if len(raw) != 32:
			raise ValueError("Fernet key must be 32 url-safe base64-encoded bytes.")
		self._signing_key = raw[:16]
		self._encryption_key = raw[16:]

	def encrypt(self, data: bytes) -> bytes:
		from Crypto.Cipher import AES
		from Crypto.Util.Padding import pad
		if not isinstance(data, (bytes, bytearray)):
			raise TypeError("data must be bytes.")
		iv = os.urandom(16)
		ts = struct.pack(">Q", int(time.time()))
		ct = AES.new(self._encryption_key, AES.MODE_CBC, iv).encrypt(pad(bytes(data), 16))
		body = b"\x80" + ts + iv + ct
		sig = hmac.new(self._signing_key, body, hashlib.sha256).digest()
		return base64.urlsafe_b64encode(body + sig)

	def decrypt(self, token, ttl=None) -> bytes:
		from Crypto.Cipher import AES
		from Crypto.Util.Padding import unpad
		tok_b = token.encode("ascii") if isinstance(token, str) else bytes(token)
		raw = base64.urlsafe_b64decode(tok_b)
		if len(raw) < 73 or raw[0] != 0x80:
			raise ValueError("Invalid Fernet token.")
		body, sig = raw[:-32], raw[-32:]
		expected = hmac.new(self._signing_key, body, hashlib.sha256).digest()
		if not hmac.compare_digest(sig, expected):
			raise ValueError("Invalid Fernet token signature.")
		if ttl is not None:
			ts = struct.unpack(">Q", body[1:9])[0]
			if ts + int(ttl) < int(time.time()):
				raise ValueError("Fernet token expired.")
		iv = body[9:25]
		ct = body[25:]
		if len(ct) % 16 != 0:
			raise ValueError("Invalid Fernet ciphertext length.")
		return unpad(AES.new(self._encryption_key, AES.MODE_CBC, iv).decrypt(ct), 16)


class File:
	def __init__(self, password: str, encode: bool = False, aes: bool = False):
		self.key = self.generate_key(password)
		self._cipher = None
		self.aes_key = hashlib.sha256(password.encode()).digest()  # Derive AES key from password
		self.file_obj = None
		self.encode = encode
		self.aes = aes

	@property
	def cipher(self):
		if self._cipher is None:
			self._cipher = self.dokey(self.key)
		return self._cipher

	@staticmethod
	def generate_key(password: str) -> bytes:
		"""
		Derive a Fernet key from the password using SHA-256.
		"""
		return base64.urlsafe_b64encode(hashlib.sha256(password.encode()).digest())

	@staticmethod
	def dokey(key: bytes):
		"""
		Create a Fernet cipher from key (prefers pycryptodome to avoid the 10 MB cryptography package).
		"""
		try:
			import Crypto.Cipher.AES  # noqa: F401
			return _CompatFernet(key)
		except ImportError:
			import importlib
			return importlib.import_module("cryptography.fernet").Fernet(key)
	def aes_encrypt(self, data: bytes) -> bytes:
		"""
		Encrypt data with AES-CBC.
		"""
		from Crypto.Cipher import AES
		from Crypto.Util.Padding import pad
		iv = os.urandom(16)
		cipher = AES.new(self.aes_key, AES.MODE_CBC, iv)
		encrypted_data = cipher.encrypt(pad(data, AES.block_size))
		return iv + encrypted_data  # Prepend IV to encrypted payload

	def aes_decrypt(self, data: bytes) -> bytes:
		"""
		Decrypt data with AES-CBC.
		"""
		from Crypto.Cipher import AES
		from Crypto.Util.Padding import unpad
		iv = data[:16]
		encrypted_data = data[16:]
		cipher = AES.new(self.aes_key, AES.MODE_CBC, iv)
		return unpad(cipher.decrypt(encrypted_data), AES.block_size)
	def open(self, file_path, mode):
		self.file_obj = open(file_path, mode)

	def close(self):
		if self.file_obj:
			self.file_obj.close()
			self.file_obj = None

	def save(self, data, file_path, mode="w+", type=""):
		if type == "json":
			data = json.dumps(data)
		elif type == "pickle":
			data = pickle.dumps(data)
		elif type == "txt":
			data = str(data)

		if self.encode:
			data = self.cipher.encrypt(data.encode('utf-8'))
			if self.aes: data = self.aes_encrypt(data)  # Apply extra AES layer
		with open(file_path, mode) as file:
			file.write(data)

	def load(self, file_path: str, mode="r+", type: str = ""):
		with open(file_path, mode) as file:
			data = file.read()
		if self.encode:
			if self.aes: data = self.aes_decrypt(data)
			data = self.cipher.decrypt(data).decode('utf-8')
		if type == "json":
			return json.loads(data)
		elif type == "pickle":
			return pickle.loads(data)
		return data

	def remove(self, file_path: str):
		if os.path.exists(file_path):
			return os.remove(file_path)

	def create(self, file_path: str):
		with open(file_path, 'w'): pass

	def check(self, file_path: str) -> bool:
		return os.path.exists(file_path)

	def replace(self, old_file, new_file):
		self.delete_file(old_file)
		shutil.move(new_file, old_file)

	def copy(self, src: str, dest: str):
		return shutil.copy(src, dest)

	def move(self, src, dest):
		return shutil.move(src, dest)
	# end class