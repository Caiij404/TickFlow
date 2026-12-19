"""秒水位动效的一次性取证脚本。

启动时钟，在同一个整分钟内抓 4 个时间点（2s / 20s / 40s / 58s）的时钟区域截图，
拼成 2x2 对比图 verify-output/p9_water_sheet.png，并逐张保存 p9_water_XXs.png。
结束时只结束本脚本启动的进程，并清理本次运行生成的 config.json / debug.log。
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass
from PIL import Image, ImageDraw, ImageGrab

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(PROJECT, "target", "release", "TickFlow.exe")
OUT = os.path.join(PROJECT, "verify-output")
os.makedirs(OUT, exist_ok=True)
DIR = os.path.join(os.environ["APPDATA"], "TickFlow")

user32 = ctypes.windll.user32


def clock_rect():
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, lp):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(hwnd, buf, 128)
            if buf.value == "TickFlow":
                r = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                found.append((r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def grab_region(rect):
    vx = user32.GetSystemMetrics(76)
    vy = user32.GetSystemMetrics(77)
    img = ImageGrab.grab(all_screens=True)
    l, t, r, b = rect
    return img.crop((l - vx, t - vy, r - vx, b - vy))


def main():
    proc = subprocess.Popen([EXE], cwd=PROJECT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        rect = None
        for _ in range(60):
            rect = clock_rect()
            if rect:
                break
            time.sleep(0.25)
        if not rect:
            print("FAIL: 找不到可见的 TickFlow 窗口")
            return 1
        print("clock rect:", rect)

        # 等整分刚过，保证 4 张图属于同一分钟、数字一致
        while True:
            t = time.time()
            if time.localtime(t).tm_sec == 0 and (t % 1.0) < 0.15:
                break
            time.sleep(0.02)

        shots = []
        for target in (2, 20, 40, 58):
            while True:
                t = time.time()
                lt = time.localtime(t)
                if lt.tm_sec == target and (t % 1.0) >= 0.6:
                    break
                time.sleep(0.02)
            img = grab_region(rect)
            p = os.path.join(OUT, "p9_water_%02ds.png" % target)
            img.save(p)
            shots.append((target, img))
            print("saved %s at %s" % (p, time.strftime("%H:%M:%S")))

        w, h = shots[0][1].size
        sheet = Image.new("RGB", (w * 2, h * 2), (16, 16, 16))
        d = ImageDraw.Draw(sheet)
        for i, (sec, img) in enumerate(shots):
            x, y = (i % 2) * w, (i // 2) * h
            sheet.paste(img, (x, y))
            d.text((x + 8, y + 6), "t=%ds" % sec, fill=(255, 80, 80))
        sp = os.path.join(OUT, "p9_water_sheet.png")
        sheet.save(sp)
        print("saved", sp)
        return 0
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass
        # 清理本次取证运行产生的配置与日志，让下次启动回到默认状态
        for name in ("config.json", "debug.log"):
            p = os.path.join(DIR, name)
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception as e:
                    print("cleanup failed:", p, e)


if __name__ == "__main__":
    sys.exit(main())
