from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8765
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "keyboard_heatmap.sqlite"
DEFAULT_COLLECTOR_LOG_PATH = PROJECT_ROOT / "data" / "windows_collector.log"
LAYOUTS_DIR = PROJECT_ROOT / "layouts"
