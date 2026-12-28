"""DSH 插件与建豪桌宠窗口之间的最小 Win32 桥。

只依赖 Python 标准库 ctypes，通过窗口消息完成状态查询、动作触发和优雅退出。
输出始终是一行 UTF-8 JSON，供 Node 宿主插件解析。
"""

from __future__ import annotations

import ctypes
import json
import sys

WINDOW_CLASS = "JianHaoDeskPetWindow"
WINDOW_TITLE = "建豪 · 桌宠"
WM_COMMAND = 0x0111
ACTIONS = {
    "wave": 101,   # 戳一下：前两次克制，连续第三次破防
    "pat": 102,    # 顺顺毛：第一次害羞，很快再顺一次或已破防时月牙笑
    "hop": 103,    # 嘴硬式蹦跳
    "return": 104, # 回到右下角
    "exit": 199,   # 正常退出
}


def _emit(payload: dict) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(payload, ensure_ascii=False))


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else "status"
    if sys.platform != "win32":
        _emit({"ok": False, "error": "unsupported-platform", "running": False})
        return 2

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.IsWindowVisible.restype = ctypes.c_int
    user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.PostMessageW.restype = ctypes.c_int

    hwnd = user32.FindWindowW(WINDOW_CLASS, None)
    running = bool(hwnd)
    visible = bool(user32.IsWindowVisible(hwnd)) if running else False

    if command == "status":
        _emit({"ok": True, "running": running, "visible": visible, "title": WINDOW_TITLE if running else None})
        return 0

    if command in ("action", "exit"):
        action = argv[2] if len(argv) > 2 else ""
        if action not in ACTIONS or (command == "exit" and action != "exit"):
            _emit({"ok": False, "error": "invalid-action", "running": running})
            return 2
        if not running:
            _emit({"ok": False, "error": "not-running", "running": False, "action": action})
            return 3
        ok = bool(user32.PostMessageW(hwnd, WM_COMMAND, ACTIONS[action], 0))
        error = ctypes.get_last_error() if not ok else 0
        _emit({"ok": ok, "running": True, "action": action, "sent": ok, "win32Error": error or None})
        return 0 if ok else 4

    _emit({"ok": False, "error": "unknown-command", "command": command})
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
