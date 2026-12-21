"""Deskclip -- the only module that touches the real OS (SPEC 4).

Three read-only calls, each with a documented safe fallback it returns instead of ever raising, because a
tick (deskclip.py) must survive a transient OS hiccup rather than crash the whole program over it:

    idle_seconds() -> float               seconds since the last keyboard/mouse input, system-wide
    foreground_window_title() -> str      title of the current foreground window ("" if none/unknown)
    clipboard_text(tk_widget) -> str|None the clipboard's text (None if it has none, or isn't text)

The two Win32 calls are Windows-only (ctypes, no extra install); everywhere else they fall back to the
same safe defaults so engine.py and the self-test run on any platform. clipboard_text() needs a live Tk
widget (it calls .clipboard_get() on it), so it's not itself platform-gated -- Tk supplies that everywhere
it runs at all.
"""
import sys

_WINDOWS = sys.platform == "win32"

if _WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32

    # Explicit argtypes/restype where the ctypes default guess (32-bit c_int) would truncate a real value on
    # 64-bit Windows: GetTickCount64 returns a 64-bit count (wraps/misreads after ~24.8 days uptime if left
    # as the default), and GetForegroundWindow returns a 64-bit HWND (a garbage handle if truncated, which
    # would then make the two GetWindowText calls silently fail or read the wrong window).
    _kernel32.GetTickCount64.restype = ctypes.c_uint64
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]


def idle_seconds() -> float:
    """Seconds since the last system-wide keyboard or mouse input. 0.0 if this can't be determined."""
    if not _WINDOWS:
        return 0.0
    try:
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not _user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        now_ticks = _kernel32.GetTickCount64()
        return max(0.0, (now_ticks - info.dwTime) / 1000.0)
    except Exception:
        return 0.0


def foreground_window_title() -> str:
    """The current foreground window's title, or "" if there is none or it can't be read."""
    if not _WINDOWS:
        return ""
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""


def clipboard_text(tk_widget) -> str | None:
    """The clipboard's text via the given Tk widget, or None if it has none or reading it fails.

    Matched in memory only by the caller for one regex check (SPEC 3.5); never written to a file, logged,
    or sent anywhere by this module or by engine.py.
    """
    try:
        value = tk_widget.clipboard_get()
    except Exception:
        return None
    return value if isinstance(value, str) and value != "" else None
