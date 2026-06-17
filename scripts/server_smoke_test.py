from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def request_json(url: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_until_ready(base_url: str) -> None:
    deadline = time.time() + 5
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            request_json(f"{base_url}/api/health")
            return
        except Exception as error:  # noqa: BLE001 - smoke test reports final error.
            last_error = error
            time.sleep(0.2)
    raise RuntimeError(f"server did not become ready: {last_error}")


def main() -> int:
    port = 9876
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as directory:
        db_path = Path(directory) / "heatmap.sqlite"
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "keyboard_heatmap",
                "--no-collector",
                "--port",
                str(port),
                "--db",
                str(db_path),
            ],
            cwd=PROJECT_ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            wait_until_ready(base_url)
            layout = request_json(f"{base_url}/api/layouts/current")
            assert layout["id"] == "qwerty-us"
            request_json(f"{base_url}/api/demo-data", method="POST", payload={})
            stats = request_json(f"{base_url}/api/stats?profile=dev")
            assert stats["summary"]["total_events"] > 0
            assert stats["transition_summary"]["total_transitions"] > 0
            transitions = request_json(f"{base_url}/api/transitions?profile=dev&from=57")
            assert transitions["transitions"]
            assert stats["recommendations"]
        finally:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
    print("server smoke test ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
