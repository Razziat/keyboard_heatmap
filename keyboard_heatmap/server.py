from __future__ import annotations

import argparse
import json
import mimetypes
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .collector_launcher import CollectorLaunch, detect_runtime, launch_collector, stop_process
from .config import (
    DEFAULT_COLLECTOR_LOG_PATH,
    DEFAULT_DB_PATH,
    DEFAULT_HOST,
    DEFAULT_PORT,
    LAYOUTS_DIR,
    PROJECT_ROOT,
)
from .storage import KeyboardStore


STATIC_DIR = Path(__file__).resolve().parent / "static"


def is_french_layout(layout_id: str) -> bool:
    value = layout_id.strip().lower()
    return value.startswith("linux:fr") or (
        len(value) == 8
        and all(character in "0123456789abcdef" for character in value)
        and value.endswith("040c")
    )


class HeatmapRequestHandler(BaseHTTPRequestHandler):
    store: KeyboardStore
    collector_enabled: bool = False
    collector_process: Any = None
    collector_log_path: Path = DEFAULT_COLLECTOR_LOG_PATH
    collector_runtime: str = detect_runtime()
    collector_kind: str = "disabled"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write("[heatmap] " + format % args + "\n")

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json({"ok": True})
            return
        if parsed.path == "/api/collector-status":
            self.send_json(self.collector_status())
            return
        if parsed.path == "/api/system-info":
            self.send_json(self.store.get_system_info())
            return
        if parsed.path == "/api/layouts/observed":
            self.send_json(self.store.observed_layouts())
            return
        if parsed.path == "/api/stats":
            query = parse_qs(parsed.query)
            layout = query.get("layout", ["all"])[0]
            self.send_json(self.store.stats(layout=layout))
            return
        if parsed.path == "/api/transitions":
            query = parse_qs(parsed.query)
            from_key = query.get("from", [None])[0]
            layout = query.get("layout", ["all"])[0]
            self.send_json(self.store.transitions(from_key=from_key, layout=layout))
            return
        if parsed.path == "/api/layout-recommendations":
            query = parse_qs(parsed.query)
            layout = query.get("layout", ["active"])[0]
            self.send_json(self.store.layout_recommendations(layout=layout))
            return
        if parsed.path == "/api/layouts/azerty":
            self.serve_file(LAYOUTS_DIR / "azerty.json", content_type="application/json")
            return
        if parsed.path == "/api/layouts/current":
            self.serve_file(self.current_layout_file(), content_type="application/json")
            return
        if parsed.path == "/api/layouts/qwerty-us":
            self.serve_file(LAYOUTS_DIR / "qwerty_us.json", content_type="application/json")
            return
        if parsed.path == "/":
            self.serve_file(STATIC_DIR / "index.html")
            return
        if parsed.path.startswith("/static/"):
            relative = parsed.path.removeprefix("/static/")
            self.serve_static(relative)
            return
        self.send_error(404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/events":
            payload = self.read_json()
            if isinstance(payload, list):
                events = payload
            else:
                events = payload.get("events", []) if isinstance(payload, dict) else []
            inserted = self.store.record_events(events)
            self.send_json({"ok": True, "events": inserted})
            return
        if parsed.path == "/api/system-info":
            payload = self.read_json()
            system_info = self.store.set_system_info(payload)
            self.send_json({"ok": True, "system_info": system_info})
            return
        if parsed.path == "/api/demo-data":
            self.store.seed_demo_data()
            self.send_json({"ok": True})
            return
        if parsed.path == "/api/reset":
            self.store.reset_counts()
            self.send_json({"ok": True})
            return
        self.send_error(404)

    def read_json(self) -> Any:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self.send_error(400, "Invalid JSON")
            return {}

    def send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def collector_status(self) -> dict[str, Any]:
        process = self.collector_process
        running = bool(process and process.poll() is None)
        exit_code = None if not process else process.poll()
        active_layout = self.store.get_active_layout()
        system_info = self.store.get_system_info()
        if active_layout != "unknown":
            system_info["keyboard_layout_id"] = active_layout
        return {
            "enabled": self.collector_enabled,
            "running": running,
            "pid": process.pid if process else None,
            "exit_code": exit_code,
            "runtime": self.collector_runtime,
            "collector": self.collector_kind,
            "active_layout": active_layout,
            "system_info": system_info,
            "log_tail": self.read_collector_log_tail(),
        }

    def current_layout_file(self) -> Path:
        layout_id = self.store.get_active_layout()
        return LAYOUTS_DIR / (
            "azerty.json" if is_french_layout(layout_id) else "qwerty_us.json"
        )

    def read_collector_log_tail(self) -> str:
        try:
            text = self.collector_log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return text[-2000:]

    def serve_static(self, relative: str) -> None:
        target = (STATIC_DIR / relative).resolve()
        root = STATIC_DIR.resolve()
        if root not in target.parents and target != root:
            self.send_error(404)
            return
        self.serve_file(target)

    def serve_file(self, path: Path, content_type: str | None = None) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(404)
            return
        body = path.read_bytes()
        guessed_type = content_type or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", guessed_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Keyboard Heatmap local server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", default=DEFAULT_PORT, type=int)
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH))
    parser.add_argument(
        "--no-collector",
        action="store_true",
        help="Do not launch the platform keyboard collector.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    db_path = Path(args.db)
    store = KeyboardStore(db_path)
    store.initialize()

    HeatmapRequestHandler.store = store
    server = ThreadingHTTPServer((args.host, args.port), HeatmapRequestHandler)
    public_host = "localhost" if args.host in {"0.0.0.0", "::"} else args.host
    endpoint = f"http://{public_host}:{args.port}/api/events"
    collector_launch = CollectorLaunch(
        process=None,
        runtime=detect_runtime(),
        collector="disabled",
    )

    if not args.no_collector:
        collector_launch = launch_collector(
            endpoint=endpoint,
            project_root=PROJECT_ROOT,
            log_path=DEFAULT_COLLECTOR_LOG_PATH,
        )
    collector_process = collector_launch.process

    HeatmapRequestHandler.collector_enabled = not args.no_collector
    HeatmapRequestHandler.collector_process = collector_process
    HeatmapRequestHandler.collector_log_path = DEFAULT_COLLECTOR_LOG_PATH
    HeatmapRequestHandler.collector_runtime = collector_launch.runtime
    HeatmapRequestHandler.collector_kind = collector_launch.collector

    def request_stop(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, request_stop)

    url = f"http://{public_host}:{args.port}"
    print(f"Keyboard Heatmap running at {url}")
    if collector_process:
        print(
            f"{collector_launch.collector.capitalize()} collector started "
            f"for {collector_launch.runtime}."
        )
    elif not args.no_collector:
        print("Windows collector not started. UI/API still running.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_process(collector_process)
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
