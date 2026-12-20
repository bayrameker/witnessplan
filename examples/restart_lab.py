# SPDX-License-Identifier: AGPL-3.0-only
"""Terminate a writer after a closed attempt. Recover in a fresh Python process."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

from witnessplan.model import parse
from witnessplan.retention import retain
from witnessplan.retention_check import RecoveryPlan

BEFORE = ("high", "middle", "low")
ROUTES = 6
LABEL = "one-closed-intent"
REVISION = "routes-v1"
OPTIONS = dict(before=BEFORE, budget=3, failures=1)


def contract():
    names = (*BEFORE, *(f"s{i}_{j}" for i in range(ROUTES) for j in range(2)))
    lines = [f"read {name} 1" for name in names]
    for i in range(ROUTES):
        for effect in (0, 1):
            late = "".join("11" if effect and i == j else "00" for j in range(ROUTES))
            grant = "hold" if effect else "hold retry"
            lines.append(f"case route{i}_effect{effect} {i:03b}{late} -> {grant}")
    return "\n".join(lines) + "\n"


MODEL = parse(contract())


def installed():
    report = json.loads(Path("plan.json").read_text())
    return RecoveryPlan(MODEL, "retry", report, **OPTIONS)


def writer(route, effect):
    plan = installed()
    raw = {k: int(b) for k, b in zip(BEFORE, f"{route:03b}", strict=True)}
    tag = plan.encode(raw)
    db = sqlite3.connect("attempt.db")
    db.execute(
        "CREATE TABLE recovery(intent TEXT PRIMARY KEY, policy TEXT NOT NULL, "
        "tag INTEGER NOT NULL, state TEXT NOT NULL)"
    )
    db.execute("CREATE TABLE orders(shard INTEGER NOT NULL)")
    with db:
        db.execute("INSERT INTO recovery VALUES (?,?,?,'open')", (LABEL, REVISION, tag))
    # The attempt is definitely closed before termination. The two commits
    # are deliberately separate. There is no late, in-flight request.
    with db:
        if effect:
            db.execute("INSERT INTO orders VALUES (?)", (route,))
        db.execute("UPDATE recovery SET state='closed' WHERE intent=?", (LABEL,))
    os._exit(73)  # Only called in the disposable writer subprocess.


def evaluate(db, plan, tag, *, closed, missing=None):
    def observe(key):
        if key == missing:
            return LABEL, None
        shard = int(key.split("_")[0][1:])
        (found,) = db.execute(
            "SELECT EXISTS(SELECT 1 FROM orders WHERE shard=?)", (shard,)
        ).fetchone()
        return LABEL, found

    return plan.recover(tag, observe, snapshot=LABEL, closed=closed)


def apply_once(db, *, tag, revision=REVISION):
    """Use only the installed plan and fresh reads from the write transaction."""
    if type(tag) is not int or revision != REVISION:
        return False
    plan = installed()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT tag FROM recovery WHERE intent=? AND policy=? AND state='closed'",
            (LABEL, REVISION),
        ).fetchone()
        if row is None or row[0] != tag:
            return False
        # A caller cannot pair an allow from a different tag with this record.
        decision = evaluate(db, plan, row[0], closed=True)
        if decision["next"] != {"act": "allow"}:
            return False
        cursor = db.execute(
            "UPDATE recovery SET state='consumed' WHERE intent=? "
            "AND policy=? AND tag=? AND state='closed'",
            (LABEL, REVISION, row[0]),
        )
        if cursor.rowcount != 1:
            return False
        # A retry lands in the new store, regardless of the initial shard.
        db.execute("INSERT INTO orders VALUES (?)", (ROUTES,))
    return True


def reader():
    plan = installed()
    db = sqlite3.connect("file:attempt.db?mode=ro", uri=True)
    tag, state = db.execute(
        "SELECT tag,state FROM recovery WHERE intent=? AND policy=?", (LABEL, REVISION)
    ).fetchone()

    def run(missing, value):
        return evaluate(db, plan, value, closed=state == "closed", missing=missing)

    traces = [run(key, tag) for key in (None, *MODEL.reads[len(BEFORE) :])]
    # Deliberately substitute another well-formed label. This control shows
    # why the caller must bind tags to the operation and installed policy.
    wrong = run(None, (tag + 1) % 3)
    db.close()
    db = sqlite3.connect("attempt.db")
    try:
        # The transactional attempts do not accept a precomputed decision.
        rejected = apply_once(db, tag=(tag + 1) % 3)
        stale = apply_once(db, tag=tag, revision="outdated")
        first = apply_once(db, tag=tag)
        repeated = apply_once(db, tag=tag)
        (orders,) = db.execute("SELECT count(*) FROM orders").fetchone()
    finally:
        db.close()
    print(
        json.dumps(
            dict(
                tag=tag,
                traces=traces,
                wrong_tag=wrong,
                wrong_tag_written=rejected,
                stale_written=stale,
                first_written=first,
                repeated_written=repeated,
                final_orders=orders,
            )
        )
    )


def experiment():
    report = retain(MODEL, "retry", **OPTIONS)
    assert report["messages"] == 3 and report["bits"] == 2
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(
            [
                str(Path(__file__).resolve().parent),
                *[str(Path(x).resolve()) for x in sys.path if x],
            ]
        ),
    )
    results = []
    for route in range(ROUTES):
        for effect in (0, 1):
            with tempfile.TemporaryDirectory() as work:
                Path(work, "plan.json").write_text(json.dumps(report))

                def worker(code):
                    return subprocess.run(
                        [sys.executable, "-c", "import restart_lab as lab; " + code],
                        cwd=work,
                        env=env,
                        stdout=subprocess.PIPE,
                        text=True,
                        timeout=30,
                    )

                outcome = worker(f"lab.writer({route},{effect})")
                if outcome.returncode != 73:
                    raise RuntimeError("writer did not reach the crash point")
                fresh = worker("lab.reader()")
                fresh.check_returncode()
                result = json.loads(fresh.stdout)
            target = "deny" if effect else "allow"
            assert len(result["traces"]) == 13
            assert all(
                t["next"] == {"act": target} and t["spent"] <= 3
                for t in result["traces"]
            )
            assert not result["wrong_tag_written"] and not result["stale_written"]
            assert result["first_written"] == (not effect)
            assert not result["repeated_written"] and result["final_orders"] == 1
            results.append(dict(route=route, committed=bool(effect), **result))
    wrong = sum(
        x["committed"] and x["wrong_tag"]["next"] == {"act": "allow"} for x in results
    )
    assert wrong == ROUTES
    curve = []
    for cap in range(1, 8):
        r = retain(MODEL, "retry", before=BEFORE, budget=cap, failures=1)
        expected = None if cap == 1 else (ROUTES + cap - 2) // (cap - 1)
        assert r["messages"] == expected
        curve.append(dict(budget=cap, messages=expected, bits=r["bits"]))
    return dict(
        frontier=curve,
        process_pairs=len(results),
        schedules=sum(len(x["traces"]) for x in results),
        max_cost=max(t["spent"] for x in results for t in x["traces"]),
        wrong_tag_false_allows=wrong,
        runs=results,
    )


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2))
