from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from .optimizer import recommend_layouts


MODIFIER_ORDER = ["Ctrl", "Alt", "AltGr", "Shift", "Win"]
TRANSITION_MAX_GAP_SECONDS = 3.0
CORRECTION_MAX_GAP_SECONDS = 2.5
BACKSPACE_CODES = {"14", "E14"}
MODIFIER_KEY_NAMES = {"Shift", "Ctrl", "Control", "Alt", "AltGr", "Win", "Menu"}


def normalize_modifiers(value: Any) -> list[str]:
    if isinstance(value, str):
        raw = [part for part in value.replace(",", "+").split("+") if part]
    elif isinstance(value, Iterable):
        raw = [str(part) for part in value if part]
    else:
        raw = []
    seen = set(raw)
    ordered = [modifier for modifier in MODIFIER_ORDER if modifier in seen]
    ordered.extend(sorted(seen - set(MODIFIER_ORDER)))
    return ordered


def timestamp_value(timestamp: Any) -> float:
    try:
        return float(timestamp)
    except (TypeError, ValueError):
        return time.time()


def minute_bucket(timestamp: Any) -> str:
    value = timestamp_value(timestamp)
    return datetime.fromtimestamp(value).replace(second=0, microsecond=0).isoformat(timespec="minutes")


def clean_text(value: Any, limit: int = 32) -> str:
    if value is None:
        return ""
    text = str(value)
    text = "".join(ch for ch in text if ch == "\t" or ord(ch) >= 32)
    return text[:limit]


def build_physical_code(event: dict[str, Any], scan_code: int) -> str:
    physical_code = clean_text(event.get("physical_code"), 12)
    if physical_code:
        return physical_code
    if scan_code < 0:
        return "unknown"
    return f"E{scan_code}" if event.get("extended") else str(scan_code)


def build_chord(modifiers: list[str], char: str, key_name: str) -> str:
    target = char or key_name
    return "+".join([*modifiers, target]) if modifiers else target


class KeyboardStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._last_event: dict[str, Any] | None = None
        self._event_before_last: dict[str, Any] | None = None
        self._pending_correction: dict[str, Any] | None = None

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS key_counts (
                    bucket_start TEXT NOT NULL,
                    profile TEXT NOT NULL,
                    physical_code TEXT NOT NULL,
                    scan_code INTEGER NOT NULL,
                    key_code INTEGER NOT NULL,
                    key_name TEXT NOT NULL,
                    char TEXT NOT NULL,
                    modifiers TEXT NOT NULL,
                    chord TEXT NOT NULL,
                    keyboard_layout_id TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (
                        bucket_start,
                        profile,
                        physical_code,
                        key_code,
                        char,
                        modifiers,
                        chord,
                        keyboard_layout_id
                    )
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_key_counts_profile
                ON key_counts(profile, bucket_start)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS key_transitions (
                    profile TEXT NOT NULL,
                    from_physical_code TEXT NOT NULL,
                    from_key_name TEXT NOT NULL,
                    to_physical_code TEXT NOT NULL,
                    to_key_name TEXT NOT NULL,
                    keyboard_layout_id TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (
                        profile,
                        from_physical_code,
                        to_physical_code,
                        keyboard_layout_id
                    )
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_key_transitions_from
                ON key_transitions(profile, from_physical_code, count DESC)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS transition_timings (
                    from_physical_code TEXT NOT NULL,
                    to_physical_code TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    total_interval_ms REAL NOT NULL,
                    min_interval_ms REAL NOT NULL,
                    max_interval_ms REAL NOT NULL,
                    keyboard_layout_id TEXT NOT NULL,
                    PRIMARY KEY (from_physical_code, to_physical_code, keyboard_layout_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS key_corrections (
                    wrong_physical_code TEXT NOT NULL,
                    corrected_physical_code TEXT NOT NULL,
                    context_physical_code TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    total_delay_ms REAL NOT NULL,
                    keyboard_layout_id TEXT NOT NULL,
                    PRIMARY KEY (
                        wrong_physical_code,
                        corrected_physical_code,
                        context_physical_code,
                        keyboard_layout_id
                    )
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_key_corrections_wrong
                ON key_corrections(wrong_physical_code, count DESC)
                """
            )
            self._ensure_layout_schema(connection)

    def _ensure_layout_schema(self, connection: sqlite3.Connection) -> None:
        def columns(table: str) -> set[str]:
            return {
                str(row["name"])
                for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            }

        if "keyboard_layout_id" not in columns("key_counts"):
            connection.execute("DROP INDEX IF EXISTS idx_key_counts_profile")
            connection.execute("ALTER TABLE key_counts RENAME TO key_counts_legacy_layout")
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
                    keyboard_layout_id TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (
                        bucket_start,
                        profile,
                        physical_code,
                        key_code,
                        char,
                        modifiers,
                        chord,
                        keyboard_layout_id
                    )
                )
                """
            )
            connection.execute(
                """
                INSERT INTO key_counts (
                    bucket_start, profile, physical_code, scan_code, key_code,
                    key_name, char, modifiers, chord, keyboard_layout_id, count
                )
                SELECT
                    bucket_start, profile, physical_code, scan_code, key_code,
                    key_name, char, modifiers, chord, 'unknown', count
                FROM key_counts_legacy_layout
                """
            )
            connection.execute("DROP TABLE key_counts_legacy_layout")

        if "keyboard_layout_id" not in columns("key_transitions"):
            connection.execute("DROP INDEX IF EXISTS idx_key_transitions_from")
            connection.execute("ALTER TABLE key_transitions RENAME TO key_transitions_legacy_layout")
            connection.execute(
                """
                CREATE TABLE key_transitions (
                    profile TEXT NOT NULL,
                    from_physical_code TEXT NOT NULL,
                    from_key_name TEXT NOT NULL,
                    to_physical_code TEXT NOT NULL,
                    to_key_name TEXT NOT NULL,
                    keyboard_layout_id TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (
                        profile,
                        from_physical_code,
                        to_physical_code,
                        keyboard_layout_id
                    )
                )
                """
            )
            connection.execute(
                """
                INSERT INTO key_transitions (
                    profile, from_physical_code, from_key_name,
                    to_physical_code, to_key_name, keyboard_layout_id, count
                )
                SELECT
                    profile, from_physical_code, from_key_name,
                    to_physical_code, to_key_name, 'unknown', count
                FROM key_transitions_legacy_layout
                """
            )
            connection.execute("DROP TABLE key_transitions_legacy_layout")

        if "keyboard_layout_id" not in columns("transition_timings"):
            connection.execute("ALTER TABLE transition_timings RENAME TO transition_timings_legacy_layout")
            connection.execute(
                """
                CREATE TABLE transition_timings (
                    from_physical_code TEXT NOT NULL,
                    to_physical_code TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    total_interval_ms REAL NOT NULL,
                    min_interval_ms REAL NOT NULL,
                    max_interval_ms REAL NOT NULL,
                    keyboard_layout_id TEXT NOT NULL,
                    PRIMARY KEY (from_physical_code, to_physical_code, keyboard_layout_id)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO transition_timings (
                    from_physical_code, to_physical_code, count,
                    total_interval_ms, min_interval_ms, max_interval_ms,
                    keyboard_layout_id
                )
                SELECT
                    from_physical_code, to_physical_code, count,
                    total_interval_ms, min_interval_ms, max_interval_ms,
                    'unknown'
                FROM transition_timings_legacy_layout
                """
            )
            connection.execute("DROP TABLE transition_timings_legacy_layout")

        if "keyboard_layout_id" not in columns("key_corrections"):
            connection.execute("DROP INDEX IF EXISTS idx_key_corrections_wrong")
            connection.execute("ALTER TABLE key_corrections RENAME TO key_corrections_legacy_layout")
            connection.execute(
                """
                CREATE TABLE key_corrections (
                    wrong_physical_code TEXT NOT NULL,
                    corrected_physical_code TEXT NOT NULL,
                    context_physical_code TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    total_delay_ms REAL NOT NULL,
                    keyboard_layout_id TEXT NOT NULL,
                    PRIMARY KEY (
                        wrong_physical_code,
                        corrected_physical_code,
                        context_physical_code,
                        keyboard_layout_id
                    )
                )
                """
            )
            connection.execute(
                """
                INSERT INTO key_corrections (
                    wrong_physical_code, corrected_physical_code,
                    context_physical_code, count, total_delay_ms,
                    keyboard_layout_id
                )
                SELECT
                    wrong_physical_code, corrected_physical_code,
                    context_physical_code, count, total_delay_ms,
                    'unknown'
                FROM key_corrections_legacy_layout
                """
            )
            connection.execute("DROP TABLE key_corrections_legacy_layout")

        connection.execute("DROP INDEX IF EXISTS idx_key_counts_profile")
        connection.execute("DROP INDEX IF EXISTS idx_key_transitions_from")
        connection.execute("DROP INDEX IF EXISTS idx_key_corrections_wrong")
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_key_counts_profile
            ON key_counts(profile, keyboard_layout_id, bucket_start)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_key_transitions_from
            ON key_transitions(profile, keyboard_layout_id, from_physical_code, count DESC)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_key_corrections_wrong
            ON key_corrections(keyboard_layout_id, wrong_physical_code, count DESC)
            """
        )

    def get_system_info(self) -> dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = 'system_info'"
            ).fetchone()
        if not row:
            return {}
        try:
            value = json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            return {}
        return value if isinstance(value, dict) else {}

    def get_active_layout(self) -> str:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = 'active_keyboard_layout'"
            ).fetchone()
        if row and row["value"]:
            return str(row["value"])
        return str(self.get_system_info().get("keyboard_layout_id") or "unknown")

    def observed_layouts(self) -> dict[str, Any]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT keyboard_layout_id AS id, SUM(count) AS total
                FROM key_counts
                GROUP BY keyboard_layout_id
                ORDER BY total DESC
                """
            ).fetchall()
        return {
            "active": self.get_active_layout(),
            "layouts": [dict(row) for row in rows],
        }

    def _resolve_layout_filter(
        self,
        connection: sqlite3.Connection,
        requested: str,
    ) -> tuple[str | None, bool]:
        if requested in {"", "all"}:
            return None, False
        resolved = self.get_active_layout() if requested == "active" else requested
        exists = connection.execute(
            "SELECT 1 FROM key_counts WHERE keyboard_layout_id = ? LIMIT 1",
            (resolved,),
        ).fetchone()
        return (resolved, False) if exists else (None, True)

    def set_system_info(self, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        fields = (
            "manufacturer",
            "model",
            "family",
            "sku",
            "keyboard_layout_id",
            "platform",
            "display_server",
            "source",
        )
        normalized = {}
        for field in fields:
            text = clean_text(value.get(field), 160).strip()
            if text:
                normalized[field] = text
        normalized["detected_at"] = time.time()
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO settings(key, value)
                VALUES ('system_info', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (json.dumps(normalized, ensure_ascii=False),),
            )
        return normalized

    def record_events(self, events: Iterable[Any]) -> int:
        normalized_events = []
        for event in events:
            if not isinstance(event, dict):
                continue
            normalized = self._normalize_event(event)
            if normalized:
                normalized_events.append(normalized)
        if not normalized_events:
            return 0

        normalized_events.sort(key=lambda item: item["timestamp"])
        rows = [self._event_to_row(event) for event in normalized_events]
        if not rows:
            return 0
        with self._lock:
            transition_rows, timing_rows, correction_rows = self._sequence_rows(normalized_events)
            with self.connect() as connection:
                connection.executemany(
                    """
                    INSERT INTO key_counts (
                        bucket_start,
                        profile,
                        physical_code,
                        scan_code,
                        key_code,
                        key_name,
                        char,
                        modifiers,
                        chord,
                        keyboard_layout_id,
                        count
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (
                        bucket_start,
                        profile,
                        physical_code,
                        key_code,
                        char,
                        modifiers,
                        chord,
                        keyboard_layout_id
                    )
                    DO UPDATE SET count = count + excluded.count
                    """,
                    rows,
                )
                if transition_rows:
                    connection.executemany(
                        """
                        INSERT INTO key_transitions (
                            profile,
                            from_physical_code,
                            from_key_name,
                            to_physical_code,
                            to_key_name,
                            keyboard_layout_id,
                            count
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (
                            profile,
                            from_physical_code,
                            to_physical_code,
                            keyboard_layout_id
                        )
                        DO UPDATE SET
                            from_key_name = excluded.from_key_name,
                            to_key_name = excluded.to_key_name,
                            count = count + excluded.count
                        """,
                        transition_rows,
                    )
                if timing_rows:
                    connection.executemany(
                        """
                        INSERT INTO transition_timings (
                            from_physical_code,
                            to_physical_code,
                            count,
                            total_interval_ms,
                            min_interval_ms,
                            max_interval_ms
                            , keyboard_layout_id
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (from_physical_code, to_physical_code, keyboard_layout_id)
                        DO UPDATE SET
                            count = count + excluded.count,
                            total_interval_ms = total_interval_ms + excluded.total_interval_ms,
                            min_interval_ms = MIN(min_interval_ms, excluded.min_interval_ms),
                            max_interval_ms = MAX(max_interval_ms, excluded.max_interval_ms)
                        """,
                        timing_rows,
                    )
                if correction_rows:
                    connection.executemany(
                        """
                        INSERT INTO key_corrections (
                            wrong_physical_code,
                            corrected_physical_code,
                            context_physical_code,
                            count,
                            total_delay_ms,
                            keyboard_layout_id
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT (
                            wrong_physical_code,
                            corrected_physical_code,
                            context_physical_code,
                            keyboard_layout_id
                        )
                        DO UPDATE SET
                            count = count + excluded.count,
                            total_delay_ms = total_delay_ms + excluded.total_delay_ms
                        """,
                        correction_rows,
                    )
                latest_layout = normalized_events[-1]["keyboard_layout_id"]
                if latest_layout != "unknown":
                    connection.execute(
                        """
                        INSERT INTO settings(key, value)
                        VALUES ('active_keyboard_layout', ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value
                        """,
                        (latest_layout,),
                    )
        return len(rows)

    def _normalize_event(self, event: dict[str, Any]) -> dict[str, Any] | None:
        try:
            scan_code = int(event.get("scan_code", -1))
        except (TypeError, ValueError):
            scan_code = -1
        try:
            key_code = int(event.get("key_code", -1))
        except (TypeError, ValueError):
            key_code = -1
        try:
            count = max(1, min(1000, int(event.get("count", 1))))
        except (TypeError, ValueError):
            count = 1

        key_name = clean_text(event.get("key_name") or f"VK_{key_code}")
        char = clean_text(event.get("char"), 8)
        modifiers = normalize_modifiers(event.get("modifiers"))
        modifier_text = "+".join(modifiers)
        chord = clean_text(event.get("chord") or build_chord(modifiers, char, key_name), 48)
        physical_code = build_physical_code(event, scan_code)
        keyboard_layout_id = clean_text(event.get("keyboard_layout_id"), 80).strip() or "unknown"
        timestamp = timestamp_value(event.get("timestamp"))

        return {
            "bucket_start": minute_bucket(timestamp),
            "profile": "default",
            "physical_code": physical_code,
            "scan_code": scan_code,
            "key_code": key_code,
            "key_name": key_name,
            "char": char,
            "modifiers": modifier_text,
            "chord": chord,
            "keyboard_layout_id": keyboard_layout_id,
            "count": count,
            "timestamp": timestamp,
        }

    def _event_to_row(self, event: dict[str, Any]) -> tuple[Any, ...]:
        return (
            event["bucket_start"],
            event["profile"],
            event["physical_code"],
            event["scan_code"],
            event["key_code"],
            event["key_name"],
            event["char"],
            event["modifiers"],
            event["chord"],
            event["keyboard_layout_id"],
            event["count"],
        )

    def _sequence_rows(
        self,
        events: list[dict[str, Any]],
    ) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        transition_rows = []
        timing_rows = []
        correction_rows = []
        previous = self._last_event
        event_before_previous = self._event_before_last
        pending_correction = self._pending_correction
        for event in events:
            if previous and self._can_transition(previous, event):
                interval_ms = max(0.0, (event["timestamp"] - previous["timestamp"]) * 1000)
                transition_rows.append(
                    (
                        "default",
                        previous["physical_code"],
                        previous["key_name"],
                        event["physical_code"],
                        event["key_name"],
                        event["keyboard_layout_id"],
                        1,
                    )
                )
                timing_rows.append(
                    (
                        previous["physical_code"],
                        event["physical_code"],
                        1,
                        interval_ms,
                        interval_ms,
                        interval_ms,
                        event["keyboard_layout_id"],
                    )
                )

            if event["count"] != 1:
                previous = None
                event_before_previous = None
                pending_correction = None
                continue

            if self._is_backspace(event):
                if (
                    previous
                    and self._is_correction_key(previous)
                    and previous["keyboard_layout_id"] == event["keyboard_layout_id"]
                    and event["timestamp"] - previous["timestamp"] <= CORRECTION_MAX_GAP_SECONDS
                ):
                    pending_correction = {
                        "wrong": previous,
                        "context": event_before_previous,
                        "backspace_timestamp": event["timestamp"],
                    }
            elif (
                pending_correction
                and self._is_correction_key(event)
                and pending_correction["wrong"]["keyboard_layout_id"]
                == event["keyboard_layout_id"]
            ):
                delay = event["timestamp"] - pending_correction["backspace_timestamp"]
                if 0 <= delay <= CORRECTION_MAX_GAP_SECONDS:
                    wrong = pending_correction["wrong"]
                    context = pending_correction.get("context")
                    correction_rows.append(
                        (
                            wrong["physical_code"],
                            event["physical_code"],
                            context["physical_code"] if context else "",
                            1,
                            max(0.0, (event["timestamp"] - wrong["timestamp"]) * 1000),
                            event["keyboard_layout_id"],
                        )
                    )
                pending_correction = None
            elif pending_correction:
                pending_correction = None

            event_before_previous = previous
            previous = event
        self._last_event = previous
        self._event_before_last = event_before_previous
        self._pending_correction = pending_correction
        return transition_rows, timing_rows, correction_rows

    def _can_transition(self, previous: dict[str, Any], event: dict[str, Any]) -> bool:
        if previous["count"] != 1 or event["count"] != 1:
            return False
        if previous["keyboard_layout_id"] != event["keyboard_layout_id"]:
            return False
        gap = event["timestamp"] - previous["timestamp"]
        return 0 <= gap <= TRANSITION_MAX_GAP_SECONDS

    def _is_backspace(self, event: dict[str, Any]) -> bool:
        return (
            event["physical_code"] in BACKSPACE_CODES
            or event["key_name"].lower() == "backspace"
        )

    def _is_correction_key(self, event: dict[str, Any]) -> bool:
        if self._is_backspace(event):
            return False
        return bool(event["char"]) and event["key_name"] not in MODIFIER_KEY_NAMES

    def stats(self, layout: str = "all") -> dict[str, Any]:
        with self.connect() as connection:
            resolved_layout, fallback = self._resolve_layout_filter(connection, layout)
            where = "WHERE keyboard_layout_id = ?" if resolved_layout else ""
            params: tuple[Any, ...] = (resolved_layout,) if resolved_layout else ()
            summary = connection.execute(
                f"""
                SELECT
                    COALESCE(SUM(count), 0) AS total_events,
                    COUNT(DISTINCT physical_code) AS distinct_keys,
                    COUNT(DISTINCT NULLIF(char, '')) AS distinct_chars
                FROM key_counts
                {where}
                """,
                params,
            ).fetchone()
            key_rows = connection.execute(
                f"""
                SELECT
                    physical_code,
                    MAX(scan_code) AS scan_code,
                    MAX(key_code) AS key_code,
                    MAX(key_name) AS key_name,
                    SUM(count) AS total
                FROM key_counts
                {where}
                GROUP BY physical_code
                ORDER BY total DESC
                LIMIT 80
                """,
                params,
            ).fetchall()
            char_rows = connection.execute(
                f"""
                SELECT char, SUM(count) AS total
                FROM key_counts
                {where} {"AND" if where else "WHERE"} char <> ''
                GROUP BY char
                ORDER BY total DESC
                LIMIT 20
                """,
                params,
            ).fetchall()
            chord_rows = connection.execute(
                f"""
                SELECT chord, modifiers, SUM(count) AS total
                FROM key_counts
                {where} {"AND" if where else "WHERE"} modifiers <> ''
                GROUP BY chord, modifiers
                ORDER BY total DESC
                LIMIT 20
                """,
                params,
            ).fetchall()
            expensive_rows = connection.execute(
                f"""
                SELECT char, chord, modifiers, SUM(count) AS total
                FROM key_counts
                {where} {"AND" if where else "WHERE"} char <> '' AND modifiers <> ''
                GROUP BY char, chord, modifiers
                ORDER BY total DESC
                LIMIT 12
                """,
                params,
            ).fetchall()
            transition_summary = connection.execute(
                f"""
                SELECT COALESCE(SUM(count), 0) AS total_transitions
                FROM key_transitions
                {where}
                """,
                params,
            ).fetchone()

        key_usage = [dict(row) for row in key_rows]
        char_usage = [dict(row) for row in char_rows]
        chord_usage = [dict(row) for row in chord_rows]
        recommendations = self._recommendations(expensive_rows, key_usage)

        return {
            "layout": resolved_layout or "all",
            "layout_fallback": fallback,
            "active_layout": self.get_active_layout(),
            "summary": dict(summary),
            "transition_summary": dict(transition_summary),
            "keys": key_usage,
            "chars": char_usage,
            "chords": chord_usage,
            "recommendations": recommendations,
        }

    def _recommendations(self, expensive_rows: list[sqlite3.Row], key_usage: list[dict[str, Any]]) -> list[dict[str, Any]]:
        recommendations: list[dict[str, Any]] = []
        seen_chars: set[str] = set()
        for row in expensive_rows:
            char = row["char"]
            if not char or char in seen_chars:
                continue
            seen_chars.add(char)
            modifier_text = row["modifiers"]
            total = int(row["total"])
            if total < 5:
                continue
            recommendations.append(
                {
                    "title": f"Rendre {char!r} plus accessible",
                    "detail": (
                        f"{total} frappes avec {modifier_text}. "
                        "Bon candidat pour une touche directe ou une couche dev."
                    ),
                    "score": total * (2 + modifier_text.count("+")),
                }
            )

        backspace = next((item for item in key_usage if item["key_name"] == "Backspace"), None)
        total_keys = sum(int(item["total"]) for item in key_usage) or 1
        if backspace and int(backspace["total"]) / total_keys > 0.08:
            recommendations.append(
                {
                    "title": "Backspace est tres present",
                    "detail": "Beaucoup de corrections peuvent indiquer une touche trop loin ou une disposition fatigante.",
                    "score": int(backspace["total"]),
                }
            )
        return sorted(recommendations, key=lambda item: item["score"], reverse=True)[:8]

    def reset_counts(self) -> None:
        with self.connect() as connection:
            connection.execute("DELETE FROM key_counts")
            connection.execute("DELETE FROM key_transitions")
            connection.execute("DELETE FROM transition_timings")
            connection.execute("DELETE FROM key_corrections")
            connection.execute("DELETE FROM settings WHERE key = 'active_keyboard_layout'")
        self._last_event = None
        self._event_before_last = None
        self._pending_correction = None

    def layout_recommendations(self, layout: str = "active") -> dict[str, Any]:
        with self.connect() as connection:
            resolved_layout, fallback = self._resolve_layout_filter(connection, layout)
            where = "WHERE keyboard_layout_id = ?" if resolved_layout else ""
            params: tuple[Any, ...] = (resolved_layout,) if resolved_layout else ()
            character_rows = connection.execute(
                f"""
                SELECT physical_code, char, modifiers, SUM(count) AS total
                FROM key_counts
                {where} {"AND" if where else "WHERE"} char <> ''
                GROUP BY physical_code, char, modifiers
                """,
                params,
            ).fetchall()
            transition_rows = connection.execute(
                f"""
                SELECT from_physical_code, to_physical_code, SUM(count) AS total
                FROM key_transitions
                {where}
                GROUP BY from_physical_code, to_physical_code
                """,
                params,
            ).fetchall()
            timing_rows = connection.execute(
                f"""
                SELECT
                    from_physical_code,
                    to_physical_code,
                    count,
                    total_interval_ms,
                    min_interval_ms,
                    max_interval_ms
                FROM transition_timings
                {where}
                """,
                params,
            ).fetchall()
            correction_rows = connection.execute(
                f"""
                SELECT
                    wrong_physical_code,
                    corrected_physical_code,
                    context_physical_code,
                    count,
                    total_delay_ms
                FROM key_corrections
                {where}
                """,
                params,
            ).fetchall()
            key_usage_rows = connection.execute(
                f"""
                SELECT physical_code, SUM(count) AS total
                FROM key_counts
                {where}
                GROUP BY physical_code
                """,
                params,
            ).fetchall()
        result = recommend_layouts(
            [dict(row) for row in character_rows],
            [dict(row) for row in transition_rows],
            [dict(row) for row in timing_rows],
            [dict(row) for row in correction_rows],
            [dict(row) for row in key_usage_rows],
        )
        result["layout"] = resolved_layout or "all"
        result["layout_fallback"] = fallback
        result["active_layout"] = self.get_active_layout()
        return result

    def transitions(self, from_key: str | None = None, layout: str = "all") -> dict[str, Any]:
        clauses = []
        params: list[Any] = []
        with self.connect() as connection:
            resolved_layout, fallback = self._resolve_layout_filter(connection, layout)
        if resolved_layout:
            clauses.append("keyboard_layout_id = ?")
            params.append(resolved_layout)
        if from_key:
            clauses.append("from_physical_code = ?")
            params.append(from_key)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as connection:
            total_clauses = []
            total_params: list[Any] = []
            if resolved_layout:
                total_clauses.append("keyboard_layout_id = ?")
                total_params.append(resolved_layout)
            if from_key:
                total_clauses.append("from_physical_code = ?")
                total_params.append(from_key)
            total_where = f"WHERE {' AND '.join(total_clauses)}" if total_clauses else ""
            total_rows = connection.execute(
                f"""
                SELECT from_physical_code, SUM(count) AS total
                FROM key_transitions
                {total_where}
                GROUP BY from_physical_code
                """,
                tuple(total_params),
            ).fetchall()
            rows = connection.execute(
                f"""
                SELECT
                    from_physical_code,
                    MAX(from_key_name) AS from_key_name,
                    to_physical_code,
                    MAX(to_key_name) AS to_key_name,
                    SUM(count) AS total
                FROM key_transitions
                {where}
                GROUP BY from_physical_code, to_physical_code
                ORDER BY total DESC
                LIMIT 120
                """,
                tuple(params),
            ).fetchall()
            all_rows = connection.execute(
                f"""
                SELECT
                    from_physical_code,
                    MAX(from_key_name) AS from_key_name,
                    to_physical_code,
                    MAX(to_key_name) AS to_key_name,
                    SUM(count) AS total
                FROM key_transitions
                {"WHERE keyboard_layout_id = ?" if resolved_layout else ""}
                GROUP BY from_physical_code, to_physical_code
                ORDER BY from_physical_code ASC, total DESC
                """,
                (resolved_layout,) if resolved_layout else (),
            ).fetchall()
            from_rows = connection.execute(
                f"""
                SELECT
                    from_physical_code,
                    MAX(from_key_name) AS from_key_name,
                    SUM(count) AS total
                FROM key_transitions
                {where}
                GROUP BY from_physical_code
                ORDER BY total DESC
                LIMIT 40
                """,
                tuple(params),
            ).fetchall()

        totals_by_from = {
            row["from_physical_code"]: int(row["total"])
            for row in total_rows
        }

        transitions = self._transition_items(rows, totals_by_from)
        by_from = self._transitions_by_from(all_rows, totals_by_from, limit=5)

        return {
            "layout": resolved_layout or "all",
            "layout_fallback": fallback,
            "active_layout": self.get_active_layout(),
            "from_key": from_key,
            "transitions": transitions,
            "from_keys": [dict(row) for row in from_rows],
            "by_from": by_from,
        }

    def _transition_items(
        self,
        rows: list[sqlite3.Row],
        totals_by_from: dict[str, int],
    ) -> list[dict[str, Any]]:
        items = []
        for row in rows:
            from_total = totals_by_from.get(row["from_physical_code"], 0) or 1
            total = int(row["total"])
            items.append(
                {
                    "from_physical_code": row["from_physical_code"],
                    "from_key_name": row["from_key_name"],
                    "to_physical_code": row["to_physical_code"],
                    "to_key_name": row["to_key_name"],
                    "total": total,
                    "probability": total / from_total,
                }
            )
        return items

    def _transitions_by_from(
        self,
        rows: list[sqlite3.Row],
        totals_by_from: dict[str, int],
        limit: int,
    ) -> list[dict[str, Any]]:
        grouped: dict[str, dict[str, Any]] = {}
        for item in self._transition_items(rows, totals_by_from):
            source = grouped.setdefault(
                item["from_physical_code"],
                {
                    "from_physical_code": item["from_physical_code"],
                    "from_key_name": item["from_key_name"],
                    "total": totals_by_from.get(item["from_physical_code"], 0),
                    "next": [],
                },
            )
            if len(source["next"]) < limit:
                source["next"].append(item)
        return sorted(
            grouped.values(),
            key=lambda item: (
                item["next"][0]["total"] if item["next"] else 0,
                item["total"],
            ),
            reverse=True,
        )

    def seed_demo_data(self) -> None:
        now = time.time()
        demo_events = [
            {"physical_code": "43", "scan_code": 43, "key_code": 220, "key_name": "OEM_5", "char": "\\", "modifiers": [], "count": 180, "timestamp": now, "keyboard_layout_id": "00000409"},
            {"physical_code": "26", "scan_code": 26, "key_code": 219, "key_name": "OEM_4", "char": "{", "modifiers": ["Shift"], "count": 120, "timestamp": now},
            {"physical_code": "27", "scan_code": 27, "key_code": 221, "key_name": "OEM_6", "char": "}", "modifiers": ["Shift"], "count": 115, "timestamp": now},
            {"physical_code": "12", "scan_code": 12, "key_code": 189, "key_name": "OEM_MINUS", "char": "_", "modifiers": ["Shift"], "count": 90, "timestamp": now},
            {"physical_code": "43", "scan_code": 43, "key_code": 220, "key_name": "OEM_5", "char": "|", "modifiers": ["Shift"], "count": 74, "timestamp": now},
            {"physical_code": "39", "scan_code": 39, "key_code": 186, "key_name": "OEM_1", "char": ";", "modifiers": [], "count": 88, "timestamp": now},
            {"physical_code": "57", "scan_code": 57, "key_code": 32, "key_name": "Space", "char": " ", "modifiers": [], "count": 460, "timestamp": now},
            {"physical_code": "14", "scan_code": 14, "key_code": 8, "key_name": "Backspace", "char": "", "modifiers": [], "count": 130, "timestamp": now},
            {"physical_code": "18", "scan_code": 18, "key_code": 69, "key_name": "E", "char": "e", "modifiers": [], "count": 260, "timestamp": now},
            {"physical_code": "30", "scan_code": 30, "key_code": 81, "key_name": "Q", "char": "a", "modifiers": [], "count": 210, "timestamp": now},
            {"physical_code": "18", "scan_code": 18, "key_code": 69, "key_name": "E", "char": "e", "modifiers": [], "count": 620, "timestamp": now},
            {"physical_code": "24", "scan_code": 24, "key_code": 79, "key_name": "O", "char": "o", "modifiers": [], "count": 360, "timestamp": now},
            {"physical_code": "16", "scan_code": 16, "key_code": 65, "key_name": "A", "char": "a", "modifiers": [], "count": 340, "timestamp": now},
            {"physical_code": "57", "scan_code": 57, "key_code": 32, "key_name": "Space", "char": " ", "modifiers": [], "count": 900, "timestamp": now},
        ]
        for event in demo_events:
            event.setdefault("keyboard_layout_id", "00000409")
        self.record_events(demo_events)
        self.seed_demo_transitions()
        self.seed_demo_learning_data()

    def seed_demo_transitions(self) -> None:
        demo_transitions = [
            ("default", "57", "Space", "20", "T", "00000409", 310),
            ("default", "57", "Space", "18", "E", "00000409", 96),
            ("default", "57", "Space", "30", "A", "00000409", 212),
            ("default", "20", "T", "35", "H", "00000409", 86),
            ("default", "20", "T", "18", "E", "00000409", 52),
            ("default", "18", "E", "57", "Space", "00000409", 405),
            ("default", "18", "E", "19", "R", "00000409", 60),
            ("default", "18", "E", "32", "D", "00000409", 42),
            ("default", "26", "OEM_4", "28", "Enter", "00000409", 34),
            ("default", "26", "OEM_4", "18", "E", "00000409", 28),
            ("default", "43", "OEM_5", "49", "N", "00000409", 40),
            ("default", "30", "A", "31", "S", "00000409", 90),
        ]
        with self.connect() as connection:
            connection.executemany(
                """
                INSERT INTO key_transitions (
                    profile,
                    from_physical_code,
                    from_key_name,
                    to_physical_code,
                    to_key_name,
                    keyboard_layout_id,
                    count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    profile,
                    from_physical_code,
                    to_physical_code,
                    keyboard_layout_id
                )
                DO UPDATE SET
                    from_key_name = excluded.from_key_name,
                    to_key_name = excluded.to_key_name,
                    count = count + excluded.count
                """,
                demo_transitions,
            )

    def seed_demo_learning_data(self) -> None:
        timing_rows = [
            ("18", "30", 180, 32400.0, 92.0, 410.0, "00000409"),
            ("30", "18", 165, 30525.0, 88.0, 430.0),
            ("18", "24", 140, 28700.0, 96.0, 510.0),
            ("24", "18", 132, 27720.0, 94.0, 490.0),
            ("26", "18", 98, 23520.0, 110.0, 620.0),
            ("43", "49", 82, 20500.0, 118.0, 690.0),
            ("39", "18", 96, 22560.0, 104.0, 590.0),
            ("18", "39", 90, 22050.0, 112.0, 640.0),
            ("16", "18", 125, 24375.0, 90.0, 460.0),
            ("18", "16", 118, 23010.0, 91.0, 455.0),
            ("12", "18", 74, 21460.0, 130.0, 780.0),
            ("27", "18", 72, 20160.0, 124.0, 740.0),
        ]
        timing_rows = [
            (*row, "00000409") if len(row) == 6 else row
            for row in timing_rows
        ]
        correction_rows = [
            ("18", "30", "57", 32, 12160.0, "00000409"),
            ("30", "18", "57", 29, 11310.0),
            ("24", "18", "57", 26, 10920.0),
            ("16", "18", "57", 22, 9680.0),
            ("26", "27", "18", 48, 23040.0),
            ("27", "26", "18", 44, 21560.0),
            ("43", "39", "18", 52, 27560.0),
            ("39", "43", "18", 39, 20280.0),
            ("12", "39", "18", 31, 18290.0),
            ("18", "24", "30", 27, 11340.0),
        ]
        correction_rows = [
            (*row, "00000409") if len(row) == 5 else row
            for row in correction_rows
        ]
        with self.connect() as connection:
            connection.executemany(
                """
                INSERT INTO transition_timings (
                    from_physical_code,
                    to_physical_code,
                    count,
                    total_interval_ms,
                    min_interval_ms,
                    max_interval_ms
                    , keyboard_layout_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (from_physical_code, to_physical_code, keyboard_layout_id)
                DO UPDATE SET
                    count = count + excluded.count,
                    total_interval_ms = total_interval_ms + excluded.total_interval_ms,
                    min_interval_ms = MIN(min_interval_ms, excluded.min_interval_ms),
                    max_interval_ms = MAX(max_interval_ms, excluded.max_interval_ms)
                """,
                timing_rows,
            )
            connection.executemany(
                """
                INSERT INTO key_corrections (
                    wrong_physical_code,
                    corrected_physical_code,
                    context_physical_code,
                    count,
                    total_delay_ms,
                    keyboard_layout_id
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    wrong_physical_code,
                    corrected_physical_code,
                    context_physical_code,
                    keyboard_layout_id
                )
                DO UPDATE SET
                    count = count + excluded.count,
                    total_delay_ms = total_delay_ms + excluded.total_delay_ms
                """,
                correction_rows,
            )
