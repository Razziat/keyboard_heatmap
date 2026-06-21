from __future__ import annotations

import tempfile
import time
import sqlite3
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from keyboard_heatmap.storage import KeyboardStore
from keyboard_heatmap.collector_launcher import detect_runtime
from collectors.linux_collector import evdev_to_physical_code, normalize_layout_id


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
        layout_id = "00000409"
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
                    "keyboard_layout_id": layout_id,
                },
                {
                    "timestamp": now + 0.1,
                    "physical_code": "57",
                    "scan_code": 57,
                    "key_code": 32,
                    "key_name": "Space",
                    "char": " ",
                    "count": 2,
                    "keyboard_layout_id": layout_id,
                },
                {
                    "timestamp": now + 0.2,
                    "physical_code": "16",
                    "scan_code": 16,
                    "key_code": 81,
                    "key_name": "Q",
                    "char": "q",
                    "keyboard_layout_id": layout_id,
                },
                {
                    "timestamp": now + 0.35,
                    "physical_code": "22",
                    "scan_code": 22,
                    "key_code": 85,
                    "key_name": "U",
                    "char": "u",
                    "keyboard_layout_id": layout_id,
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
                    "keyboard_layout_id": layout_id,
                },
                {
                    "timestamp": now + 0.65,
                    "physical_code": "14",
                    "scan_code": 14,
                    "key_code": 8,
                    "key_name": "Backspace",
                    "char": "",
                    "keyboard_layout_id": layout_id,
                },
                {
                    "timestamp": now + 0.82,
                    "physical_code": "46",
                    "scan_code": 46,
                    "key_code": 67,
                    "key_name": "C",
                    "char": "c",
                    "keyboard_layout_id": layout_id,
                },
            ]
        )
        assert correction_inserted == 3
        french_inserted = store.record_events(
            [
                {
                    "timestamp": now + 1.2,
                    "physical_code": "16",
                    "scan_code": 16,
                    "key_code": 65,
                    "key_name": "A",
                    "char": "a",
                    "count": 3,
                    "keyboard_layout_id": "0000040C",
                }
            ]
        )
        assert french_inserted == 1
        stats = store.stats()
        assert stats["summary"]["total_events"] == 16
        assert store.stats(layout=layout_id)["summary"]["total_events"] == 13
        assert store.stats(layout="0000040C")["summary"]["total_events"] == 3
        assert stats["keys"][0]["physical_code"] == "26"
        assert stats["chars"][0]["char"] == "{"
        transitions = store.transitions(from_key="16")
        assert transitions["transitions"][0]["to_physical_code"] == "22"
        assert transitions["transitions"][0]["probability"] == 1
        assert stats["recommendations"]
        layouts = store.layout_recommendations(layout=layout_id)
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
        assert layouts == store.layout_recommendations(layout=layout_id)
        observed = store.observed_layouts()
        assert observed["active"] == "0000040C"
        assert {item["id"] for item in observed["layouts"]} == {"00000409", "0000040C"}

        assert detect_runtime() in {"windows", "wsl", "linux"}
        assert evdev_to_physical_code(30) == "30"
        assert evdev_to_physical_code(97) == "E29"
        assert normalize_layout_id("US intl") == "linux:us-intl"

        legacy_path = Path(directory) / "legacy.sqlite"
        with sqlite3.connect(legacy_path) as connection:
            connection.execute(
                """
                CREATE TABLE key_counts (
                    bucket_start TEXT NOT NULL,
                    profile TEXT NOT NULL,
                    physical_code TEXT NOT NULL,
                    scan_code INTEGER NOT NULL,
                    key_code INTEGER NOT NULL,
                    key_name TEXT NOT NULL,
                    char TEXT NOT NULL,
                    modifiers TEXT NOT NULL,
                    chord TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (
                        bucket_start, profile, physical_code, key_code,
                        char, modifiers, chord
                    )
                )
                """
            )
            connection.execute(
                """
                INSERT INTO key_counts VALUES
                ('2026-01-01T00:00', 'default', '30', 30, 65, 'A', 'a', '', 'a', 4)
                """
            )
        legacy = KeyboardStore(legacy_path)
        legacy.initialize()
        assert legacy.stats()["summary"]["total_events"] == 4
        assert legacy.observed_layouts()["layouts"][0]["id"] == "unknown"
    print("smoke test ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
