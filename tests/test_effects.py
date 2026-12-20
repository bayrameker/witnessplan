# SPDX-License-Identifier: AGPL-3.0-only
"""Test the public store on real connections, including an abrupt process exit."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest

from witnessplan import SQLiteEffects

ROOT = Path(__file__).resolve().parents[1]
SQL = "UPDATE stock SET units=units-1 WHERE sku=:payload AND units>0"


def install(db, statement=SQL, version="reserve.v1"):
    return SQLiteEffects(db, operation=version, statement=statement)


class Effects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "shop.db"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(
            "CREATE TABLE stock(sku TEXT, units INTEGER); INSERT INTO stock VALUES ('tea',10);"
        )
        self.store = install(self.db)

    def stock(self):
        return self.db.execute("SELECT units FROM stock WHERE sku='tea'").fetchone()[0]

    def test_replay_binding_and_retention(self):
        q = self.store
        self.assertEqual(q.stage("a", "tea"), "pending")
        self.assertEqual(q.stage("a", "tea"), "pending")
        self.assertEqual(q.pending(), ["a"])
        with self.assertRaises(ValueError):
            install(self.db, SQL + " ").pending()
        self.assertEqual(install(self.db, version="reserve.v2").pending(), [])
        for wrong in (
            install(self.db, SQL + " "),
            install(self.db, version="reserve.v2"),
        ):
            with self.assertRaises(ValueError):
                wrong.stage("a", "tea")
            with self.assertRaises(ValueError):
                wrong.apply("a")
        with self.assertRaises(ValueError):
            q.stage("a", "coffee")
        self.assertTrue(q.apply("a"))
        self.assertFalse(q.apply("a"))
        self.assertEqual(q.stage("a", "tea"), "applied")
        with self.assertRaises(ValueError):
            q.stage("a", "coffee")
        self.assertEqual(q.pending(), [])
        self.assertEqual(self.stock(), 9)
        self.assertEqual(
            self.db.execute("SELECT payload FROM witnessplan_effects_v1").fetchone(),
            (None,),
        )

    def test_threads_compete_for_one_decrement(self):
        self.store.stage("a", "tea")
        ready = Barrier(8, timeout=20)

        def attempt(_):
            with closing(sqlite3.connect(self.path, timeout=15)) as db:
                worker = install(db)
                ready.wait()
                return worker.apply("a")

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(attempt, range(8))), 1)
        self.assertEqual(self.stock(), 9)

    def test_termination_before_during_and_after_commit(self):
        script = """
import sys,sqlite3,os
from witnessplan import SQLiteEffects
db=sqlite3.connect(sys.argv[1])
q=SQLiteEffects(db,operation='reserve.v1',statement=sys.argv[2])
key=sys.argv[3]
q.stage(key,'tea')
if key=='before':
    os._exit(71)
if key=='during':
    db.create_function('crash',0,lambda:os._exit(72))
    db.execute('CREATE TEMP TRIGGER halt AFTER UPDATE ON stock BEGIN SELECT crash(); END')
q.apply(key)
os._exit(73)
"""
        for i, key in enumerate(("before", "during", "after")):
            with self.subTest(key=key):
                run = subprocess.run(
                    [sys.executable, "-c", script, str(self.path), SQL, key],
                    cwd=ROOT,
                    timeout=15,
                )
                self.assertEqual(run.returncode, 71 + i)
                with closing(sqlite3.connect(self.path)) as db:
                    replacement = install(db)
                    self.assertEqual(replacement.pending(), [] if i == 2 else [key])
                    self.assertEqual(replacement.apply(key), i != 2)
                    self.assertFalse(replacement.apply(key))
                self.assertEqual(self.stock(), 9 - i)

    def test_no_match_many_matches_and_returning_all_rollback(self):
        self.store.stage("zero", "coffee")
        with self.assertRaises(ValueError):
            self.store.apply("zero")
        with self.db:
            self.db.execute("INSERT INTO stock VALUES ('tea',3)")
        self.store.stage("two", "tea")
        with self.assertRaises(ValueError):
            self.store.apply("two")
        self.assertEqual(self.stock(), 10)
        self.assertEqual(self.store.pending(), ["two", "zero"])
        if sqlite3.sqlite_version_info >= (3, 35, 0):
            q = install(self.db, SQL + " RETURNING units")
            q.stage("three", "tea")
            with self.assertRaises(ValueError):
                q.apply("three")
            self.assertEqual(self.stock(), 10)

    def test_external_transaction_is_never_committed(self):
        self.db.execute("UPDATE stock SET units=3")
        with self.assertRaises(RuntimeError):
            self.store.stage("a", "tea")
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(self.stock(), 10)

    def test_busy_database_remains_recoverable(self):
        self.store.stage("a", "tea")
        with closing(sqlite3.connect(self.path, timeout=0)) as db:
            q = install(db)
            self.db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                q.apply("a")
            self.db.rollback()
            self.assertEqual(q.pending(), ["a"])
            self.assertTrue(q.apply("a"))

    def test_page_and_query_parameters(self):
        q = install(self.db, "INSERT INTO stock VALUES(:payload,1)")
        for key in ["b", "a", "c"]:
            q.stage(key, "it's tea")
        self.assertEqual(q.pending(limit=2), ["a", "b"])
        self.assertEqual(q.pending(after="b"), ["c"])
        self.assertTrue(q.apply("b"))
        self.assertEqual(
            self.db.execute("SELECT sku FROM stock WHERE units=1").fetchone()[0],
            "it's tea",
        )
        with self.assertRaises(KeyError):
            q.apply("unknown")
        with self.assertRaises(ValueError):
            q.pending(limit=True)
        for k in ("", None, 0, "   ", "\0"):
            with self.assertRaises(ValueError):
                q.stage(k, "tea")

    def test_bad_record_and_unsupported_statement_stop(self):
        with self.assertRaises(ValueError):
            install(self.db, "COMMIT")
        self.store.stage("a", "tea")
        with self.db:
            self.db.execute("UPDATE witnessplan_effects_v1 SET payload='changed'")
        with self.assertRaises(ValueError):
            self.store.apply("a")
        self.assertEqual(self.stock(), 10)
