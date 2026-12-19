# -*- coding: utf-8 -*-
"""阶段 7–8 实机验证（Windows 交互式桌面会话）。

阶段 7：全局快捷键
  - 默认 6 个热键启动注册成功（Ctrl+Alt+S 打开设置 / T 切置顶 / L 切锁定 / Q 退出 / D 倒计时 / R 取消）
  - 合成 Ctrl+Alt+T / Ctrl+Alt+L / Ctrl+Alt+S 真实触发对应动作（配置 + 窗口层级 + 鼠标穿透）
  - 设置页录制新键：录制期间本应用热键暂停（按旧键不触发动作，而是被页面当作输入捕获）
  - 应用内重复键 -> 报错并保留原键；被其它程序占用的键（辅助进程 RegisterHotKey 占位）-> 报错并保留原键
  - 清除快捷键 -> 配置为空且该热键不再触发；恢复默认 -> 6 项恢复默认并重新注册
  - 录制中直接关窗 -> Destroyed 兜底重新注册，热键不失效
  - 自定义热键重启后持久化（Ctrl+Alt+K 生效，旧 Ctrl+Alt+T 失效）
  - Ctrl+Alt+Q 退出进程
阶段 8：独立设置窗口
  - 托盘右键菜单「设置…」/ 托盘左键单击 / 时钟右键菜单「设置…」/ Ctrl+Alt+S 四种入口都能打开
  - 独立普通窗口：有系统标题栏与关闭按钮、非置顶、不透明；同一时刻只存在一个（重复打开=聚焦已有）
  - 设置页开关：置顶 / 锁定 立即生效并写 config.json，时钟菜单/托盘/设置页状态互相同步
  - 关闭设置窗口不会退出时钟；设置页「退出应用」按钮真正结束进程
  - 设置窗口内容截图留证

截图 -> verify-output/p78_*.png，日志 -> verify-output/p78_report.txt
"""
import ctypes
import ctypes.wintypes as wt
import faulthandler
import json
import os
import subprocess
import sys
import time
from datetime import datetime

faulthandler.enable()

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_phases_4_6 as v46  # noqa: E402

user32 = ctypes.windll.user32
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT
OUT = v46.OUT
HOLD_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hold_hotkey.py")

SETTINGS_TITLE = "TickFlow 设置"
FLYOUT_TITLE = "系统托盘溢出窗口。"
WM_CLOSE = 0x0010

# 设置窗口内各控件在截图（crop，原点 = 窗口左上角 - (20,20)）中的坐标（本机 175% 缩放下实测）
ROW_Y = {1: 496, 2: 591, 3: 686, 4: 782}   # 1=打开设置 2=切换置顶 3=切换锁定 4=退出应用
KEY_X, CLEAR_X = 694, 900
SW_TOPMOST = (902, 1028)
SW_LOCK = (902, 1149)
RESET_POS = (896, 303)
QUIT_POS = (150, 1297)
CLOSE_X_POS = (975, 48)

VK_RETURN, VK_DOWN, VK_ESCAPE = 0x0D, 0x28, 0x1B
VK_LCONTROL, VK_LMENU = 0xA2, 0xA4
VK = {"S": 0x53, "T": 0x54, "L": 0x4C, "Q": 0x51, "K": 0x4B, "J": 0x4A}

CLOCK_PID = None
victim_hwnd = None
holder_proc = None
report = []
REPORT_FILE = os.path.join(OUT, "p78_report.txt")


def log(msg):
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    report.append(line)
    try:
        with open(REPORT_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def check(cond, msg):
    log(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        raise AssertionError(msg)


# ----------------------------------------------------------------------------
# 配置 / 日志小工具
# ----------------------------------------------------------------------------

def cfg():
    return v46.read_config()


def topmost():
    return cfg()["alwaysOnTop"]


def locked():
    return cfg()["locked"]


def sc(name):
    return cfg()["shortcuts"][name]


def log_has(sub, expect=True, desc=None):
    ok = sub in v46.dlog()
    if desc is None:
        desc = f"debug.log {'包含' if expect else '不包含'} {sub!r}"
    check(ok == expect, desc)


def wait_for(pred, timeout=2.0, step=0.1):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(step)
    return pred()


def start_clock():
    """启动时钟（子进程不继承本脚本的 stdout/stderr 管道，避免脚本异常退出后管道被孤儿进程持有）。"""
    proc = subprocess.Popen([v46.EXE], cwd=os.path.dirname(v46.EXE),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    hwnd = None
    while time.time() - t0 < 15:
        ws = v46.clock_windows()
        if ws:
            hwnd = ws[0]
            break
        time.sleep(0.1)
    if not hwnd:
        raise RuntimeError("clock window did not appear within 15s")
    time.sleep(1.5)  # 等首帧显示 + 托盘就绪
    return proc, hwnd


# ----------------------------------------------------------------------------
# 窗口枚举
# ----------------------------------------------------------------------------

def windows_where(pred):
    res = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, lp):
        if user32.IsWindowVisible(hwnd) and pred(hwnd):
            res.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return res


def class_of(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def pid_of(hwnd):
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def settings_windows():
    return windows_where(lambda h: v46.window_title(h) == SETTINGS_TITLE)


def menu_windows():
    return windows_where(lambda h: class_of(h) == "#32768" and pid_of(h) == CLOCK_PID)


def flyout_open():
    return bool(windows_where(lambda h: v46.window_title(h) == FLYOUT_TITLE))


def ensure_fg(hwnd, attempts=4):
    for _ in range(attempts):
        if user32.GetForegroundWindow() == hwnd:
            return True
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.35)
    return user32.GetForegroundWindow() == hwnd


def bring_victim_front(attempts=4):
    """把受害窗口切实激活到前台（真实鼠标同时活动时合成点击可能落空，故校验并重试）。"""
    for _ in range(attempts):
        if user32.GetForegroundWindow() == victim_hwnd:
            return True
        v46.click(*v46.VICTIM_SPOT)
        time.sleep(0.45)
        if user32.GetForegroundWindow() == victim_hwnd:
            return True
        user32.SetForegroundWindow(victim_hwnd)
        time.sleep(0.4)
        if user32.GetForegroundWindow() == victim_hwnd:
            return True
        log("  retry bring victim window to front")
    return user32.GetForegroundWindow() == victim_hwnd


def clock_hit(expect, desc, attempts=3):
    """把受害窗口带到前台后，检查时钟中心处最上层窗口标题；真实桌面干扰时重试。"""
    for attempt in range(attempts):
        bring_victim_front()
        time.sleep(0.25)
        hit = v46.root_title_of_point(*v46.CLOCK_CENTER)
        if hit == expect:
            return True
        log(f"  clock_hit retry {attempt + 1}: got {hit!r}, expect {expect!r} [{desc}]")
        time.sleep(0.45)
    bring_victim_front()
    time.sleep(0.25)
    hit = v46.root_title_of_point(*v46.CLOCK_CENTER)
    log(f"  clock_hit final: got {hit!r}, expect {expect!r} [{desc}]")
    return hit == expect


# ----------------------------------------------------------------------------
# 合成输入
# ----------------------------------------------------------------------------

def scan_code(vk):
    """硬件扫描码：keybd_event 不带扫描码时，WebView2（Chromium）拿到的 e.code 不是 KeyK 这类值。"""
    return user32.MapVirtualKeyW(vk, 0)


def hotkey(key_char, ctrl=True, alt=True, shift=False):
    """按下 Ctrl+Alt+<key>（左修饰键 + 字母键，带扫描码），然后逆序抬起。"""
    mods = []
    if ctrl:
        mods.append(VK_LCONTROL)
    if alt:
        mods.append(VK_LMENU)
    if shift:
        mods.append(0xA0)
    vk = VK[key_char]
    for m in mods:
        user32.keybd_event(m, scan_code(m), 0, 0)
        time.sleep(0.04)
    time.sleep(0.06)
    user32.keybd_event(vk, scan_code(vk), 0, 0)
    time.sleep(0.06)
    user32.keybd_event(vk, scan_code(vk), 2, 0)
    time.sleep(0.04)
    for m in reversed(mods):
        user32.keybd_event(m, scan_code(m), 2, 0)
        time.sleep(0.04)
    time.sleep(0.35)


def hotkey_until(key_char, pred, attempts=4, timeout=1.8, desc=""):
    for attempt in range(attempts):
        hotkey(key_char)
        if wait_for(pred, timeout):
            return True
        log(f"  retry hotkey Ctrl+Alt+{key_char} {desc}")
    return pred()


def click_until(x, y, pred, attempts=4, timeout=1.6, desc=""):
    for attempt in range(attempts):
        v46.click(x, y)
        if wait_for(pred, timeout):
            return True
        log(f"  retry click ({x},{y}) {desc}")
    return pred()


# ----------------------------------------------------------------------------
# 托盘
# ----------------------------------------------------------------------------

def show_flyout(attempts=4):
    for attempt in range(attempts):
        user32.SetCursorPos(*v46.TASKBAR_WAKE_POINT)
        time.sleep(1.2)
        v46.click(*v46.TRAY_CHEVRON)
        time.sleep(0.9)
        if flyout_open():
            return True
        log(f"  tray flyout not open, retry {attempt + 1}")
    return False


def tray_menu_open(attempts=3):
    for _ in range(attempts):
        if not show_flyout():
            continue
        v46.click(*v46.TRAY_ICON, button="R")
        if wait_for(lambda: bool(menu_windows()), 3.0):
            time.sleep(0.35)
            return True
        v46.esc(2)
        time.sleep(0.3)
    return False


def tray_menu_invoke(index, shot_name=None, settle=0.5):
    """打开托盘原生菜单，用键盘 ↓×index + Enter 执行第 index 个动作项
    （index: 1=设置… 2=窗口置顶 3=锁定 4=退出应用；分隔线不参与键盘导航）。"""
    for attempt in range(3):
        if not tray_menu_open():
            log(f"  tray menu not opened, retry {attempt + 1}")
            continue
        if shot_name:
            v46.shot_crop(shot_name, (2800, 1560, 3600, 2060))
        for _ in range(index):
            v46.key(VK_DOWN)
            time.sleep(0.12)
        time.sleep(0.1)
        v46.key(VK_RETURN)
        time.sleep(settle)
        if not menu_windows():
            return True
        v46.esc(1)
        time.sleep(0.3)
    return False


# ----------------------------------------------------------------------------
# 设置窗口
# ----------------------------------------------------------------------------

def wait_settings_window(timeout=6.0, render_wait=1.6):
    if not wait_for(lambda: bool(settings_windows()), timeout):
        return None
    h = settings_windows()[0]
    time.sleep(render_wait)  # 等 WebView2 渲染完 + 前端 refresh 完成
    return h


def open_settings_expect_open(desc):
    """等设置窗口出现（不主动触发，仅用于热键/菜单/托盘点击之后）。"""
    h = wait_settings_window()
    check(h is not None, f"{desc} -> 设置窗口已打开")
    return h


def open_settings_via_settings_hotkey():
    hotkey_until("S", lambda: bool(settings_windows()), desc="open settings")
    return wait_settings_window()


def spt(rect, cx, cy):
    """设置窗口截图 crop 坐标 -> 物理屏幕坐标。"""
    return (rect[0] - 20 + cx, rect[1] - 20 + cy)


def shot_settings(name, rect, pad=20):
    return v46.shot_crop(name, rect, pad)


def screenshot_switch_state(img, rect, row):
    """根据设置窗口截图里开关轨道的蓝色/灰色像素判断开关状态。"""
    y0, y1 = (1008, 1049) if row == 0 else (1128, 1170)
    blue = gray = 0
    for cy in range(y0, y1):
        for cx in range(864, 941):
            c = img.getpixel((rect[0] - 20 + cx - v46.VX, rect[1] - 20 + cy - v46.VY))
            if abs(c[0] - 77) <= 12 and abs(c[1] - 163) <= 12 and abs(c[2] - 255) <= 12:
                blue += 1
            elif abs(c[0] - 58) <= 8 and abs(c[1] - 63) <= 8 and abs(c[2] - 74) <= 8:
                gray += 1
    return ("on" if blue > 200 else ("off" if gray > 200 else "unknown")), blue, gray


def find_key_btn_center(srect, row):
    """按截图像素定位某一行组合键按钮的中心（行内出现「注册失败」标记时布局会整体左移）。"""
    yc = ROW_Y[row]
    for attempt in range(3):
        sws = settings_windows()
        if sws:
            ensure_fg(sws[0])
            time.sleep(0.25)
        img = v46.grab()
        xs = []
        for cy in range(yc - 22, yc + 23, 2):
            for cx in range(140, 1000, 2):
                c = img.getpixel((srect[0] - 20 + cx - v46.VX, srect[1] - 20 + cy - v46.VY))
                if c == (36, 39, 46):
                    xs.append(cx)
        if xs:
            return ((min(xs) + max(xs)) // 2, yc)
    return (KEY_X, yc)


def screenshot_row_state(img, srect, row):
    """某一行右侧区域是否存在红色「注册失败（被占用）」标记文字。"""
    yc = ROW_Y[row]
    red = 0
    for cy in range(yc - 30, yc + 31):
        for cx in range(300, 1000):
            c = img.getpixel((srect[0] - 20 + cx - v46.VX, srect[1] - 20 + cy - v46.VY))
            if c[0] >= 170 and c[1] <= 150 and c[2] <= 150 and c[0] - c[1] >= 50:
                red += 1
    return red


def read_switch(srect, row, settle=0.9, attempts=3):
    """把设置窗口带到前台后截屏读取开关状态（防止被其它窗口遮挡导致误读）。"""
    for _ in range(attempts):
        time.sleep(settle)
        sws = settings_windows()
        if sws:
            ensure_fg(sws[0])
            time.sleep(0.3)
            img = v46.grab()
            st, b, g = screenshot_switch_state(img, srect, row)
            if st != "unknown":
                return st, b, g
        settle = 0.6
    return "unknown", 0, 0


def screenshot_msg_state(img, rect):
    """快捷键区底部提示文字（scMsg）的颜色：红色=报错，绿色=成功。"""
    red = green = 0
    for cy in range(812, 900):
        for cx in range(95, 1000):
            c = img.getpixel((rect[0] - 20 + cx - v46.VX, rect[1] - 20 + cy - v46.VY))
            if c[0] >= 170 and c[1] <= 150 and c[2] <= 150 and c[0] - c[1] >= 50:
                red += 1
            elif c[1] >= 150 and c[0] <= 140 and c[2] >= 90 and c[1] - c[0] >= 40:
                green += 1
    return red, green


REC_START = "shortcut recording started: global shortcuts paused"


def start_recording(rect, row, attempts=3):
    """点击第 row 行组合键按钮，等待 Rust 侧确实进入录制（全局热键已暂停）。"""
    for attempt in range(attempts):
        before = v46.dlog().count(REC_START)
        ensure_fg(settings_windows()[0])
        kx, ky = find_key_btn_center(rect, row)
        v46.click(*spt(rect, kx, ky))
        if wait_for(lambda: v46.dlog().count(REC_START) > before, 2.5):
            time.sleep(0.15)
            if user32.GetForegroundWindow() == settings_windows()[0]:
                return True
        # 可能点击其实已进入录制（对同一按钮再点不会重复写日志）
        text = v46.dlog()
        if text.count(REC_START) > text.count("shortcut recording ended"):
            log("  已处于录制中 -> 直接使用当前录制状态")
            return True
        log(f"  retry start recording row {row}")
    return False


def record_combo(rect, row, key_char, desc=""):
    """点击第 row 行组合键按钮 -> 等录制暂停 -> 按 Ctrl+Alt+<key> -> 等保存/恢复注册。"""
    check(start_recording(rect, row), f"点击快捷键按钮开始录制（{desc or key_char}）")
    hotkey(key_char)
    time.sleep(1.4)


def close_settings_x(rect):
    ensure_fg(settings_windows()[0])
    v46.click(*spt(rect, *CLOSE_X_POS))


# ----------------------------------------------------------------------------
# 验证流程
# ----------------------------------------------------------------------------

def main():
    global CLOCK_PID, victim_hwnd, holder_proc
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(REPORT_FILE):
        os.remove(REPORT_FILE)
    v46.kill_clock()
    for f in (v46.CONFIG, v46.CONFIG + ".bak", v46.DEBUG, v46.VICTIM_LOG, v46.VICTIM_LOG + ".hwnd"):
        if os.path.exists(f):
            os.remove(f)

    # 受害窗口：垫在时钟下方，用于验证置顶层级 & 锁定穿透
    victim = subprocess.Popen([sys.executable, v46.VICTIM_SCRIPT, v46.VICTIM_LOG,
                               str(v46.VICTIM_X), str(v46.VICTIM_Y), str(v46.VICTIM_W), str(v46.VICTIM_H)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_for(lambda: os.path.exists(v46.VICTIM_LOG + ".hwnd"), 10)
    if not os.path.exists(v46.VICTIM_LOG + ".hwnd"):
        raise RuntimeError("victim window did not start")
    time.sleep(0.6)
    victim_hwnd = int(open(v46.VICTIM_LOG + ".hwnd", encoding="utf-8").read().strip())
    log(f"victim hwnd={victim_hwnd} rect={v46.get_rect(victim_hwnd)}")

    proc, hwnd = start_clock()
    CLOCK_PID = proc.pid
    rect_clock = v46.get_rect(hwnd)
    log(f"clock pid={proc.pid} hwnd={hwnd} rect={rect_clock}")
    check(rect_clock == v46.CLOCK_REGION, f"时钟初始位置正确 {rect_clock}")

    # =====================================================================
    # 阶段 7-A：默认全局快捷键启动注册 + Ctrl+Alt+T / Ctrl+Alt+L / Ctrl+Alt+S
    # =====================================================================
    log("==== 阶段 7-A：默认全局快捷键 ====")
    defaults = {"openSettings": "Ctrl+Alt+S", "toggleTopmost": "Ctrl+Alt+T",
                "toggleLock": "Ctrl+Alt+L", "quit": "Ctrl+Alt+Q",
                "toggleCountdown": "Ctrl+Alt+D", "cancelCountdown": "Ctrl+Alt+R"}
    check(cfg()["shortcuts"] == defaults, f"默认快捷键配置正确 {cfg()['shortcuts']}")
    log_has("shortcuts registered: 6 ok, 0 failed")

    # Ctrl+Alt+T 切置顶：开 -> 关 -> 开
    ok = hotkey_until("T", lambda: topmost() is False, desc="topmost off")
    check(ok, "Ctrl+Alt+T 关闭置顶（config alwaysOnTop=false）")
    log_has("global shortcut pressed: toggleTopmost")
    log_has("alwaysOnTop -> false")
    check(clock_hit(v46.VICTIM_TITLE, "关闭置顶后时钟被受害窗口盖住"), "关闭置顶后时钟被受害窗口盖住")
    v46.shot_crop("p78_topmost_off_via_hotkey", v46.CLOCK_REGION, 150)

    ok = hotkey_until("T", lambda: topmost() is True, desc="topmost on")
    check(ok, "Ctrl+Alt+T 再次开启置顶（config alwaysOnTop=true）")
    check(clock_hit(v46.WINDOW_TITLE, "重新置顶后时钟浮在受害窗口之上"), "重新置顶后时钟浮在受害窗口之上")

    # Ctrl+Alt+L 切锁定：开 -> 穿透 -> 关
    ok = hotkey_until("L", lambda: locked() is True, desc="lock on")
    check(ok, "Ctrl+Alt+L 开启锁定（config locked=true）")
    log_has("global shortcut pressed: toggleLock")
    log_has("locked -> true")
    check(clock_hit(v46.VICTIM_TITLE, "锁定后时钟鼠标穿透到受害窗口"), "锁定后时钟鼠标穿透到受害窗口")
    lines = v46.victim_click_lines(*v46.CLOCK_CENTER, button="L")
    check(any(" L (" in ln for ln in lines), f"锁定后点击穿透到受害窗口 {[ln.split(' ', 1)[1] for ln in lines]}")
    v46.shot_crop("p78_locked_via_hotkey", v46.CLOCK_REGION, 150)

    ok = hotkey_until("L", lambda: locked() is False, desc="lock off")
    check(ok, "Ctrl+Alt+L 再次解锁（config locked=false）")
    check(clock_hit(v46.WINDOW_TITLE, "解锁后时钟恢复在最上层可点击"), "解锁后时钟恢复在最上层可点击")

    # Ctrl+Alt+S 打开设置窗口
    hotkey_until("S", lambda: bool(settings_windows()), desc="open settings")
    sh = wait_settings_window()
    check(sh is not None, "Ctrl+Alt+S 打开设置窗口")
    log_has("global shortcut pressed: openSettings")
    log_has("settings window created")
    srect = v46.get_rect(sh)
    log(f"settings hwnd={sh} rect={srect} size={srect[2] - srect[0]}x{srect[3] - srect[1]}")
    style = user32.GetWindowLongW(sh, -16)
    exstyle = user32.GetWindowLongW(sh, -20)
    check(bool(style & 0x00C00000), "设置窗口有系统标题栏（WS_CAPTION）")
    check(not bool(exstyle & 0x00000008), "设置窗口不是置顶窗口（无 WS_EX_TOPMOST）")
    check(v46.window_title(sh) == SETTINGS_TITLE, f"设置窗口标题 = {SETTINGS_TITLE!r}")
    ok_fg = wait_for(lambda: v46.root_title_of_point((srect[0] + srect[2]) // 2, (srect[1] + srect[3]) // 2) == SETTINGS_TITLE, 3.0)
    hit = v46.root_title_of_point((srect[0] + srect[2]) // 2, (srect[1] + srect[3]) // 2)
    check(ok_fg, f"设置窗口已置于前台可见（WindowFromPoint -> {hit!r}）")
    fg = user32.GetForegroundWindow()
    log(f"  foreground hwnd={fg} title={v46.window_title(fg)!r}")
    img = v46.grab()
    st0, b0, g0 = screenshot_switch_state(img, srect, 0)
    st1, b1, g1 = screenshot_switch_state(img, srect, 1)
    log(f"  截图像素检测: 置顶开关={st0} (blue={b0},gray={g0}); 锁定开关={st1} (blue={b1},gray={g1})")
    check(st0 == "on" and st1 == "off", "设置页开关初始状态正确（置顶=开 蓝色 / 锁定=关 灰色）")
    v46.shot_crop("p78_settings_open", srect, 20)

    # 重复触发 Ctrl+Alt+S：只聚焦已有窗口，不新建第二个
    hotkey("S")
    time.sleep(1.2)
    check(len(settings_windows()) == 1 and settings_windows()[0] == sh, "再次 Ctrl+Alt+S 不新建第二个设置窗口")
    log_has("settings window already exists -> show + focus")

    # =====================================================================
    # 阶段 8-B：设置页开关（置顶 / 锁定）
    # =====================================================================
    log("==== 阶段 8-B：设置页置顶 / 锁定开关 ====")
    ensure_fg(sh)
    ok = click_until(*spt(srect, *SW_TOPMOST), lambda: topmost() is False, desc="settings switch topmost off")
    check(ok, "设置页「窗口置顶」开关 -> 关闭")
    log_has("settings: set alwaysOnTop -> false")
    check(clock_hit(v46.VICTIM_TITLE, "设置页关置顶后时钟被受害窗口盖住"), "设置页关置顶后时钟被受害窗口盖住")
    img = v46.grab()
    st, _, _ = screenshot_switch_state(img, srect, 0)
    check(st == "off", "设置页置顶开关显示为关闭（截图像素=灰色）")
    v46.shot_crop("p78_settings_topmost_off", srect, 20)

    ensure_fg(sh)
    ok = click_until(*spt(srect, *SW_TOPMOST), lambda: topmost() is True, desc="settings switch topmost on")
    check(ok, "设置页「窗口置顶」开关 -> 重新开启")
    log_has("settings: set alwaysOnTop -> true")
    check(clock_hit(v46.WINDOW_TITLE, "设置页开置顶后时钟浮在受害窗口之上"), "设置页开置顶后时钟浮在受害窗口之上")

    ensure_fg(sh)
    ok = click_until(*spt(srect, *SW_LOCK), lambda: locked() is True, desc="settings switch lock on")
    check(ok, "设置页「锁定」开关 -> 开启")
    log_has("settings: set locked -> true")
    check(clock_hit(v46.VICTIM_TITLE, "设置页锁定时钟鼠标穿透"), "设置页锁定时钟鼠标穿透")
    lines = v46.victim_click_lines(*v46.CLOCK_CENTER, button="L")
    check(any(" L (" in ln for ln in lines), "设置页锁定后点击穿透到受害窗口")
    img = v46.grab()
    st, _, _ = screenshot_switch_state(img, srect, 1)
    check(st == "on", "设置页锁定开关显示为开启（截图像素=蓝色）")
    v46.shot_crop("p78_settings_lock_on", srect, 20)

    ensure_fg(sh)
    ok = click_until(*spt(srect, *SW_LOCK), lambda: locked() is False, desc="settings switch lock off")
    check(ok, "设置页「锁定」开关 -> 关闭")
    log_has("settings: set locked -> false")
    check(clock_hit(v46.WINDOW_TITLE, "设置页解锁后时钟恢复可点击"), "设置页解锁后时钟恢复可点击")

    # =====================================================================
    # 阶段 7-C：录制新快捷键 Ctrl+Alt+K（替换「切换窗口置顶」）
    # =====================================================================
    log("==== 阶段 7-C：录制新快捷键 ====")
    record_combo(srect, 2, "K", desc="record toggleTopmost = Ctrl+Alt+K")
    log_has("shortcut recording started: global shortcuts paused")
    log_has('shortcut changed during recording: toggleTopmost = "Ctrl+Alt+K"')
    log_has("shortcut recording ended: global shortcuts re-registered")
    check(sc("toggleTopmost") == "Ctrl+Alt+K", f"配置已写入新快捷键 toggleTopmost={sc('toggleTopmost')!r}")
    img = v46.grab()
    red, green = screenshot_msg_state(img, srect)
    log(f"  提示文字像素: red={red} green={green}")
    check(green > 30, "设置页显示成功提示（绿色文字）")
    v46.shot_crop("p78_shortcut_recorded", srect, 20)

    # 旧键 Ctrl+Alt+T 已失效：按下不改变状态
    before = topmost()
    hotkey("T")
    time.sleep(1.0)
    check(topmost() == before, f"旧快捷键 Ctrl+Alt+T 已失效（alwaysOnTop 保持 {before}）")

    # 新键 Ctrl+Alt+K 生效：开->关->开
    ok = hotkey_until("K", lambda: topmost() is False, desc="new hotkey off")
    check(ok, "新快捷键 Ctrl+Alt+K 关闭置顶")
    log_has("alwaysOnTop -> false")
    ok = hotkey_until("K", lambda: topmost() is True, desc="new hotkey on")
    check(ok, "新快捷键 Ctrl+Alt+K 再次开启置顶")

    # =====================================================================
    # 阶段 7-D：录制时热键暂停 + 应用内重复键报错并保留原键
    # =====================================================================
    log("==== 阶段 7-D：录制暂停 + 应用内重复键 ====")
    n_ended_before = v46.dlog().count("shortcut recording ended")
    n_focus_before = v46.dlog().count("settings window already exists -> show + focus")
    check(start_recording(srect, 3), "点击「切换锁定」快捷键按钮开始录制")
    fg = user32.GetForegroundWindow()
    log(f"  录制中 foreground={v46.window_title(fg)!r}")
    # 录制期间全局热键已暂停：按已分配给「打开设置」的 Ctrl+Alt+S，
    # 不应触发打开/聚焦设置的动作，而是作为输入被设置页捕获 -> 与其它动作重复 -> 报错并保留原键。
    hotkey("S")
    time.sleep(1.4)
    n_focus_after = v46.dlog().count("settings window already exists -> show + focus")
    log(f"  录制中按 Ctrl+Alt+S: 'already exists' 日志计数 {n_focus_before} -> {n_focus_after}")
    check(n_focus_after == n_focus_before, "录制期间全局热键暂停：按 Ctrl+Alt+S 未触发打开设置动作")
    check(sc("toggleLock") == "Ctrl+Alt+L", f"应用内重复键被拒绝，原快捷键保留 toggleLock={sc('toggleLock')!r}")
    check(sc("toggleTopmost") == "Ctrl+Alt+K" and topmost() is True, "冲突后其余快捷键与置顶状态不变")
    check(v46.dlog().count("shortcut recording ended") == n_ended_before + 1, "报错后录制结束并恢复注册（shortcut recording ended）")
    img = v46.grab()
    red, green = screenshot_msg_state(img, srect)
    log(f"  冲突提示文字像素: red={red} green={green}")
    check(red > 30, "设置页显示冲突报错提示（红色文字）")
    v46.shot_crop("p78_duplicate_conflict", srect, 20)

    # =====================================================================
    # 阶段 7-E：被其它程序占用（系统级冲突）
    #   ① 默认键在启动时被占用 -> 应用照常运行、其它热键正常、设置页该行标红「注册失败（被占用）」
    #   ② 按被占用的组合键 -> 系统把按键交给占用方，设置页收不到（保持等待，不报错不崩溃），Esc 可取消
    #   ③ 被占用状态下「恢复默认」-> 提示里列出注册失败的项（红色）
    #   ④ 用户改键（Ctrl+Alt+K）-> 注册成功，标红消失，新热键生效
    # =====================================================================
    log("==== 阶段 7-E：被其它程序占用（系统级冲突） ====")
    ensure_fg(sh)
    ok = click_until(*spt(srect, *RESET_POS), lambda: cfg()["shortcuts"] == defaults, desc="reset before occupied test")
    check(ok, "先恢复默认快捷键（为占用测试准备）")
    time.sleep(1.0)

    # 先结束时钟释放它自己持有的 Ctrl+Alt+T，再由辅助进程占用，然后重启时钟
    v46.kill_clock()
    holder = subprocess.Popen([sys.executable, HOLD_SCRIPT, str(VK["T"]), "3"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    holder_proc = holder
    line = holder.stdout.readline().strip()
    log(f"  hold_hotkey(Ctrl+Alt+T) -> {line!r}")
    check(line == "REGISTERED=1", "辅助进程成功占用默认键 Ctrl+Alt+T")
    proc, hwnd = start_clock()
    CLOCK_PID = proc.pid
    log(f"  restarted clock under occupied default key: pid={proc.pid} hwnd={hwnd}")
    check(proc.poll() is None and len(v46.clock_windows()) == 1, "默认热键被占用时应用照常启动运行（不崩溃）")
    log_has('shortcut register failed (toggleTopmost = "Ctrl+Alt+T")')
    log_has("shortcuts registered: 5 ok, 1 failed")
    check(cfg()["shortcuts"] == defaults, "启动时被占用的热键不改变配置（仍为默认值）")
    check(wait_for(lambda: topmost() is True, 1.0) and locked() is False, "启动状态：置顶开 / 锁定关")

    # 其它 3 个热键仍正常：Ctrl+Alt+L 锁定/解锁（锁定态穿透）
    ok = hotkey_until("L", lambda: locked() is True, desc="occupied-case lock on")
    check(ok, "被占用时其它快捷键仍生效：Ctrl+Alt+L 锁定")
    check(clock_hit(v46.VICTIM_TITLE, "占用场景锁定时钟仍鼠标穿透"), "占用场景下锁定时钟仍鼠标穿透")
    ok = hotkey_until("L", lambda: locked() is False, desc="occupied-case lock off")
    check(ok, "Ctrl+Alt+L 解锁")

    # 设置页：Ctrl+Alt+S 打开 -> 「切换窗口置顶」行标红
    hotkey("S")
    sh = open_settings_expect_open("占用场景 Ctrl+Alt+S 打开设置")
    srect = v46.get_rect(sh)
    red2 = screenshot_row_state(v46.grab(), srect, 2)
    log(f"  设置页第 2 行（切换窗口置顶）红色提示像素: {red2}")
    check(red2 > 30, "设置页对注册失败的「切换窗口置顶」标红提示（注册失败（被占用））")
    v46.shot_crop("p78_occupied_fail_tag", srect, 20)

    # 尝试录制被占用的组合键：系统把按键交给占用方，设置页收不到 -> 保持录制等待，不报错不崩溃
    check(start_recording(srect, 2), "点击第 2 行快捷键按钮开始录制")
    n_ended_before = v46.dlog().count("shortcut recording ended")
    hotkey("T")
    time.sleep(1.0)
    check(sc("toggleTopmost") == "Ctrl+Alt+T", "按被占用的 Ctrl+Alt+T：配置不变（保留原键）")
    check(v46.dlog().count("shortcut recording ended") == n_ended_before, "按被占用的键：页面保持在录制等待（不崩溃）")
    v46.shot_crop("p78_occupied_key_waits", srect, 20)
    v46.key(VK_ESCAPE)
    check(wait_for(lambda: v46.dlog().count("shortcut recording ended") > n_ended_before, 2.5), "Esc 取消录制 -> 恢复全局热键注册")
    log_has("shortcuts registered: 5 ok, 1 failed")

    # 被占用状态下「恢复默认」：提示里列出注册失败的项（红色），该行继续标红
    ensure_fg(sh)
    n_reset = v46.dlog().count("shortcuts reset to defaults")
    ok = click_until(*spt(srect, *RESET_POS), lambda: v46.dlog().count("shortcuts reset to defaults") > n_reset, desc="reset while occupied")
    check(ok, "被占用状态下点击「恢复默认」")
    time.sleep(1.0)
    img = v46.grab()
    red_m, green_m = screenshot_msg_state(img, srect)
    log(f"  恢复默认（含被占用键）提示像素: red={red_m} green={green_m}")
    check(red_m > 30, "恢复默认后被占用项在提示中列出（红色文字）")
    red2 = screenshot_row_state(img, srect, 2)
    check(red2 > 30, "恢复默认后被占用行仍标红")
    v46.shot_crop("p78_reset_occupied", srect, 20)

    # 用户改键：把「切换窗口置顶」录成 Ctrl+Alt+K -> 注册成功、标红消失、新热键生效
    n_ok6 = v46.dlog().count("shortcuts registered: 6 ok, 0 failed")
    record_combo(srect, 2, "K", desc="reassign occupied toggleTopmost to Ctrl+Alt+K")
    check(sc("toggleTopmost") == "Ctrl+Alt+K", f"改键成功 toggleTopmost={sc('toggleTopmost')!r}")
    check(v46.dlog().count("shortcuts registered: 6 ok, 0 failed") > n_ok6, "改键后全部 6 项热键注册成功（6 ok, 0 failed）")
    time.sleep(0.5)
    img = v46.grab()
    red2 = screenshot_row_state(img, srect, 2)
    log(f"  改键后第 2 行红色像素: {red2}")
    check(red2 == 0, "改键后该行「注册失败」标红消失")
    v46.shot_crop("p78_occupied_resolved", srect, 20)
    ok = hotkey_until("K", lambda: topmost() is False, desc="reassigned hotkey off")
    check(ok, "改键后的 Ctrl+Alt+K 生效（关闭置顶）")
    ok = hotkey_until("K", lambda: topmost() is True, desc="reassigned hotkey on")
    check(ok, "Ctrl+Alt+K 再次开启置顶")

    holder.terminate()
    holder.wait(timeout=5)
    holder_proc = None
    time.sleep(0.4)
    # 释放占用后恢复默认：6 项全部注册成功
    ensure_fg(sh)
    ok = click_until(*spt(srect, *RESET_POS), lambda: cfg()["shortcuts"] == defaults, desc="reset after release")
    check(ok, "占用释放后恢复默认快捷键")
    time.sleep(1.0)
    img = v46.grab()
    red_m, green_m = screenshot_msg_state(img, srect)
    log(f"  占用释放后恢复默认提示像素: red={red_m} green={green_m}")
    check(green_m > 30 and red_m == 0, "占用释放后恢复默认：成功提示（绿色，无红色）")
    log_has("shortcuts registered: 6 ok, 0 failed")

    # =====================================================================
    # 阶段 7-F：清除快捷键 -> 不再触发；暂停录制中的旧热键仍然正常（录制已结束）
    # =====================================================================
    log("==== 阶段 7-F：清除快捷键 ====")
    ensure_fg(sh)
    ok = click_until(*spt(srect, CLEAR_X, ROW_Y[1]), lambda: sc("openSettings") == "", desc="clear openSettings")
    check(ok, "点击「清除」-> openSettings 配置为空")
    log_has('shortcut set: openSettings = ""')
    img = v46.grab()
    red, green = screenshot_msg_state(img, srect)
    log(f"  清除成功提示像素: red={red} green={green}")
    check(green > 30, "设置页显示已清除提示（绿色文字）")
    v46.shot_crop("p78_shortcut_cleared", srect, 20)

    # 关闭设置窗口（点 X）：时钟继续运行；Ctrl+Alt+S 已清除，不再打开设置
    close_settings_x(srect)
    check(wait_for(lambda: not settings_windows(), 3.0), "点击标题栏关闭按钮 -> 设置窗口关闭")
    log_has("settings window destroyed (was_recording=false)")
    time.sleep(1.0)
    check(proc.poll() is None and len(v46.clock_windows()) == 1, "关闭设置窗口后时钟进程与窗口仍在运行")
    hotkey("S")
    time.sleep(1.5)
    check(not settings_windows(), "清除后的 Ctrl+Alt+S 不再打开设置窗口")

    # =====================================================================
    # 阶段 8-G：托盘右键菜单「设置…」 + 恢复默认 + 外部热键同步设置页 UI
    # =====================================================================
    log("==== 阶段 8-G：托盘菜单打开设置 + 恢复默认 ====")
    ok = tray_menu_invoke(1, shot_name="p78_tray_menu")
    check(ok, "托盘右键菜单键盘选中第 1 项「设置…」并执行")
    log_has("tray menu event: open_settings")
    log_has("open settings requested from tray menu")
    sh = open_settings_expect_open("托盘菜单「设置…」")
    srect = v46.get_rect(sh)

    ensure_fg(sh)
    ok = click_until(*spt(srect, *RESET_POS), lambda: cfg()["shortcuts"] == defaults, desc="reset shortcuts")
    check(ok, f"点击「恢复默认」-> 6 项快捷键恢复默认 {cfg()['shortcuts']}")
    log_has("shortcuts reset to defaults")
    img = v46.grab()
    red, green = screenshot_msg_state(img, srect)
    log(f"  恢复默认提示像素: red={red} green={green}")
    check(green > 30, "设置页显示已恢复默认提示（绿色文字）")
    v46.shot_crop("p78_shortcuts_reset", srect, 20)

    # 恢复后 Ctrl+Alt+T 再次生效，且设置页开关随外部热键同步（settings-state 事件）
    check(topmost() is True, "恢复默认后 alwaysOnTop=true")
    ok = hotkey_until("T", lambda: topmost() is False, desc="restored hotkey off")
    check(ok, "恢复默认后 Ctrl+Alt+T 重新生效（关闭置顶）")
    st, b, g = read_switch(srect, 0)
    log(f"  外部热键关置顶后 设置页开关像素: {st} (blue={b}, gray={g})")
    check(st == "off", "全局热键改变置顶后，设置页开关自动同步为关闭（settings-state 事件）")
    v46.shot_crop("p78_settings_synced_topmost_off", srect, 20)

    ok = hotkey_until("T", lambda: topmost() is True, desc="restored hotkey on")
    check(ok, "Ctrl+Alt+T 恢复开启置顶")
    st, b, g = read_switch(srect, 0)
    log(f"  外部热键开置顶后 设置页开关像素: {st} (blue={b}, gray={g})")
    check(st == "on", "设置页开关自动同步为开启")

    # Ctrl+Alt+S 已恢复：聚焦已有设置窗口，不新建
    hotkey("S")
    time.sleep(1.0)
    check(len(settings_windows()) == 1, "恢复默认后 Ctrl+Alt+S 生效且只聚焦已有窗口")

    # 关闭设置窗口
    close_settings_x(srect)
    check(wait_for(lambda: not settings_windows(), 3.0), "关闭设置窗口（X）")
    check(proc.poll() is None and len(v46.clock_windows()) == 1, "关闭设置窗口后时钟继续运行")

    # =====================================================================
    # 阶段 8-H：时钟右键菜单（新增「设置…」首项）+ 键盘顺序
    # =====================================================================
    log("==== 阶段 8-H：时钟右键菜单 ====")
    v46.click(*v46.CLOCK_CENTER, button="R")
    time.sleep(0.6)
    v46.shot_crop("p78_clock_menu", v46.CLOCK_REGION, 40)
    v46.key(VK_RETURN)  # 第一项 = 设置…
    sh = open_settings_expect_open("时钟右键菜单「设置…」(Enter)")
    log_has("open settings requested from clock context menu")
    srect = v46.get_rect(sh)
    close_settings_x(srect)
    check(wait_for(lambda: not settings_windows(), 3.0), "关闭设置窗口（X）")

    # 键盘顺序：第二项 = 窗口置顶（右键 -> ↓ -> Enter）
    ok = False
    for attempt in range(3):
        if topmost() is not True:
            hotkey_until("T", lambda: topmost() is True, desc="restore topmost before clock menu")
        v46.click(*v46.CLOCK_CENTER, button="R")
        time.sleep(0.55)
        v46.key(VK_DOWN)
        time.sleep(0.15)
        v46.key(VK_RETURN)
        time.sleep(0.8)
        if topmost() is False:
            ok = True
            break
    check(ok, "时钟右键菜单 ↓+Enter（第二项 窗口置顶）关闭置顶")
    log_has("alwaysOnTop -> false")
    hotkey("T")  # 恢复置顶（后面步骤需要时钟在最上层）
    check(wait_for(lambda: topmost() is True, 2.0), "恢复置顶")

    # =====================================================================
    # 阶段 7-H：录制中直接关窗（Destroyed 兜底恢复热键注册）
    # =====================================================================
    log("==== 阶段 7-H：录制中关窗兜底 ====")
    hotkey("S")
    sh = open_settings_expect_open("Ctrl+Alt+S 打开设置")
    srect = v46.get_rect(sh)
    check(start_recording(srect, 2), "点击「切换窗口置顶」快捷键按钮开始录制（热键暂停）")
    log_has(REC_START)
    n_before = v46.dlog().count("shortcut recording ended")
    # 绕过 blur：直接向设置窗口发 WM_CLOSE（等价于系统关闭按钮）
    user32.PostMessageW(sh, WM_CLOSE, 0, 0)
    check(wait_for(lambda: not settings_windows(), 3.0), "录制中关闭设置窗口 -> 窗口销毁")
    log_has("settings window destroyed (was_recording=true)")
    check(v46.dlog().count("shortcut recording ended") == n_before, "未走页面 end 命令，由 Destroyed 兜底恢复")
    check(proc.poll() is None and len(v46.clock_windows()) == 1, "录制中关窗后时钟继续运行")
    # 兜底恢复注册后热键立即生效
    ok = hotkey_until("T", lambda: topmost() is False, desc="fallback re-register off")
    check(ok, "录制中关窗后 Ctrl+Alt+T 仍生效（热键已兜底恢复注册）")
    ok = hotkey_until("T", lambda: topmost() is True, desc="fallback re-register on")
    check(ok, "Ctrl+Alt+T 再次恢复置顶")

    # =====================================================================
    # 阶段 8-I：托盘左键单击打开设置 + 自定义热键重启持久化
    # =====================================================================
    log("==== 阶段 8-I：托盘左键单击打开设置 ====")
    opened = False
    for attempt in range(3):
        if not show_flyout():
            continue
        v46.click(*v46.TRAY_ICON, button="L")
        if wait_for(lambda: bool(settings_windows()), 4.0):
            opened = True
            break
        v46.esc(1)
    check(opened, "托盘图标左键单击 -> 打开设置窗口")
    sh = wait_settings_window()
    srect = v46.get_rect(sh)
    log_has("tray icon left click -> open settings")
    ok_fg = wait_for(lambda: v46.root_title_of_point((srect[0] + srect[2]) // 2, (srect[1] + srect[3]) // 2) == SETTINGS_TITLE, 3.0)
    hit = v46.root_title_of_point((srect[0] + srect[2]) // 2, (srect[1] + srect[3]) // 2)
    check(ok_fg, f"托盘左键打开的设置窗口位于前台（WindowFromPoint -> {hit!r}）")
    v46.shot_crop("p78_settings_from_tray_click", srect, 20)

    # 改 toggleTopmost = Ctrl+Alt+K 用于持久化测试
    record_combo(srect, 2, "K", desc="record toggleTopmost = Ctrl+Alt+K (persist)")
    check(sc("toggleTopmost") == "Ctrl+Alt+K", "再次录制 toggleTopmost=Ctrl+Alt+K 成功")
    close_settings_x(srect)
    check(wait_for(lambda: not settings_windows(), 3.0), "关闭设置窗口（X）")

    # 重启后自定义热键保持生效
    log("==== 持久化：重启后自定义热键仍生效 ====")
    v46.kill_clock()
    proc, hwnd = start_clock()
    CLOCK_PID = proc.pid
    check(cfg()["shortcuts"]["toggleTopmost"] == "Ctrl+Alt+K", "重启后配置仍为 toggleTopmost=Ctrl+Alt+K")
    log_has("shortcuts registered: 6 ok, 0 failed")
    check(topmost() is True, "重启后 alwaysOnTop=true")
    ok = hotkey_until("K", lambda: topmost() is False, desc="persisted hotkey off")
    check(ok, "重启后 Ctrl+Alt+K 生效（关闭置顶）")
    hotkey("T")
    time.sleep(1.0)
    check(topmost() is False, "重启后旧键 Ctrl+Alt+T 不生效（仍为关闭置顶）")
    ok = hotkey_until("K", lambda: topmost() is True, desc="persisted hotkey on")
    check(ok, "重启后 Ctrl+Alt+K 再次开启置顶")

    # 新进程里用 Ctrl+Alt+S 打开设置 -> 恢复默认 -> Ctrl+Alt+Q 退出
    hotkey("S")
    sh = open_settings_expect_open("新进程 Ctrl+Alt+S 打开设置")
    srect = v46.get_rect(sh)
    ensure_fg(sh)
    ok = click_until(*spt(srect, *RESET_POS), lambda: cfg()["shortcuts"] == defaults, desc="reset shortcuts 2")
    check(ok, "新进程恢复默认快捷键")
    close_settings_x(srect)
    check(wait_for(lambda: not settings_windows(), 3.0), "关闭设置窗口（X）")

    log("==== 阶段 7-I：Ctrl+Alt+Q 全局快捷键退出 ====")
    hotkey("Q")
    exited = wait_for(lambda: proc.poll() is not None, 6.0)
    time.sleep(0.8)
    n_proc = v46.clock_process_count()
    n_win = len(v46.clock_windows())
    n_set = len(settings_windows())
    log(f"  Ctrl+Alt+Q 后: exited={exited} returncode={proc.returncode} processes={n_proc} clock_windows={n_win} settings_windows={n_set}")
    check(exited and n_proc == 0 and n_win == 0 and n_set == 0, "Ctrl+Alt+Q 真正结束进程（无进程/无窗口）")
    log_has("global shortcut pressed: quit")
    log_has("quit requested from global shortcut")

    # =====================================================================
    # 阶段 8-J：设置页「退出应用」按钮
    # =====================================================================
    log("==== 阶段 8-J：设置页退出应用按钮 ====")
    proc, hwnd = start_clock()
    CLOCK_PID = proc.pid
    hotkey("S")
    sh = open_settings_expect_open("Ctrl+Alt+S 打开设置（退出按钮测试）")
    srect = v46.get_rect(sh)
    ensure_fg(sh)
    v46.click(*spt(srect, *QUIT_POS))
    exited = wait_for(lambda: proc.poll() is not None, 6.0)
    time.sleep(0.8)
    n_proc = v46.clock_process_count()
    n_win = len(v46.clock_windows())
    n_set = len(settings_windows())
    log(f"  点击设置页「退出应用」后: exited={exited} returncode={proc.returncode} processes={n_proc} windows={n_win} settings={n_set}")
    check(exited and n_proc == 0 and n_win == 0 and n_set == 0, "设置页「退出应用」按钮真正结束进程")
    log_has("quit requested from settings/clock UI")

    victim.terminate()
    log("ALL PHASES 7-8 CHECKS PASSED")


if __name__ == "__main__":
    code = 0
    try:
        main()
    except Exception as e:
        log(f"FAILED: {e!r}")
        import traceback
        traceback.print_exc()
        code = 1
    finally:
        if holder_proc is not None:
            try:
                holder_proc.terminate()
            except Exception:
                pass
        subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
        subprocess.run(["taskkill", "/F", "/FI", "WINDOWTITLE eq TickFlowVictim*"], capture_output=True)
        try:
            with open(REPORT_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(report))
        except OSError:
            pass
    sys.exit(code)
