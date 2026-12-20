# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Exhaustive two-worker replay of an acknowledgement lost on a single write."""

from contextlib import closing
from dataclasses import dataclass
from itertools import permutations
import sqlite3

from .effects import SQLiteEffects
from .model import parse
from .retention import retain
from .retention_check import RecoveryPlan


@dataclass(frozen=True)
class Receipt:
    """What a worker can observe right now. A missing receipt may still arrive."""

    closed: bool
    present: bool


def _bit(value):
    if type(value) is not bool:
        raise ValueError("A write decision must be a bool")
    return value


def _trial(order, effect, observe, submit, revisit, mode):
    # Each step is indivisible. A single connection executes the selected
    # serialization. The workers retain distinct private observations.
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        db.execute("CREATE TABLE orders(intent TEXT, actor TEXT)")
        if mode == "key":
            db.execute("CREATE UNIQUE INDEX one_order ON orders(intent)")
        if mode == "stored":
            store = SQLiteEffects(
                db,
                operation="order-v1",
                statement="INSERT INTO orders VALUES(:intent, worker())",
            )
            store.stage("demo", "one order")

        closed = False
        saved = {}
        events = []

        def read():
            present = db.execute("SELECT EXISTS(SELECT 1 FROM orders)").fetchone()[0]
            return Receipt(closed, bool(present))

        def write(actor):
            if mode == "stored":
                db.create_function("worker", 0, lambda: actor)
                return store.apply("demo")
            return bool(
                db.execute(
                    "INSERT INTO orders VALUES('demo', ?) ON CONFLICT DO NOTHING",
                    (actor,),
                ).rowcount
            )

        for step in order:
            if step == "F":
                changed = effect and write("original")
                closed = True
                events.append(
                    "original wrote" if changed else "original closed without a new row"
                )
            elif step.islower():
                view = read()
                saved[step] = observe(view)
                events.append(
                    f"{step.upper()} saw "
                    + ("closed" if closed else "open")
                    + (", present" if view.present else ", absent")
                )
            else:
                attempt = _bit(submit(saved[step.lower()], read()))
                outcome = (
                    ("wrote" if write(step.lower()) else "deduplicated")
                    if attempt
                    else "skipped"
                )
                events.append(f"{step} {outcome}")
        if revisit is not None and _bit(revisit(saved["a"], saved["b"], read())):
            events.append("sweep wrote" if write("sweep") else "sweep deduplicated")
        writers = [r[0] for r in db.execute("SELECT actor FROM orders ORDER BY rowid")]
    return dict(
        order=order, original_would_commit=effect, events=events, writers=writers
    )


def _run(observe, submit, revisit, mode):
    cases = []
    counts = dict(missing=0, one=0, duplicate=0)
    for effect in (False, True):
        for sequence in permutations("aAbBF"):
            order = "".join(sequence)
            if order.index("a") > order.index("A") or order.index("b") > order.index(
                "B"
            ):
                continue
            record = _trial(order, effect, observe, submit, revisit, mode)
            counts[("missing", "one", "duplicate")[min(2, len(record["writers"]))]] += 1
            cases.append(record)
    return dict(passed=counts["one"] == len(cases), counts=counts, cases=cases)


def retry_race(observe, submit, *, revisit=None):
    """Check a pure retry rule over 60 schedules. This runs no real tool calls.

    observe(receipt) returns a private token for one worker. submit(token, now)
    returns a bool. Reading now and applying True form one indivisible event.
    Optional revisit(token_a, token_b, now) runs once after all five events.
    Keep callbacks local, deterministic and free of side effects.
    """
    return _run(observe, submit, revisit, "custom")


def compare_rules():
    """Compare observation timing, write conditions and two host controls."""
    model = parse("read present 1\ncase absent 0 -> retry\ncase applied 1 -> hold")
    options = dict(before=(), budget=1)
    plan = RecoveryPlan(model, "retry", retain(model, "retry", **options), **options)
    tag = plan.encode({})

    def decision(receipt):
        result = plan.recover(
            tag,
            lambda _: ("demo", int(receipt.present)),
            snapshot="demo",
            closed=receipt.closed,
        )
        if result["next"] == {"stop": "attempt_open"}:
            return "wait"
        if result["next"] == {"act": "allow"}:
            return "allow"
        if result["next"] == {"act": "deny"}:
            return "deny"
        raise RuntimeError("Unexpected recovery verdict")

    def cached(old, now):
        return old == "allow"

    def guarded(old, now):
        return cached(old, now) and decision(now) == "allow"

    def sweep(a, b, now):
        return "wait" in (a, b) and decision(now) == "allow"

    result = {
        "timeout": retry_race(lambda r: decision(Receipt(True, r.present)), cached),
        "closed": retry_race(decision, cached),
        "atomic": retry_race(decision, guarded),
        "revisit": retry_race(decision, guarded, revisit=sweep),
    }
    for mode in ("key", "stored"):
        result[mode] = _run(lambda _: None, lambda old, now: True, None, mode)
    return result


def summarize(results):
    names = {
        "timeout": "Treat timeout as completion",
        "closed": "Wait for closure",
        "atomic": "Also recheck on write",
        "revisit": "Also revisit deferred work",
        "key": "Server uniqueness",
        "stored": "SQLiteEffects",
    }
    lines = [
        "Two workers, one order, 60 schedules per rule",
        "",
        f"{'Rule':<32} {'Missing':>7} {'One':>6} {'Duplicate':>10}",
    ]
    for key, result in results.items():
        c = result["counts"]
        lines.append(
            f"{names[key]:<32} {c['missing']:7} {c['one']:6} {c['duplicate']:10}"
        )
    for key, size in (("closed", 2), ("atomic", 0)):
        case = next(x for x in results[key]["cases"] if len(x["writers"]) == size)
        lines.extend(
            ["", names[key] + f" ({size} orders)", " -> ".join(case["events"])]
        )
    lines.extend(
        [
            "",
            "Local, ordered SQLite steps. Counts describe coverage, not live failure rates.",
        ]
    )
    return "\n".join(lines)
