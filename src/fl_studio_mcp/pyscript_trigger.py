"""Trigger FL's "Run last script again" hotkey from the daemon.

Windows uses the existing AttachThreadInput + synthetic-Alt focus path, then
sends Ctrl+Alt+Y. macOS activates FL Studio through AppleScript, then sends
Cmd+Opt+Y through System Events. The Piano Roll must be FL's active panel for the
shortcut to fire because "Run last script again" is a piano-roll command.
"""

from __future__ import annotations

import subprocess
import sys
import time


def _trigger_macos(settle=0.35):
    """Focus FL Studio on macOS and send Cmd+Opt+Y."""
    try:
        subprocess.check_call(
            ["osascript", "-e", 'tell application id "com.image-line.flstudio" to activate'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        focused = True
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        return {
            "platform": "macos",
            "fl_found": False,
            "focused": False,
            "sent_hotkey": False,
            "shortcut": "Cmd+Opt+Y",
            "error": f"{type(e).__name__}: {e}",
        }

    time.sleep(settle)
    try:
        # System Events needs the same Accessibility permission pyautogui did,
        # without installing a GUI-automation package.
        subprocess.check_call(
            ["osascript", "-e",
             'tell application "System Events" to keystroke "y" '
             'using {command down, option down}'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        return {
            "platform": "macos",
            "fl_found": True,
            "focused": focused,
            "sent_hotkey": False,
            "shortcut": "Cmd+Opt+Y",
            "error": "Could not send the key. Grant Accessibility permission to the "
                     "app running this server (System Settings > Privacy & Security "
                     "> Accessibility). %s: %s" % (type(e).__name__, e),
        }
    return {
        "platform": "macos",
        "fl_found": True,
        "focused": focused,
        "sent_hotkey": True,
        "shortcut": "Cmd+Opt+Y",
    }


def _windows_api():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.IsIconic.argtypes = [wintypes.HWND]
    return user32, kernel32


def find_fl_hwnd():
    """Return the FL Studio main-window handle on Windows."""
    if sys.platform != "win32":
        return None
    _u, _k = _windows_api()
    _FL_WINDOW_CLASS = "TFruityLoopsMainForm"   # FL Studio main window (Delphi VCL)
    return _u.FindWindowW(_FL_WINDOW_CLASS, None)


def force_focus(hwnd):
    """Force a window to the foreground, defeating Windows foreground-lock."""
    if sys.platform != "win32":
        return False
    if not hwnd:
        return False
    _u, _k = _windows_api()
    _SW_RESTORE = 9
    _VK_MENU = 0x12          # Alt
    _KEYEVENTF_KEYUP = 0x02
    if _u.IsIconic(hwnd):
        _u.ShowWindow(hwnd, _SW_RESTORE)
    fg = _u.GetForegroundWindow()
    cur_tid = _k.GetCurrentThreadId()
    fg_tid = _u.GetWindowThreadProcessId(fg, None)
    tgt_tid = _u.GetWindowThreadProcessId(hwnd, None)
    _u.AttachThreadInput(cur_tid, fg_tid, True)
    _u.AttachThreadInput(cur_tid, tgt_tid, True)
    # A synthetic Alt tap lets SetForegroundWindow succeed under foreground-lock.
    _u.keybd_event(_VK_MENU, 0, 0, 0)
    _u.keybd_event(_VK_MENU, 0, _KEYEVENTF_KEYUP, 0)
    _u.BringWindowToTop(hwnd)
    _u.SetForegroundWindow(hwnd)
    _u.AttachThreadInput(cur_tid, fg_tid, False)
    _u.AttachThreadInput(cur_tid, tgt_tid, False)
    return _u.GetForegroundWindow() == hwnd


def _send_ctrl_alt_y():
    """Ctrl+Alt+Y by virtual-key code, independent of the keyboard layout.

    pyautogui resolves 'y' with VkKeyScanA against the current layout. Under a
    layout without a Latin 'y' (Russian, Greek, ...) that returns -1, and
    pyautogui presses VK 0xFF instead of Y, so FL never sees the shortcut."""
    import ctypes

    u = ctypes.windll.user32
    VK_CONTROL, VK_MENU, VK_Y, KEYUP = 0x11, 0x12, 0x59, 0x02
    try:
        for vk in (VK_CONTROL, VK_MENU, VK_Y):
            u.keybd_event(vk, u.MapVirtualKeyW(vk, 0), 0, 0)
            time.sleep(0.02)
    finally:
        for vk in (VK_Y, VK_MENU, VK_CONTROL):
            u.keybd_event(vk, u.MapVirtualKeyW(vk, 0), KEYUP, 0)
            time.sleep(0.02)


def _trigger_windows(settle=0.35):
    """Focus FL Studio on Windows and send Ctrl+Alt+Y."""
    hwnd = find_fl_hwnd()
    focused = force_focus(hwnd) if hwnd else False
    time.sleep(settle)
    _send_ctrl_alt_y()
    return {
        "platform": "windows",
        "fl_found": bool(hwnd),
        "focused": bool(focused),
        "sent_hotkey": True,
        "shortcut": "Ctrl+Alt+Y",
    }


def trigger_run_last_script(settle=0.35):
    """Focus FL Studio and send the platform "Run last script again" shortcut."""
    if sys.platform == "win32":
        return _trigger_windows(settle)
    if sys.platform == "darwin":
        return _trigger_macos(settle)
    return {
        "platform": sys.platform,
        "fl_found": False,
        "focused": False,
        "sent_hotkey": False,
        "shortcut": "Ctrl+Alt+Y",
        "error": "Automatic pyscript triggering is only supported on Windows and macOS.",
    }


_WIN_VK = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "menu": 0x12,
    "shift": 0x10,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "insert": 0x2D,
    "backspace": 0x08,
    "delete": 0x2E,
    "minus": 0xBD,
    "plus": 0xBB,
    "period": 0xBE,
    "apps": 0x5D,
}

_DPI_INITIALIZED = False


def ensure_dpi_aware() -> None:
    """Enable per-monitor DPI awareness on Windows once so Win32 rects match pixels."""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED or sys.platform != "win32":
        return
    _DPI_INITIALIZED = True
    try:
        import ctypes
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _resolve_win_vk(key: str) -> int:
    k = key.strip().lower()
    if k in _WIN_VK:
        return _WIN_VK[k]
    if len(k) == 1 and "a" <= k <= "z":
        return ord(k.upper())
    if len(k) == 1 and "0" <= k <= "9":
        return ord(k)
    raise ValueError(f"Unsupported key for Windows VK trigger: {key!r}")


_MAC_KEYCODES = {
    "enter": 36,
    "return": 36,
    "tab": 48,
    "space": 49,
    "backspace": 51,
    "esc": 53,
    "escape": 53,
    "delete": 117,
    "home": 115,
    "end": 119,
    "pageup": 116,
    "pagedown": 121,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
    "f1": 122,
    "f2": 120,
    "f3": 99,
    "f4": 118,
    "f5": 96,
    "f6": 97,
    "f7": 98,
    "f8": 100,
    "f9": 101,
    "f10": 109,
    "f11": 103,
    "f12": 111,
}

_MAC_MODIFIERS = {
    "ctrl": "command down",
    "control": "command down",
    "cmd": "command down",
    "command": "command down",
    "alt": "option down",
    "option": "option down",
    "menu": "option down",
    "shift": "shift down",
}


def activate_fl_macos() -> bool:
    """Bring FL Studio to the foreground on macOS via AppleScript."""
    if sys.platform != "darwin":
        return False
    try:
        subprocess.check_call(
            ["osascript", "-e", 'tell application id "com.image-line.flstudio" to activate'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def _trigger_hotkey_macos(keys: list[str], settle: float = 0.25, focus_fl: bool = True) -> dict:
    """Send a shortcut on macOS via AppleScript System Events (maps ctrl -> Cmd)."""
    focused = activate_fl_macos() if focus_fl else False
    if settle > 0:
        time.sleep(settle)

    mods: list[str] = []
    main_key: str | None = None
    for raw in keys:
        k = raw.strip().lower()
        if k in _MAC_MODIFIERS:
            mod = _MAC_MODIFIERS[k]
            if mod not in mods:
                mods.append(mod)
        else:
            main_key = k

    if main_key is None:
        return {
            "platform": "macos",
            "fl_found": focused,
            "focused": focused,
            "sent_hotkey": False,
            "shortcut": "+".join(keys),
            "error": "No non-modifier key supplied.",
        }

    using_clause = f" using {{{', '.join(mods)}}}" if mods else ""
    if main_key in _MAC_KEYCODES:
        script = (
            f'tell application "System Events" to key code '
            f"{_MAC_KEYCODES[main_key]}{using_clause}"
        )
    elif len(main_key) == 1:
        escaped = main_key.replace("\\", "\\\\").replace('"', '\\"')
        script = f'tell application "System Events" to keystroke "{escaped}"{using_clause}'
    else:
        return {
            "platform": "macos",
            "fl_found": focused,
            "focused": focused,
            "sent_hotkey": False,
            "shortcut": "+".join(keys),
            "error": f"Unsupported key for macOS hotkey trigger: {main_key!r}",
        }

    try:
        subprocess.check_call(
            ["osascript", "-e", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        return {
            "platform": "macos",
            "fl_found": focused,
            "focused": focused,
            "sent_hotkey": False,
            "shortcut": "+".join(keys),
            "error": f"osascript failed (grant Accessibility permission): {type(e).__name__}: {e}",
        }
    return {
        "platform": "macos",
        "fl_found": True,
        "focused": focused,
        "sent_hotkey": True,
        "shortcut": "+".join(keys),
    }


def trigger_hotkey(keys: list[str], settle: float = 0.25, focus_fl: bool = True) -> dict:
    """Focus FL Studio (optional) and send a layout-independent shortcut on Windows or macOS."""
    if sys.platform == "darwin":
        return _trigger_hotkey_macos(keys, settle=settle, focus_fl=focus_fl)
    if sys.platform != "win32":
        return {
            "platform": sys.platform,
            "fl_found": False,
            "focused": False,
            "sent_hotkey": False,
            "shortcut": "+".join(keys),
            "error": "trigger_hotkey is supported on Windows and macOS.",
        }
    import ctypes

    vks = [_resolve_win_vk(k) for k in keys]
    hwnd = find_fl_hwnd()
    focused = bool(force_focus(hwnd)) if (focus_fl and hwnd) else False
    if settle > 0:
        time.sleep(settle)
    u = ctypes.windll.user32
    KEYUP = 0x02
    try:
        for vk in vks:
            u.keybd_event(vk, u.MapVirtualKeyW(vk, 0), 0, 0)
            time.sleep(0.025)
    finally:
        for vk in reversed(vks):
            u.keybd_event(vk, u.MapVirtualKeyW(vk, 0), KEYUP, 0)
            time.sleep(0.025)
    return {
        "platform": "windows",
        "fl_found": bool(hwnd),
        "focused": focused,
        "sent_hotkey": True,
        "shortcut": "+".join(keys),
    }


def trigger_route_channel_to_mixer(settle: float = 0.25) -> dict:
    """Send Ctrl+L to route the selected channel to the active mixer track."""
    return trigger_hotkey(["ctrl", "l"], settle=settle)


def trigger_open_piano_roll(settle: float = 0.25) -> dict:
    """Send F7 to open/focus the Piano Roll for the selected channel."""
    return trigger_hotkey(["f7"], settle=settle)


def trigger_save_project(settle: float = 0.25) -> dict:
    """Send Ctrl+S to save the active FL Studio project."""
    return trigger_hotkey(["ctrl", "s"], settle=settle)


def trigger_plugin_picker(settle: float = 0.35) -> dict:
    """Send F8 to open FL Studio's Plugin Picker."""
    return trigger_hotkey(["f8"], settle=settle)


def trigger_export_wav(settle: float = 0.35) -> dict:
    """Send Ctrl+R to open FL Studio's Wave file export dialog."""
    return trigger_hotkey(["ctrl", "r"], settle=settle)


def type_ascii(text: str, interval: float = 0.03) -> dict:
    """Type ASCII text on Windows (VK codes) or macOS (AppleScript System Events)."""
    if sys.platform == "darwin":
        escaped = text.replace("\\", "\\\\").replace('"', '\\"')
        try:
            subprocess.check_call(
                ["osascript", "-e", f'tell application "System Events" to keystroke "{escaped}"'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return {"ok": True, "typed": len(text)}
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            return {"ok": False, "error": f"macOS type_ascii failed: {type(e).__name__}: {e}"}
    if sys.platform != "win32":
        return {"ok": False, "error": "type_ascii is supported on Windows and macOS."}
    import ctypes

    u = ctypes.windll.user32
    KEYUP = 0x02
    VK_SHIFT = 0x10
    typed = 0
    for ch in text:
        need_shift = False
        if ch == " ":
            vk = 0x20
        elif "a" <= ch.lower() <= "z":
            vk = ord(ch.upper())
        elif "0" <= ch <= "9":
            vk = ord(ch)
        else:
            res = u.VkKeyScanW(ord(ch))
            if res == -1:
                continue
            vk = res & 0xFF
            need_shift = bool((res >> 8) & 1)
        scan = u.MapVirtualKeyW(vk, 0)
        if need_shift:
            u.keybd_event(VK_SHIFT, u.MapVirtualKeyW(VK_SHIFT, 0), 0, 0)
        try:
            u.keybd_event(vk, scan, 0, 0)
            time.sleep(0.015)
            u.keybd_event(vk, scan, KEYUP, 0)
        finally:
            if need_shift:
                u.keybd_event(VK_SHIFT, u.MapVirtualKeyW(VK_SHIFT, 0), KEYUP, 0)
        typed += 1
        if interval > 0:
            time.sleep(interval)
    return {"ok": True, "typed": typed}


def _set_clipboard_windows(text: str) -> None:
    """Write Unicode text directly to the Windows clipboard via ctypes (no pyperclip needed)."""
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    data = text.encode("utf-16-le") + b"\x00\x00"
    if not user32.OpenClipboard(None):
        raise OSError("Could not open Windows clipboard")
    hmem = None
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not hmem:
            raise MemoryError("GlobalAlloc failed")
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            raise MemoryError("GlobalLock failed")
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            raise OSError("SetClipboardData failed")
        hmem = None  # ownership transferred to Windows clipboard
    finally:
        if hmem is not None:
            kernel32.GlobalFree(hmem)
        user32.CloseClipboard()


def paste_text(text: str, settle: float = 0.15) -> dict:
    """Copy text to clipboard and send Ctrl+V (Windows) or Cmd+V (macOS)."""
    if sys.platform == "darwin":
        try:
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            return {"ok": False, "error": f"pbcopy failed: {type(e).__name__}: {e}"}
        time.sleep(0.05)
        return trigger_hotkey(["ctrl", "v"], settle=settle, focus_fl=False)
    if sys.platform != "win32":
        return {"ok": False, "error": "paste_text is supported on Windows and macOS."}
    _set_clipboard_windows(text)
    time.sleep(0.05)
    return trigger_hotkey(["ctrl", "v"], settle=settle, focus_fl=False)


def _macos_cg_mouse_click(x: int, y: int, button: str = "left", double: bool = False) -> None:
    """Send a synthetic mouse click at logical point (x, y) on macOS via CoreGraphics."""
    import ctypes

    class CGPoint(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGEventCreateMouseEvent.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, CGPoint, ctypes.c_uint32,
    ]
    cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
    cg.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
    cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFRelease.argtypes = [ctypes.c_void_p]

    pt = CGPoint(float(x), float(y))
    if button == "right":
        down_t, up_t, btn_code = 3, 4, 1  # kCGEventRightMouseDown/Up, kCGMouseButtonRight
    else:
        down_t, up_t, btn_code = 1, 2, 0  # kCGEventLeftMouseDown/Up, kCGMouseButtonLeft

    kCGHIDEventTap = 0
    kCGMouseEventClickState = 1
    clicks = 2 if double else 1
    for click_num in range(1, clicks + 1):
        ev_down = cg.CGEventCreateMouseEvent(None, down_t, pt, btn_code)
        ev_up = cg.CGEventCreateMouseEvent(None, up_t, pt, btn_code)
        try:
            cg.CGEventSetIntegerValueField(ev_down, kCGMouseEventClickState, click_num)
            cg.CGEventSetIntegerValueField(ev_up, kCGMouseEventClickState, click_num)
            cg.CGEventPost(kCGHIDEventTap, ev_down)
            time.sleep(0.02)
            cg.CGEventPost(kCGHIDEventTap, ev_up)
        finally:
            cf.CFRelease(ev_down)
            cf.CFRelease(ev_up)
        if click_num < clicks:
            time.sleep(0.05)


def mouse_click(x: int, y: int, button: str = "left", double: bool = False) -> None:
    """Click (x, y) on Windows (pyautogui) or macOS (CoreGraphics CGEvent)."""
    if sys.platform == "darwin":
        _macos_cg_mouse_click(int(x), int(y), button=button, double=double)
        return
    if sys.platform != "win32":
        raise RuntimeError("mouse_click is supported on Windows and macOS.")
    import pyautogui

    ensure_dpi_aware()
    if double:
        pyautogui.doubleClick(int(x), int(y), button=button)
    else:
        pyautogui.click(int(x), int(y), button=button)


def mouse_scroll(x: int, y: int, notches: int, shift: bool = False) -> None:
    """Scroll at (x, y) on Windows (pyautogui) or macOS (CoreGraphics CGEvent)."""
    if sys.platform == "darwin":
        import ctypes

        class CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWarpMouseCursorPosition.argtypes = [CGPoint]
        cg.CGEventCreateScrollWheelEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32,
        ]
        cg.CGEventCreateScrollWheelEvent.restype = ctypes.c_void_p
        cg.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
        cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]

        cg.CGWarpMouseCursorPosition(CGPoint(float(x), float(y)))
        time.sleep(0.03)
        # kCGScrollEventUnitLine = 1; pass horizontal wheel2 when shift=True
        ev = cg.CGEventCreateScrollWheelEvent(None, 1, 2, 0 if shift else int(notches), int(notches) if shift else 0)
        try:
            if shift:
                cg.CGEventSetFlags(ev, 0x00020000)  # kCGEventFlagMaskShift
            cg.CGEventPost(0, ev)
        finally:
            cf.CFRelease(ev)
        return
    if sys.platform != "win32":
        raise RuntimeError("mouse_scroll is supported on Windows and macOS.")
    import pyautogui

    ensure_dpi_aware()
    pyautogui.moveTo(int(x), int(y))
    if shift:
        pyautogui.keyDown("shift")
    try:
        pyautogui.scroll(int(notches), x=int(x), y=int(y))
    finally:
        if shift:
            pyautogui.keyUp("shift")


def focus_fl_window() -> bool:
    """Bring FL Studio to the foreground on Windows or macOS."""
    if sys.platform == "darwin":
        return activate_fl_macos()
    if sys.platform == "win32":
        hwnd = find_fl_hwnd()
        return bool(force_focus(hwnd)) if hwnd else False
    return False
