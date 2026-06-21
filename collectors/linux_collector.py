"""Linux keyboard collector for Keyboard Heatmap.

The collector uses pynput for global key events. X11 is supported directly.
Wayland support depends on the compositor and its global-input policy.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable


EXTENDED_EVDEV_CODES = {
    96: "E28",
    97: "E29",
    98: "E35",
    100: "E56",
    125: "E91",
    126: "E92",
    127: "E93",
}

SPECIAL_KEY_NAMES = {
    "alt": "Alt",
    "alt_l": "Alt",
    "alt_r": "AltGr",
    "alt_gr": "AltGr",
    "backspace": "Backspace",
    "caps_lock": "CapsLock",
    "cmd": "Win",
    "cmd_l": "Win",
    "cmd_r": "Win",
    "ctrl": "Ctrl",
    "ctrl_l": "Ctrl",
    "ctrl_r": "Ctrl",
    "delete": "Delete",
    "down": "ArrowDown",
    "end": "End",
    "enter": "Enter",
    "esc": "Escape",
    "home": "Home",
    "insert": "Insert",
    "left": "ArrowLeft",
    "menu": "Menu",
    "page_down": "PageDown",
    "page_up": "PageUp",
    "right": "ArrowRight",
    "shift": "Shift",
    "shift_l": "Shift",
    "shift_r": "Shift",
    "space": "Space",
    "tab": "Tab",
    "up": "ArrowUp",
}

MODIFIER_NAMES = {
    "alt": "Alt",
    "alt_l": "Alt",
    "alt_r": "AltGr",
    "alt_gr": "AltGr",
    "ctrl": "Ctrl",
    "ctrl_l": "Ctrl",
    "ctrl_r": "Ctrl",
    "shift": "Shift",
    "shift_l": "Shift",
    "shift_r": "Shift",
    "cmd": "Win",
    "cmd_l": "Win",
    "cmd_r": "Win",
}


def run_command(command: list[str], timeout: float = 0.5) -> str:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def normalize_layout_id(value: str, source: str = "linux") -> str:
    normalized = "-".join(value.strip().lower().replace("_", "-").split())
    return f"{source}:{normalized}" if normalized else "unknown"


class LinuxLayoutDetector:
    def __init__(self, cache_seconds: float = 0.35):
        self.cache_seconds = cache_seconds
        self._last_check = 0.0
        self._last_value = "unknown"

    def current(self, force: bool = False) -> str:
        now = time.monotonic()
        if not force and now - self._last_check < self.cache_seconds:
            return self._last_value
        self._last_check = now
        detected = self._from_xkb_switch() or self._from_sway() or self._from_setxkbmap()
        if not detected:
            detected = self._from_environment()
        if detected:
            self._last_value = detected
        return self._last_value

    def _from_xkb_switch(self) -> str:
        if not shutil.which("xkb-switch"):
            return ""
        value = run_command(["xkb-switch", "-p"])
        return normalize_layout_id(value) if value else ""

    def _from_sway(self) -> str:
        if not os.environ.get("SWAYSOCK") or not shutil.which("swaymsg"):
            return ""
        raw = run_command(["swaymsg", "-t", "get_inputs", "-r"])
        if not raw:
            return ""
        try:
            inputs = json.loads(raw)
        except json.JSONDecodeError:
            return ""
        for item in inputs if isinstance(inputs, list) else []:
            value = item.get("xkb_active_layout_name")
            if value:
                return normalize_layout_id(str(value))
        return ""

    def _from_setxkbmap(self) -> str:
        if not os.environ.get("DISPLAY") or not shutil.which("setxkbmap"):
            return ""
        raw = run_command(["setxkbmap", "-query"])
        layout = ""
        variant = ""
        for line in raw.splitlines():
            key, separator, value = line.partition(":")
            if not separator:
                continue
            if key.strip() == "layout":
                layout = value.strip().split(",")[0]
            elif key.strip() == "variant":
                variant = value.strip().split(",")[0]
        value = f"{layout}-{variant}" if variant else layout
        return normalize_layout_id(value) if value else ""

    def _from_environment(self) -> str:
        layout = os.environ.get("XKB_DEFAULT_LAYOUT", "")
        variant = os.environ.get("XKB_DEFAULT_VARIANT", "")
        value = f"{layout}-{variant}" if layout and variant else layout
        return normalize_layout_id(value) if value else ""


def linux_system_info(layout_detector: LinuxLayoutDetector) -> dict[str, str]:
    dmi_fields = {
        "manufacturer": "/sys/devices/virtual/dmi/id/sys_vendor",
        "model": "/sys/devices/virtual/dmi/id/product_name",
        "family": "/sys/devices/virtual/dmi/id/product_family",
        "sku": "/sys/devices/virtual/dmi/id/product_sku",
    }
    info: dict[str, str] = {}
    for field, filename in dmi_fields.items():
        try:
            value = Path(filename).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if value:
            info[field] = value
    info["keyboard_layout_id"] = layout_detector.current(force=True)
    info["platform"] = "linux"
    info["display_server"] = "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11"
    info["source"] = "linux-dmi-xkb"
    return info


def evdev_to_physical_code(evdev_code: int) -> str:
    return EXTENDED_EVDEV_CODES.get(evdev_code, str(evdev_code) if evdev_code >= 0 else "unknown")


def pynput_vk(key: Any) -> int:
    value = getattr(key, "vk", None)
    if value is None:
        value = getattr(getattr(key, "value", None), "vk", None)
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def key_identifier(key: Any) -> str:
    name = getattr(key, "name", None)
    if name:
        return str(name)
    text = str(key)
    return text.removeprefix("Key.").strip("'")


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


class Reporter(threading.Thread):
    def __init__(self, endpoint: str, payload: dict[str, str], stop_event: threading.Event):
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
    def __init__(self, endpoint: str, stop_event: threading.Event, on_failure: Callable[[], None]):
        super().__init__(daemon=True)
        self.endpoint = endpoint
        self.stop_event = stop_event
        self.on_failure = on_failure

    def run(self) -> None:
        failures = 0
        while not self.stop_event.wait(2.0):
            try:
                urllib.request.urlopen(self.endpoint, timeout=1.0).read()
            except (urllib.error.URLError, TimeoutError, OSError):
                failures += 1
                if failures >= 3:
                    self.on_failure()
                    return
            else:
                failures = 0


class LinuxKeyboardCollector:
    def __init__(
        self,
        endpoint: str,
        health_endpoint: str,
        system_info_endpoint: str,
        keyboard_module: Any,
    ):
        self.endpoint = endpoint
        self.keyboard = keyboard_module
        self.layout_detector = LinuxLayoutDetector()
        self.stop_event = threading.Event()
        self.events: "queue.Queue[dict]" = queue.Queue(maxsize=5000)
        self.modifiers: set[str] = set()
        self.listener: Any = None
        self.sender = Sender(endpoint, self.events, self.stop_event)
        self.reporter = Reporter(
            system_info_endpoint,
            linux_system_info(self.layout_detector),
            self.stop_event,
        )
        self.monitor = HealthMonitor(health_endpoint, self.stop_event, self.stop)

    def start(self) -> None:
        self.sender.start()
        self.reporter.start()
        self.monitor.start()
        self.listener = self.keyboard.Listener(on_press=self.on_press, on_release=self.on_release)
        self.listener.start()
        self.listener.join()

    def stop(self) -> None:
        self.stop_event.set()
        if self.listener:
            self.listener.stop()

    def on_press(self, key: Any) -> None:
        identifier = key_identifier(key)
        modifier = MODIFIER_NAMES.get(identifier)
        if modifier:
            self.modifiers.add(modifier)

        vk = pynput_vk(key)
        evdev_code = vk - 8 if vk >= 8 else -1
        physical_code = evdev_to_physical_code(evdev_code)
        name = SPECIAL_KEY_NAMES.get(identifier)
        char = getattr(key, "char", None) or ""
        if not name:
            name = char.upper() if len(char) == 1 and char.isalpha() else identifier
        modifiers = sorted(self.modifiers, key=("Ctrl", "Alt", "AltGr", "Shift", "Win").index)
        if modifier in modifiers:
            modifiers.remove(modifier)
        if "Ctrl" in modifiers and "AltGr" not in modifiers:
            char = ""
        target = char or name
        payload = {
            "timestamp": time.time(),
            "key_code": vk,
            "scan_code": evdev_code,
            "physical_code": physical_code,
            "key_name": name,
            "char": char,
            "modifiers": modifiers,
            "chord": "+".join([*modifiers, target]) if modifiers else target,
            "keyboard_layout_id": self.layout_detector.current(),
            "source": "linux-pynput",
        }
        try:
            self.events.put_nowait(payload)
        except queue.Full:
            pass

    def on_release(self, key: Any) -> None:
        modifier = MODIFIER_NAMES.get(key_identifier(key))
        if modifier:
            self.modifiers.discard(modifier)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Keyboard Heatmap Linux collector")
    parser.add_argument("--endpoint", default="http://127.0.0.1:8765/api/events")
    parser.add_argument("--health-endpoint", default="http://127.0.0.1:8765/api/health")
    parser.add_argument("--system-info-endpoint", default="http://127.0.0.1:8765/api/system-info")
    parser.add_argument("--print-system-info", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    detector = LinuxLayoutDetector()
    if args.print_system_info:
        print(json.dumps(linux_system_info(detector), ensure_ascii=False))
        return 0
    try:
        from pynput import keyboard
    except ImportError:
        print(
            "Linux collector requires pynput. Run: "
            "python3 -m pip install -r requirements-linux.txt",
            flush=True,
        )
        return 2

    if os.environ.get("WAYLAND_DISPLAY"):
        print(
            "Wayland detected. Global capture depends on compositor permissions; "
            "an X11 session may be required.",
            flush=True,
        )
    collector = LinuxKeyboardCollector(
        endpoint=args.endpoint,
        health_endpoint=args.health_endpoint,
        system_info_endpoint=args.system_info_endpoint,
        keyboard_module=keyboard,
    )

    def stop(_signum: int, _frame: object) -> None:
        collector.stop()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    print(f"Linux keyboard collector sending to {args.endpoint}", flush=True)
    try:
        collector.start()
    except Exception as error:  # noqa: BLE001 - provide backend/display diagnostics in the log.
        print(f"Linux collector failed: {error}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
