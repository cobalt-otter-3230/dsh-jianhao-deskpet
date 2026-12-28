"""Windows 原生透明桌宠窗口（Win32 逐像素 Alpha + Pillow 合成）。

不依赖 PyQt / Electron：只用 Python 标准库 ctypes 调用系统的分层窗口 API。
"""

from __future__ import annotations

import ctypes
import math
import os
import random
import sys
import time
import traceback
from collections import OrderedDict
from ctypes import wintypes
from pathlib import Path

from PIL import Image

from .controller import PetController
from .renderer import premultiplied_bgra, render_bubble, with_opacity

# ---------------------------------------------------------------------------
# Win32 常量与类型
# ---------------------------------------------------------------------------
LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

CS_VREDRAW = 0x0001
CS_HREDRAW = 0x0002
CS_DBLCLKS = 0x0008

SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
HWND_TOPMOST = ctypes.c_void_p(-1)

WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CAPTURECHANGED = 0x0215
WM_COMMAND = 0x0111

MF_STRING = 0x0000
MF_GRAYED = 0x0001
MF_DISABLED = 0x0002
MF_SEPARATOR = 0x0800

TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
BI_RGB = 0
SPI_GETWORKAREA = 0x0030
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

TIMER_ANIM = 1
TICK_MS = 30
FALL_GRAVITY = 2900.0
FALL_MAX_SPEED = 1250.0


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", ctypes.c_void_p),
        ("hIcon", ctypes.c_void_p),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", ctypes.c_void_p),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", ctypes.c_void_p),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", wintypes.BYTE),
        ("BlendFlags", wintypes.BYTE),
        ("SourceConstantAlpha", wintypes.BYTE),
        ("AlphaFormat", wintypes.BYTE),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 1)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
        ("lPrivate", wintypes.DWORD),
    ]


# ---------------------------------------------------------------------------
# 函数签名（64 位下必须显式声明，避免句柄被截断）
# ---------------------------------------------------------------------------
def _bind() -> None:
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.LoadCursorW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.LoadCursorW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, ctypes.c_void_p, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
        ctypes.c_void_p, ctypes.POINTER(POINT), wintypes.DWORD,
        ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
    ]
    user32.UpdateLayeredWindow.restype = wintypes.BOOL
    user32.SetTimer.argtypes = [wintypes.HWND, ULONG_PTR, wintypes.UINT, ctypes.c_void_p]
    user32.SetTimer.restype = ULONG_PTR
    user32.KillTimer.argtypes = [wintypes.HWND, ULONG_PTR]
    user32.KillTimer.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.SetCapture.argtypes = [wintypes.HWND]
    user32.SetCapture.restype = wintypes.HWND
    user32.ReleaseCapture.argtypes = []
    user32.ReleaseCapture.restype = wintypes.BOOL
    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    user32.SystemParametersInfoW.restype = wintypes.BOOL
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = ctypes.c_void_p
    user32.AppendMenuW.argtypes = [ctypes.c_void_p, wintypes.UINT, ULONG_PTR, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.DestroyMenu.argtypes = [ctypes.c_void_p]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        ctypes.c_void_p, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    user32.MessageBoxW.restype = ctypes.c_int
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    if hasattr(user32, "SetProcessDpiAwarenessContext"):
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL

    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.CreateDIBSection.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteObject.restype = wintypes.BOOL

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = ctypes.c_void_p


_bind()


def enable_dpi_awareness() -> None:
    try:
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            if user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
                return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def get_work_area() -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    if not user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    return rect.left, rect.top, rect.right, rect.bottom


# 菜单命令 ID
ID_WAVE = 101
ID_PAT = 102
ID_HOP = 103
ID_RETURN = 104
ID_ABOUT = 105
ID_EXIT = 199


class DesktopPet:
    """一个 WS_EX_LAYERED 弹出窗口，加上动画状态机。"""

    CLASS_NAME = "JianHaoDeskPetWindow"
    WINDOW_TITLE = "建豪 · 桌宠"

    def __init__(self, assets_dir: Path, *, start_action: str | None = None, greet: bool = True):
        import json

        self.assets_dir = Path(assets_dir)
        self.manifest = json.loads((self.assets_dir / "manifest.json").read_text(encoding="utf-8"))
        self.width, self.height = self.manifest["canvas"]
        frames_dir = self.assets_dir / "frames"

        # 只解码一次，之后每帧只在内存里合成。
        self.frames: dict[str, Image.Image] = {}
        for name in self._all_frame_names():
            with Image.open(frames_dir / name) as im:
                self.frames[name] = im.convert("RGBA")
        for key in ("frames", "shy_frames"):
            for name in self.manifest["hearts"].get(key, []):
                if name not in self.frames:
                    with Image.open(frames_dir / name) as im:
                        self.frames[name] = im.convert("RGBA")

        self.ctrl = PetController(self.manifest, now=time.perf_counter())
        self.bubbles: dict[str, Image.Image] = {}
        self.composed: OrderedDict[tuple, bytes] = OrderedDict()
        self._compose_limit = 96

        # 窗口与输入状态
        self.hwnd: ctypes.c_void_p | None = None
        self._proc: WNDPROC | None = None
        self._screen_dc: int | None = None
        self._mem_dc: int | None = None
        self._bitmap: int | None = None
        self._old_bitmap: int | None = None
        self._bits: ctypes.c_void_p | None = None
        self._timer_on = False
        self._pressed = False
        self._dragging = False
        self._drag_candidate = False
        self._grab_dx = 0.0
        self._grab_dy = 0.0
        self._press_cursor = (0, 0)
        self._click_history: tuple[float, float, float] | None = None
        self.falling = False
        self._fall_vy = 0.0
        self._fall_last_tick = 0.0
        self._last_tick = time.perf_counter()
        self._pending_greeting_at: float | None = None
        self._trace_path = os.environ.get("DESKPET_TRACE")

        self.work_left, self.work_top, self.work_right, self.work_bottom = get_work_area()
        # 角色脚底接触地面的基准：manifest 里的 ground_y 是阴影中心，脚底比它高约 1px。
        self.ground_top = int(self.work_bottom - self.manifest["ground_y"])
        self.x = int(self.work_right - self.width - 42)
        self.y = int(self.ground_top)
        self._initial_action = start_action
        self._greet = greet

    def _all_frame_names(self) -> list[str]:
        names: list[str] = []
        for meta in self.manifest["actions"].values():
            for name in meta["frames"]:
                if name not in names:
                    names.append(name)
        for name in self.manifest["blink"]["frames"]:
            if name not in names:
                names.append(name)
        return names

    def _trace(self, event: str) -> None:
        """仅在设置 DESKPET_TRACE 环境变量时记录交互事件，普通运行不写日志。"""
        if not self._trace_path:
            return
        try:
            with open(self._trace_path, "a", encoding="utf-8") as fh:
                fh.write(f"{time.perf_counter():.4f} {event}\n")
        except Exception:
            pass

    # ------------------------------------------------------------------ 窗口
    def _create_window(self) -> None:
        hinstance = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._wndproc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = CS_HREDRAW | CS_VREDRAW | CS_DBLCLKS
        wc.lpfnWndProc = self._proc
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = hinstance
        wc.hIcon = None
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))  # IDC_ARROW
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = self.CLASS_NAME
        wc.hIconSm = None
        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            err = ctypes.get_last_error()
            if err not in (0, 1410):  # ERROR_CLASS_ALREADY_EXISTS
                raise ctypes.WinError(err)

        # 默认用 TOOLWINDOW 隐藏任务栏图标；设置 DESKPET_APPWINDOW=1 可供辅助工具枚举窗口（调试用）。
        taskbar_style = 0x00040000 if os.environ.get("DESKPET_APPWINDOW") == "1" else WS_EX_TOOLWINDOW
        exstyle = WS_EX_LAYERED | taskbar_style | WS_EX_TOPMOST
        self.hwnd = user32.CreateWindowExW(
            exstyle, self.CLASS_NAME, self.WINDOW_TITLE, WS_POPUP,
            self.x, self.y, self.width, self.height,
            None, None, hinstance, None,
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())

    def _init_gdi(self) -> None:
        self._screen_dc = user32.GetDC(None)
        if not self._screen_dc:
            raise ctypes.WinError(ctypes.get_last_error())
        self._mem_dc = gdi32.CreateCompatibleDC(self._screen_dc)
        if not self._mem_dc:
            raise ctypes.WinError(ctypes.get_last_error())
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.width
        bmi.bmiHeader.biHeight = -self.height  # 负数表示自上而下
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        self._bits = ctypes.c_void_p()
        self._bitmap = gdi32.CreateDIBSection(
            self._mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(self._bits), None, 0
        )
        if not self._bitmap:
            raise ctypes.WinError(ctypes.get_last_error())
        self._old_bitmap = gdi32.SelectObject(self._mem_dc, self._bitmap)

    def _cleanup_gdi(self) -> None:
        if self._mem_dc and self._old_bitmap:
            gdi32.SelectObject(self._mem_dc, self._old_bitmap)
            self._old_bitmap = None
        if self._bitmap:
            gdi32.DeleteObject(self._bitmap)
            self._bitmap = None
        if self._mem_dc:
            gdi32.DeleteDC(self._mem_dc)
            self._mem_dc = None
        if self._screen_dc:
            user32.ReleaseDC(None, self._screen_dc)
            self._screen_dc = None

    def _present(self, data: bytes) -> None:
        if not self.hwnd or not self._bits:
            return
        ctypes.memmove(self._bits.value, data, len(data))
        pt_dst = POINT(self.x, self.y)
        size = SIZE(self.width, self.height)
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        ok = user32.UpdateLayeredWindow(
            self.hwnd, self._screen_dc, ctypes.byref(pt_dst), ctypes.byref(size),
            self._mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    def _set_position(self, x: float, y: float) -> None:
        self.x = int(round(x))
        self.y = int(round(y))
        if self.hwnd:
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.x, self.y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    def _move_to_default(self) -> None:
        self._set_position(self.work_right - self.width - 42, self.ground_top)

    # ------------------------------------------------------------------ 渲染
    def _bubble_layer(self, text: str) -> Image.Image:
        layer = self.bubbles.get(text)
        if layer is None:
            layer = render_bubble(text)
            self.bubbles[text] = layer
        return layer

    def _compose(self, now: float) -> bytes:
        frame_name = self.ctrl.frame_name(now)
        overlay_name = self.ctrl.hearts_frame(now)
        opacity = self.ctrl.bubble_opacity(now)
        alpha_byte = int(round(opacity * 255))
        bubble_text = self.ctrl.bubble_text if alpha_byte > 0 else None
        key = (frame_name, bubble_text, alpha_byte, overlay_name)
        cached = self.composed.get(key)
        if cached is not None:
            self.composed.move_to_end(key)
            return cached

        image = self.frames[frame_name]
        if bubble_text is not None:
            bubble_layer = self._bubble_layer(bubble_text)
            if alpha_byte < 255:
                bubble_layer = with_opacity(bubble_layer, opacity)
            image = Image.alpha_composite(image, bubble_layer)
        if overlay_name is not None:
            image = Image.alpha_composite(image, self.frames[overlay_name])
        data = premultiplied_bgra(image)

        self.composed[key] = data
        if len(self.composed) > self._compose_limit:
            self.composed.popitem(last=False)
        return data

    def _render_now(self, now: float | None = None) -> None:
        if now is None:
            now = time.perf_counter()
        self._present(self._compose(now))

    # ------------------------------------------------------------------ 动作
    def _cancel_greeting(self) -> None:
        self._pending_greeting_at = None

    def _trigger(self, name: str, now: float | None = None, *, greeting: bool = False) -> None:
        """播放一次互动。

        name 是互动入口（wave / pat / hop）；真正用哪套动作由闷骚情绪状态决定：
        - wave：先克制小幅挥手，连续戳到第三下或已经破防时换成忍不住的大笑挥手；
        - pat：第一次闭眼抿嘴只漏一两颗爱心，很快再顺一次或已破防时换成月牙笑和满屏爱心；
        - hop：虽然嘴硬，腾空最高点还是没忍住笑出来。
        """
        if now is None:
            now = time.perf_counter()
        if self.falling or self._dragging:
            return
        if name == "hop" and self.ctrl.action == "air":
            return
        self._cancel_greeting()
        self._click_history = None
        if name == "wave":
            if greeting:
                action, kind = "wave", "greet"
            else:
                action, kind = self.ctrl.react_tap(now)
        elif name == "pat":
            action, kind = self.ctrl.react_pat(now)
        elif name == "hop":
            action, kind = "hop", "hop"
        else:
            action, kind = name, name
        self.ctrl.set_action(action, now)
        duration = {"wave": 2.45, "wave_warm": 2.45, "pat_shy": 2.1, "pat": 2.15, "hop": 1.8}.get(action, 1.8)
        line = self.ctrl.choose_line(kind)
        self.ctrl.show_bubble(line, duration, now)
        self._trace(f"trigger {action} mood={kind} warm={self.ctrl.is_warm(now)} line={line}")

    def _land(self, now: float) -> None:
        self.falling = False
        self._fall_vy = 0.0
        self.ctrl.set_action("land", now)
        self.ctrl.show_bubble(self.ctrl.choose_line("land"), 1.55, now)
        self._trace(f"land at ({self.x},{self.y}) bubble={self.ctrl.bubble_text!r}")

    # ------------------------------------------------------------------ 鼠标
    def _cursor_pos(self) -> tuple[int, int]:
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def _on_lbutton_down(self) -> None:
        if not self.hwnd:
            return
        cx, cy = self._cursor_pos()
        self._pressed = True
        self._drag_candidate = True
        self._dragging = False
        self._press_cursor = (cx, cy)
        self._grab_dx = cx - self.x
        self._grab_dy = cy - self.y
        self._cancel_greeting()
        self._trace(f"ldown at ({self.x},{self.y})")
        user32.SetCapture(self.hwnd)

    def _on_mousemove(self) -> None:
        if not self._pressed or (not self._drag_candidate and not self._dragging):
            return
        cx, cy = self._cursor_pos()
        if not self._dragging:
            if math.hypot(cx - self._press_cursor[0], cy - self._press_cursor[1]) < 5.0:
                return
            self._dragging = True
            self._drag_candidate = False
            self._click_history = None
            now = time.perf_counter()
            self._cancel_greeting()
            self.ctrl.set_action("air", now)
            self.ctrl.show_bubble(self.ctrl.choose_line("drag"), 1.65, now)
            self._trace(f"drag_start at ({self.x},{self.y})")
        tx = cx - self._grab_dx
        ty = cy - self._grab_dy
        x = max(self.work_left, min(tx, self.work_right - self.width))
        y = max(self.work_top, min(ty, self.ground_top))
        self._set_position(x, y)

    def _on_lbutton_up(self) -> None:
        if not self._pressed:
            return
        was_dragging = self._dragging
        self._pressed = False
        self._dragging = False
        self._drag_candidate = False
        user32.ReleaseCapture()
        now = time.perf_counter()
        if was_dragging:
            self._click_history = None
            self.ctrl.clear_bubble()
            self._trace(f"drag_release at ({self.x},{self.y}) ground_top={self.ground_top}")
            if self.y >= self.ground_top - 1:
                self._set_position(self.x, self.ground_top)
                self._land(now)
            else:
                self.falling = True
                self._fall_vy = 0.0
                self._fall_last_tick = now
                # 下落时沿用 air 动作的惊讶表情，让帧从头播放
                self.ctrl.set_action("air", now)
            return

        # 没有拖动：左键单击 = 挥手；快速再点一下 = 摸头（双击）
        cx, cy = self._cursor_pos()
        history = self._click_history
        self._trace(f"lup no-drag gap={(now - history[0]) if history else None}")
        if history is not None and now - history[0] <= 0.50 and math.hypot(cx - history[1], cy - history[2]) <= 14:
            self._click_history = None
            self._trigger("pat", now)
        else:
            self._trigger("wave", now)
            # 记录这次单击，若 0.5 秒内又在原处点了一下，就升级成“摸摸头”。
            self._click_history = (now, cx, cy)

    def _on_capture_changed(self) -> None:
        # 失去鼠标捕获（例如切换到别的窗口）时，别让角色卡在“被拎起”状态。
        if self._dragging or self._drag_candidate:
            self._pressed = False
            self._dragging = False
            self._drag_candidate = False
            if self.ctrl.action == "air":
                self.ctrl.clear_bubble()
                if self.y < self.ground_top - 1:
                    self.falling = True
                    self._fall_vy = 0.0
                    self._fall_last_tick = time.perf_counter()
                else:
                    self.ctrl.back_to_idle(time.perf_counter())

    # ------------------------------------------------------------------ 右键菜单
    def _show_menu(self) -> None:
        if not self.hwnd:
            return
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        self._trace(f"rbuttonup menu={menu} foreground={user32.GetForegroundWindow()}")
        try:
            user32.AppendMenuW(menu, MF_STRING | MF_DISABLED | MF_GRAYED, 0, "建豪 · 桌宠")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, ID_WAVE, "戳一下　(单击)")
            user32.AppendMenuW(menu, MF_STRING, ID_PAT, "顺顺毛　(双击)")
            user32.AppendMenuW(menu, MF_STRING, ID_HOP, "让他蹦一下")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, ID_RETURN, "回到右下角")
            user32.AppendMenuW(menu, MF_STRING, ID_ABOUT, "关于建豪")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "退出桌宠")
            cx, cy = self._cursor_pos()
            ok_fg = user32.SetForegroundWindow(self.hwnd)
            self._trace(f"menu_track at ({cx},{cy}) set_fg={ok_fg} now_fg={user32.GetForegroundWindow()}")
            cmd = user32.TrackPopupMenu(
                menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY, cx, cy, 0, self.hwnd, None
            )
            self._trace(f"menu_return cmd={cmd} err={ctypes.get_last_error()}")
            user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        finally:
            user32.DestroyMenu(menu)
        if cmd:
            self._handle_command(int(cmd))

    def _handle_command(self, cmd: int) -> None:
        now = time.perf_counter()
        if cmd in (ID_WAVE, ID_PAT, ID_HOP):
            names = {ID_WAVE: "wave", ID_PAT: "pat", ID_HOP: "hop"}
            self._trigger(names[cmd], now)
        elif cmd == ID_RETURN:
            self.falling = False
            self._dragging = False
            self._pressed = False
            self.ctrl.back_to_idle(now)
            self._move_to_default()
            self.ctrl.show_bubble(self.ctrl.choose_line("return"), 1.8, now)
            self._render_now(now)
        elif cmd == ID_ABOUT:
            text = (
                "建豪 · Q 版桌面宠物  v1.1 · 闷骚模式\n\n"
                "表面淡定、嘴硬心软；关心都藏在后半句，被戳穿会悄悄脸红。\n\n"
                "左键单击：戳一下。前两下只半垂眼、小幅挥手；连续戳第三下，嘴角就压不住了。\n"
                "左键双击：顺顺毛。第一次闭眼抿嘴、只飘一两颗小爱心；再顺一次会破防成月牙笑。\n"
                "按住拖动：嘴上说“不慌”，手舞足蹈和汗珠却出卖了他；松手会落回桌面底部。\n"
                "右键 → 让他蹦一下：满脸不情愿，腾空到最高点还是会没忍住笑。\n"
                "破防后会软一会儿，过一阵又会重新端起一点架子。\n\n"
                "鼠标右键：打开这个菜单"
            )
            user32.MessageBoxW(self.hwnd, text, "关于建豪", 0x00000040)  # MB_ICONINFORMATION
        elif cmd == ID_EXIT:
            if self.hwnd:
                user32.DestroyWindow(self.hwnd)

    # ------------------------------------------------------------------ 定时推进
    def _on_tick(self) -> None:
        if not self.hwnd:
            return
        now = time.perf_counter()
        if self._pending_greeting_at is not None and now >= self._pending_greeting_at:
            self._pending_greeting_at = None
            if not self._pressed and not self.falling and self.ctrl.action == "idle":
                self._trigger("wave", now, greeting=True)
        if self.falling:
            dt = min(max(now - self._fall_last_tick, 0.001), 0.045)
            self._fall_last_tick = now
            self._fall_vy = min(FALL_MAX_SPEED, self._fall_vy + FALL_GRAVITY * dt)
            new_y = self.y + self._fall_vy * dt
            if new_y >= self.ground_top:
                self._set_position(self.x, self.ground_top)
                self._land(now)
            else:
                self._set_position(self.x, new_y)
        self._last_tick = now
        self.ctrl.update(now)
        self._present(self._compose(now))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TIMER:
                if wparam == TIMER_ANIM:
                    self._on_tick()
                return 0
            if msg == WM_LBUTTONDOWN:
                self._on_lbutton_down()
                return 0
            if msg == WM_MOUSEMOVE:
                self._on_mousemove()
                return 0
            if msg == WM_LBUTTONUP:
                self._on_lbutton_up()
                return 0
            if msg == WM_LBUTTONDBLCLK:
                # 系统识别出的双击：直接摸摸头，并忽略随后的那一次抬起。
                self._pressed = False
                self._dragging = False
                self._drag_candidate = False
                user32.ReleaseCapture()
                self._trace("WM_LBUTTONDBLCLK")
                self._trigger("pat", time.perf_counter())
                return 0
            if msg == WM_RBUTTONUP:
                self._show_menu()
                return 0
            if msg == WM_CAPTURECHANGED:
                self._on_capture_changed()
                return 0
            if msg == WM_COMMAND:
                self._handle_command(int(wparam) & 0xFFFF)
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                if self._timer_on:
                    user32.KillTimer(hwnd, TIMER_ANIM)
                    self._timer_on = False
                self.hwnd = None
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            self._report_error()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _report_error(self) -> None:
        text = traceback.format_exc()
        try:
            log_path = Path(__file__).resolve().parent.parent / "deskpet_error.log"
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n") + text + "\n")
        except Exception:
            pass
        if sys.stderr is not None:
            try:
                sys.stderr.write(text)
            except Exception:
                pass

    # ------------------------------------------------------------------ 生命周期
    def run(self) -> None:
        self._create_window()
        self._init_gdi()
        now = time.perf_counter()
        self.ctrl.action_started = now
        self._fall_last_tick = now
        self._last_tick = now
        if self._initial_action in ("wave", "pat", "hop"):
            # 预览模式：直接展示第一反应（克制的小幅挥手 / 第一次被顺毛 / 嘴硬蹦跳）。
            preview = {
                "wave": ("wave", "wave", 2.45),
                "pat": ("pat_shy", "pat_shy", 2.1),
                "hop": ("hop", "hop", 1.8),
            }
            action, kind, duration = preview[self._initial_action]
            self.ctrl.set_action(action, now)
            self.ctrl.show_bubble(self.ctrl.choose_line(kind), duration, now)
            self._greet = False
        else:
            self.ctrl.set_action("idle", now)
        self._render_now(now)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        self._timer_on = bool(user32.SetTimer(self.hwnd, TIMER_ANIM, TICK_MS, None))
        if self._greet:
            self._pending_greeting_at = now + 0.65
        try:
            msg = MSG()
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0:
                    break
                if ret == -1:
                    raise ctypes.WinError(ctypes.get_last_error())
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._cleanup_gdi()


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="建豪 · Q 版 Windows 桌宠")
    parser.add_argument("--assets", default=str(Path(__file__).resolve().parent.parent / "assets"),
                        help="素材目录（默认是项目根目录下的 assets）")
    parser.add_argument("--no-greeting", action="store_true", help="启动时不自动挥手")
    parser.add_argument("--start-action", default=None, choices=["wave", "pat", "hop"],
                        help="启动后直接展示某个动作（用于预览）")
    args = parser.parse_args(argv)

    enable_dpi_awareness()
    pet = DesktopPet(Path(args.assets), start_action=args.start_action, greet=not args.no_greeting)
    pet.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
