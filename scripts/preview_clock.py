"""用无头 Chrome 预览 ui/index.html 的画法（不改动运行中的程序）。

做法：复制 ui/index.html，在 <body> 开头注入：
  - 固定时间的假 Date（便于稳定检查 4 / 6 等特定数字）；
  - 假的 window.__TAURI__（get_state 返回指定的 appearance，listen 空实现）；
  - 一层壁纸状背景（真实窗口是透明的，这里只是让截图看得见）。
然后对每个用例跑一次 `chrome --headless=new --screenshot`。
输出到 verify-output/_preview/ 下（仅开发期自检，不属于交付内容）。
"""
import json
import os
import subprocess
import sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT, "ui", "index.html")
OUT_DIR = os.path.join(PROJECT, "verify-output", "_preview")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

MOCK_SCRIPT = """
<script>
(function () {
  var RealDate = Date;
  var FIXED = new RealDate(%(year)d, %(month)d, %(day)d, %(hour)d, %(minute)d, %(second)d, %(ms)d).getTime();
  function FakeDate() {
    if (!(this instanceof FakeDate)) return new RealDate(FIXED).toString();
    if (arguments.length === 0) return new RealDate(FIXED);
    var args = [null].concat(Array.prototype.slice.call(arguments));
    return new (Function.prototype.bind.apply(RealDate, args))();
  }
  FakeDate.prototype = RealDate.prototype;
  FakeDate.now = function () { return FIXED; };
  FakeDate.parse = RealDate.parse;
  FakeDate.UTC = RealDate.UTC;
  window.Date = FakeDate;

  var APPERANCE = %(appearance)s;
  window.__TAURI__ = {
    core: {
      invoke: function (cmd) {
        if (cmd === 'get_state') {
          return Promise.resolve({ position: null, alwaysOnTop: true, locked: false, appearance: APPERANCE });
        }
        return Promise.resolve({});
      }
    },
    event: { listen: function () { return Promise.resolve(function () {}); } }
  };
})();
</script>
"""

BG_STYLE = """
<style>
  html, body { background: #2b3440 !important; background: linear-gradient(135deg, #27313a 0%%, #3d4b57 48%%, #232a33 100%%) !important; }
</style>
"""

CASES = [
    # name, time(h,m,s,ms), appearance
    ("default_1746_28s", (17, 46, 28, 500), {"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("default_1746_57s", (17, 46, 57, 300), {"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("fat0_1746_28s", (17, 46, 28, 500), {"fatness": 0, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("fat100_1746_28s", (17, 46, 28, 500), {"fatness": 100, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("orange_clear_wave80", (17, 46, 28, 500), {"fatness": 35, "outlineColor": "orange", "waterColor": "clear", "waveStrength": 80}),
    ("blue_ice_wave0", (17, 46, 28, 500), {"fatness": 35, "outlineColor": "blue", "waterColor": "ice", "waveStrength": 0}),
    ("default_1808_33s", (18, 8, 33, 0), {"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("fat100_1808_33s", (18, 8, 33, 0), {"fatness": 100, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("default_1656_40s", (16, 56, 40, 0), {"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("default_1239_20s", (12, 39, 20, 0), {"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    # 新 6（Segoe UI Semibold 字形）+ 四位数检查
    ("default_1846_37s", (18, 46, 37, 0), {"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("fat100_1846_37s", (18, 46, 37, 0), {"fatness": 100, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
    ("orange_clear_1846_37s", (18, 46, 37, 0), {"fatness": 25, "outlineColor": "orange", "waterColor": "clear", "waveStrength": 60}),
    # 炫彩：同一时刻附近两帧（相隔 0.6s）看色带流动/晃动；以及波纹 0 对照
    ("holo_1746_a", (17, 46, 28, 500), {"fatness": 25, "outlineColor": "black", "waterColor": "holo", "waveStrength": 60}),
    ("holo_1746_b", (17, 46, 29, 100), {"fatness": 25, "outlineColor": "black", "waterColor": "holo", "waveStrength": 60}),
    ("holo_1746_wave0", (17, 46, 28, 500), {"fatness": 25, "outlineColor": "black", "waterColor": "holo", "waveStrength": 0}),
    ("orange_holo_1846", (18, 46, 37, 0), {"fatness": 35, "outlineColor": "orange", "waterColor": "holo", "waveStrength": 80}),
]


def build_case(name, tm, appearance):
    h, m, s, ms = tm
    year, month, day = 2026, 11, 19
    html = open(SRC, "r", encoding="utf-8").read()
    mock = MOCK_SCRIPT % {
        "year": year, "month": month, "day": day, "hour": h, "minute": m, "second": s, "ms": ms,
        "appearance": json.dumps(appearance),
    }
    html = html.replace("<body>", "<body>" + mock, 1)
    html = html.replace('src="clock.js"', 'src="../../ui/clock.js"').replace('src="sand.js"', 'src="../../ui/sand.js"')
    html = html.replace("</head>", BG_STYLE + "</head>", 1)
    case_html = os.path.join(OUT_DIR, "_case.html")
    with open(case_html, "w", encoding="utf-8") as f:
        f.write(html)
    png = os.path.join(OUT_DIR, name + ".png")
    cmd = [
        CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--window-size=400,170", "--force-device-scale-factor=1.75",
        "--virtual-time-budget=1500",
        "--screenshot=" + png,
        "file:///" + case_html.replace("\\", "/"),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=60)
    ok = os.path.exists(png)
    print(("OK " if ok else "FAIL ") + name, "rc=", r.returncode, "" if ok else r.stderr[-300:])
    return png if ok else None


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, tm, ap in CASES:
        build_case(name, tm, ap)
    return 0


if __name__ == "__main__":
    sys.exit(main())
