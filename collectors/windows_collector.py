"""Windows keyboard collector for Keyboard Heatmap.

This process runs on Windows and sends anonymous aggregated-friendly key events
to the local WSL server. It does not store typed text.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import queue
import signal
import threading
import time
import urllib.error
import urllib.request
import winreg
from ctypes import wintypes
from collections.abc import Callable


WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012

LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_PAUSE = 0x13
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C
VK_INSERT = 0x2D
VK_DELETE = 0x2E
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_NUMPAD0 = 0x60
VK_NUMPAD9 = 0x69
VK_MULTIPLY = 0x6A
VK_ADD = 0x6B
VK_SEPARATOR = 0x6C
VK_SUBTRACT = 0x6D
VK_DECIMAL = 0x6E
VK_DIVIDE = 0x6F
VK_F1 = 0x70
VK_F24 = 0x87
VK_NUMLOCK = 0x90
VK_SCROLL = 0x91
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

SPECIAL_KEYS = {
    VK_BACK: "Backspace",
    VK_TAB: "Tab",
    VK_RETURN: "Enter",
    VK_SHIFT: "Shift",
    VK_CONTROL: "Ctrl",
    VK_MENU: "Alt",
    VK_PAUSE: "Pause",
    VK_CAPITAL: "CapsLock",
    VK_ESCAPE: "Escape",
    VK_SPACE: "Space",
    VK_PRIOR: "PageUp",
    VK_NEXT: "PageDown",
    VK_END: "End",
    VK_HOME: "Home",
    VK_LEFT: "ArrowLeft",
    VK_UP: "ArrowUp",
    VK_RIGHT: "ArrowRight",
    VK_DOWN: "ArrowDown",
    VK_SNAPSHOT: "PrintScreen",
    VK_INSERT: "Insert",
    VK_DELETE: "Delete",
    VK_LWIN: "Win",
    VK_RWIN: "Win",
    VK_MULTIPLY: "Numpad*",
    VK_ADD: "Numpad+",
    VK_SEPARATOR: "NumpadSeparator",
    VK_SUBTRACT: "Numpad-",
    VK_DECIMAL: "Numpad.",
    VK_DIVIDE: "Numpad/",
    VK_NUMLOCK: "NumLock",
    VK_SCROLL: "ScrollLock",
    VK_LSHIFT: "Shift",
    VK_RSHIFT: "Shift",
    VK_LCONTROL: "Ctrl",
    VK_RCONTROL: "Ctrl",
    VK_LMENU: "Alt",
    VK_RMENU: "AltGr",
    0xBA: "OEM_1",
    0xBB: "OEM_PLUS",
    0xBC: "OEM_COMMA",
    0xBD: "OEM_MINUS",
    0xBE: "OEM_PERIOD",
    0xBF: "OEM_2",
    0xC0: "OEM_3",
    0xDB: "OEM_4",
    0xDC: "OEM_5",
    0xDD: "OEM_6",
    0xDE: "OEM_7",
    0xE2: "OEM_102",
}


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


LowLevelKeyboardProc = ctypes.WINFUNCTYPE(
    wintypes.LPARAM,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
HHOOK = getattr(wintypes, "HHOOK", wintypes.HANDLE)
HKL = getattr(wintypes, "HKL", wintypes.HANDLE)

user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int,
    LowLevelKeyboardProc,
    wintypes.HINSTANCE,
    wintypes.DWORD,
]
user32.SetWindowsHookExW.restype = HHOOK
user32.CallNextHookEx.argtypes = [
    wintypes.HHOOK,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.CallNextHookEx.restype = wintypes.LPARAM
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
user32.GetMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
user32.GetKeyboardState.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
user32.GetKeyboardState.restype = wintypes.BOOL
user32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
user32.GetKeyboardLayout.restype = HKL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetKeyboardLayoutNameW.argtypes = [wintypes.LPWSTR]
user32.GetKeyboardLayoutNameW.restype = wintypes.BOOL
user32.ToUnicodeEx.argtypes = [
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_ubyte),
    wintypes.LPWSTR,
    ctypes.c_int,
    wintypes.UINT,
    wintypes.HKL,
]
user32.ToUnicodeEx.restype = ctypes.c_int


def active_keyboard_layout() -> tuple[HKL, str]:
    window = user32.GetForegroundWindow()
    thread_id = user32.GetWindowThreadProcessId(window, None) if window else 0
    layout = user32.GetKeyboardLayout(thread_id)
    raw_value = ctypes.cast(layout, ctypes.c_void_p).value or 0
    return layout, f"{raw_value & 0xFFFFFFFF:08X}"


def windows_system_info() -> dict[str, str]:
    registry_names = {
        "manufacturer": "SystemManufacturer",
        "model": "SystemProductName",
        "family": "SystemFamily",
        "sku": "SystemSKU",
    }
    info: dict[str, str] = {}
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\BIOS",
        ) as key:
            for field, value_name in registry_names.items():
                try:
                    value, _value_type = winreg.QueryValueEx(key, value_name)
                except OSError:
                    continue
                text = str(value).strip()
                if text:
                    info[field] = text
    except OSError:
        pass

    _layout, layout_id = active_keyboard_layout()
    info["keyboard_layout_id"] = layout_id
    info["platform"] = "windows"
    info["source"] = "windows-registry"
    return info


def is_down(vk_code: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk_code) & 0x8000)


def key_name(vk_code: int) -> str:
    if 0x30 <= vk_code <= 0x39 or 0x41 <= vk_code <= 0x5A:
        return chr(vk_code)
    if VK_NUMPAD0 <= vk_code <= VK_NUMPAD9:
        return f"Numpad{vk_code - VK_NUMPAD0}"
    if VK_F1 <= vk_code <= VK_F24:
        return f"F{vk_code - VK_F1 + 1}"
    return SPECIAL_KEYS.get(vk_code, f"VK_{vk_code}")


def active_modifiers(vk_code: int) -> list[str]:
    shift = is_down(VK_SHIFT) or is_down(VK_LSHIFT) or is_down(VK_RSHIFT)
    ctrl = is_down(VK_CONTROL) or is_down(VK_LCONTROL) or is_down(VK_RCONTROL)
    alt = is_down(VK_MENU) or is_down(VK_LMENU) or is_down(VK_RMENU)
    win = is_down(VK_LWIN) or is_down(VK_RWIN)
    altgr = is_down(VK_RMENU) and ctrl

    modifiers: list[str] = []
    if ctrl and not altgr:
        modifiers.append("Ctrl")
    if alt and not altgr:
        modifiers.append("Alt")
    if altgr:
        modifiers.append("AltGr")
    if shift:
        modifiers.append("Shift")
    if win:
        modifiers.append("Win")

    modifier_keys = {
        VK_SHIFT,
        VK_LSHIFT,
        VK_RSHIFT,
        VK_CONTROL,
        VK_LCONTROL,
        VK_RCONTROL,
        VK_MENU,
        VK_LMENU,
        VK_RMENU,
        VK_LWIN,
        VK_RWIN,
    }
    if vk_code in modifier_keys:
        return [m for m in modifiers if m != key_name(vk_code)]
    return modifiers


def to_unicode(vk_code: int, scan_code: int, modifiers: list[str], layout: HKL) -> str:
    # Ctrl shortcuts do not produce text. AltGr is the exception on many layouts.
    if "Ctrl" in modifiers and "AltGr" not in modifiers:
        return ""
    keyboard_state = (ctypes.c_ubyte * 256)()
    if not user32.GetKeyboardState(keyboard_state):
        return ""
    buffer = ctypes.create_unicode_buffer(8)
    result = user32.ToUnicodeEx(
        vk_code,
        scan_code,
        keyboard_state,
        buffer,
        len(buffer),
        0,
        layout,
    )
    if result <= 0:
        return ""
    value = buffer.value[:result]
    if any(ord(ch) < 32 for ch in value):
        return ""
    return value


def build_chord(modifiers: list[str], char: str, name: str) -> str:
    target = char or name
    return "+".join([*modifiers, target]) if modifiers else target


class Sender(threading.Thread):
    def __init__(self, endpoint: str, events: "queue.Queue[dict]", stop_event: threading.Event):
        super().__init__(daemon=True)
        self.endpoint = endpoint
        self.events = events
        self.stop_event = stop_event
        self.pending: list[dict] = []

    def run(self) -> None:
        while not self.stop_event.is_set():
            self._drain_once(timeout=0.5)
            self._flush()
        while not self.events.empty():
            self._drain_once(timeout=0)
        self._flush()

    def _drain_once(self, timeout: float) -> None:
        try:
            item = self.events.get(timeout=timeout)
        except queue.Empty:
            return
        self.pending.append(item)
        while len(self.pending) < 100:
            try:
                self.pending.append(self.events.get_nowait())
            except queue.Empty:
                break

    def _flush(self) -> None:
        if not self.pending:
            return
        batch = self.pending[:100]
        body = json.dumps({"events": batch}).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(request, timeout=1.0).read()
        except (urllib.error.URLError, TimeoutError, OSError):
            self.pending = (batch + self.pending[100:])[-1000:]
            time.sleep(1.0)
            return
        self.pending = self.pending[100:]


class SystemInfoReporter(threading.Thread):
    def __init__(
        self,
        endpoint: str,
        payload: dict[str, str],
        stop_event: threading.Event,
    ):
        super().__init__(daemon=True)
        self.endpoint = endpoint
        self.payload = payload
        self.stop_event = stop_event

    def run(self) -> None:
        body = json.dumps(self.payload).encode("utf-8")
        while not self.stop_event.is_set():
            request = urllib.request.Request(
                self.endpoint,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(request, timeout=1.0).read()
            except (urllib.error.URLError, TimeoutError, OSError):
                self.stop_event.wait(1.0)
                continue
            return


class HealthMonitor(threading.Thread):
    def __init__(
        self,
        endpoint: str,
        stop_event: threading.Event,
        on_failure: Callable[[], None],
        interval: float = 2.0,
        max_failures: int = 3,
    ):
        super().__init__(daemon=True)
        self.endpoint = endpoint
        self.stop_event = stop_event
        self.on_failure = on_failure
        self.interval = interval
        self.max_failures = max_failures

    def run(self) -> None:
        failures = 0
        while not self.stop_event.wait(self.interval):
            request = urllib.request.Request(self.endpoint, method="GET")
            try:
                urllib.request.urlopen(request, timeout=1.0).read()
            except (urllib.error.URLError, TimeoutError, OSError):
                failures += 1
                if failures >= self.max_failures:
                    self.on_failure()
                    return
            else:
                failures = 0


class KeyboardCollector:
    def __init__(
        self,
        endpoint: str,
        health_endpoint: str,
        system_info_endpoint: str,
        ignore_injected: bool,
    ):
        self.endpoint = endpoint
        self.health_endpoint = health_endpoint
        self.system_info_endpoint = system_info_endpoint
        self.ignore_injected = ignore_injected
        self.events: "queue.Queue[dict]" = queue.Queue(maxsize=5000)
        self.stop_event = threading.Event()
        self.sender = Sender(endpoint, self.events, self.stop_event)
        self.system_info = windows_system_info()
        self.system_info_reporter = SystemInfoReporter(
            system_info_endpoint,
            self.system_info,
            self.stop_event,
        )
        self.monitor = HealthMonitor(health_endpoint, self.stop_event, self.stop)
        self.hook: HHOOK | None = None
        self.callback = LowLevelKeyboardProc(self._hook_proc)
        self.message_thread_id = 0

    def start(self) -> None:
        self.sender.start()
        self.system_info_reporter.start()
        self.monitor.start()
        module = kernel32.GetModuleHandleW(None)
        self.hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self.callback, module, 0)
        if not self.hook:
            raise ctypes.WinError(ctypes.get_last_error())
        self.message_thread_id = int(kernel32.GetCurrentThreadId())
        self._message_loop()

    def stop(self) -> None:
        self.stop_event.set()
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)
            self.hook = None
        if self.message_thread_id:
            user32.PostThreadMessageW(self.message_thread_id, WM_QUIT, 0, 0)

    def _message_loop(self) -> None:
        msg = wintypes.MSG()
        while not self.stop_event.is_set():
            result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if result == 0 or result == -1:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _hook_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code == 0 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
            event = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not (self.ignore_injected and event.flags & LLKHF_INJECTED):
                self._enqueue_event(event)
        return user32.CallNextHookEx(self.hook, n_code, w_param, l_param)

    def _enqueue_event(self, event: KBDLLHOOKSTRUCT) -> None:
        vk_code = int(event.vkCode)
        scan_code = int(event.scanCode)
        extended = bool(event.flags & LLKHF_EXTENDED)
        name = key_name(vk_code)
        modifiers = active_modifiers(vk_code)
        layout, layout_id = active_keyboard_layout()
        char = to_unicode(vk_code, scan_code, modifiers, layout)
        payload = {
            "timestamp": time.time(),
            "key_code": vk_code,
            "scan_code": scan_code,
            "physical_code": f"E{scan_code}" if extended else str(scan_code),
            "key_name": name,
            "char": char,
            "modifiers": modifiers,
            "chord": build_chord(modifiers, char, name),
            "keyboard_layout_id": layout_id,
            "source": "windows-hook",
        }
        try:
            self.events.put_nowait(payload)
        except queue.Full:
            pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Keyboard Heatmap Windows collector")
    parser.add_argument(
        "--endpoint",
        default="http://127.0.0.1:8765/api/events",
        help="Local server endpoint receiving events",
    )
    parser.add_argument(
        "--health-endpoint",
        default="http://127.0.0.1:8765/api/health",
        help="Local server health endpoint used to stop when the server is gone",
    )
    parser.add_argument(
        "--system-info-endpoint",
        default="http://127.0.0.1:8765/api/system-info",
        help="Local server endpoint receiving detected Windows hardware information",
    )
    parser.add_argument(
        "--include-injected",
        action="store_true",
        help="Also count injected/synthetic key events.",
    )
    parser.add_argument(
        "--print-system-info",
        action="store_true",
        help="Print detected Windows hardware information and exit.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.print_system_info:
        print(json.dumps(windows_system_info(), ensure_ascii=False))
        return 0

    collector = KeyboardCollector(
        endpoint=args.endpoint,
        health_endpoint=args.health_endpoint,
        system_info_endpoint=args.system_info_endpoint,
        ignore_injected=not args.include_injected,
    )

    def stop(_signum: int, _frame: object) -> None:
        collector.stop()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    detected_model = collector.system_info.get("model", "unknown model")
    print(f"Keyboard collector sending to {args.endpoint}", flush=True)
    print(f"Detected Windows device: {detected_model}", flush=True)
    collector.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
