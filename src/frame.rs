//! Only the transparent clock should be a frameless popup. Keep the settings window native.
use tauri::WebviewWindow;
use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, LRESULT, WPARAM},
    UI::{
        Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
        WindowsAndMessaging::*,
    },
};

const CLOCK_FRAME: usize = 1;

// Tao keeps WS_CAPTION on undecorated top-level windows and expands the client area.
// SetWindowRgn can expose the real caption during a non-client repaint. Remove the
// frame at the source, including when Tao rewrites styles for lock or topmost.
fn frameless(index: i32, style: u32) -> u32 {
    match index {
        GWL_STYLE => (style & !(WS_CAPTION | WS_THICKFRAME | WS_SYSMENU)) | WS_POPUP,
        GWL_EXSTYLE => style & !(WS_EX_WINDOWEDGE | WS_EX_CLIENTEDGE),
        _ => style,
    }
}

unsafe extern "system" fn clock_proc(
    hwnd: HWND,
    msg: u32,
    w: WPARAM,
    l: LPARAM,
    id: usize,
    _: usize,
) -> LRESULT {
    // SAFETY: WM_STYLECHANGING provides a writable STYLESTRUCT for this call only.
    unsafe {
        // This HWND has no non-client UI. Keep Tao activation handling but
        // tell DefWindowProc not to paint a caption during activation changes.
        if msg == WM_NCPAINT {
            return 0;
        }
        if msg == WM_NCACTIVATE {
            return DefSubclassProc(hwnd, msg, w, -1);
        }
        if msg == WM_STYLECHANGING && l != 0 {
            let change = &mut *(l as *mut STYLESTRUCT);
            change.styleNew = frameless(w as i32, change.styleNew);
        } else if msg == WM_NCDESTROY {
            RemoveWindowSubclass(hwnd, Some(clock_proc), id);
        }
        DefSubclassProc(hwnd, msg, w, l)
    }
}

pub fn install(window: &WebviewWindow) -> tauri::Result<()> {
    let hwnd = window.hwnd()?.0;
    // SAFETY: setup runs on the owner thread, before showing the clock. The
    // subclass uses no borrowed state and removes itself on WM_NCDESTROY.
    unsafe {
        if SetWindowSubclass(hwnd, Some(clock_proc), CLOCK_FRAME, 0) == 0 {
            return Err(std::io::Error::other("Cannot install clock frame handler").into());
        }
        for index in [GWL_STYLE, GWL_EXSTYLE] {
            let style = GetWindowLongW(hwnd, index) as u32;
            let next = frameless(index, style);
            if next != style {
                SetWindowLongW(hwnd, index, next as i32);
                if GetWindowLongW(hwnd, index) as u32 != next {
                    return Err(std::io::Error::other("Cannot remove clock frame").into());
                }
            }
        }
        if SetWindowPos(
            hwnd,
            std::ptr::null_mut(),
            0,
            0,
            0,
            0,
            SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
        ) == 0
        {
            return Err(std::io::Error::last_os_error().into());
        }
    }
    Ok(())
}
