"""用无头 Chrome 预览 ui/settings.html（钟面、读秒、倒计时和通用设置）的布局。

复制 ui/settings.html，在 <body> 开头注入带内存状态的假 window.__TAURI__，
再在页面末尾追加脚本：加载后切换分页。
输出到 verify-output/_preview/ 下，仅开发期自检用。
"""
import json
import os
import subprocess
import sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT, "ui", "settings.html")
OUT_DIR = os.path.join(PROJECT, "verify-output", "_preview")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

MOCK = """
<script>
(function () {
  var ST = %(state)s;
  window.__TAURI__ = {
    core: {
      invoke: function (cmd, args) {
        if (cmd === 'set_appearance_cmd' && args && args.appearance) {
          ST.appearance = Object.assign({}, ST.appearance, args.appearance);
          return Promise.resolve(JSON.parse(JSON.stringify(ST)));
        }
        if (cmd === 'reset_appearance_cmd') {
          ST.appearance = { fatness: 25, outlineColor: 'black', waterColor: 'white', waveStrength: 40 };
          return Promise.resolve(JSON.parse(JSON.stringify(ST)));
        }
        return Promise.resolve(JSON.parse(JSON.stringify(ST)));
      }
    },
    event: { listen: function () { return Promise.resolve(function () {}); } }
  };
})();
</script>
"""

TAIL = """
<script>
window.addEventListener('load', function () {
  setTimeout(function () {
    %(action)s
  }, 80);
});
</script>
"""

BASE_STATE = {
    "alwaysOnTop": True,
    "locked": False,
    "shortcuts": [
        {"action": "openSettings", "label": "打开设置", "accelerator": "Ctrl+Alt+S", "failed": False},
        {"action": "toggleTopmost", "label": "切换窗口置顶", "accelerator": "Ctrl+Alt+T", "failed": False},
        {"action": "toggleLock", "label": "切换锁定（鼠标穿透）", "accelerator": "Ctrl+Alt+L", "failed": False},
        {"action": "toggleCountdown", "label": "开始 / 暂停 / 继续", "accelerator": "Ctrl+Alt+D", "failed": False},
        {"action": "cancelCountdown", "label": "取消倒计时", "accelerator": "Ctrl+Alt+R", "failed": False},
        {"action": "quit", "label": "退出应用", "accelerator": "Ctrl+Alt+Q", "failed": False},
    ],
}

CASES = [
    ("settings_timer", dict(BASE_STATE, countdownMinutes=25, appearance={"fatness": 34}), "navTimer.click();"),
    ("settings_main", dict(BASE_STATE, appearance={"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}), "navMain.click();"),
    ("settings_appearance_default", dict(BASE_STATE, appearance={"fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}),
     "navAppearance.click();"),
    ("settings_appearance_orange_clear", dict(BASE_STATE, appearance={"fatness": 60, "outlineColor": "orange", "waterColor": "clear", "waveStrength": 80}),
     "navEffects.click();"),
    ("settings_appearance_holo", dict(BASE_STATE, appearance={"fatness": 25, "outlineColor": "rose", "waterColor": "holo", "waveStrength": 80}),
     "navEffects.click();"),
]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    src = open(SRC, "r", encoding="utf-8").read()
    for name, st, action in CASES:
        html = src.replace('src="clock.js"', 'src="../../ui/clock.js"').replace('src="sand.js"', 'src="../../ui/sand.js"').replace("<body>", "<body>" + (MOCK % {"state": json.dumps(st)}), 1)
        html = html.replace("</body>", (TAIL % {"action": action}) + "</body>", 1)
        case_html = os.path.join(OUT_DIR, "_case_settings.html")
        with open(case_html, "w", encoding="utf-8") as f:
            f.write(html)
        png = os.path.join(OUT_DIR, name + ".png")
        cmd = [
            CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--window-size=600,640", "--force-device-scale-factor=1.75",
            "--virtual-time-budget=1500",
            "--screenshot=" + png,
            "file:///" + case_html.replace("\\", "/"),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=60)
        ok = os.path.exists(png)
        print(("OK " if ok else "FAIL ") + name, "rc=", r.returncode, "" if ok else r.stderr[-300:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
