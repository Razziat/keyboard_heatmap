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
        store.set_current_profile("dev")
        now = time.time()
        inserted = store.record_events(
            [
                {
                    "timestamp": now,
                    "profile": "active",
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
                    "profile": "active",
                    "physical_code": "57",
                    "scan_code": 57,
                    "key_code": 32,
                    "key_name": "Space",
                    "char": " ",
                    "count": 2,
                },
                {
                    "timestamp": now + 0.2,
                    "profile": "active",
                    "physical_code": "16",
                    "scan_code": 16,
                    "key_code": 81,
                    "key_name": "Q",
                    "char": "q",
                },
                {
                    "timestamp": now + 0.35,
                    "profile": "active",
                    "physical_code": "22",
                    "scan_code": 22,
                    "key_code": 85,
                    "key_name": "U",
                    "char": "u",
                },
            ]
        )
        assert inserted == 4
        stats = store.stats(profile="dev")
        assert stats["summary"]["total_events"] == 10
        assert stats["keys"][0]["physical_code"] == "26"
        assert stats["chars"][0]["char"] == "{"
        transitions = store.transitions(profile="dev", from_key="16")
        assert transitions["transitions"][0]["to_physical_code"] == "22"
        assert transitions["transitions"][0]["probability"] == 1
        assert stats["recommendations"]
    print("smoke test ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
