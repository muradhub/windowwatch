"""Persistent event-time aggregation for service telemetry."""

import re
import sqlite3
from contextlib import contextmanager

WINDOW = 60
LATENESS = 90
MAX_BATCH = 1000
IDENTIFIER = re.compile(r"[A-Za-z0-9_.:-]{1,80}")


def validate(event):
    if not isinstance(event, dict):
        raise ValueError("Each event must be an object.")
    event_id, service = event.get("id"), event.get("service")
    if any(not isinstance(v, str) or not IDENTIFIER.fullmatch(v)
           for v in (event_id, service)):
        raise ValueError("id and service need 1–80 letters, digits, or . _ : -")
    timestamp = event.get("ts")
    if type(timestamp) is not int or not 0 <= timestamp <= 253402300739:
        raise ValueError("ts must be a nonnegative Unix timestamp in seconds.")
    latency = event.get("latency_ms")
    if type(latency) not in (int, float) or not 0 <= latency <= 3_600_000:
        raise ValueError("latency_ms must be a number between 0 and 3,600,000.")
    ok = event.get("ok")
    if type(ok) is not bool:
        raise ValueError("ok must be a boolean.")
    return event_id, service, timestamp, latency, ok


class Store:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, late INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    max_ts INTEGER,
                    accepted INTEGER NOT NULL DEFAULT 0,
                    late INTEGER NOT NULL DEFAULT 0,
                    duplicate INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO state (id) VALUES (1);
                CREATE TABLE IF NOT EXISTS windows (
                    service TEXT, start INTEGER,
                    requests INTEGER NOT NULL,
                    errors INTEGER NOT NULL,
                    latency_sum REAL NOT NULL,
                    latency_max REAL NOT NULL,
                    PRIMARY KEY (service, start)
                );
                CREATE INDEX IF NOT EXISTS windows_by_start ON windows(start DESC);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, batch):
        if not isinstance(batch, list) or not 1 <= len(batch) <= MAX_BATCH:
            raise ValueError(f"Send an array of 1–{MAX_BATCH} events.")
        events = [validate(event) for event in batch]
        counts = dict(accepted=0, late=0, duplicate=0)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            max_ts = db.execute("SELECT max_ts FROM state").fetchone()[0]
            for event_id, service, ts, latency, ok in events:
                start = ts // WINDOW * WINDOW
                late = max_ts is not None and start + WINDOW <= max_ts - LATENESS
                inserted = db.execute(
                    "INSERT OR IGNORE INTO events VALUES (?, ?)", (event_id, late)
                )
                if not inserted.rowcount:
                    counts["duplicate"] += 1
                    continue
                if late:
                    counts["late"] += 1
                    continue
                max_ts = ts if max_ts is None else max(max_ts, ts)
                db.execute("""
                    INSERT INTO windows VALUES (?, ?, 1, ?, ?, ?)
                    ON CONFLICT(service, start) DO UPDATE SET
                        requests = requests + 1,
                        errors = errors + excluded.errors,
                        latency_sum = latency_sum + excluded.latency_sum,
                        latency_max = MAX(latency_max, excluded.latency_max)
                """, (service, start, not ok, latency, latency))
                counts["accepted"] += 1
            db.execute("""
                UPDATE state SET max_ts = ?, accepted = accepted + ?,
                    late = late + ?, duplicate = duplicate + ?
            """, (max_ts, counts["accepted"], counts["late"], counts["duplicate"]))
        return counts

    def snapshot(self, service=None):
        with self.connect() as db:
            db.execute("BEGIN")
            state = dict(db.execute("SELECT * FROM state").fetchone())
            # Seek to the next service in the (service, start) primary-key index.
            services = [row[0] for row in db.execute("""
                WITH RECURSIVE service_names(name) AS (
                    SELECT MIN(service) FROM windows
                    UNION ALL
                    SELECT (SELECT MIN(service) FROM windows WHERE service > service_names.name)
                    FROM service_names WHERE name IS NOT NULL
                )
                SELECT name FROM service_names WHERE name IS NOT NULL ORDER BY name
            """)]
            query = "SELECT * FROM windows"
            params = ()
            if service:
                query += " WHERE service = ?"
                params = (service,)
            rows = db.execute(query + " ORDER BY start DESC, service LIMIT 180", params)
            watermark = None if state["max_ts"] is None else state["max_ts"] - LATENESS
            windows = []
            for row in rows:
                window = dict(row)
                window["mean_ms"] = round(window.pop("latency_sum") / row["requests"], 1)
                window["final"] = row["start"] + WINDOW <= watermark
                windows.append(window)
        return {
            "services": services, "windows": windows, "watermark": watermark,
            "counts": {key: state[key] for key in ("accepted", "late", "duplicate")},
        }
