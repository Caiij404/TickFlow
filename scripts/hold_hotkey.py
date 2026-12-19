# -*- coding: utf-8 -*-
"""占位辅助进程：用 RegisterHotKey 占用一个全局热键并保持，直到被结束。

用法: python hold_hotkey.py <vk_dec> [mods_dec]
  mods 默认 0x3 = MOD_ALT | MOD_CONTROL
"""
import ctypes
import sys
import time

vk = int(sys.argv[1], 0)
mods = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x3
user32 = ctypes.windll.user32
ok = bool(user32.RegisterHotKey(None, 1, mods, vk))
print("REGISTERED=%d" % (1 if ok else 0), flush=True)
if ok:
    while True:
        time.sleep(1.0)
