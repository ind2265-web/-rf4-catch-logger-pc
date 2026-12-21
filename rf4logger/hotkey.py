# -*- coding: utf-8 -*-
"""Windows 전역 단축키 (기본 F9) — 게임(RF4) 창이 앞에 있어도 동작.

Windows API RegisterHotKey + 전용 메시지 루프 스레드로 등록한다.
리눅스(개발·테스트 환경)에서는 supported=False 로 두고 아무 것도 하지 않는다.
"""
from __future__ import annotations

import os
import threading
import time

IS_WINDOWS = os.name == "nt"

VK = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75,
    "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "PRINTSCREEN": 0x2C, "PAUSE": 0x13, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
    "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34, "5": 0x35, "6": 0x36, "7": 0x37, "8": 0x38, "9": 0x39, "0": 0x30,
}
MOD = {"CTRL": 0x0002, "CONTROL": 0x0002, "ALT": 0x0001, "SHIFT": 0x0004, "WIN": 0x0008, "WINDOWS": 0x0008}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

HOTKEY_OPTIONS = ["F9", "F8", "F10", "F7", "F6", "Ctrl+F9", "Alt+F9", "Shift+F9"]


def parse_hotkey(combo: str):
    """'Ctrl+F9' → (modifiers, vk). 알 수 없는 조합이면 None."""
    parts = [p.strip().upper() for p in str(combo or "").split("+") if p.strip()]
    if not parts:
        return None
    key = parts[-1]
    vk = VK.get(key)
    if vk is None:
        return None
    mods = 0
    for p in parts[:-1]:
        m = MOD.get(p)
        if m is None:
            return None
        mods |= m
    return mods, vk


class HotkeyManager:
    def __init__(self, log=None):
        self.supported = IS_WINDOWS
        self.combo = "F9"
        self.active = False
        self.error = "" if IS_WINDOWS else "Windows PC에서만 전역 단축키를 사용할 수 있습니다."
        self._callback = None
        self._thread = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._log = log
        self._pending_combo = None

    def start(self, combo: str = "F9", callback=None):
        self.stop()
        self.combo = str(combo or "F9")
        self._callback = callback
        parsed = parse_hotkey(self.combo)
        if not self.supported:
            self.active = False
            self.error = "Windows PC에서만 전역 단축키를 사용할 수 있습니다."
            return False
        if not parsed:
            self.active = False
            self.error = f"알 수 없는 단축키: {self.combo}"
            return False
        self._ready.clear()
        self.error = ""
        self._thread = threading.Thread(target=self._run, args=(parsed[0], parsed[1]), daemon=True)
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return self.active

    def stop(self):
        if self._thread is not None and self._thread.is_alive() and IS_WINDOWS:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
            self._thread.join(timeout=1.0)
        self._thread = None
        self.active = False

    def _run(self, mods: int, vk: int):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = ctypes.c_int
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        self._thread_id = kernel32.GetCurrentThreadId()
        HOTKEY_ID = 0x5246  # 'RF'
        ok = user32.RegisterHotKey(None, HOTKEY_ID, mods | MOD_NOREPEAT, vk)
        if not ok:
            self.error = f"단축키 {self.combo} 을(를) Windows에 등록하지 못했습니다 (다른 프로그램이 사용 중일 수 있습니다)."
            self._ready.set()
            return
        self.active = True
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while True:
                r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r <= 0:
                    break
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    cb = self._callback
                    if cb:
                        try:
                            threading.Thread(target=cb, daemon=True).start()
                        except Exception:
                            pass
                elif msg.message == WM_QUIT:
                    break
        finally:
            try:
                user32.UnregisterHotKey(None, HOTKEY_ID)
            except Exception:
                pass
            self.active = False

    def info(self):
        return {
            "supported": self.supported,
            "active": bool(self.active),
            "combo": self.combo,
            "error": self.error,
            "options": HOTKEY_OPTIONS,
        }
