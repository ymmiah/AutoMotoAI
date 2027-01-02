"""Win32 hidden-window identity fixture, intentionally not a general desktop API.

Only creates and reads its own disposable hidden STATIC window. No enumerating
windows, screen capture, GetWindowText, UI Automation, keyboard or mouse.
An opaque host ID never accepts a raw HWND from a planner or IPC client.
"""
from __future__ import annotations

import ctypes
import os
import secrets
from ctypes import wintypes

from mewlith.mewpilot_broker import PilotDenied

FIXTURE_ID = "fixture-window"


class HiddenWindowFixture:
    def __init__(self):
        if os.name != "nt":
            raise PilotDenied("Win32 native window fixture is unavailable.")
        self._u = ctypes.WinDLL("user32", use_last_error=True)
        self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._handle = None
        self._pid = os.getpid()
        self._property = "MewPilotFixture_" + secrets.token_hex(16)
        self._generation = secrets.randbits(30) + 1
        self._configure()
        self._thread = self._k.GetCurrentThreadId()
        # A fixed hidden, non-interactive window; no WS_VISIBLE or activation.
        hwnd = self._u.CreateWindowExW(
            0, "STATIC", "MewPilot disposable fixture", 0x80000000,
            0, 0, 320, 160, None, None, None, None
        )
        if not hwnd:
            raise PilotDenied("Cannot create isolated hidden Win32 test window.")
        self._handle = hwnd
        if not self._u.SetPropW(hwnd, self._property, self._generation):
            self._u.DestroyWindow(hwnd)
            self._handle = None
            raise PilotDenied("Cannot bind window generation.")
        try:
            self.identity_for(FIXTURE_ID)
        except BaseException:
            self.close()
            raise

    def _configure(self):
        u, k = self._u, self._k
        def bind(dll, name, args, result):
            fn=getattr(dll,name); fn.argtypes=args; fn.restype=result
        H=wintypes.HWND
        bind(k,"GetCurrentThreadId",[],wintypes.DWORD)
        bind(u,"CreateWindowExW",[wintypes.DWORD,wintypes.LPCWSTR,wintypes.LPCWSTR,
             wintypes.DWORD,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,H,
             wintypes.HMENU,wintypes.HINSTANCE,wintypes.LPVOID],H)
        bind(u,"IsWindow",[H],wintypes.BOOL)
        bind(u,"GetWindowThreadProcessId",[H,ctypes.POINTER(wintypes.DWORD)],wintypes.DWORD)
        bind(u,"SetPropW",[H,wintypes.LPCWSTR,wintypes.HANDLE],wintypes.BOOL)
        bind(u,"GetPropW",[H,wintypes.LPCWSTR],wintypes.HANDLE)
        bind(u,"RemovePropW",[H,wintypes.LPCWSTR],wintypes.HANDLE)
        bind(u,"GetClientRect",[H,ctypes.POINTER(wintypes.RECT)],wintypes.BOOL)
        bind(u,"IsWindowVisible",[H],wintypes.BOOL)
        bind(u,"DestroyWindow",[H],wintypes.BOOL)

    def identity_for(self, window_id):
        hwnd=self._handle
        if window_id != FIXTURE_ID or not hwnd or self._k.GetCurrentThreadId()!=self._thread:
            raise PilotDenied("Selected fixture window unavailable.")
        if not self._u.IsWindow(hwnd):
            raise PilotDenied("Selected fixture window was destroyed.")
        pid=wintypes.DWORD()
        tid=self._u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        # Never inspect a replacement owned by another process/thread.
        if pid.value!=self._pid or tid!=self._thread:
            raise PilotDenied("Selected fixture window owner changed.")
        if self._u.GetPropW(hwnd,self._property)!=self._generation:
            raise PilotDenied("Selected fixture window generation changed.")
        return (FIXTURE_ID, self._pid, self._thread, self._generation)

    def resource_identity(self, action):
        if action.kind!="inspect_window" or action.element_id is not None:
            raise PilotDenied("Only read-only fixture metadata is available.")
        return self.identity_for(action.window_id)

    def inspect(self, lease):
        lease.checkpoint()
        if self.resource_identity(lease.action)!=lease.identity:
            raise PilotDenied("Selected fixture identity changed.")
        rect=wintypes.RECT()
        if not self._u.GetClientRect(self._handle,ctypes.byref(rect)):
            raise PilotDenied("Selected fixture metadata unavailable.")
        visible=bool(self._u.IsWindowVisible(self._handle))
        if visible:
            raise PilotDenied("Fixture must stay hidden.")
        width,height=rect.right-rect.left,rect.bottom-rect.top
        if not (0<width<=4096 and 0<height<=4096):
            raise PilotDenied("Fixture dimensions out of bounds.")
        lease.checkpoint()
        return {"kind":"inspect_window","window_id":FIXTURE_ID,"platform":"windows",
                "fixture":True,"visible":False,"client_width":width,"client_height":height,
                "process_id":self._pid}

    def close(self):
        if self._handle:
            try:
                self.identity_for(FIXTURE_ID)
            except PilotDenied:
                # Never destroy an unrecognised or replaced HWND.
                self._handle=None
                return
            self._u.RemovePropW(self._handle,self._property)
            self._u.DestroyWindow(self._handle)
            self._handle=None
