# -*- coding: utf-8 -*-
"""探测：启动时钟后把自动隐藏的任务栏唤出来并截图，确认托盘图标/溢出区位置。"""
import ctypes, ctypes.wintypes as wt, os, shutil, subprocess, time

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass
from PIL import ImageGrab

user32 = ctypes.windll.user32
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(PROJECT, "target", "release", "TickFlow.exe")
OUT = os.path.join(PROJECT, "verify-output")
os.makedirs(OUT, exist_ok=True)
DIR = os.path.join(os.environ["APPDATA"], "TickFlow")
for name in ("config.json", "config.json.bak", "debug.log"):
    p = os.path.join(DIR, name)
    if os.path.exists(p):
        os.remove(p)

subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
time.sleep(0.5)
proc = subprocess.Popen([EXE], cwd=os.path.dirname(EXE))
time.sleep(3.0)

user32.FindWindowW.restype = wt.HWND
tray = user32.FindWindowW("Shell_TrayWnd", None)


def tray_rect():
    r = wt.RECT()
    user32.GetWindowRect(tray, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


print("tray rect (hidden state):", tray_rect())
# 隐藏时任务栏只有底部约 2px 露在屏内（rect 下沿 2242 > 屏高 2160），把光标移到最底行唤出
user32.SetCursorPos(1900, 2159)
time.sleep(1.2)
print("tray rect (after cursor at bottom edge):", tray_rect())
img = ImageGrab.grab(all_screens=True)
vx, vy = -2160, -779
strip = img.crop((0 - vx, 2020 - vy, 3840 - vx, 2160 - vy))
strip.save(os.path.join(OUT, "tray_probe_taskbar.png"))
print("saved tray_probe_taskbar.png", strip.size)
img.save(os.path.join(OUT, "tray_probe_full.png"))
print("debug.log:")
log = os.path.join(DIR, "debug.log")
if os.path.exists(log):
    print(open(log, encoding="utf-8").read())
proc.terminate()
