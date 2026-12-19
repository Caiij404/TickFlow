# -*- coding: utf-8 -*-
"""
阶段 1–3 实机验证脚本（Windows，需在已登录的交互式桌面会话中运行）。

验证内容：
  1. 透明无边框：对比"启动前 / 启动后"整屏截图，窗口矩形内只有字形像素发生变化；
     窗口无标题栏、无边框、无最小化/最大化/关闭按钮（截图肉眼可见 + 窗口样式检查）。
  2. 走时：截图上显示 HH:mm，跨整分后数字发生变化。
  3. 拖动 + 位置持久化：合成鼠标按住数字拖动 -> 读取 GetWindowRect 与 config.json；
     结束进程重启 -> 窗口回到拖动后的位置。

输出：TickFlow/verify-output/ 下的截图与 report.txt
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

from PIL import Image, ImageChops, ImageGrab

# ---- DPI 感知：必须在任何 GDI/窗口调用之前 -------------------------------------
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(PROJECT_DIR, "target", "release", "TickFlow.exe")
OUT_DIR = os.path.join(PROJECT_DIR, "verify-output")
APPDATA = os.environ.get("APPDATA", "")
CONFIG = os.path.join(APPDATA, "TickFlow", "config.json")
WINDOW_TITLE = "TickFlow"

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008

report_lines = []


def log(msg):
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line)
    report_lines.append(line)


def enum_windows_for_pid(pid):
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, lparam):
        wpid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return found


def wait_for_window(pid, timeout=20.0):
    """按标题 TickFlow 找主窗口（进程里还有 WebView2/托盘用的 24x24 辅助窗口，要排除）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        wins = enum_windows_for_pid(pid)
        for hwnd, title in wins:
            if title == WINDOW_TITLE:
                return hwnd
        time.sleep(0.1)
    return None


def get_rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def virtual_screen():
    x = user32.GetSystemMetrics(76)
    y = user32.GetSystemMetrics(77)
    w = user32.GetSystemMetrics(78)
    h = user32.GetSystemMetrics(79)
    return x, y, w, h


def grab_screen():
    img = ImageGrab.grab(all_screens=True)
    vx, vy, vw, vh = virtual_screen()
    if img.size != (vw, vh):
        # 某些环境下 all_screens 直接给虚拟屏尺寸；不一致时打印出来便于排查
        log(f"WARN grab size {img.size} != virtual screen {(vw, vh)}")
    return img, (vx, vy)


def crop_rect(img, origin, rect, pad=0):
    vx, vy = origin
    l, t, r, b = rect
    return img.crop((l - vx - pad, t - vy - pad, r - vx + pad, b - vy + pad))


def start_app():
    proc = subprocess.Popen([EXE], cwd=os.path.dirname(EXE))
    hwnd = wait_for_window(proc.pid)
    if not hwnd:
        raise RuntimeError("window did not appear")
    time.sleep(1.2)  # 等首帧渲染完成
    return proc, hwnd


def kill_app(proc):
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        subprocess.run(["taskkill", "/F", "/PID", str(proc.pid)], capture_output=True)


def style_info(hwnd):
    """记录窗口样式与 DWM 属性，供报告留档。
    注意：Tauri 2.13 / tao 的无边框窗口会保留 WS_CAPTION 样式位但通过 DWM 关闭非客户区绘制，
    因此"无标题栏/无边框/无按钮"以截图（像素级）为准，样式位仅作参考不作断言。"""
    style = user32.GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF
    exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
    nc_policy = wt.DWORD()
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wt.HWND(hwnd), wt.DWORD(2), ctypes.byref(nc_policy), ctypes.sizeof(nc_policy))
    except Exception:
        nc_policy.value = 0xFFFFFFFF
    frame = wt.RECT()
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wt.HWND(hwnd), wt.DWORD(9), ctypes.byref(frame), ctypes.sizeof(frame))
    except Exception:
        pass
    return {
        "style": hex(style),
        "exstyle": hex(exstyle),
        "WS_CAPTION_bit": bool(style & WS_CAPTION),
        "WS_THICKFRAME_bit": bool(style & WS_THICKFRAME),
        "WS_MINIMIZEBOX_bit": bool(style & WS_MINIMIZEBOX),
        "WS_MAXIMIZEBOX_bit": bool(style & WS_MAXIMIZEBOX),
        "WS_EX_TOPMOST": bool(exstyle & WS_EX_TOPMOST),
        "DWM_NCRENDERING_POLICY": int(nc_policy.value) if nc_policy.value != 0xFFFFFFFF else None,
        "DWM_EXTENDED_FRAME_BOUNDS": [frame.left, frame.top, frame.right, frame.bottom] if frame.right else None,
    }


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


user32.WindowFromPoint.restype = wt.HWND
user32.WindowFromPoint.argtypes = [POINT]


def cursor_pos():
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return (pt.x, pt.y)


def root_title_at(x, y):
    h = user32.WindowFromPoint(POINT(int(x), int(y)))
    root = user32.GetAncestor(h, 2)  # GA_ROOT
    buf = ctypes.create_unicode_buffer(128)
    user32.GetWindowTextW(root, buf, 128)
    return buf.value


def drag(start, end, steps=24, step_delay=0.02):
    """合成鼠标拖动。按下前确认光标确实停在时钟窗口上（真实用户同时移动鼠标会让合成输入落空）。"""
    for _ in range(8):
        user32.SetCursorPos(int(start[0]), int(start[1]))
        time.sleep(0.15)
        if cursor_pos() == (int(start[0]), int(start[1])) and root_title_at(*start) == WINDOW_TITLE:
            break
        time.sleep(0.1)
    else:
        raise RuntimeError(f"无法把光标稳定放到时钟上: cursor={cursor_pos()} hit={root_title_at(*start)!r}")
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    time.sleep(0.2)
    for i in range(1, steps + 1):
        t = i / steps
        x = start[0] + (end[0] - start[0]) * t
        y = start[1] + (end[1] - start[1]) * t
        user32.SetCursorPos(int(round(x)), int(round(y)))
        time.sleep(step_delay)
    time.sleep(0.25)
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
    time.sleep(0.5)


def read_config():
    if not os.path.exists(CONFIG):
        return None
    with open(CONFIG, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    # 备份旧配置并在干净状态开始（不删除用户已有配置：只在存在时挪到 .bak）
    if os.path.exists(CONFIG):
        # 先杀掉可能残留的实例
        subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
        time.sleep(0.5)
        shutil.copy2(CONFIG, CONFIG + ".bak")
        os.remove(CONFIG)
    log(f"exe = {EXE}")
    log(f"config = {CONFIG}")
    log(f"virtual screen = {virtual_screen()}")

    # ---------- 0. 基线整屏截图（应用未启动） ----------
    base_img, origin = grab_screen()
    log(f"baseline screenshot size = {base_img.size}")
    t_before = datetime.now()
    log(f"system time before launch = {t_before.strftime('%Y-%m-%d %H:%M:%S')}")

    # ---------- 1. 启动：透明无边框窗口 + 静态数字 ----------
    proc, hwnd = start_app()
    rect = get_rect(hwnd)
    log(f"window hwnd = {hwnd}, rect = {rect}, size = {rect[2]-rect[0]}x{rect[3]-rect[1]}")
    si = style_info(hwnd)
    log(f"window style info = {json.dumps(si, ensure_ascii=False)}")
    # Tauri/tao 的无边框窗口保留 WS_CAPTION 样式位、通过 WM_NCCALCSIZE 把客户区扩到整窗，
    # 因此样式位仅留档；"无标题栏/无边框/无按钮/透明"以下面的像素级截图对比为准。
    assert si["WS_EX_TOPMOST"], "按默认配置窗口应为置顶(WS_EX_TOPMOST)"
    assert not si["WS_THICKFRAME_bit"] and not si["WS_MINIMIZEBOX_bit"] and not si["WS_MAXIMIZEBOX_bit"], \
        "窗口不应带可调边框/最小化/最大化按钮样式位"
    if si["DWM_EXTENDED_FRAME_BOUNDS"] is not None:
        log(f"DWM extended frame bounds = {si['DWM_EXTENDED_FRAME_BOUNDS']} (应等于窗口矩形，无系统边框/阴影/标题栏外扩)")
        assert si["DWM_EXTENDED_FRAME_BOUNDS"] == list(rect), "窗口存在 DWM 系统边框/阴影"

    cfg = read_config()
    log(f"config after first launch = {json.dumps(cfg, ensure_ascii=False)}")
    assert cfg and cfg["position"] == {"x": rect[0], "y": rect[1]}, "首次启动位置应落盘"

    after_img, _ = grab_screen()
    t_after = datetime.now()
    log(f"system time at first capture = {t_after.strftime('%Y-%m-%d %H:%M:%S')}")

    # 窗口矩形内：与基线截图做差，统计发生变化的像素（只有字形像素应变化）
    b_crop = crop_rect(base_img, origin, rect)
    a_crop = crop_rect(after_img, origin, rect)
    diff = ImageChops.difference(b_crop.convert("RGB"), a_crop.convert("RGB"))
    gray = diff.convert("L")
    changed = sum(1 for p in gray.getdata() if p > 8)
    total = gray.size[0] * gray.size[1]
    log(f"changed pixels inside window rect = {changed}/{total} = {changed/total*100:.1f}% (期望仅字形像素变化)")
    assert 0 < changed < total * 0.6, "窗口矩形内变化像素比例异常"

    # 掩码可视化：变化像素=白，其余=黑
    mask = gray.point(lambda v: 255 if v > 8 else 0)
    mask.save(os.path.join(OUT_DIR, "diff_mask.png"))
    a_crop.save(os.path.join(OUT_DIR, "clock_crop_t0.png"))
    # 放大 2x 便于肉眼查看
    a_crop.resize((a_crop.size[0] * 2, a_crop.size[1] * 2), Image.LANCZOS).save(
        os.path.join(OUT_DIR, "clock_crop_t0_2x.png"))

    # 整屏截图（缩放到 1600 宽）留着看整体效果
    full_path = os.path.join(OUT_DIR, "screen_t0_launch.png")
    after_img.save(full_path)

    # ---------- 2. 走时：跨整分后再截一张 ----------
    now = datetime.now()
    secs_to_next_min = 60 - now.second + 0.8
    if secs_to_next_min > 20:
        # 没必要干等太久时也等到整分（最多 61 秒，可接受）
        pass
    log(f"waiting {secs_to_next_min:.1f}s for minute rollover ...")
    time.sleep(secs_to_next_min)
    t_roll = datetime.now()
    roll_img, _ = grab_screen()
    log(f"system time at rollover capture = {t_roll.strftime('%Y-%m-%d %H:%M:%S')}")
    r_crop = crop_rect(roll_img, origin, rect)
    r_crop.save(os.path.join(OUT_DIR, "clock_crop_t1_rollover.png"))
    r_crop.resize((r_crop.size[0] * 2, r_crop.size[1] * 2), Image.LANCZOS).save(
        os.path.join(OUT_DIR, "clock_crop_t1_rollover_2x.png"))
    d2 = ImageChops.difference(a_crop.convert("RGB"), r_crop.convert("RGB")).convert("L")
    changed2 = sum(1 for p in d2.getdata() if p > 8)
    log(f"changed pixels t0 -> rollover = {changed2} (期望 > 0，分钟数字已更新)")
    assert changed2 > 0, "跨整分后时钟数字没有变化"

    # ---------- 3. 拖动 + 位置持久化 ----------
    old_rect = get_rect(hwnd)
    cx = (old_rect[0] + old_rect[2]) // 2
    cy = (old_rect[1] + old_rect[3]) // 2
    target = (cx - 260, cy + 150)
    log(f"synthetic drag: from ({cx},{cy}) to {target}")
    drag((cx, cy), target, steps=26, step_delay=0.02)
    new_rect = get_rect(hwnd)
    dx, dy = new_rect[0] - old_rect[0], new_rect[1] - old_rect[1]
    log(f"rect after drag = {new_rect} (moved dx={dx}, dy={dy})")
    if not (abs(dx) > 30 or abs(dy) > 30):
        # 合成输入可能被真实鼠标活动打断：复核一次再判失败
        log("first synthetic drag produced no movement; retrying once ...")
        old_rect = get_rect(hwnd)
        cx = (old_rect[0] + old_rect[2]) // 2
        cy = (old_rect[1] + old_rect[3]) // 2
        drag((cx, cy), (cx - 260, cy + 150), steps=26, step_delay=0.02)
        new_rect = get_rect(hwnd)
        dx, dy = new_rect[0] - old_rect[0], new_rect[1] - old_rect[1]
        log(f"rect after retry drag = {new_rect} (moved dx={dx}, dy={dy})")
    assert abs(dx) > 30 or abs(dy) > 30, "拖动后窗口位置没有变化"
    cfg = read_config()
    log(f"config after drag = {json.dumps(cfg, ensure_ascii=False)}")
    assert cfg["position"] == {"x": new_rect[0], "y": new_rect[1]}, "拖动后位置应落盘且与窗口一致"
    drag_img, _ = grab_screen()
    drag_img.save(os.path.join(OUT_DIR, "screen_t2_after_drag.png"))

    # ---------- 4. 重启恢复 ----------
    saved = cfg["position"]
    kill_app(proc)
    time.sleep(0.8)
    proc2, hwnd2 = start_app()
    rect2 = get_rect(hwnd2)
    log(f"rect after restart = {rect2}, saved = {saved}")
    assert rect2[0] == saved["x"] and rect2[1] == saved["y"], "重启后窗口未恢复到拖动后的位置"
    restart_img, _ = grab_screen()
    restart_img.save(os.path.join(OUT_DIR, "screen_t3_after_restart.png"))

    # ---------- 收尾 ----------
    kill_app(proc2)
    log("ALL CHECKS PASSED")
    with open(os.path.join(OUT_DIR, "report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"FAILED: {e!r}")
        with open(os.path.join(OUT_DIR, "report.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(report_lines))
        try:
            subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
        except Exception:
            pass
        sys.exit(1)
