from __future__ import annotations

import tempfile
import time
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from keyboard_heatmap.storage import KeyboardStore


def main() -> int:
    with tempfile.TemporaryDirectory() as directory:
        store = KeyboardStore(Path(directory) / "heatmap.sqlite")
        store.initialize()
        stored_system = store.set_system_info(
            {
                "manufacturer": "HP",
                "model": "HP ProBook Test",
                "keyboard_layout_id": "00000409",
                "source": "windows-registry",
            }
        )
        assert stored_system["manufacturer"] == "HP"
        assert store.get_system_info()["model"] == "HP ProBook Test"
        now = time.time()
        inserted = store.record_events(
            [
                {
                    "timestamp": now,
                    "physical_code": "26",
                    "scan_code": 26,
                    "key_code": 219,
                    "key_name": "OEM_4",
                    "char": "{",
                    "modifiers": ["Shift"],
                    "count": 6,
                },
                {
                    "timestamp": now + 0.1,
                    "physical_code": "57",
                    "scan_code": 57,
                    "key_code": 32,
                    "key_name": "Space",
                    "char": " ",
                    "count": 2,
                },
                {
                    "timestamp": now + 0.2,
                    "physical_code": "16",
                    "scan_code": 16,
                    "key_code": 81,
                    "key_name": "Q",
                    "char": "q",
                },
                {
                    "timestamp": now + 0.35,
                    "physical_code": "22",
                    "scan_code": 22,
                    "key_code": 85,
                    "key_name": "U",
                    "char": "u",
                },
            ]
        )
        assert inserted == 4
        correction_inserted = store.record_events(
            [
                {
                    "timestamp": now + 0.5,
                    "physical_code": "45",
                    "scan_code": 45,
                    "key_code": 88,
                    "key_name": "X",
                    "char": "x",
                },
                {
                    "timestamp": now + 0.65,
                    "physical_code": "14",
                    "scan_code": 14,
                    "key_code": 8,
                    "key_name": "Backspace",
                    "char": "",
                },
                {
                    "timestamp": now + 0.82,
                    "physical_code": "46",
                    "scan_code": 46,
                    "key_code": 67,
                    "key_name": "C",
                    "char": "c",
                },
            ]
        )
        assert correction_inserted == 3
        stats = store.stats()
        assert stats["summary"]["total_events"] == 13
        assert stats["keys"][0]["physical_code"] == "26"
        assert stats["chars"][0]["char"] == "{"
        transitions = store.transitions(from_key="16")
        assert transitions["transitions"][0]["to_physical_code"] == "22"
        assert transitions["transitions"][0]["probability"] == 1
        assert stats["recommendations"]
        layouts = store.layout_recommendations()
        assert layouts["status"] == "collecting"
        assert layouts["sample"]["correction_events"] == 1
        assert layouts["sample"]["timing_events"] >= 2
        assert layouts["existing"]["rows"]
        assert [len(row) for row in layouts["custom"]["rows"]] == [13, 13, 11, 10]
        assert [len(row) for row in layouts["custom"]["shift_rows"]] == [13, 13, 11, 10]
        displayed_symbols = {
            key
            for layer in (layouts["custom"]["rows"], layouts["custom"]["shift_rows"])
            for row in layer
            for key in row
        }
        assert "[" in displayed_symbols
        assert not any(symbol.startswith("__empty_") for symbol in displayed_symbols)
        assert layouts == store.layout_recommendations()
    print("smoke test ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
