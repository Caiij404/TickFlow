# -*- coding: utf-8 -*-
"""验证用"受害窗口"：一个普通的 Tk 顶层窗口，把所有收到的鼠标点击写入日志。
用法: python victim_window.py <log_path> <x> <y> <w> <h>
日志文件同目录写入 <log_path>.hwnd（顶层窗口句柄，十进制）。
"""
import ctypes
import sys
import time
import tkinter as tk

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

log_path = sys.argv[1]
x, y, w, h = (int(v) for v in sys.argv[2:6])


def log(msg):
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"{time.time():.3f} {msg}\n")


root = tk.Tk()
root.title("TickFlowVictim")
root.configure(bg="#1d5fbf")
root.geometry(f"{w}x{h}+{x}+{y}")
root.attributes("-topmost", False)

label = tk.Label(root, text="VICTIM WINDOW", bg="#1d5fbf", fg="#ffffff",
                 font=("Segoe UI", 22, "bold"))
label.pack(expand=True)
hint = tk.Label(root, text="(test target behind the clock)", bg="#1d5fbf", fg="#cfe0ff",
                font=("Segoe UI", 11))
hint.pack(pady=(0, 24))


def on_click(e):
    log(f"L ({e.x_root},{e.y_root}) widget={e.widget}")


def on_rclick(e):
    log(f"R ({e.x_root},{e.y_root}) widget={e.widget}")


def on_dclick(e):
    log(f"D ({e.x_root},{e.y_root})")


def on_wheel(e):
    log(f"W delta={e.delta} ({e.x_root},{e.y_root})")


root.bind_all("<Button-1>", on_click)
root.bind_all("<Button-3>", on_rclick)
root.bind_all("<Double-Button-1>", on_dclick)
root.bind_all("<MouseWheel>", on_wheel)

root.update_idletasks()
root.update()
with open(log_path + ".hwnd", "w", encoding="utf-8") as f:
    f.write(str(int(root.frame(), 16)))
log("victim started")
root.mainloop()
