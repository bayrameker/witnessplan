# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Durable intents for one trusted local SQLite mutation per operation."""

from contextlib import contextmanager
from hashlib import sha256
import sqlite3

_TABLE = """CREATE TABLE IF NOT EXISTS main.witnessplan_effects_v1 (
    intent TEXT PRIMARY KEY NOT NULL,
    operation TEXT NOT NULL,
    statement_id TEXT NOT NULL,
    payload_id TEXT NOT NULL,
    payload TEXT,
    state TEXT NOT NULL CHECK((state='pending' AND payload IS NOT NULL)
                          OR (state='applied' AND payload IS NULL))
)"""
_ROW = """SELECT operation, statement_id, payload_id, payload, state
          FROM main.witnessplan_effects_v1 WHERE intent=?"""


def _name(value):
    if type(value) is not str or not value.strip() or "\x00" in value:
        raise ValueError("Expected a non-empty name")
    return value


class SQLiteEffects:
    """Stage an intent, then apply its bound SQL and receipt in one transaction.

    Give each worker its own idle connection to the same database. The statement
    belongs to the application. Bind :intent and/or :payload as data. It must
    affect exactly one row in the main database and have no external effects.
    """

    def __init__(self, db: sqlite3.Connection, *, operation: str, statement: str):
        self._db = db
        self._operation = _name(operation)
        if _name(statement).split(None, 1)[0].upper() not in (
            "INSERT",
            "UPDATE",
            "DELETE",
        ):
            raise ValueError("Expected one INSERT, UPDATE or DELETE")
        self._statement = statement
        self._binding = sha256(statement.encode()).hexdigest()
        with self._transaction():
            db.execute(_TABLE)
            db.execute("""CREATE INDEX IF NOT EXISTS main.witnessplan_pending_v1
                ON witnessplan_effects_v1(operation, statement_id, intent)
                WHERE state='pending'""")

    @contextmanager
    def _transaction(self):
        db = self._db
        if db.in_transaction:
            raise RuntimeError("SQLiteEffects needs an idle connection")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def _row(self, intent):
        row = self._db.execute(_ROW, (_name(intent),)).fetchone()
        if row is None:
            raise KeyError("Unknown intent")
        operation, binding, digest, payload, state = row
        if operation != self._operation or binding != self._binding:
            raise ValueError("Intent belongs to another operation or statement")
        if state == "pending":
            if (
                type(payload) is not str
                or digest != sha256(payload.encode()).hexdigest()
            ):
                raise ValueError("Invalid pending payload")
        elif state != "applied" or payload is not None:
            raise ValueError("Invalid intent record")
        return payload, digest, state

    def stage(self, intent: str, payload: str) -> str:
        """Save the intent before dispatch. A replay must match the original data."""
        if type(payload) is not str:
            raise ValueError("Payload must be text")
        digest = sha256(payload.encode()).hexdigest()
        with self._transaction():
            self._db.execute(
                """INSERT INTO main.witnessplan_effects_v1
                   (intent, operation, statement_id, payload_id, payload, state)
                   VALUES (?, ?, ?, ?, ?, 'pending') ON CONFLICT(intent) DO NOTHING""",
                (_name(intent), self._operation, self._binding, digest, payload),
            )
            _, previous, state = self._row(intent)
            if previous != digest:
                raise ValueError("Intent already bound to different data")
            return state

    def pending(self, *, limit: int = 100, after: str = "") -> list[str]:
        """List unfinished intents for this exact installation, in key order."""
        if type(limit) is not int or not 1 <= limit <= 10000 or type(after) is not str:
            raise ValueError("Invalid page")
        drift = self._db.execute(
            """SELECT 1 FROM main.witnessplan_effects_v1
               WHERE operation=? AND statement_id<>? AND state='pending' LIMIT 1""",
            (self._operation, self._binding),
        )
        if drift.fetchone():
            raise ValueError(
                "Pending work uses a different statement for this operation"
            )
        rows = self._db.execute(
            """SELECT intent FROM main.witnessplan_effects_v1
               WHERE operation=? AND statement_id=? AND state='pending' AND intent>?
               ORDER BY intent LIMIT ?""",
            (self._operation, self._binding, after, limit),
        )
        return [r[0] for r in rows]

    def apply(self, intent: str) -> bool:
        """Return True on a fresh commit and False on an already applied intent."""
        with self._transaction():
            payload, digest, state = self._row(intent)
            if state == "applied":
                return False
            mutation = self._db.execute(
                self._statement, {"intent": intent, "payload": payload}
            )
            if mutation.description is not None or mutation.rowcount != 1:
                mutation.close()
                raise ValueError(
                    "The statement must affect exactly one row without RETURNING"
                )
            receipt = self._db.execute(
                """UPDATE main.witnessplan_effects_v1 SET state='applied', payload=NULL
                   WHERE intent=? AND operation=? AND statement_id=? AND payload_id=? AND payload=? AND state='pending'""",
                (intent, self._operation, self._binding, digest, payload),
            )
            if receipt.rowcount != 1:
                raise ValueError("Intent changed during execution")
            return True
