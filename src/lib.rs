//! TickFlow · Windows 透明桌面时钟

mod countdown;
#[cfg(windows)]
mod frame;
use countdown::Countdown;
use std::fs;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::Instant;

use serde::{Deserialize, Serialize};
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, WebviewUrl, WebviewWindow, WebviewWindowBuilder,
    WindowEvent, Wry,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

/// 配置保存在当前用户的漫游应用数据目录。
const CONFIG_DIR_NAME: &str = "TickFlow";
const CONFIG_FILE_NAME: &str = "config.json";
/// 首次启动/位置失效时，距主屏右上角的逻辑边距。
const DEFAULT_MARGIN_LOGICAL: f64 = 40.0;
/// 判定"记录的位置仍可见"所需的最小可见尺寸（物理像素）。
const MIN_VISIBLE_W: i32 = 80;
const MIN_VISIBLE_H: i32 = 40;

const CLOCK_LABEL: &str = "clock";
const SETTINGS_LABEL: &str = "settings";
const SETTINGS_TITLE: &str = "TickFlow 设置";
/// 设置窗口初始逻辑尺寸。
const SETTINGS_WIDTH: f64 = 600.0;
const SETTINGS_HEIGHT: f64 = 640.0;

const TRAY_ID: &str = "tickflow-tray";
const MENU_OPEN_SETTINGS: &str = "open_settings";
const MENU_TOGGLE_TOPMOST: &str = "toggle_topmost";
const MENU_TOGGLE_LOCK: &str = "toggle_lock";
const MENU_QUIT: &str = "quit";

pub struct AppState {
    pub config: Mutex<AppConfig>,
    countdown: Mutex<Countdown>,
    scale_preview: Mutex<Option<ScaleAnchor>>,
    clock_box: Mutex<ClockBox>,
    /// 托盘里的"窗口置顶"勾选项，用于与其它入口同步勾选态。
    pub topmost_item: Mutex<Option<CheckMenuItem<Wry>>>,
    /// 托盘里的"锁定"勾选项。
    pub lock_item: Mutex<Option<CheckMenuItem<Wry>>>,
    /// 当前已成功注册的全局快捷键（动作 -> 解析后的 Shortcut），回调里用于反查动作。
    pub registered: Mutex<Vec<(ShortcutAction, Shortcut)>>,
    /// 最近一次注册时失败（被系统/其它程序占用、无法解析）的动作。
    pub failed: Mutex<Vec<ShortcutAction>>,
    /// 设置页是否正在录制快捷键（录制期间本应用的全局快捷键全部暂停，避免被系统吞掉按键）。
    pub recording: Mutex<bool>,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
pub struct Position {
    pub x: i32,
    pub y: i32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct Shortcuts {
    pub open_settings: String,
    pub toggle_topmost: String,
    pub toggle_lock: String,
    pub quit: String,
    pub toggle_countdown: String,
    pub cancel_countdown: String,
}

impl Default for Shortcuts {
    fn default() -> Self {
        Self {
            open_settings: "Ctrl+Alt+S".into(),
            toggle_topmost: "Ctrl+Alt+T".into(),
            toggle_lock: "Ctrl+Alt+L".into(),
            quit: "Ctrl+Alt+Q".into(),
            toggle_countdown: "Ctrl+Alt+D".into(),
            cancel_countdown: "Ctrl+Alt+R".into(),
        }
    }
}

/// 全局快捷键对应的动作（设置页 `data-action`、配置字段映射都靠它）。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ShortcutAction {
    OpenSettings,
    ToggleTopmost,
    ToggleLock,
    Quit,
    ToggleCountdown,
    CancelCountdown,
}

impl ShortcutAction {
    const ALL: [ShortcutAction; 6] = [
        ShortcutAction::OpenSettings,
        ShortcutAction::ToggleTopmost,
        ShortcutAction::ToggleLock,
        ShortcutAction::Quit,
        ShortcutAction::ToggleCountdown,
        ShortcutAction::CancelCountdown,
    ];

    /// 与设置页 JS 约定的动作键名。
    fn key(self) -> &'static str {
        match self {
            Self::OpenSettings => "openSettings",
            Self::ToggleTopmost => "toggleTopmost",
            Self::ToggleLock => "toggleLock",
            Self::Quit => "quit",
            Self::ToggleCountdown => "toggleCountdown",
            Self::CancelCountdown => "cancelCountdown",
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::OpenSettings => "打开设置",
            Self::ToggleTopmost => "切换窗口置顶",
            Self::ToggleLock => "切换锁定（鼠标穿透）",
            Self::Quit => "退出应用",
            Self::ToggleCountdown => "开始 / 暂停 / 继续",
            Self::CancelCountdown => "取消倒计时",
        }
    }

    fn from_key(key: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|a| a.key() == key)
    }
}

impl Shortcuts {
    fn get(&self, action: ShortcutAction) -> &str {
        match action {
            ShortcutAction::OpenSettings => &self.open_settings,
            ShortcutAction::ToggleTopmost => &self.toggle_topmost,
            ShortcutAction::ToggleLock => &self.toggle_lock,
            ShortcutAction::Quit => &self.quit,
            ShortcutAction::ToggleCountdown => &self.toggle_countdown,
            ShortcutAction::CancelCountdown => &self.cancel_countdown,
        }
    }

    fn set(&mut self, action: ShortcutAction, value: String) {
        match action {
            ShortcutAction::OpenSettings => self.open_settings = value,
            ShortcutAction::ToggleTopmost => self.toggle_topmost = value,
            ShortcutAction::ToggleLock => self.toggle_lock = value,
            ShortcutAction::Quit => self.quit = value,
            ShortcutAction::ToggleCountdown => self.toggle_countdown = value,
            ShortcutAction::CancelCountdown => self.cancel_countdown = value,
        }
    }
}

/// 轮廓颜色的预设 id（与 `ui/clock.js` 的 `OUTLINE_COLORS` 对应）。
const OUTLINE_COLOR_IDS: [&str; 6] = ["black", "white", "gray", "blue", "orange", "rose"];
/// “秒”的水色预设 id（与 `ui/clock.js` 的 `WATER_COLORS` 对应；`clear` = 透明水感，`holo` = 炫彩）。
const WATER_COLOR_IDS: [&str; 7] = ["white", "clear", "holo", "ice", "mint", "amber", "rose"];

/// 外观设置：数字胖度 / 轮廓色 / 水色 / 水波纹强度。
/// 色值本身只存在于前端预设表里，配置只存预设 id。
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase", default)]
pub struct Appearance {
    pub clock_scale: u32,
    pub digit_style: String,
    pub seconds_effect: String,
    pub paper_palette: String,
    pub paper_size: u32,
    pub paper_drift: u32,
    pub paper_overflow: bool,
    pub water_overflow: bool,
    /// 波速百分档，50 对应原速，不改变秒数。
    pub wave_speed: u32,
    /// 胖度 0–100：0 = 原字形，100 = 在字形外再加粗约 4.5 逻辑像素。
    pub fatness: u32,
    /// 轮廓颜色 id：black / white / gray / blue / orange / rose。
    pub outline_color: String,
    /// 水色 id：white / clear / holo / ice / mint / amber / rose。
    pub water_color: String,
    /// 水波纹强度 0–100（0 = 平静水面）。
    pub wave_strength: u32,
}

impl Default for Appearance {
    fn default() -> Self {
        Self {
            clock_scale: 100,
            digit_style: "square".into(),
            seconds_effect: "water".into(),
            paper_palette: "fiesta".into(),
            paper_size: 50,
            paper_drift: 55,
            paper_overflow: true,
            water_overflow: true,
            wave_speed: 50,
            fatness: 25,
            outline_color: "black".into(),
            water_color: "white".into(),
            wave_strength: 40,
        }
    }
}

impl Appearance {
    /// 夹取数值并校验预设 id；未知 id 视为非法输入（加载时则退回默认外观）。
    fn sanitized(mut self) -> Result<Self, String> {
        if !matches!(self.digit_style.as_str(), "square" | "round") {
            self.digit_style = "square".into();
        }
        if !matches!(self.seconds_effect.as_str(), "water" | "confetti") {
            self.seconds_effect = "water".into();
        }
        if !matches!(
            self.paper_palette.as_str(),
            "fiesta" | "candy" | "aurora" | "sunset" | "gold"
        ) {
            self.paper_palette = "fiesta".into();
        }
        self.clock_scale = self.clock_scale.clamp(50, 200);
        self.paper_size = self.paper_size.min(100);
        self.paper_drift = self.paper_drift.min(100);
        self.wave_speed = self.wave_speed.min(100);
        self.fatness = self.fatness.min(100);
        self.wave_strength = self.wave_strength.min(100);
        if !OUTLINE_COLOR_IDS.contains(&self.outline_color.as_str()) {
            return Err(format!("未知的轮廓颜色选项: {}", self.outline_color));
        }
        if !WATER_COLOR_IDS.contains(&self.water_color.as_str()) {
            return Err(format!("未知的水色选项: {}", self.water_color));
        }
        Ok(self)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct AppConfig {
    pub version: u32,
    /// 窗口左上角（物理像素，虚拟桌面坐标）。None = 从未落盘。
    pub position: Option<Position>,
    pub always_on_top: bool,
    pub locked: bool,
    pub shortcuts: Shortcuts,
    pub countdown_minutes: u32,
    pub appearance: Appearance,
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            version: 1,
            position: None,
            always_on_top: true,
            locked: false,
            shortcuts: Shortcuts::default(),
            countdown_minutes: 25,
            appearance: Appearance::default(),
        }
    }
}

fn config_root(app: &AppHandle) -> PathBuf {
    let base = app
        .path()
        .config_dir()
        .unwrap_or_else(|_| PathBuf::from(std::env::var("APPDATA").unwrap_or_else(|_| ".".into())));
    base
}

fn config_path(app: &AppHandle) -> PathBuf {
    config_root(app)
        .join(CONFIG_DIR_NAME)
        .join(CONFIG_FILE_NAME)
}

fn load_config(app: &AppHandle) -> AppConfig {
    let path = config_path(app);
    // 首次启动时沿用旧版偏好，旧文件保持原样，已有 TickFlow 配置优先。
    let source = if path.exists() {
        path.clone()
    } else {
        config_root(app).join("桌面数字时钟").join(CONFIG_FILE_NAME)
    };
    match fs::read_to_string(&source) {
        Ok(text) => {
            let mut cfg = serde_json::from_str::<AppConfig>(&text).unwrap_or_default();
            cfg.countdown_minutes = cfg.countdown_minutes.clamp(1, 60);
            cfg.appearance = cfg.appearance.sanitized().unwrap_or_default();
            cfg
        }
        Err(_) => AppConfig::default(),
    }
}

/// 原子写入：先写临时文件，再整体替换，避免半截文件。
fn write_config(app: &AppHandle, cfg: &AppConfig) -> Result<(), String> {
    let path = config_path(app);
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir).map_err(|e| format!("创建配置目录失败: {e}"))?;
    }
    let json = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    let tmp = path.with_extension("json.tmp");
    fs::write(&tmp, json.as_bytes()).map_err(|e| format!("写入临时配置失败: {e}"))?;
    fs::rename(&tmp, &path).map_err(|e| format!("替换配置文件失败: {e}"))?;
    Ok(())
}

fn debug_log(app: &AppHandle, msg: &str) {
    use std::io::Write;
    let path = config_path(app).with_file_name("debug.log");
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(&path) {
        let _ = writeln!(f, "[{:?}] {}", std::time::SystemTime::now(), msg);
    }
}

#[derive(Clone, Copy)]
struct Rect {
    x: i32,
    y: i32,
    w: i32,
    h: i32,
}

fn monitor_rects(app: &AppHandle) -> Vec<Rect> {
    app.available_monitors()
        .map(|list| {
            list.iter()
                .map(|m| Rect {
                    x: m.position().x,
                    y: m.position().y,
                    w: m.size().width as i32,
                    h: m.size().height as i32,
                })
                .collect()
        })
        .unwrap_or_default()
}

// 字形和动效按 400 × 170 的设计尺寸等比绘制，小尺寸时仅为右键菜单保留高度。
fn clock_size(percent: u32, dpi: f64) -> tauri::PhysicalSize<u32> {
    let scale = percent as f64 / 100.0;
    tauri::LogicalSize::new(400.0 * scale, 170.0 * scale.max(1.0)).to_physical(dpi)
}

// 即使无边框窗口在激活或打印时被系统绘制了标题区域，也不让该区域
// 进入窗口裁剪区。额外高度由原生窗口承担，钟面和菜单不损失绘制空间。
fn clock_inset(dpi: f64) -> i32 {
    if cfg!(windows) {
        (48.0 * dpi).round() as i32
    } else {
        0
    }
}

// 原生窗口在启动时一次性留出 200% 的绘制空间。钟面框用窗口内逻辑坐标，
// 配置仍保存钟面框的屏幕物理坐标，兼容旧版位置和不同 DPI。
#[derive(Default, Clone, Copy, Serialize)]
struct ClockBox {
    // 钟面框到当前显示器工作区上沿的逻辑距离。与保存的窗口位置分开。
    #[serde(rename = "topGap")]
    top_gap: Option<f64>,
    x: f64,
    y: f64,
    w: f64,
    h: f64,
}

impl ClockBox {
    fn from_rect(rect: Rect, dpi: f64, gap: Option<i32>) -> Self {
        Self {
            top_gap: gap.map(|px| px as f64 / dpi),
            x: rect.x as f64 / dpi,
            y: rect.y as f64 / dpi,
            w: rect.w as f64 / dpi,
            h: rect.h as f64 / dpi,
        }
    }
    fn physical(self, dpi: f64) -> Rect {
        let px = |n: f64| (n * dpi).round() as i32;
        Rect {
            x: px(self.x),
            y: px(self.y),
            w: px(self.w),
            h: px(self.h),
        }
    }
}

// WebView 的透明像素也可能接收点击。只在手势期间放开区域，
// 结束后将可见和可点击范围同时限制回钟面框，避免挡住桌面。
#[cfg(windows)]
fn clip_clock(window: &WebviewWindow, rect: Rect) -> tauri::Result<()> {
    use windows_sys::Win32::Graphics::Gdi::{
        CreateRectRgn, DeleteObject, RedrawWindow, SetWindowRgn, RDW_ALLCHILDREN, RDW_INVALIDATE,
        RDW_UPDATENOW,
    };
    let hwnd = window.hwnd()?.0;
    // SAFETY: hwnd 属于当前时钟。SetWindowRgn 成功后由系统接管区域句柄。
    unsafe {
        let region = CreateRectRgn(rect.x, rect.y, rect.x + rect.w, rect.y + rect.h);
        if region.is_null() {
            return Err(std::io::Error::last_os_error().into());
        }
        if SetWindowRgn(hwnd, region, 1) == 0 {
            let err = std::io::Error::last_os_error();
            DeleteObject(region);
            return Err(err.into());
        }
        // 分层（透明）窗口改可见区域后，WebView 不会重画新露出的那块区域，
        // 合成器会继续用上一帧的图块，透明窗口上就留下一条色带。
        // 强制整棵子窗口树立即重画，让新区域按当前内容重新合成。
        RedrawWindow(
            hwnd,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
            RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW,
        );
    }
    Ok(())
}

#[cfg(not(windows))]
fn clip_clock(_: &WebviewWindow, _: Rect) -> tauri::Result<()> {
    Ok(())
}

#[derive(Clone, Copy)]
struct ScaleAnchor {
    initial: Rect,
    area: Option<Rect>,
    dpi: f64,
}

impl ScaleAnchor {
    fn capture(window: &WebviewWindow, initial: Rect) -> tauri::Result<Self> {
        let area = window.current_monitor()?.map(|m| {
            let a = m.work_area();
            Rect {
                x: a.position.x,
                y: a.position.y,
                w: a.size.width as i32,
                h: a.size.height as i32,
            }
        });
        Ok(Self {
            initial,
            area,
            dpi: window.scale_factor()?,
        })
    }

    fn local(window: &WebviewWindow, state: &AppState) -> tauri::Result<Self> {
        let pos = window.outer_position()?;
        let dpi = window.scale_factor()?;
        let initial = state.clock_box.lock().unwrap().physical(dpi);
        let mut anchor = Self::capture(window, initial)?;
        if let Some(area) = &mut anchor.area {
            area.x -= pos.x;
            area.y -= pos.y;
        }
        Ok(anchor)
    }

    fn view(self, rect: Rect) -> ClockBox {
        ClockBox::from_rect(rect, self.dpi, self.area.map(|area| rect.y - area.y))
    }

    fn local_bounds(self, percent: u32) -> Rect {
        let mut r = self.bounds(percent);
        let frame = clock_size(200, self.dpi);
        r.x = r.x.clamp(0, frame.width as i32 - r.w);
        let top = clock_inset(self.dpi);
        r.y = r.y.clamp(top, top + frame.height as i32 - r.h);
        r
    }

    fn bounds(self, percent: u32) -> Rect {
        let pos = self.initial;
        let size = clock_size(percent, self.dpi);
        let area = self.area;
        // 贴边时固定原边，其余位置固定中心。分别取整，来回缩放时避免逐步偏移。
        let fit = |origin: i32, before: u32, after: u32, bounds: Option<(i32, u32)>| {
            let centered = origin + (before / 2) as i32 - (after / 2) as i32;
            let Some((start, available)) = bounds else {
                return centered;
            };
            let end = start + available as i32;
            if after > available {
                start + (available as i32 - after as i32) / 2
            } else if origin == start {
                start
            } else if origin + before as i32 == end {
                end - after as i32
            } else {
                centered.clamp(start, end - after as i32)
            }
        };
        let x = fit(
            pos.x,
            pos.w as u32,
            size.width,
            area.map(|a| (a.x, a.w as u32)),
        );
        let y = fit(
            pos.y,
            pos.h as u32,
            size.height,
            area.map(|a| (a.y, a.h as u32)),
        );
        Rect {
            x,
            y,
            w: size.width as i32,
            h: size.height as i32,
        }
    }
}

// 只在首次显示前调整原生窗口。后续点击、拖动和提交共用同一坐标系。
fn prepare_clock(
    window: &WebviewWindow,
    target: Position,
    percent: u32,
) -> tauri::Result<ClockBox> {
    window.set_position(PhysicalPosition::new(target.x, target.y))?;
    let dpi = window.scale_factor()?;
    let size = clock_size(percent, dpi);
    let initial = Rect {
        x: target.x,
        y: target.y,
        w: size.width as i32,
        h: size.height as i32,
    };
    let anchor = ScaleAnchor::capture(window, initial)?;
    let frame = anchor.bounds(200);
    let local = Rect {
        x: (target.x - frame.x).clamp(0, frame.w - initial.w),
        y: clock_inset(dpi) + (target.y - frame.y).clamp(0, frame.h - initial.h),
        ..initial
    };
    let mut native = clock_size(200, dpi);
    native.height += clock_inset(dpi) as u32;
    window.set_size(native)?;
    window.set_position(PhysicalPosition::new(
        target.x - local.x,
        target.y - local.y,
    ))?;
    clip_clock(window, local)?;
    Ok(ClockBox::from_rect(
        local,
        dpi,
        anchor.area.map(|area| target.y - area.y),
    ))
}

#[tauri::command]
fn preview_scale_cmd(app: AppHandle, percent: u32) -> tauri::Result<()> {
    let window = app
        .get_webview_window(CLOCK_LABEL)
        .ok_or(tauri::Error::WindowNotFound)?;
    let state = app.state::<AppState>();
    let current = *state.scale_preview.lock().unwrap();
    let anchor = match current {
        Some(anchor) => anchor,
        None => {
            let anchor = ScaleAnchor::local(&window, &state)?;
            let size = clock_size(200, anchor.dpi);
            clip_clock(
                &window,
                Rect {
                    x: 0,
                    y: clock_inset(anchor.dpi),
                    w: size.width as i32,
                    h: size.height as i32,
                },
            )?;
            *state.scale_preview.lock().unwrap() = Some(anchor);
            anchor
        }
    };
    let target = anchor.local_bounds(percent.clamp(50, 200));
    window.emit("scale-preview", anchor.view(target))
}

fn resize_clock(app: &AppHandle, percent: u32) -> tauri::Result<Position> {
    let window = app
        .get_webview_window(CLOCK_LABEL)
        .ok_or(tauri::Error::WindowNotFound)?;
    let state = app.state::<AppState>();
    let current = state.scale_preview.lock().unwrap().take();
    let anchor = match current {
        Some(a) => a,
        None => ScaleAnchor::local(&window, &state)?,
    };
    let pos = window.outer_position()?;
    let rect = anchor.local_bounds(percent);
    let view = anchor.view(rect);
    clip_clock(&window, rect)?;
    *state.clock_box.lock().unwrap() = view;
    window.emit("scale-commit", view)?;
    Ok(Position {
        x: pos.x + rect.x,
        y: pos.y + rect.y,
    })
}

/// 决定窗口初始位置：上次位置仍可见则沿用，否则放到主屏右上角（留边距）。
fn resolve_initial_position(
    app: &AppHandle,
    window: &WebviewWindow,
    saved: Option<Position>,
    percent: u32,
) -> Position {
    let size = clock_size(percent, window.scale_factor().unwrap_or(1.0));
    let (w, h) = (size.width as i32, size.height as i32);
    let monitors = monitor_rects(app);

    if let Some(p) = saved {
        let visible = monitors.iter().any(|m| {
            let ix = (p.x + w).min(m.x + m.w) - p.x.max(m.x);
            let iy = (p.y + h).min(m.y + m.h) - p.y.max(m.y);
            ix >= MIN_VISIBLE_W && iy >= MIN_VISIBLE_H
        });
        if visible {
            return p;
        }
    }

    // 默认位置：主屏右上角附近。
    let primary = app.primary_monitor().ok().flatten().or_else(|| {
        app.available_monitors()
            .ok()
            .and_then(|v| v.into_iter().next())
    });
    let scale = window.scale_factor().unwrap_or(1.0);
    let margin = (DEFAULT_MARGIN_LOGICAL * scale).round() as i32;
    if let Some(m) = primary {
        return Position {
            x: m.position().x + m.size().width as i32 - w - margin,
            y: m.position().y + margin,
        };
    }
    Position { x: 40, y: 40 }
}

// ---------------------------------------------------------------------------
// 设置窗口状态（推送给设置页 + 命令返回值）
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct ShortcutItem {
    action: &'static str,
    label: &'static str,
    accelerator: String,
    failed: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct SettingsState {
    countdown_minutes: u32,
    countdown: Option<TimerSnapshot>,
    always_on_top: bool,
    locked: bool,
    shortcuts: Vec<ShortcutItem>,
    appearance: Appearance,
}

fn settings_state(app: &AppHandle) -> SettingsState {
    let state = app.state::<AppState>();
    let cfg = state.config.lock().unwrap();
    let failed = state.failed.lock().unwrap();
    SettingsState {
        countdown_minutes: cfg.countdown_minutes,
        countdown: timer_snapshot(&state),
        always_on_top: cfg.always_on_top,
        locked: cfg.locked,
        appearance: cfg.appearance.clone(),
        shortcuts: ShortcutAction::ALL
            .iter()
            .map(|&action| ShortcutItem {
                action: action.key(),
                label: action.label(),
                accelerator: cfg.shortcuts.get(action).to_string(),
                failed: failed.contains(&action),
            })
            .collect(),
    }
}

/// 把最新状态广播给所有已打开的窗口（设置页监听 `settings-state`；没有监听者时是无害的空操作）。
fn broadcast_state(app: &AppHandle) {
    let _ = app.emit("settings-state", settings_state(app));
}

// ---------------------------------------------------------------------------
// 全局快捷键：注册 / 注销（唯一入口 register_all_shortcuts）
// ---------------------------------------------------------------------------

/// 注销本应用注册的全部全局快捷键，并清空已注册表。
fn unregister_all_shortcuts(app: &AppHandle) {
    let state = app.state::<AppState>();
    state.registered.lock().unwrap().clear();
    if let Err(e) = app.global_shortcut().unregister_all() {
        debug_log(app, &format!("unregister_all shortcuts failed: {e}"));
    }
}

/// 按当前配置（重新）注册全部全局快捷键。
/// 空字符串 = 已清除（不注册）；被系统/其它程序占用或无法解析的动作记入 `failed`，不影响其余热键。
fn register_all_shortcuts(app: &AppHandle) {
    unregister_all_shortcuts(app);

    let shortcuts_cfg = {
        let state = app.state::<AppState>();
        let cfg = state.config.lock().unwrap();
        cfg.shortcuts.clone()
    };

    let mut registered: Vec<(ShortcutAction, Shortcut)> = Vec::new();
    let mut failed: Vec<ShortcutAction> = Vec::new();
    let gs = app.global_shortcut();
    for action in ShortcutAction::ALL {
        let accelerator = shortcuts_cfg.get(action).trim().to_string();
        if accelerator.is_empty() {
            continue;
        }
        let shortcut: Shortcut = match accelerator.parse() {
            Ok(sc) => sc,
            Err(e) => {
                failed.push(action);
                debug_log(
                    app,
                    &format!(
                        "shortcut parse failed ({} = {:?}): {e}",
                        action.key(),
                        accelerator
                    ),
                );
                continue;
            }
        };
        match gs.register(shortcut) {
            Ok(()) => registered.push((action, shortcut)),
            Err(e) => {
                failed.push(action);
                debug_log(
                    app,
                    &format!(
                        "shortcut register failed ({} = {:?}): {e}",
                        action.key(),
                        accelerator
                    ),
                );
            }
        }
    }

    debug_log(
        app,
        &format!(
            "shortcuts registered: {} ok, {} failed",
            registered.len(),
            failed.len()
        ),
    );
    let state = app.state::<AppState>();
    *state.registered.lock().unwrap() = registered;
    *state.failed.lock().unwrap() = failed;
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct TimerSnapshot {
    duration_ms: u64,
    remaining_ms: i64,
    paused: bool,
}

fn timer_snapshot(state: &AppState) -> Option<TimerSnapshot> {
    state.countdown.lock().unwrap().sample(Instant::now()).map(
        |(duration_ms, remaining_ms, paused)| TimerSnapshot {
            duration_ms,
            remaining_ms,
            paused,
        },
    )
}

fn control_countdown(app: &AppHandle, cancel: bool) {
    let state = app.state::<AppState>();
    let minutes = state.config.lock().unwrap().countdown_minutes;
    {
        let mut timer = state.countdown.lock().unwrap();
        if cancel {
            *timer = Countdown::Idle;
        } else {
            timer.toggle(Instant::now(), minutes);
        }
    }
    broadcast_state(app);
}

#[tauri::command]
fn countdown_cmd(app: AppHandle, cancel: bool) {
    control_countdown(&app, cancel);
}

#[tauri::command]
fn set_countdown_minutes_cmd(app: AppHandle, minutes: u32) -> Result<(), String> {
    let state = app.state::<AppState>();
    {
        let mut cfg = state.config.lock().unwrap();
        let previous = cfg.countdown_minutes;
        cfg.countdown_minutes = minutes.clamp(1, 60);
        if let Err(e) = write_config(&app, &cfg) {
            cfg.countdown_minutes = previous;
            return Err(e);
        }
    }
    broadcast_state(&app);
    Ok(())
}

fn handle_shortcut_action(app: &AppHandle, action: ShortcutAction) {
    match action {
        ShortcutAction::OpenSettings => open_settings(app),
        ShortcutAction::ToggleCountdown => control_countdown(app, false),
        ShortcutAction::CancelCountdown => control_countdown(app, true),
        ShortcutAction::ToggleTopmost => {
            toggle_topmost(app);
        }
        ShortcutAction::ToggleLock => {
            toggle_lock(app);
        }
        ShortcutAction::Quit => {
            debug_log(app, "quit requested from global shortcut");
            app.exit(0);
        }
    }
}

// ---------------------------------------------------------------------------
// 设置窗口：独立普通窗口（不透明、系统标题栏、可关闭；同一时刻只存在一个）
// ---------------------------------------------------------------------------

fn open_settings(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(SETTINGS_LABEL) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
        debug_log(app, "settings window already exists -> show + focus");
        return;
    }

    let built = WebviewWindowBuilder::new(
        app,
        SETTINGS_LABEL,
        WebviewUrl::App(PathBuf::from("settings.html")),
    )
    .title(SETTINGS_TITLE)
    .inner_size(SETTINGS_WIDTH, SETTINGS_HEIGHT)
    .min_inner_size(520.0, 420.0)
    .resizable(true)
    .maximizable(false)
    .center()
    .focused(true)
    .always_on_top(false)
    .decorations(true)
    .transparent(false)
    .shadow(true)
    .build();

    match built {
        Ok(window) => {
            debug_log(app, "settings window created");
            // 从托盘/全局热键打开时本进程不是前台进程，Windows 前台锁定策略可能让新窗口
            // 只闪一下任务栏而停在其它窗口后面；set_focus 内部会处理前台权限，再延迟补一次。
            let _ = window.set_focus();
            let focus_window = window.clone();
            std::thread::spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(150));
                let _ = focus_window.set_focus();
            });
            let handle = app.clone();
            window.on_window_event(move |event| {
                if let WindowEvent::Destroyed = event {
                    let handle = handle.clone();
                    let state = handle.state::<AppState>();
                    if state.scale_preview.lock().unwrap().is_some() {
                        let scale = state.config.lock().unwrap().appearance.clock_scale;
                        let _ = resize_clock(&handle, scale);
                    }
                    let was_recording = {
                        let state = handle.state::<AppState>();
                        let mut rec = state.recording.lock().unwrap();
                        std::mem::replace(&mut *rec, false)
                    };
                    debug_log(
                        &handle,
                        &format!("settings window destroyed (was_recording={was_recording})"),
                    );
                    if was_recording {
                        // 录制中直接关窗：兜底恢复全局快捷键注册，避免热键永久失效。
                        register_all_shortcuts(&handle);
                        broadcast_state(&handle);
                    }
                }
            });
        }
        Err(e) => debug_log(app, &format!("settings window create failed: {e}")),
    }
}

// ---------------------------------------------------------------------------
// 置顶 / 锁定：唯一的状态变更入口（托盘菜单、时钟右键菜单、设置页、全局快捷键都走这里）
// ---------------------------------------------------------------------------

fn set_always_on_top(app: &AppHandle, value: bool) {
    if let Some(window) = app.get_webview_window(CLOCK_LABEL) {
        if let Err(e) = window.set_always_on_top(value) {
            debug_log(app, &format!("set_always_on_top({value}) failed: {e}"));
        }
    }
    let state = app.state::<AppState>();
    {
        let mut cfg = state.config.lock().unwrap();
        if cfg.always_on_top != value {
            cfg.always_on_top = value;
            let _ = write_config(app, &cfg);
        }
    }
    let item = state.topmost_item.lock().unwrap().clone();
    if let Some(item) = item {
        let _ = item.set_checked(value);
    }
    debug_log(app, &format!("alwaysOnTop -> {value}"));
    broadcast_state(app);
}

/// 锁定 = 不可移动 + 不可点击 + 鼠标事件穿透：整窗开启 ignore cursor events 后，
/// 鼠标左右键/双击/滚轮/悬停全部直接落到下方窗口。
fn set_locked(app: &AppHandle, value: bool) {
    if let Some(window) = app.get_webview_window(CLOCK_LABEL) {
        if let Err(e) = window.set_ignore_cursor_events(value) {
            debug_log(
                app,
                &format!("set_ignore_cursor_events({value}) failed: {e}"),
            );
        }
    }
    let state = app.state::<AppState>();
    {
        let mut cfg = state.config.lock().unwrap();
        if cfg.locked != value {
            cfg.locked = value;
            let _ = write_config(app, &cfg);
        }
    }
    let item = state.lock_item.lock().unwrap().clone();
    if let Some(item) = item {
        let _ = item.set_checked(value);
    }
    debug_log(app, &format!("locked -> {value}"));
    broadcast_state(app);
}

fn toggle_topmost(app: &AppHandle) -> bool {
    let next = !app.state::<AppState>().config.lock().unwrap().always_on_top;
    set_always_on_top(app, next);
    next
}

fn toggle_lock(app: &AppHandle) -> bool {
    let next = !app.state::<AppState>().config.lock().unwrap().locked;
    set_locked(app, next);
    next
}

// ---------------------------------------------------------------------------
// 前端命令
// ---------------------------------------------------------------------------

#[tauri::command]
fn debug_log_from_frontend(app: AppHandle, msg: String) {
    debug_log(&app, &format!("[frontend] {msg}"));
}

/// 原生窗口拖动（在字形上按下左键时调用）。锁定态下直接忽略。
#[tauri::command]
fn start_dragging(window: WebviewWindow) -> Result<(), String> {
    let app = window.app_handle().clone();
    if app
        .state::<AppState>()
        .scale_preview
        .lock()
        .unwrap()
        .is_some()
        || app.state::<AppState>().config.lock().unwrap().locked
    {
        debug_log(&app, "start_dragging ignored: locked");
        return Ok(());
    }
    debug_log(&app, "start_dragging: command entered");
    let r = window.start_dragging().map_err(|e| e.to_string());
    debug_log(&app, &format!("start_dragging: returned {:?}", r));
    r
}

/// 首帧绘制完成后由前端调用，显示窗口。
#[tauri::command]
fn show_window(window: WebviewWindow) -> Result<(), String> {
    window.show().map_err(|e| e.to_string())
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct ClockState {
    countdown: Option<TimerSnapshot>,
    clock_box: ClockBox,
    position: Option<Position>,
    always_on_top: bool,
    locked: bool,
    appearance: Appearance,
}

#[tauri::command]
fn get_state(state: tauri::State<'_, AppState>) -> ClockState {
    let cfg = state.config.lock().unwrap();
    ClockState {
        countdown: timer_snapshot(&state),
        clock_box: *state.clock_box.lock().unwrap(),
        position: cfg.position,
        always_on_top: cfg.always_on_top,
        locked: cfg.locked,
        appearance: cfg.appearance.clone(),
    }
}

/// 时钟右键菜单 / 托盘：切换置顶，返回新状态。
#[tauri::command]
fn toggle_topmost_cmd(app: AppHandle) -> bool {
    toggle_topmost(&app)
}

/// 时钟右键菜单 / 托盘：切换锁定，返回新状态。
#[tauri::command]
fn toggle_lock_cmd(app: AppHandle) -> bool {
    toggle_lock(&app)
}

/// 时钟右键菜单：打开设置窗口。
/// 必须用 async：同步命令跑在主线程上，在 IPC 回调里同步 build 新 WebView 会把事件循环
/// 卡死（设置窗口永远不出现）；async 命令在线程池执行，build 再回到主线程事件循环创建。
#[tauri::command]
async fn open_settings_cmd(app: AppHandle) {
    debug_log(&app, "open settings requested from clock context menu");
    open_settings(&app);
}

/// 设置页：读取完整设置状态（置顶 / 锁定 / 快捷键及注册失败标记）。
#[tauri::command]
fn get_settings_state_cmd(app: AppHandle) -> SettingsState {
    settings_state(&app)
}

/// 设置页：切换置顶。
#[tauri::command]
fn set_always_on_top_cmd(app: AppHandle, value: bool) -> SettingsState {
    debug_log(&app, &format!("settings: set alwaysOnTop -> {value}"));
    set_always_on_top(&app, value);
    settings_state(&app)
}

/// 设置页：切换锁定。
#[tauri::command]
fn set_locked_cmd(app: AppHandle, value: bool) -> SettingsState {
    debug_log(&app, &format!("settings: set locked -> {value}"));
    set_locked(&app, value);
    settings_state(&app)
}

/// 更新数字大小、外观及读秒动效，
/// 立即写配置并广播 `settings-state`（时钟窗口监听后实时重绘）。
#[tauri::command]
fn set_appearance_cmd(app: AppHandle, appearance: Appearance) -> Result<SettingsState, String> {
    let next = appearance.sanitized()?;
    let state = app.state::<AppState>();
    let old_scale = state.config.lock().unwrap().appearance.clock_scale;
    // 移动窗口会触发 Moved 回调，该回调也需要配置锁。
    let previewing = state.scale_preview.lock().unwrap().is_some();
    let position = if previewing || next.clock_scale != old_scale {
        Some(resize_clock(&app, next.clock_scale).map_err(|e| format!("调整时钟大小失败：{e}"))?)
    } else {
        None
    };
    {
        let mut cfg = state.config.lock().unwrap();
        let old = cfg.appearance.clone();
        let old_pos = cfg.position;
        if position.is_some() {
            cfg.position = position;
        }
        cfg.appearance = next.clone();
        if let Err(e) = write_config(&app, &cfg) {
            cfg.appearance = old;
            cfg.position = old_pos;
            drop(cfg);
            if next.clock_scale != old_scale {
                let _ = resize_clock(&app, old_scale);
            }
            return Err(format!("保存配置失败：{e}"));
        }
    }
    debug_log(
        &app,
        &format!(
            "settings: appearance -> fatness={} outline={} water={} wave={}",
            next.fatness, next.outline_color, next.water_color, next.wave_strength
        ),
    );
    broadcast_state(&app);
    Ok(settings_state(&app))
}

/// 设置页（外观子页）：恢复默认外观。
#[tauri::command]
fn reset_appearance_cmd(app: AppHandle) -> Result<SettingsState, String> {
    debug_log(&app, "appearance reset to defaults");
    set_appearance_cmd(app, Appearance::default())
}

/// 设置页：修改/清除某一项快捷键。
/// - `accelerator` 为空字符串 = 清除该项；
/// - 应用内重复 / 无法解析 / 被其他程序占用（注册失败）时返回 Err，配置回滚为原键。
#[tauri::command]
fn set_shortcut_cmd(
    app: AppHandle,
    action: String,
    accelerator: String,
) -> Result<SettingsState, String> {
    let act =
        ShortcutAction::from_key(&action).ok_or_else(|| format!("未知的快捷键动作: {action}"))?;
    let new_accel = accelerator.trim().to_string();

    // 1) 校验：解析 + 应用内查重（在动配置之前）
    let parsed_new: Option<Shortcut> = if new_accel.is_empty() {
        None
    } else {
        let sc: Shortcut = new_accel
            .parse()
            .map_err(|e| format!("无效的快捷键组合「{new_accel}」：{e}"))?;
        let state = app.state::<AppState>();
        let cfg = state.config.lock().unwrap();
        for other in ShortcutAction::ALL {
            if other == act {
                continue;
            }
            let other_accel = cfg.shortcuts.get(other).trim();
            if other_accel.is_empty() {
                continue;
            }
            if let Ok(other_sc) = other_accel.parse::<Shortcut>() {
                if other_sc == sc {
                    return Err(format!(
                        "「{new_accel}」已分配给「{}」，请换一个组合键。",
                        other.label()
                    ));
                }
            }
        }
        Some(sc)
    };

    // 2) 写入配置（保存失败则回滚内存状态）
    let old_accel = {
        let state = app.state::<AppState>();
        let mut cfg = state.config.lock().unwrap();
        let old = cfg.shortcuts.get(act).to_string();
        cfg.shortcuts.set(act, new_accel.clone());
        if let Err(e) = write_config(&app, &cfg) {
            cfg.shortcuts.set(act, old.clone());
            return Err(format!("保存配置失败：{e}"));
        }
        old
    };

    let recording = *app.state::<AppState>().recording.lock().unwrap();
    if recording {
        // 录制期间本应用的全局热键处于暂停状态：单独试注册一次检测是否被系统/其它程序占用，
        // 成功后立刻注销（等待 end_shortcut_recording_cmd 统一恢复注册）。
        if let Some(sc) = parsed_new {
            if app.global_shortcut().register(sc).is_ok() {
                let _ = app.global_shortcut().unregister(sc);
            } else {
                restore_shortcut_config(&app, act, &old_accel);
                broadcast_state(&app);
                let msg = format!(
                    "无法注册「{new_accel}」：该组合键可能已被系统或其他程序占用，已保留原快捷键。"
                );
                debug_log(&app, &msg);
                return Err(msg);
            }
        }
        app.state::<AppState>()
            .failed
            .lock()
            .unwrap()
            .retain(|a| *a != act);
        debug_log(
            &app,
            &format!(
                "shortcut changed during recording: {} = {:?} (old {:?})",
                act.key(),
                new_accel,
                old_accel
            ),
        );
        broadcast_state(&app);
        return Ok(settings_state(&app));
    }

    // 3) 非录制状态：立即重新注册全部快捷键
    register_all_shortcuts(&app);
    let failed_now = app
        .state::<AppState>()
        .failed
        .lock()
        .unwrap()
        .contains(&act);
    if !new_accel.is_empty() && failed_now {
        // 注册失败（被其他程序占用）：回滚到原快捷键并重新注册
        restore_shortcut_config(&app, act, &old_accel);
        register_all_shortcuts(&app);
        broadcast_state(&app);
        let msg = format!(
            "无法注册「{new_accel}」：该组合键可能已被系统或其他程序占用，已保留原快捷键。"
        );
        debug_log(&app, &msg);
        return Err(msg);
    }

    debug_log(
        &app,
        &format!(
            "shortcut set: {} = {:?} (old {:?})",
            act.key(),
            new_accel,
            old_accel
        ),
    );
    broadcast_state(&app);
    Ok(settings_state(&app))
}

fn restore_shortcut_config(app: &AppHandle, action: ShortcutAction, old_accel: &str) {
    let state = app.state::<AppState>();
    let mut cfg = state.config.lock().unwrap();
    cfg.shortcuts.set(action, old_accel.to_string());
    let _ = write_config(app, &cfg);
}

/// 设置页：恢复默认快捷键（Ctrl+Alt+S / T / L / Q）。
#[tauri::command]
fn reset_shortcuts_cmd(app: AppHandle) -> SettingsState {
    {
        let state = app.state::<AppState>();
        *state.recording.lock().unwrap() = false;
        let mut cfg = state.config.lock().unwrap();
        cfg.shortcuts = Shortcuts::default();
        let _ = write_config(&app, &cfg);
    }
    register_all_shortcuts(&app);
    debug_log(&app, "shortcuts reset to defaults");
    broadcast_state(&app);
    settings_state(&app)
}

/// 设置页：开始录制快捷键 -> 暂停本应用全部全局热键（否则按键会被系统直接吞掉）。
#[tauri::command]
fn begin_shortcut_recording_cmd(app: AppHandle) {
    {
        let state = app.state::<AppState>();
        *state.recording.lock().unwrap() = true;
    }
    unregister_all_shortcuts(&app);
    debug_log(&app, "shortcut recording started: global shortcuts paused");
}

/// 设置页：结束录制 -> 按当前配置重新注册全部全局热键。
#[tauri::command]
fn end_shortcut_recording_cmd(app: AppHandle) {
    let was_recording = {
        let state = app.state::<AppState>();
        let mut rec = state.recording.lock().unwrap();
        std::mem::replace(&mut *rec, false)
    };
    if was_recording {
        register_all_shortcuts(&app);
        debug_log(
            &app,
            "shortcut recording ended: global shortcuts re-registered",
        );
        broadcast_state(&app);
    }
}

/// 退出应用（真正结束进程，托盘图标一并消失）。
#[tauri::command]
fn quit_app(app: AppHandle) {
    debug_log(&app, "quit requested from settings/clock UI");
    app.exit(0);
}

fn build_tray(app: &tauri::App, cfg: &AppConfig) -> tauri::Result<()> {
    let settings_item = MenuItem::with_id(app, MENU_OPEN_SETTINGS, "设置…", true, None::<&str>)?;
    let sep_top = PredefinedMenuItem::separator(app)?;
    let topmost_item = CheckMenuItem::with_id(
        app,
        MENU_TOGGLE_TOPMOST,
        "窗口置顶",
        true,
        cfg.always_on_top,
        None::<&str>,
    )?;
    let lock_item = CheckMenuItem::with_id(
        app,
        MENU_TOGGLE_LOCK,
        "锁定（不可移动 · 鼠标穿透）",
        true,
        cfg.locked,
        None::<&str>,
    )?;
    let sep_bottom = PredefinedMenuItem::separator(app)?;
    let quit_item = MenuItem::with_id(app, MENU_QUIT, "退出应用", true, None::<&str>)?;
    let menu = Menu::with_items(
        app,
        &[
            &settings_item,
            &sep_top,
            &topmost_item,
            &lock_item,
            &sep_bottom,
            &quit_item,
        ],
    )?;

    {
        let state = app.state::<AppState>();
        *state.topmost_item.lock().unwrap() = Some(topmost_item.clone());
        *state.lock_item.lock().unwrap() = Some(lock_item.clone());
    }

    let mut builder = TrayIconBuilder::with_id(TRAY_ID)
        .menu(&menu)
        .tooltip("TickFlow — 桌面数字时钟")
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| {
            let id = event.id().as_ref();
            debug_log(app, &format!("tray menu event: {id}"));
            match id {
                MENU_OPEN_SETTINGS => {
                    debug_log(app, "open settings requested from tray menu");
                    open_settings(app);
                }
                MENU_TOGGLE_TOPMOST => {
                    toggle_topmost(app);
                }
                MENU_TOGGLE_LOCK => {
                    toggle_lock(app);
                }
                MENU_QUIT => {
                    debug_log(app, "quit requested from tray menu");
                    app.exit(0);
                }
                _ => {}
            }
        })
        .on_tray_icon_event(|tray, event| {
            let open_settings_now = match event {
                TrayIconEvent::Click {
                    button: MouseButton::Left,
                    button_state: MouseButtonState::Up,
                    ..
                } => true,
                TrayIconEvent::DoubleClick {
                    button: MouseButton::Left,
                    ..
                } => true,
                _ => false,
            };
            if open_settings_now {
                let app = tray.app_handle();
                debug_log(app, "tray icon left click -> open settings");
                open_settings(app);
            }
        });

    if let Some(icon) = app.default_window_icon().cloned() {
        builder = builder.icon(icon);
    }
    builder.build(app)?;
    debug_log(app.handle(), "tray icon built");
    Ok(())
}

pub fn run() {
    tauri::Builder::default()
        // 单实例插件必须最先注册：第二次启动不会再开一个时钟，而是触发这里的回调。
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            debug_log(app, "second instance launched -> ignored (single-instance)");
            if let Some(window) = app.get_webview_window(CLOCK_LABEL) {
                let _ = window.show();
            }
        }))
        // 全局快捷键插件：所有热键在 setup 里按配置统一注册（register_all_shortcuts）。
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| {
                    if event.state != ShortcutState::Pressed {
                        return;
                    }
                    let action = {
                        let state = app.state::<AppState>();
                        let registered = state.registered.lock().unwrap();
                        registered
                            .iter()
                            .find(|(_, sc)| sc == shortcut)
                            .map(|(action, _)| *action)
                    };
                    let Some(action) = action else { return };
                    debug_log(app, &format!("global shortcut pressed: {}", action.key()));
                    handle_shortcut_action(app, action);
                })
                .build(),
        )
        .invoke_handler(tauri::generate_handler![
            start_dragging,
            show_window,
            get_state,
            toggle_topmost_cmd,
            toggle_lock_cmd,
            open_settings_cmd,
            get_settings_state_cmd,
            set_always_on_top_cmd,
            set_locked_cmd,
            countdown_cmd,
            set_countdown_minutes_cmd,
            preview_scale_cmd,
            set_appearance_cmd,
            reset_appearance_cmd,
            set_shortcut_cmd,
            reset_shortcuts_cmd,
            begin_shortcut_recording_cmd,
            end_shortcut_recording_cmd,
            quit_app,
            debug_log_from_frontend
        ])
        .setup(|app| {
            let handle = app.handle().clone();
            let cfg = load_config(&handle);
            app.manage(AppState {
                config: Mutex::new(cfg.clone()),
                countdown: Mutex::new(Countdown::Idle),
                scale_preview: Mutex::new(None),
                clock_box: Mutex::new(ClockBox::default()),
                topmost_item: Mutex::new(None),
                lock_item: Mutex::new(None),
                registered: Mutex::new(Vec::new()),
                failed: Mutex::new(Vec::new()),
                recording: Mutex::new(false),
            });

            let window = app
                .get_webview_window(CLOCK_LABEL)
                .expect("window `clock` is declared in tauri.conf.json");
            #[cfg(windows)]
            frame::install(&window)?;
            let target = resolve_initial_position(
                &handle,
                &window,
                cfg.position,
                cfg.appearance.clock_scale,
            );

            // 恢复持久化的置顶 / 锁定状态（锁定在启动时即生效）。
            let _ = window.set_always_on_top(cfg.always_on_top);
            let _ = window.set_ignore_cursor_events(cfg.locked);
            let view = prepare_clock(&window, target, cfg.appearance.clock_scale)?;
            *handle.state::<AppState>().clock_box.lock().unwrap() = view;

            // 把解析后的位置落盘（首次启动记录默认位置；失效位置被夹回后也被记录）。
            {
                let state = handle.state::<AppState>();
                let mut guard = state.config.lock().unwrap();
                if guard.position != Some(target) || !config_path(&handle).exists() {
                    guard.position = Some(target);
                    let _ = write_config(&handle, &guard);
                }
            }

            // 拖动（或任何来源的移动）结束后位置即落盘：监听窗口 Moved 事件。
            let move_handle = handle.clone();
            window.on_window_event(move |event| {
                if let WindowEvent::ScaleFactorChanged { scale_factor, .. } = event {
                    if let Some(clock) = move_handle.get_webview_window(CLOCK_LABEL) {
                        let state = move_handle.state::<AppState>();
                        let bounds = state.clock_box.lock().unwrap().physical(*scale_factor);
                        let _ = clip_clock(&clock, bounds);
                    }
                }
                if let WindowEvent::Moved(pos) = event {
                    let state = move_handle.state::<AppState>();
                    if state.scale_preview.lock().unwrap().is_some() {
                        return;
                    }
                    let Some(clock) = move_handle.get_webview_window(CLOCK_LABEL) else {
                        return;
                    };
                    let Ok(dpi) = clock.scale_factor() else {
                        return;
                    };
                    let offset = state.clock_box.lock().unwrap().physical(dpi);
                    let p = Position {
                        x: pos.x + offset.x,
                        y: pos.y + offset.y,
                    };
                    // 移动只改变画布的对齐方式，保持裁剪区、拖动坐标和菜单锚点稳定。
                    let top_gap = clock
                        .current_monitor()
                        .ok()
                        .flatten()
                        .map(|m| (p.y - m.work_area().position.y) as f64 / dpi);
                    let (previous, view) = {
                        let mut view = state.clock_box.lock().unwrap();
                        let previous = view.top_gap;
                        view.top_gap = top_gap;
                        (previous, *view)
                    };
                    // 最大钟面高 340，离开上沿半个钟面后始终居中。
                    let near = |gap: Option<f64>| gap.is_some_and(|y| y < 170.0);
                    if previous != top_gap && (near(previous) || near(top_gap)) {
                        let _ = clock.emit("scale-commit", view);
                    }
                    let mut guard = state.config.lock().unwrap();
                    if guard.position != Some(p) {
                        guard.position = Some(p);
                        let _ = write_config(&move_handle, &guard);
                    }
                }
            });

            // 自检：设 TICKFLOW_SELFTEST=1 启动后，循环拖动数字大小并切换主题，
            // 用来复现/回归"透明窗口上残留一条色带"这类合成层问题。
            // 每轮结束恢复原外观，配置不会留下改动。
            if std::env::var("TICKFLOW_SELFTEST").as_deref() == Ok("1") {
                let app2 = app.handle().clone();
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_millis(2500));
                    let origin = app2
                        .state::<AppState>()
                        .config
                        .lock()
                        .unwrap()
                        .appearance
                        .clone();
                    let scales = [70u32, 186, 50, 200, 184, 100, 199];
                    let looks = [
                        ("square", "water", "white"),
                        ("round", "confetti", "holo"),
                        ("square", "confetti", "holo"),
                        ("round", "water", "clear"),
                    ];
                    let mut i = 0usize;
                    let mut cycle = 0usize;
                    loop {
                        // 1) 拖动数字大小：逐帧预览，松手提交
                        let p = scales[i % scales.len()];
                        i += 1;
                        let _ = preview_scale_cmd(app2.clone(), p);
                        std::thread::sleep(std::time::Duration::from_millis(120));
                        if i % scales.len() == 0 {
                            let mut ap = origin.clone();
                            ap.clock_scale = p;
                            let _ = set_appearance_cmd(app2.clone(), ap);
                            // 2) 切换主题（数字字形 + 读秒动效 + 水色）
                            let (style, effect, water) = looks[cycle % looks.len()];
                            cycle += 1;
                            let mut ap2 = origin.clone();
                            ap2.clock_scale = if cycle % 2 == 0 { 186 } else { 200 };
                            ap2.digit_style = style.to_string();
                            ap2.seconds_effect = effect.to_string();
                            ap2.water_color = water.to_string();
                            let _ = set_appearance_cmd(app2.clone(), ap2);
                            std::thread::sleep(std::time::Duration::from_millis(400));
                            // 3) 回到原外观，配置不留改动（先恢复再等待，尽量让配置停在原值上）
                            let _ = set_appearance_cmd(app2.clone(), origin.clone());
                            std::thread::sleep(std::time::Duration::from_millis(1400));
                        }
                    }
                });
            }

            // 托盘图标 + 菜单（设置… / 窗口置顶 / 锁定 / 退出应用）。
            build_tray(app, &cfg)?;

            // 阶段 7：按配置注册全局快捷键（默认 Ctrl+Alt+S / T / L / Q）。
            register_all_shortcuts(&handle);

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running TickFlow");
}
