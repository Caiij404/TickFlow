"""外观设置子页的真实应用 CDP 端到端检查（不依赖系统级合成键鼠，不抢前台）。

启动时钟程序时通过 WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS 打开本机调试端口，
然后经 DevTools 协议驱动真实 WebView2 里的时钟页与设置页：
  1. 时钟页 invoke('open_settings_cmd') 打开真实设置窗口；
  2. 设置页 DOM：点「钟面外观」→ 胖度 100 / 轮廓暖橙 / 水色透明水感 / 波纹 100；
  3. 校验 config.json、debug.log 与设置页状态；CDP 截设置页与时钟页（统计橙色轮廓像素）；
  4. 点「重置动效和钟面」→ 校验配置与画面回到默认；点「通用设置」回到主页面；
  5. 结束测试实例，重新以普通方式启动新实例留在桌面。
"""
import base64
import colorsys
import ctypes
import ctypes.wintypes as wt
import io
import json
import os
import subprocess
import sys
import time

from PIL import Image
import requests
from websockets.sync.client import connect

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(PROJECT, "target", "release", "TickFlow.exe")
OUT = os.path.join(PROJECT, "verify-output")
DIR = os.path.join(os.environ["APPDATA"], "TickFlow")
CONFIG = os.path.join(DIR, "config.json")
DEBUG = os.path.join(DIR, "debug.log")
PORT = 9333
BASE = "http://127.0.0.1:%d" % PORT

lines = []


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    lines.append(line)


def check(cond, msg):
    log(("PASS  " if cond else "FAIL  ") + msg)
    if not cond:
        raise AssertionError(msg)


def dump_cfg():
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def targets():
    try:
        return requests.get(BASE + "/json", timeout=1.0).json()
    except Exception:
        return []


def find_target(sub):
    for t in targets():
        if sub in (t.get("url") or ""):
            return t
    return None


class CDP:
    def __init__(self, ws_url):
        self.ws = connect(ws_url, max_size=None, open_timeout=8)
        self.seq = 0

    def call(self, method, **params):
        self.seq += 1
        mid = self.seq
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        deadline = time.time() + 15
        while time.time() < deadline:
            msg = json.loads(self.ws.recv(timeout=max(0.1, deadline - time.time())))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("%s -> %s" % (method, msg["error"]))
                return msg.get("result", {})
        raise TimeoutError(method)

    def eval(self, expr, await_promise=True):
        r = self.call("Runtime.evaluate", expression=expr, awaitPromise=await_promise, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError("eval failed: %s" % json.dumps(r["exceptionDetails"])[:500])
        return (r.get("result") or {}).get("value")

    def screenshot(self, path):
        r = self.call("Page.captureScreenshot", format="png")
        raw = base64.b64decode(r["data"])
        img = Image.open(io.BytesIO(raw))
        img.save(os.path.join(OUT, path))
        log("saved %s size=%s mode=%s" % (path, img.size, img.mode))
        return img

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def orange_pixels(img):
    """统计近似 #f59e0b（暖橙）的像素数。"""
    rgb = img.convert("RGB")
    n = 0
    for r, g, b in rgb.getdata():
        if r > 200 and 110 < g < 200 and b < 90:
            n += 1
    return n


def holo_stats(img):
    """炫彩统计：返回 (高饱和彩色像素数估算, {(x,y): 色相°})，隔行隔列采样（×4 还原像素数）。"""
    rgb = img.convert("RGB")
    px = rgb.load()
    w, h = rgb.size
    n = 0
    hues = {}
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = px[x, y]
            mx, mn = max(r, g, b), min(r, g, b)
            if mx - mn >= 90 and mx >= 150:
                hh, ss, vv = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                hues[(x, y)] = hh * 360.0
                n += 1
    return n * 4, hues


def mean_hue_shift(hues0, hues1):
    """两帧在同像素位置上的平均色相变化（°）与可比样本数。"""
    keys = [k for k in hues0 if k in hues1]
    if not keys:
        return (0.0, 0)
    tot = 0.0
    for k in keys:
        d = abs(hues0[k] - hues1[k])
        if d > 180:
            d = 360 - d
        tot += d
    return (tot / len(keys), len(keys))


def wait_until(pred, timeout=8.0, step=0.15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = pred()
        if v:
            return v
        time.sleep(step)
    return None


def check_scale_gesture(clock, settings, target, drag=False):
    """从按下前采样到提交后的稳定帧，检查轨道点击、滑块按压及松手。"""
    start, left, span, y = settings.eval("""(() => {
        const r = scaleRange.getBoundingClientRect();
        const thumb = 14;
        return [scaleRange.valueAsNumber, r.left + thumb / 2, r.width - thumb, r.top + r.height / 2];
    })()""")

    def mouse(kind, value):
        settings.call("Input.dispatchMouseEvent", type=kind, button="left", clickCount=1,
                      buttons=0 if kind == "mouseReleased" else 1,
                      x=left + span * (value - 50) / 150, y=y)

    clock.eval("""(() => {
        const probe = window.scaleProbe = { widths: [], resizes: 0 };
        probe.resize = () => probe.resizes++;
        window.addEventListener('resize', probe.resize);
        function sample() {
            probe.widths.push(face.getBoundingClientRect().width);
            probe.id = requestAnimationFrame(sample);
        }
        sample();
    })()""")
    mouse("mousePressed", start if drag else target)
    time.sleep(0.1)
    if drag and target != start:
        for i in range(1, 17):
            mouse("mouseMoved", start + (target - start) * i / 16)
            time.sleep(0.015)
    mouse("mouseReleased", target)
    time.sleep(0.35)
    widths, resizes = clock.eval("""(() => {
        const p = window.scaleProbe;
        cancelAnimationFrame(p.id);
        window.removeEventListener('resize', p.resize);
        delete window.scaleProbe;
        return [p.widths, p.resizes];
    })()""")
    end = settings.eval("scaleRange.valueAsNumber")
    lo, hi = sorted((start * 4, end * 4))
    check(abs(end - target) <= 1 and len(widths) > 2 and resizes == 0
          and min(widths) >= lo - 1 and max(widths) <= hi + 1
          and abs(widths[-1] - end * 4) <= 1,
          f"缩放 {start}% 到 {end}% 无跳变，窗口变化 {resizes} 次，宽度 {min(widths):.1f}–{max(widths):.1f}")


def kill_all():
    subprocess.run(["taskkill", "/F", "/IM", "TickFlow.exe"], capture_output=True)
    time.sleep(0.8)


def launch(env_extra=None):
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    proc = subprocess.Popen([EXE], cwd=PROJECT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proc


def main():
    os.makedirs(OUT, exist_ok=True)
    kill_all()
    # 清掉旧的 debug.log，便于断言本次行为（配置文件保留：位置由应用自己读回）
    try:
        if os.path.exists(DEBUG):
            os.remove(DEBUG)
    except OSError:
        pass

    proc = launch({"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--remote-debugging-port=%d --remote-allow-origins=*" % PORT})
    try:
        tgt_clock = wait_until(lambda: find_target("index.html") or find_target("tauri.localhost/?") or find_target("tauri.localhost/"), 20, 0.3)
        if not tgt_clock:
            log("targets=%s" % [(t.get("type"), t.get("url"), t.get("title")) for t in targets()])
            raise RuntimeError("clock webview target not found")
        log("clock target: %s %s" % (tgt_clock.get("title"), tgt_clock.get("url")))
        time.sleep(1.2)
        clock = CDP(tgt_clock["webSocketDebuggerUrl"])
        clock.call("Page.enable")
        # 先记下用户当前外观（测试结束后原样还原），测试本身从默认外观开始
        cur = dump_cfg().get("appearance")
        default_ap = {"clockScale": 100, "paperPalette": "fiesta", "paperSize": 50, "paperDrift": 55, "paperOverflow": True, "waterOverflow": True, "digitStyle": "square", "secondsEffect": "water", "waveSpeed": 50, "fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40}
        saved_ap = {**default_ap, **(cur or {})}
        log("config.appearance at start=%s (测试结束后还原)" % cur)
        if cur and cur != default_ap:
            clock.eval("window.__TAURI__.core.invoke('reset_appearance_cmd')")
            time.sleep(0.5)
            check(dump_cfg().get("appearance") == default_ap, "测试前先重置动效和钟面（原设置已记录，结束时还原）")
        img0 = clock.screenshot("cdp_clock_0_default.png")
        o0 = orange_pixels(img0)
        log("clock default orange pixels=%d" % o0)
        check(o0 < 50, "默认外观下时钟没有橙色轮廓像素")

        # 1) 通过真实命令打开设置窗口
        clock.eval("window.__TAURI__.core.invoke('open_settings_cmd')")
        tgt_set = wait_until(lambda: find_target("settings.html"), 8, 0.2)
        check(tgt_set is not None, "open_settings_cmd 打开设置窗口（settings.html 目标出现）")
        time.sleep(1.2)
        st = CDP(tgt_set["webSocketDebuggerUrl"])
        st.call("Page.enable")
        # 等设置页脚本初始化完成（refresh 回来之后 pageTitle 等元素肯定就绪）
        wait_until(lambda: st.eval("document.readyState === 'complete' && document.getElementById('outlineSwatches').children.length === 6 && document.getElementById('waterSwatches').children.length === 7"), 8, 0.15)
        time.sleep(0.5)
        st.eval("navMain.click()")
        info = json.loads(st.eval("JSON.stringify({ready:document.readyState,title:pageTitle.textContent,mainHidden:viewMain.hidden,appHidden:viewAppearance.hidden})"))
        log("settings init=%s" % info)
        check(info["ready"] == "complete" and info["title"] == "TickFlow" and info["mainHidden"] is False and info["appHidden"] is True,
              "设置页主视图就绪，外观子页初始隐藏")
        st.screenshot("cdp_settings_1_main.png")

        # 通用设置只缩放桌面钟面，预览比例与笔画参数保持不变。
        try:
            check_scale_gesture(clock, st, 115)
            check_scale_gesture(clock, st, 115, drag=True)
            check_scale_gesture(clock, st, 161, drag=True)
            check_scale_gesture(clock, st, 100)
            # 连续拖动阶段只合成画面，不重建位图，也不提交临时尺寸。
            original_width = clock.eval("face.width")
            original_mtime = os.stat(CONFIG).st_mtime_ns
            st.eval("""new Promise(resolve => {
              let current = 100;
              function step() {
                scaleRange.value = --current;
                scaleRange.dispatchEvent(new Event('input'));
                if (current > 50) requestAnimationFrame(step);
                else resolve(true);
              }
              requestAnimationFrame(step);
            })""")
            check(wait_until(lambda: clock.eval("Math.abs(face.getBoundingClientRect().width - 200) < 2"))
                  and clock.eval("face.width") == original_width
                  and os.stat(CONFIG).st_mtime_ns == original_mtime,
                  "拖动期间预览实时变化，画布尺寸和配置文件保持不变")
            st.eval("scaleRange.dispatchEvent(new Event('change'))")
            check(wait_until(lambda: (dump_cfg() or {}).get("appearance") == {**default_ap, "clockScale": 50}
                             and clock.eval("Math.abs(face.getBoundingClientRect().width-200)<=1 && Math.abs(face.width/face.height-400/170)<0.03")
                             and st.eval("scaleValue.value==='50%'")),
                  "数字等比缩小到 50%，其余设置保持不变")
        finally:
            st.eval("resetScale.click()")
        check(wait_until(lambda: (dump_cfg() or {}).get("appearance") == default_ap
                         and clock.eval("Math.abs(face.getBoundingClientRect().width-400)<=1")),
              "恢复原大小后回到 100%")

        # 2) 点「钟面外观」
        st.eval("document.getElementById('navAppearance').click()")
        time.sleep(0.35)
        info = json.loads(st.eval("JSON.stringify({title:pageTitle.textContent,mainHidden:viewMain.hidden,appHidden:viewAppearance.hidden,nav:document.getElementById('navAppearance').textContent})"))
        log("after nav=%s" % info)
        check(info["title"] == "TickFlow" and info["mainHidden"] is True and info["appHidden"] is False and "钟面外观" in info["nav"],
              "点击「钟面外观」切换到外观子页")
        st.screenshot("cdp_settings_2_appearance.png")

        # 3) 操作控件：胖度 100 / 暖橙 / 透明水感 / 波纹 100
        st.eval(
            "(function(){"
            "function setRange(id,v){var el=document.getElementById(id);el.focus();el.value=String(v);"
            "el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));}"
            "setRange('fatRange',100);"
            "document.querySelector('#outlineSwatches .swatch[data-id=\"orange\"]').click();"
            "navEffects.click();document.querySelector('#waterSwatches .swatch[data-id=\"clear\"]').click();"
            "setRange('waveRange',100);"
            "return 'ok';})()"
        )
        time.sleep(0.9)
        cfg = dump_cfg()
        ap = cfg.get("appearance", {})
        log("config.appearance after edits=%s" % ap)
        check(ap == {**default_ap, "fatness": 100, "outlineColor": "orange", "waterColor": "clear", "waveStrength": 100},
              "config.json 写入新外观（胖度100 / 暖橙 / 透明水感 / 波纹100）")
        with open(DEBUG, "r", encoding="utf-8") as f:
            dlog = f.read()
        check("settings: appearance -> fatness=100 outline=orange water=clear wave=100" in dlog,
              "debug.log 记录 appearance 更新")
        dom = json.loads(st.eval(
            "JSON.stringify({fatVal:fatRange.nextElementSibling.value,waveVal:waveRange.nextElementSibling.value,"
            "outline:[...outlineSwatches.children].filter(e=>e.getAttribute('aria-checked')==='true').map(e=>e.dataset.id),"
            "water:[...waterSwatches.children].filter(e=>e.getAttribute('aria-checked')==='true').map(e=>e.dataset.id),"
            "fatRange:fatRange.value,waveRange:waveRange.value})"
        ))
        log("settings dom after edits=%s" % dom)
        check(dom["outline"] == ["orange"] and dom["water"] == ["clear"] and dom["fatVal"] == "100" and dom["waveVal"] == "100"
              and dom["fatRange"] == "100" and dom["waveRange"] == "100",
              "设置页控件状态与文案同步（暖橙 / 透明水感 / 粗壮 / 涌动）")
        st.screenshot("cdp_settings_3_changed.png")

        # 4) 时钟页实时画面（经 settings-state 广播重绘）
        time.sleep(0.35)
        img1 = clock.screenshot("cdp_clock_1_orange_clear.png")
        o1 = orange_pixels(img1)
        log("clock orange pixels after edits=%d" % o1)
        check(o1 > 1500, "时钟实时重绘出暖橙轮廓（橙色像素 %d）" % o1)

        # 4b) 水色换成「炫彩」：设置页 → 配置 → 时钟画面出现高饱和彩色，且颜色随时间/水波流动
        st.eval("document.querySelector('#waterSwatches .swatch[data-id=\"holo\"]').click()")
        time.sleep(0.8)
        ap = dump_cfg().get("appearance", {})
        log("config.appearance after holo=%s" % ap)
        check(ap.get("waterColor") == "holo" and ap.get("outlineColor") == "orange" and ap.get("fatness") == 100,
              "config.json 写入炫彩水色（waterColor=holo，其余外观保持不变）")
        with open(DEBUG, "r", encoding="utf-8") as f:
            dlog = f.read()
        check("outline=orange water=holo wave=100" in dlog, "debug.log 记录 water=holo")
        dom = json.loads(st.eval(
            "JSON.stringify({water:[...waterSwatches.children].filter(e=>e.getAttribute('aria-checked')==='true').map(e=>e.dataset.id)})"
        ))
        check(dom["water"] == ["holo"], "设置页「炫彩」色板选中态正确")
        st.screenshot("cdp_settings_3b_holo.png")
        holo0 = clock.screenshot("cdp_clock_3_holo_t0.png")
        sat0, hues0 = holo_stats(holo0)
        time.sleep(0.75)
        holo1 = clock.screenshot("cdp_clock_4_holo_t1.png")
        sat1, hues1 = holo_stats(holo1)
        log("holo saturated pixels t0=%d t1=%d" % (sat0, sat1))
        check(sat0 > 1500 and sat1 > 1500, "时钟实时重绘出炫彩水面（高饱和像素 t0=%d t1=%d）" % (sat0, sat1))
        hs, hn = mean_hue_shift(hues0, hues1)
        log("holo mean hue shift over 0.75s = %.1f deg (common=%d px)" % (hs, hn))
        check(hn > 800 and hs > 8.0, "炫彩颜色随时间/水波流动（0.75s 内同像素色相平均变化 %.1f°，%d 个样本）" % (hs, hn))

        # 5) 重置动效和钟面
        # 真实鼠标点按钮会先把焦点移到按钮上（程序化 click 不会），这里同样先 focus 再 click
        st.eval("(function(){resetEffect.click();navAppearance.click();var b=document.getElementById('resetAppearanceBtn');b.focus();b.click();return 'ok';})()")
        time.sleep(0.8)
        ap = dump_cfg().get("appearance", {})
        log("config.appearance after reset=%s" % ap)
        check(ap == {**default_ap, "fatness": 25, "outlineColor": "black", "waterColor": "white", "waveStrength": 40},
              "「重置动效和钟面」把 config.json 写回默认")
        dom = json.loads(st.eval(
            "JSON.stringify({fatVal:fatRange.nextElementSibling.value,waveVal:waveRange.nextElementSibling.value,"
            "outline:[...outlineSwatches.children].filter(e=>e.getAttribute('aria-checked')==='true').map(e=>e.dataset.id),"
            "water:[...waterSwatches.children].filter(e=>e.getAttribute('aria-checked')==='true').map(e=>e.dataset.id),"
            "fatRange:fatRange.value,waveRange:waveRange.value})"
        ))
        log("settings dom after reset=%s" % dom)
        check(dom["outline"] == ["black"] and dom["water"] == ["white"] and dom["fatVal"] == "25" and dom["waveVal"] == "40"
              and dom["fatRange"] == "25" and dom["waveRange"] == "40",
              "恢复默认后设置页控件回到默认选中态（含两条滑块数值 25 / 40）")
        st.screenshot("cdp_settings_4_reset.png")
        time.sleep(0.35)
        img2 = clock.screenshot("cdp_clock_2_after_reset.png")
        o2 = orange_pixels(img2)
        log("clock orange pixels after reset=%d" % o2)
        check(o2 < 50, "恢复默认后时钟画面回到默认轮廓（橙色像素消失）")

        # 6) 返回主页面
        st.eval("navMain.click()")
        time.sleep(0.35)
        info = json.loads(st.eval("JSON.stringify({title:pageTitle.textContent,mainHidden:viewMain.hidden,appHidden:viewAppearance.hidden,nav:document.getElementById('navAppearance').textContent})"))
        log("after back=%s" % info)
        check(info["title"] == "TickFlow" and info["mainHidden"] is False and info["appHidden"] is True and "钟面外观" in info["nav"],
              "「通用设置」回到主页面")
        st.screenshot("cdp_settings_5_main_back.png")

        # 7) 还原测试前的用户外观（如有）
        if saved_ap != default_ap:
            clock.eval("window.__TAURI__.core.invoke('set_appearance_cmd', {appearance: %s})" % json.dumps(saved_ap))
            time.sleep(0.5)
            ap = dump_cfg().get("appearance", {})
            log("config.appearance restored=%s" % ap)
            check(ap == saved_ap, "测试结束后还原测试前的外观 %s" % saved_ap)

        st.close()
        clock.close()
        log("ALL CDP APPEARANCE CHECKS PASSED")
        return 0
    finally:
        # 结束带调试端口的实例，恢复为普通方式启动并留在桌面
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except Exception:
            pass
        kill_all()
        try:
            # 归档一份本次调试日志到 verify-output，再从 %APPDATA% 删掉（不把调试端口痕迹留在用户日志里）
            import shutil
            if os.path.exists(DEBUG):
                shutil.copyfile(DEBUG, os.path.join(OUT, "cdp_debug.log"))
            os.remove(DEBUG)
        except OSError:
            pass
        launch(None)
        time.sleep(1.5)


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    except Exception as e:
        log("ERROR: %r" % (e,))
        rc = 1
    try:
        with open(os.path.join(OUT, "cdp_appearance_report.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass
    sys.exit(rc)
