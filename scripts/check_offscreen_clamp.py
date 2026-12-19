# -*- coding: utf-8 -*-
"""补充检查：配置里的位置已不可见（-9000,-9000）时，启动应夹回主屏右上角默认位置 (3070, 70)。
输出：verify-output/clamp_check.txt
"""
import ctypes, ctypes.wintypes as wt, json, os, subprocess, time

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

user32 = ctypes.windll.user32
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(PROJECT, "target", "release", "TickFlow.exe")
OUT = os.path.join(PROJECT, "verify-output")
os.makedirs(OUT, exist_ok=True)
CONFIG_DIR = os.path.join(os.environ["APPDATA"], "TickFlow")
CONFIG = os.path.join(CONFIG_DIR, "config.json")
lines = []


def log(s):
    print(s)
    lines.append(s)


def find_clock(pid, timeout=15.0):
    t0 = time.time()
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, lp):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            b = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(hwnd, b, 128)
            if b.value == "TickFlow":
                found.append(hwnd)
        return True

    while time.time() - t0 < timeout:
        found.clear()
        user32.EnumWindows(cb, 0)
        if found:
            return found[0]
        time.sleep(0.1)
    return None


def rect_of(h):
    r = wt.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
time.sleep(0.5)
os.makedirs(CONFIG_DIR, exist_ok=True)
with open(CONFIG, "w", encoding="utf-8") as f:
    json.dump({"version": 1, "position": {"x": -9000, "y": -9000}}, f)

proc = subprocess.Popen([EXE], cwd=os.path.dirname(EXE))
hwnd = find_clock(proc.pid)
time.sleep(1.0)
rect = rect_of(hwnd) if hwnd else None
log(f"invalid saved position (-9000,-9000) -> actual window rect = {rect}")
with open(CONFIG, "r", encoding="utf-8") as f:
    cfg = json.load(f)
log(f"config after launch = {json.dumps(cfg, ensure_ascii=False)}")
ok = rect == (3070, 70, 3770, 368) and cfg.get("position") == {"x": 3070, "y": 70}
log(f"clamp check: {'PASS' if ok else 'FAIL'} (期望夹回主屏右上角默认位置 3070,70 并落盘)")
proc.terminate()
with open(os.path.join(OUT, "clamp_check.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
