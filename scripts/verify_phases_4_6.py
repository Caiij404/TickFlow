# -*- coding: utf-8 -*-
"""阶段 4–6 实机验证（Windows 交互式桌面会话）。

阶段 4：托盘图标 + 托盘菜单（置顶/锁定/退出）+ 单实例 + 退出真正结束进程
阶段 5：置顶开关（关 -> 被其他窗口盖住；开 -> 浮在其他窗口之上），托盘与时钟右键菜单两个入口
阶段 6：锁定（不可移动 + 不可点击 + 鼠标事件穿透），含锁定态重启持久化、托盘解锁

做法：
  - 起一个普通 Tk "受害窗口"（victim_window.py）垫在时钟正下方，记录它收到的每一次鼠标点击。
  - 合成鼠标/键盘输入驱动真实 UI：时钟上的右键菜单用 右键 -> Enter / ↓ -> Enter 操作；
    托盘走 任务栏底边唤出 -> 溢出区箭头 -> TickFlow 图标右键 -> 点菜单项。
  - 截图存到 verify-output/p46_*.png，日志存 verify-output/p46_report.txt。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass
from PIL import ImageGrab

user32 = ctypes.windll.user32

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(PROJECT, "target", "release", "TickFlow.exe")
VICTIM_SCRIPT = os.path.join(PROJECT, "scripts", "victim_window.py")
OUT = os.path.join(PROJECT, "verify-output")
DIR = os.path.join(os.environ["APPDATA"], "TickFlow")
CONFIG = os.path.join(DIR, "config.json")
DEBUG = os.path.join(DIR, "debug.log")
VICTIM_LOG = os.path.join(OUT, "victim_clicks.log")

WINDOW_TITLE = "TickFlow"
VICTIM_TITLE = "TickFlowVictim"

VX, VY = -2160, -779

# 时钟默认位置（主屏 3840x2160 @175%，窗口 700x298 物理像素）
CLOCK_REGION = (3070, 70, 3770, 368)
CLOCK_CENTER = (3420, 219)

# 受害窗口：盖住时钟数字区域 (2600..3700, 120..770)
VICTIM_X, VICTIM_Y, VICTIM_W, VICTIM_H = 2600, 120, 1100, 650
VICTIM_SPOT = (2800, 700)  # 受害窗口上不被时钟遮挡的位置

# 托盘（坐标由 tray_probe*.py 在本机实测得到）
TASKBAR_WAKE_POINT = (1900, 2159)   # 自动隐藏任务栏露出的最底行
TRAY_CHEVRON = (3126, 2117)         # 任务栏 "^" 溢出区箭头
TRAY_ICON = (2991, 1873)            # 溢出区第一格 = TickFlow 图标
TRAY_MENU_TOPMOST = (3150, 1767)    # 托盘菜单第 1 项：窗口置顶
TRAY_MENU_LOCK = (3150, 1805)       # 托盘菜单第 2 项：锁定（不可移动 · 鼠标穿透）
TRAY_MENU_QUIT = (3150, 1852)       # 托盘菜单第 3 项：退出应用

VK_RETURN, VK_DOWN, VK_ESCAPE = 0x0D, 0x28, 0x1B
SW_MINIMIZE, SW_RESTORE = 6, 9

report = []


def log(msg):
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line)
    report.append(line)


# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def cursor_pos():
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return (pt.x, pt.y)


def root_of(hwnd):
    return user32.GetAncestor(hwnd, 2)


def window_title(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetWindowTextW(hwnd, buf, 128)
    return buf.value


user32.WindowFromPoint.restype = wt.HWND
user32.WindowFromPoint.argtypes = [POINT]


def root_title_of_point(x, y):
    """屏幕上 (x, y) 处最上层可见窗口（提升到顶层窗口后）的标题。"""
    h = user32.WindowFromPoint(POINT(int(x), int(y)))
    return window_title(root_of(h))


def get_rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def clock_windows():
    res = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, lp):
        if user32.IsWindowVisible(hwnd) and window_title(hwnd) == WINDOW_TITLE:
            res.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return res


def clock_process_count():
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq TickFlow.exe", "/FO", "CSV", "/NH"],
        capture_output=True, text=True).stdout
    return sum(1 for line in out.splitlines() if line.lower().startswith('"tickflow.exe"'))


def start_clock():
    proc = subprocess.Popen([EXE], cwd=os.path.dirname(EXE))
    t0 = time.time()
    hwnd = None
    while time.time() - t0 < 15:
        ws = clock_windows()
        if ws:
            hwnd = ws[0]
            break
        time.sleep(0.1)
    if not hwnd:
        raise RuntimeError("clock window did not appear within 15s")
    time.sleep(1.5)  # 等首帧显示 + 托盘就绪
    return proc, hwnd


def kill_clock():
    subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
    time.sleep(0.6)


def read_config():
    if not os.path.exists(CONFIG):
        return None
    with open(CONFIG, "r", encoding="utf-8") as f:
        return json.load(f)


def dlog():
    if not os.path.exists(DEBUG):
        return ""
    with open(DEBUG, "r", encoding="utf-8") as f:
        return f.read()


def log_has(sub):
    ok = sub in dlog()
    log(f"debug.log contains {sub!r}: {ok}")
    return ok


def vlines():
    if not os.path.exists(VICTIM_LOG):
        return []
    with open(VICTIM_LOG, "r", encoding="utf-8") as f:
        return [ln for ln in f.read().splitlines() if ln.strip()]


def vcount():
    return len(vlines())


def grab():
    return ImageGrab.grab(all_screens=True)


def shot_crop(name, rect, pad=0):
    img = grab()
    l, t, r, b = rect
    c = img.crop((l - VX - pad, t - VY - pad, r - VX + pad, b - VY + pad))
    c.save(os.path.join(OUT, name + ".png"))
    log(f"screenshot saved: {name}.png {c.size}")
    return c


# ----------------------------------------------------------------------------
# 合成输入
# ----------------------------------------------------------------------------

def click(x, y, button="L"):
    target = (int(x), int(y))
    for _ in range(10):
        user32.SetCursorPos(*target)
        time.sleep(0.1)
        if cursor_pos() == target:
            break
    down, up = (0x0002, 0x0004) if button == "L" else (0x0008, 0x0010)
    user32.mouse_event(down, 0, 0, 0, 0)
    time.sleep(0.06)
    user32.mouse_event(up, 0, 0, 0, 0)
    time.sleep(0.12)


def victim_click_lines(x, y, button="L", attempts=3, timeout=1.5):
    """在 (x, y) 处点击并等待受害窗口记到新点击；真实鼠标同时移动导致落空时重试。"""
    for _ in range(attempts):
        n = vcount()
        click(x, y, button=button)
        t0 = time.time()
        while time.time() - t0 < timeout:
            lines = vlines()
            if len(lines) > n:
                return lines[n:]
            time.sleep(0.1)
    return []


def dclick(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.15)
    for _ in range(2):
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.03)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.05)


def drag_synth(start, end, steps=24, step_delay=0.02):  # noqa: D401
    user32.SetCursorPos(int(start[0]), int(start[1]))
    time.sleep(0.2)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.2)
    for i in range(1, steps + 1):
        t = i / steps
        user32.SetCursorPos(int(round(start[0] + (end[0] - start[0]) * t)),
                            int(round(start[1] + (end[1] - start[1]) * t)))
        time.sleep(step_delay)
    time.sleep(0.25)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.5)


def key(vk):
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(vk, 0, 2, 0)
    time.sleep(0.1)


def esc(n=1):
    for _ in range(n):
        key(VK_ESCAPE)


def open_tray_menu(save_as=None):
    """唤出自动隐藏的任务栏 -> 打开溢出区 -> 右键 TickFlow 图标 -> 原生托盘菜单。"""
    esc(2)
    user32.SetCursorPos(*TASKBAR_WAKE_POINT)
    time.sleep(1.3)
    click(*TRAY_CHEVRON)
    time.sleep(0.9)
    click(*TRAY_ICON, button="R")
    time.sleep(0.9)
    if save_as:
        shot_crop(save_as, (2850, 1650, 3550, 2050))


# ----------------------------------------------------------------------------
# 验证流程
# ----------------------------------------------------------------------------

def main():
    os.makedirs(OUT, exist_ok=True)
    kill_clock()
    for f in (CONFIG, CONFIG + ".bak", DEBUG, VICTIM_LOG, VICTIM_LOG + ".hwnd"):
        if os.path.exists(f):
            os.remove(f)

    # 起受害窗口
    victim = subprocess.Popen([sys.executable, VICTIM_SCRIPT, VICTIM_LOG,
                               str(VICTIM_X), str(VICTIM_Y), str(VICTIM_W), str(VICTIM_H)])
    t0 = time.time()
    while time.time() - t0 < 10 and not os.path.exists(VICTIM_LOG + ".hwnd"):
        time.sleep(0.1)
    if not os.path.exists(VICTIM_LOG + ".hwnd"):
        raise RuntimeError("victim window did not start")
    time.sleep(0.6)
    victim_hwnd = int(open(VICTIM_LOG + ".hwnd", encoding="utf-8").read().strip())
    log(f"victim hwnd={victim_hwnd} rect={get_rect(victim_hwnd)}")

    proc, hwnd = start_clock()
    rect = get_rect(hwnd)
    log(f"clock hwnd={hwnd} rect={rect}")
    assert rect == CLOCK_REGION, f"时钟初始位置异常: {rect}"

    # ============ 阶段 4：单实例 / 托盘 / 退出 ============
    cfg = read_config()
    log(f"config after first launch = {json.dumps(cfg, ensure_ascii=False)}")
    assert cfg["alwaysOnTop"] is True and cfg["locked"] is False
    assert log_has("tray icon built"), "托盘未创建"

    # 4a 单实例：第二次启动立即退出，不产生第二个时钟
    proc2 = subprocess.Popen([EXE], cwd=os.path.dirname(EXE))
    try:
        proc2.wait(timeout=8)
        second_exited = True
    except subprocess.TimeoutExpired:
        second_exited = False
        proc2.kill()
    log(f"second launch exited by itself: {second_exited} (returncode={proc2.returncode})")
    time.sleep(0.8)
    n_proc = clock_process_count()
    n_win = len(clock_windows())
    log(f"TickFlow processes = {n_proc}, visible TickFlow windows = {n_win}")
    assert second_exited and n_proc == 1 and n_win == 1, "单实例失败：出现了第二个实例/窗口"
    assert log_has("second instance launched -> ignored"), "单实例回调未触发"
    assert get_rect(hwnd) == CLOCK_REGION, "第二次启动不应移动窗口"

    # ============ 阶段 5：置顶开关 ============
    click(*VICTIM_SPOT)  # 让受害窗口成为前台/激活
    time.sleep(0.4)
    hit = root_title_of_point(*CLOCK_CENTER)
    log(f"topmost ON: WindowFromPoint(clock center) -> {hit!r}")
    assert hit == WINDOW_TITLE, "置顶开启时时钟应浮在受害窗口之上"
    shot_crop("p46_topmost_on", CLOCK_REGION, 150)

    # 通过时钟右键菜单关闭置顶：右键 -> 截图菜单 -> ↓（跳过首项 设置…，选中 窗口置顶）-> Enter
    click(*CLOCK_CENTER, button="R")
    time.sleep(0.55)
    shot_crop("p46_clock_menu_topmost_on", CLOCK_REGION, 40)
    key(VK_DOWN)
    time.sleep(0.15)
    key(VK_RETURN)
    time.sleep(0.7)
    cfg = read_config()
    log(f"config after menu toggle topmost = alwaysOnTop:{cfg['alwaysOnTop']}")
    assert cfg["alwaysOnTop"] is False, "右键菜单未能关闭置顶"
    assert log_has("alwaysOnTop -> false")

    # 激活受害窗口 -> 时钟不再置顶，应被盖住
    click(*VICTIM_SPOT)
    time.sleep(0.5)
    hit = root_title_of_point(*CLOCK_CENTER)
    log(f"topmost OFF (victim in front): WindowFromPoint(clock center) -> {hit!r}")
    assert hit == VICTIM_TITLE, "关闭置顶后时钟应被受害窗口盖住"
    shot_crop("p46_topmost_off_covered", CLOCK_REGION, 150)

    # 最小化受害窗口 -> 右键时钟 -> ↓ + Enter 重新打开置顶
    user32.ShowWindow(victim_hwnd, SW_MINIMIZE)
    time.sleep(0.6)
    click(*CLOCK_CENTER, button="R")
    time.sleep(0.55)
    key(VK_DOWN)
    time.sleep(0.15)
    key(VK_RETURN)
    time.sleep(0.7)
    cfg = read_config()
    log(f"config after re-enabling topmost = alwaysOnTop:{cfg['alwaysOnTop']}")
    assert cfg["alwaysOnTop"] is True, "右键菜单未能重新开启置顶"
    assert log_has("alwaysOnTop -> true")

    user32.ShowWindow(victim_hwnd, SW_RESTORE)
    time.sleep(0.5)
    click(*VICTIM_SPOT)  # 受害窗口再次到前台
    time.sleep(0.5)
    hit = root_title_of_point(*CLOCK_CENTER)
    log(f"topmost ON again (victim in front): WindowFromPoint(clock center) -> {hit!r}")
    assert hit == WINDOW_TITLE, "重新开启置顶后时钟应仍在受害窗口之上"
    shot_crop("p46_topmost_on_again", CLOCK_REGION, 150)

    # ============ 阶段 6：锁定（不可移动 + 不可点击 + 鼠标穿透） ============
    # 6a 对照组（未锁定）：点时钟不会穿透到受害窗口
    pass_through = False
    for attempt in range(3):
        n0 = vcount()
        click(*CLOCK_CENTER)
        time.sleep(0.6)
        new0 = vlines()[n0:]
        if not new0:
            break
        log(f"  unlocked control attempt {attempt + 1}: victim logged {[ln.split(' ', 1)[1] for ln in new0]} (疑似真实鼠标挪走了光标，重试)")
        if any(f"L ({CLOCK_CENTER[0]},{CLOCK_CENTER[1]})" in ln for ln in new0):
            pass_through = True
            break
    log(f"unlocked control: victim received click at clock center = {pass_through} (期望 False)")
    assert not pass_through, "未锁定时点击不应穿透到下方窗口"

    # 6b 通过时钟右键菜单锁定：右键 -> ↓↓（跳过 设置… / 窗口置顶，选中第三项 锁定）-> Enter
    click(*CLOCK_CENTER, button="R")
    time.sleep(0.55)
    key(VK_DOWN)
    time.sleep(0.15)
    key(VK_DOWN)
    time.sleep(0.15)
    key(VK_RETURN)
    time.sleep(0.8)
    cfg = read_config()
    log(f"config after lock = locked:{cfg['locked']}")
    assert cfg["locked"] is True, "右键菜单未能开启锁定"
    assert log_has("locked -> true")
    hit = root_title_of_point(*CLOCK_CENTER)
    log(f"locked: WindowFromPoint(clock center) -> {hit!r}")
    assert hit == VICTIM_TITLE, "锁定后鼠标应穿透到受害窗口"
    shot_crop("p46_locked_state", CLOCK_REGION, 150)

    # 6c 锁定后：拖动不生效，且按下事件穿透到受害窗口
    rect0, pos0 = get_rect(hwnd), cfg["position"]
    new_lines = []
    for _ in range(2):
        n1 = vcount()
        drag_synth(CLOCK_CENTER, (3160, 369))
        time.sleep(0.5)
        new_lines = vlines()[n1:]
        if any(" L (" in ln for ln in new_lines):
            break
    rect1 = get_rect(hwnd)
    log(f"locked drag attempt: rect {rect0[:2]} -> {rect1[:2]}; cfg position={read_config()['position']}")
    log(f"  victim clicks during drag: {[ln.split(' ', 1)[1] for ln in new_lines]}")
    assert rect1 == rect0 and read_config()["position"] == pos0, "锁定后窗口不应能被拖动/移动"
    assert any(" L (" in ln for ln in new_lines), "锁定后按下事件应穿透到受害窗口"

    # 6d 锁定后：双击穿透
    lines2 = []
    for _ in range(2):
        n2 = vcount()
        dclick(*CLOCK_CENTER)
        time.sleep(0.6)
        lines2 = vlines()[n2:]
        if sum(1 for ln in lines2 if " D (" in ln or " L (" in ln) >= 2:
            break
    log(f"locked double-click: victim clicks: {[ln.split(' ', 1)[1] for ln in lines2]}")
    assert sum(1 for ln in lines2 if " D (" in ln or " L (" in ln) >= 2, "锁定后双击应穿透到受害窗口"

    # 6e 锁定后：右键穿透，时钟不弹菜单
    lines3 = victim_click_lines(*CLOCK_CENTER, button="R")
    log(f"locked right-click: victim clicks: {[ln.split(' ', 1)[1] for ln in lines3]}")
    assert any(" R (" in ln for ln in lines3), "锁定后右键应穿透到受害窗口"
    shot_crop("p46_locked_rightclick", CLOCK_REGION, 150)

    # 6f 锁定持久化：重启后仍是锁定 + 穿透
    kill_clock()
    proc, hwnd = start_clock()
    cfg = read_config()
    log(f"after restart: config locked={cfg['locked']} alwaysOnTop={cfg['alwaysOnTop']} "
        f"position={cfg['position']} rect={get_rect(hwnd)}")
    assert cfg["locked"] is True and cfg["alwaysOnTop"] is True
    assert get_rect(hwnd) == CLOCK_REGION
    hit = root_title_of_point(*CLOCK_CENTER)
    log(f"locked after restart: WindowFromPoint(clock center) -> {hit!r}")
    assert hit == VICTIM_TITLE, "重启后锁定（穿透）未保持"
    lines4 = victim_click_lines(*CLOCK_CENTER, button="L")
    log(f"locked after restart: click -> victim clicks: {[ln.split(' ', 1)[1] for ln in lines4]}")
    assert any(" L (" in ln for ln in lines4), "重启后锁定态点击应穿透"
    shot_crop("p46_locked_after_restart", CLOCK_REGION, 150)

    # 6g 托盘菜单（锁定态逃生口）：解锁
    open_tray_menu("p46_tray_menu_locked")
    click(*TRAY_MENU_LOCK)
    time.sleep(0.9)
    cfg = read_config()
    log(f"after tray unlock: locked={cfg['locked']}")
    assert cfg["locked"] is False, "托盘菜单未能解锁"
    assert log_has("locked -> false")
    hit = root_title_of_point(*CLOCK_CENTER)
    log(f"after tray unlock: WindowFromPoint(clock center) -> {hit!r}")
    assert hit == WINDOW_TITLE, "解锁后时钟应恢复可点击（置顶在最上）"

    # 6h 托盘菜单切换置顶：关 -> 开
    open_tray_menu()
    click(*TRAY_MENU_TOPMOST)
    time.sleep(0.9)
    cfg = read_config()
    log(f"after tray toggle topmost #1: alwaysOnTop={cfg['alwaysOnTop']}")
    assert cfg["alwaysOnTop"] is False, "托盘菜单未能关闭置顶"
    open_tray_menu()
    click(*TRAY_MENU_TOPMOST)
    time.sleep(0.9)
    cfg = read_config()
    log(f"after tray toggle topmost #2: alwaysOnTop={cfg['alwaysOnTop']}")
    assert cfg["alwaysOnTop"] is True, "托盘菜单未能重新开启置顶"

    # ============ 阶段 4 收尾：托盘「退出应用」真正结束进程 ============
    open_tray_menu("p46_tray_menu_final")
    click(*TRAY_MENU_QUIT)
    t0 = time.time()
    while time.time() - t0 < 6 and proc.poll() is None:
        time.sleep(0.1)
    exited = proc.poll() is not None
    time.sleep(1.0)
    n_proc = clock_process_count()
    n_win = len(clock_windows())
    log(f"after tray quit: exited={exited} returncode={proc.returncode} processes={n_proc} windows={n_win}")
    assert exited and n_proc == 0 and n_win == 0, "托盘退出未真正结束进程"
    assert log_has("quit requested from tray menu")

    # 退出后托盘溢出区里 TickFlow 图标应消失：唤出任务栏截图留证
    esc(1)
    user32.SetCursorPos(*TASKBAR_WAKE_POINT)
    time.sleep(1.3)
    click(*TRAY_CHEVRON)
    time.sleep(0.9)
    shot_crop("p46_tray_after_quit", (2900, 1800, 3330, 2040))
    esc(2)

    log("ALL PHASES 4-6 CHECKS PASSED")
    victim.terminate()
    with open(os.path.join(OUT, "p46_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(report))


if __name__ == "__main__":
    code = 0
    try:
        main()
    except Exception as e:
        log(f"FAILED: {e!r}")
        code = 1
        with open(os.path.join(OUT, "p46_report.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(report))
    finally:
        subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
        subprocess.run(["taskkill", "/F", "/FI", "WINDOWTITLE eq TickFlowVictim*"], capture_output=True)
    sys.exit(code)
