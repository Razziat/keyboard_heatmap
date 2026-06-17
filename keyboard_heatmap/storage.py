from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import PROFILE_IDS


MODIFIER_ORDER = ["Ctrl", "Alt", "AltGr", "Shift", "Win"]
TRANSITION_MAX_GAP_SECONDS = 3.0


def normalize_profile(value: Any) -> str:
    profile = str(value or "default")
    if profile == "active":
        return "active"
    return profile if profile in PROFILE_IDS else "default"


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
        self._last_event_by_profile: dict[str, dict[str, Any]] = {}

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
                    count INTEGER NOT NULL,
                    PRIMARY KEY (
                        bucket_start,
                        profile,
                        physical_code,
                        key_code,
                        char,
                        modifiers,
                        chord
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
                    count INTEGER NOT NULL,
                    PRIMARY KEY (
                        profile,
                        from_physical_code,
                        to_physical_code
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
                INSERT OR IGNORE INTO settings(key, value)
                VALUES ('current_profile', 'default')
                """
            )

    def get_current_profile(self) -> str:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = 'current_profile'"
            ).fetchone()
        return normalize_profile(row["value"] if row else "default")

    def set_current_profile(self, profile: str) -> None:
        normalized = normalize_profile(profile)
        if normalized == "active":
            normalized = "default"
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO settings(key, value)
                VALUES ('current_profile', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (normalized,),
            )

    def record_events(self, events: Iterable[Any]) -> int:
        current_profile = self.get_current_profile()
        normalized_events = []
        for event in events:
            if not isinstance(event, dict):
                continue
            normalized = self._normalize_event(event, current_profile=current_profile)
            if normalized:
                normalized_events.append(normalized)
        if not normalized_events:
            return 0

        normalized_events.sort(key=lambda item: item["timestamp"])
        rows = [self._event_to_row(event) for event in normalized_events]
        if not rows:
            return 0
        with self._lock:
            transition_rows = self._transition_rows(normalized_events)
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
                        count
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (
                        bucket_start,
                        profile,
                        physical_code,
                        key_code,
                        char,
                        modifiers,
                        chord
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
                            count
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT (
                            profile,
                            from_physical_code,
                            to_physical_code
                        )
                        DO UPDATE SET
                            from_key_name = excluded.from_key_name,
                            to_key_name = excluded.to_key_name,
                            count = count + excluded.count
                        """,
                        transition_rows,
                    )
        return len(rows)

    def _normalize_event(self, event: dict[str, Any], current_profile: str) -> dict[str, Any] | None:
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

        profile = normalize_profile(event.get("profile"))
        if profile == "active":
            profile = current_profile

        key_name = clean_text(event.get("key_name") or f"VK_{key_code}")
        char = clean_text(event.get("char"), 8)
        modifiers = normalize_modifiers(event.get("modifiers"))
        modifier_text = "+".join(modifiers)
        chord = clean_text(event.get("chord") or build_chord(modifiers, char, key_name), 48)
        physical_code = build_physical_code(event, scan_code)
        timestamp = timestamp_value(event.get("timestamp"))

        return {
            "bucket_start": minute_bucket(timestamp),
            "profile": profile,
            "physical_code": physical_code,
            "scan_code": scan_code,
            "key_code": key_code,
            "key_name": key_name,
            "char": char,
            "modifiers": modifier_text,
            "chord": chord,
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
            event["count"],
        )

    def _transition_rows(self, events: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        transition_rows = []
        last_by_profile = dict(self._last_event_by_profile)
        for event in events:
            profile = event["profile"]
            previous = last_by_profile.get(profile)
            if previous and self._can_transition(previous, event):
                transition_rows.append(
                    (
                        profile,
                        previous["physical_code"],
                        previous["key_name"],
                        event["physical_code"],
                        event["key_name"],
                        1,
                    )
                )
            if event["count"] == 1:
                last_by_profile[profile] = event
            else:
                last_by_profile.pop(profile, None)
        self._last_event_by_profile = last_by_profile
        return transition_rows

    def _can_transition(self, previous: dict[str, Any], event: dict[str, Any]) -> bool:
        if previous["count"] != 1 or event["count"] != 1:
            return False
        gap = event["timestamp"] - previous["timestamp"]
        return 0 <= gap <= TRANSITION_MAX_GAP_SECONDS

    def stats(self, profile: str = "all") -> dict[str, Any]:
        normalized = normalize_profile(profile)
        use_profile = None if profile == "all" else normalized
        where = "WHERE profile = ?" if use_profile else ""
        params: tuple[Any, ...] = (use_profile,) if use_profile else ()
        with self.connect() as connection:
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
            profile_rows = connection.execute(
                """
                SELECT profile, SUM(count) AS total
                FROM key_counts
                GROUP BY profile
                ORDER BY total DESC
                """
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
        profile_usage = [dict(row) for row in profile_rows]
        recommendations = self._recommendations(expensive_rows, key_usage)

        return {
            "summary": dict(summary),
            "transition_summary": dict(transition_summary),
            "keys": key_usage,
            "chars": char_usage,
            "chords": chord_usage,
            "profiles": profile_usage,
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
        self._last_event_by_profile.clear()

    def transitions(self, profile: str = "all", from_key: str | None = None) -> dict[str, Any]:
        normalized = normalize_profile(profile)
        use_profile = None if profile == "all" else normalized
        clauses = []
        params: list[Any] = []
        if use_profile:
            clauses.append("profile = ?")
            params.append(use_profile)
        if from_key:
            clauses.append("from_physical_code = ?")
            params.append(from_key)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as connection:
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

        totals_by_from: dict[str, int] = {}
        for row in rows:
            totals_by_from[row["from_physical_code"]] = (
                totals_by_from.get(row["from_physical_code"], 0) + int(row["total"])
            )

        transitions = []
        for row in rows:
            from_total = totals_by_from.get(row["from_physical_code"], 0) or 1
            total = int(row["total"])
            transitions.append(
                {
                    "from_physical_code": row["from_physical_code"],
                    "from_key_name": row["from_key_name"],
                    "to_physical_code": row["to_physical_code"],
                    "to_key_name": row["to_key_name"],
                    "total": total,
                    "probability": total / from_total,
                }
            )

        return {
            "from_key": from_key,
            "transitions": transitions,
            "from_keys": [dict(row) for row in from_rows],
        }

    def seed_demo_data(self) -> None:
        now = time.time()
        demo_events = [
            {"profile": "dev", "physical_code": "43", "scan_code": 43, "key_code": 220, "key_name": "OEM_5", "char": "\\", "modifiers": [], "count": 180, "timestamp": now},
            {"profile": "dev", "physical_code": "26", "scan_code": 26, "key_code": 219, "key_name": "OEM_4", "char": "{", "modifiers": ["Shift"], "count": 120, "timestamp": now},
            {"profile": "dev", "physical_code": "27", "scan_code": 27, "key_code": 221, "key_name": "OEM_6", "char": "}", "modifiers": ["Shift"], "count": 115, "timestamp": now},
            {"profile": "dev", "physical_code": "12", "scan_code": 12, "key_code": 189, "key_name": "OEM_MINUS", "char": "_", "modifiers": ["Shift"], "count": 90, "timestamp": now},
            {"profile": "dev", "physical_code": "43", "scan_code": 43, "key_code": 220, "key_name": "OEM_5", "char": "|", "modifiers": ["Shift"], "count": 74, "timestamp": now},
            {"profile": "dev", "physical_code": "39", "scan_code": 39, "key_code": 186, "key_name": "OEM_1", "char": ";", "modifiers": [], "count": 88, "timestamp": now},
            {"profile": "dev", "physical_code": "57", "scan_code": 57, "key_code": 32, "key_name": "Space", "char": " ", "modifiers": [], "count": 460, "timestamp": now},
            {"profile": "dev", "physical_code": "14", "scan_code": 14, "key_code": 8, "key_name": "Backspace", "char": "", "modifiers": [], "count": 130, "timestamp": now},
            {"profile": "dev", "physical_code": "18", "scan_code": 18, "key_code": 69, "key_name": "E", "char": "e", "modifiers": [], "count": 260, "timestamp": now},
            {"profile": "dev", "physical_code": "30", "scan_code": 30, "key_code": 81, "key_name": "Q", "char": "a", "modifiers": [], "count": 210, "timestamp": now},
            {"profile": "text", "physical_code": "18", "scan_code": 18, "key_code": 69, "key_name": "E", "char": "e", "modifiers": [], "count": 620, "timestamp": now},
            {"profile": "text", "physical_code": "24", "scan_code": 24, "key_code": 79, "key_name": "O", "char": "o", "modifiers": [], "count": 360, "timestamp": now},
            {"profile": "text", "physical_code": "16", "scan_code": 16, "key_code": 65, "key_name": "A", "char": "a", "modifiers": [], "count": 340, "timestamp": now},
            {"profile": "text", "physical_code": "57", "scan_code": 57, "key_code": 32, "key_name": "Space", "char": " ", "modifiers": [], "count": 900, "timestamp": now},
        ]
        self.record_events(demo_events)
        self.seed_demo_transitions()

    def seed_demo_transitions(self) -> None:
        demo_transitions = [
            ("dev", "57", "Space", "20", "T", 130),
            ("dev", "57", "Space", "18", "E", 96),
            ("dev", "57", "Space", "30", "A", 72),
            ("dev", "20", "T", "35", "H", 86),
            ("dev", "20", "T", "18", "E", 52),
            ("dev", "18", "E", "57", "Space", 145),
            ("dev", "18", "E", "19", "R", 60),
            ("dev", "18", "E", "32", "D", 42),
            ("dev", "26", "OEM_4", "28", "Enter", 34),
            ("dev", "26", "OEM_4", "18", "E", 28),
            ("dev", "43", "OEM_5", "49", "N", 40),
            ("text", "57", "Space", "20", "T", 180),
            ("text", "57", "Space", "30", "A", 140),
            ("text", "18", "E", "57", "Space", 260),
            ("text", "30", "A", "31", "S", 90),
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
                    count
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    profile,
                    from_physical_code,
                    to_physical_code
                )
                DO UPDATE SET
                    from_key_name = excluded.from_key_name,
                    to_key_name = excluded.to_key_name,
                    count = count + excluded.count
                """,
                demo_transitions,
            )
