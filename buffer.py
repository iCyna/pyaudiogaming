# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Shared runtime buffers and handle registries for PyAudioGaming.
# Supports Windows, Linux, macOS, Android, and iOS.

import weakref

name_window = ""
names_window=[]
version=0
author=""
frame=None
hstreambuffers={}
hsamplebuffers={}
hthreadbuffers={}
hdatabuffers={}
hfxbuffers={}
hAudiobuffers={}
hSound_poolbuffers=weakref.WeakValueDictionary()
hrecordthreadbuffers=weakref.WeakValueDictionary()
hmidibuffers=weakref.WeakValueDictionary()
hspeechwrapper=None
nvda_use_ssml = False
soft=None
wx=None