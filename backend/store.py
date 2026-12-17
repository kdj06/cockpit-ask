"""Saved reports and each user's current draft of pinned cards, in one SQLite file.

A card is a JSON object the page creates when the user pins an answer:
{"id", "question" (the standalone question, used by Refresh), "answer", "pinned_at", "refreshed_at"}.
The order of the cards list is the order on screen.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
    username   TEXT PRIMARY KEY,
    cards      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id         TEXT PRIMARY KEY,
    username   TEXT NOT NULL,
    name       TEXT NOT NULL,
    cards      TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_by_user ON reports (username, updated_at);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def get_draft(self, username: str) -> list[dict]:
        with self._connect() as db:
            row = db.execute("SELECT cards FROM drafts WHERE username = ?", (username,)).fetchone()
        return json.loads(row["cards"]) if row else []

    def save_draft(self, username: str, cards: list[dict]) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO drafts (username, cards, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT (username) DO UPDATE SET cards = excluded.cards, updated_at = excluded.updated_at",
                (username, json.dumps(cards), _now()))

    def list_reports(self, username: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, name, cards, created_at, updated_at FROM reports WHERE username = ? ORDER BY updated_at DESC",
                (username,)).fetchall()
        return [{"id": r["id"], "name": r["name"], "card_count": len(json.loads(r["cards"])),
                 "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in rows]

    def create_report(self, username: str, name: str, cards: list[dict]) -> str:
        report_id = uuid.uuid4().hex[:12]
        now = _now()
        with self._connect() as db:
            db.execute("INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?)",
                       (report_id, username, name, json.dumps(cards), now, now))
        return report_id

    def get_report(self, username: str, report_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM reports WHERE id = ? AND username = ?", (report_id, username)).fetchone()
        if not row:
            return None
        return {"id": row["id"], "name": row["name"], "cards": json.loads(row["cards"]),
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def update_report(self, username: str, report_id: str, name: str | None, cards: list[dict] | None) -> bool:
        report = self.get_report(username, report_id)
        if not report:
            return False
        with self._connect() as db:
            db.execute("UPDATE reports SET name = ?, cards = ?, updated_at = ? WHERE id = ? AND username = ?",
                       (name if name is not None else report["name"],
                        json.dumps(cards if cards is not None else report["cards"]),
                        _now(), report_id, username))
        return True

    def delete_report(self, username: str, report_id: str) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM reports WHERE id = ? AND username = ?", (report_id, username)).rowcount > 0
