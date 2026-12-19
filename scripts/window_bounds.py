"""读取屏幕物理坐标。钟面在固定的原生窗口内使用独立的可见区域。"""
import ctypes
from ctypes import wintypes as wt


def native_rect(hwnd):
    rect = wt.RECT()
    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError()
    return rect.left, rect.top, rect.right, rect.bottom


def get_rect(hwnd):
    frame = native_rect(hwnd)
    region = wt.RECT()
    if ctypes.windll.user32.GetWindowRgnBox(hwnd, ctypes.byref(region)) <= 1:
        return frame
    x, y = frame[:2]
    return x + region.left, y + region.top, x + region.right, y + region.bottom
