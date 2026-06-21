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
    with urllib.request.urlopen(request, timeout=15) as response:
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
            function_row = layout["rows"][0]
            assert function_row["variant"] == "function"
            function_codes = [
                key["code"]
                for key in function_row["keys"]
                if "code" in key
            ]
            assert function_codes == [
                "1", "59", "60", "61", "62", "63", "64",
                "65", "66", "67", "68", "87", "88",
            ]
            system_info_response = request_json(
                f"{base_url}/api/system-info",
                method="POST",
                payload={
                    "manufacturer": "HP",
                    "model": "HP ProBook Test",
                    "keyboard_layout_id": "00000409",
                    "source": "windows-registry",
                },
            )
            assert system_info_response["system_info"]["manufacturer"] == "HP"
            system_info = request_json(f"{base_url}/api/system-info")
            assert system_info["model"] == "HP ProBook Test"
            collector_status = request_json(f"{base_url}/api/collector-status")
            assert collector_status["system_info"]["keyboard_layout_id"] == "00000409"
            assert collector_status["runtime"] in {"windows", "wsl", "linux"}
            request_json(f"{base_url}/api/demo-data", method="POST", payload={})
            stats = request_json(f"{base_url}/api/stats")
            assert stats["summary"]["total_events"] > 0
            assert stats["transition_summary"]["total_transitions"] > 0
            transitions = request_json(f"{base_url}/api/transitions?from=57")
            assert transitions["transitions"]
            grouped = request_json(f"{base_url}/api/transitions")
            assert grouped["by_from"]
            assert len(grouped["by_from"][0]["next"]) <= 5
            top_combo_totals = [
                group["next"][0]["total"]
                for group in grouped["by_from"]
                if group["next"]
            ]
            assert top_combo_totals == sorted(top_combo_totals, reverse=True)
            assert stats["recommendations"]
            layouts = request_json(f"{base_url}/api/layout-recommendations")
            assert layouts["status"] == "collecting"
            assert layouts["method"]["latency_model"] == "trained"
            assert layouts["method"]["error_model"] == "trained"
            assert layouts["sample"]["correction_events"] >= 300
            assert layouts["existing"]["id"] in {
                "qwerty-us", "colemak", "dvorak", "azerty-fr",
            }
            assert [len(row) for row in layouts["custom"]["rows"]] == [13, 13, 11, 10]
            assert [len(row) for row in layouts["custom"]["shift_rows"]] == [13, 13, 11, 10]
            assert layouts["custom"]["estimated_wpm"] > 0
            observed = request_json(f"{base_url}/api/layouts/observed")
            assert observed["active"] == "00000409"
            filtered_stats = request_json(f"{base_url}/api/stats?layout=00000409")
            assert filtered_stats["summary"]["total_events"] == stats["summary"]["total_events"]

            request_json(
                f"{base_url}/api/events",
                method="POST",
                payload={
                    "events": [
                        {
                            "timestamp": time.time(),
                            "physical_code": "16",
                            "scan_code": 16,
                            "key_code": 65,
                            "key_name": "A",
                            "char": "a",
                            "keyboard_layout_id": "040C040C",
                        }
                    ]
                },
            )
            observed = request_json(f"{base_url}/api/layouts/observed")
            assert observed["active"] == "040C040C"
            current_layout = request_json(f"{base_url}/api/layouts/current")
            assert current_layout["id"] == "azerty-fr"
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
