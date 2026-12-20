# SPDX-License-Identifier: AGPL-3.0-only
"""Drop an HTTP response after a transaction closes, then reconcile a retry."""

from collections import Counter
from contextlib import closing, contextmanager, ExitStack
from tempfile import TemporaryDirectory
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sqlite3
from threading import Thread

from witnessplan import Case, Model, parse, run_session
from witnessplan.resilience import resilience
from witnessplan.resilience_check import run_resilient

MODEL = parse(Path(__file__).with_name("order.wp").read_text())
LABEL = "intent-7.closed"
BUDGET = 5
NOMINAL = Model(
    MODEL.reads,
    MODEL.costs,
    tuple(
        Case(
            row.name,
            row.bits,
            frozenset({"allow" if "retry" in row.actions else "deny"}),
        )
        for row in MODEL.cases
    ),
)
# Facts are stored separately from the input table, then compared with it.
SEED = {
    "absent": None,
    "legacy": ("legacy", 1, 1),
    "new_only": ("new", 0, 0),
    "indexed": ("new", 1, 0),
    "receipted": ("new", 0, 1),
    "mirrored": ("new", 1, 1),
}
PREDICATE = {
    "legacy_index": "indexed=1",
    "legacy_receipt": "receipted=1",
    "journal": "1",
    "new_store": "backend='new'",
}


@contextmanager
def service(case, outage, behind=()):
    with ExitStack() as stack:
        path = ":memory:"
        if behind:
            path = str(Path(stack.enter_context(TemporaryDirectory())) / "orders.db")
        db = stack.enter_context(
            closing(sqlite3.connect(path, check_same_thread=False))
        )
        if behind and db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("SQLite WAL mode required")
        db.execute(
            "CREATE TABLE orders (backend TEXT, indexed INTEGER, receipted INTEGER, intent TEXT UNIQUE)"
        )
        reader = db
        if behind:
            # Pin a real pre-commit view. The writer remains free to commit in WAL mode.
            reader = stack.enter_context(
                closing(sqlite3.connect(path, check_same_thread=False))
            )
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM orders").fetchone()
        posts = 0

        def facts():
            return {
                key: db.execute(
                    "SELECT EXISTS(SELECT 1 FROM orders WHERE " + expr + ")"
                ).fetchone()[0]
                for key, expr in PREDICATE.items()
            }

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                nonlocal posts
                if self.path != "/orders":
                    return self.reply(404, {})
                posts += 1
                record = SEED[case] if posts == 1 else ("new", 0, 0)
                if record:
                    with db:
                        db.execute(
                            "INSERT OR IGNORE INTO orders VALUES (?,?,?,?)",
                            (*record, self.headers.get("Idempotency-Key")),
                        )
                if posts == 1:
                    # No status line reaches the client, even on a committed order.
                    self.close_connection = True
                    return
                self.reply(200, {})

            def do_GET(self):
                fresh = self.path.startswith("/current/")
                key = (
                    self.path.removeprefix("/current/")
                    if fresh
                    else self.path.lstrip("/")
                )
                if key not in PREDICATE:
                    return self.reply(404, {})
                if key == outage:
                    return self.reply(503, {"snapshot": LABEL})
                connection = reader if key in behind and not fresh else db
                value = connection.execute(
                    "SELECT EXISTS(SELECT 1 FROM orders WHERE " + PREDICATE[key] + ")"
                ).fetchone()[0]
                self.reply(200, {"snapshot": LABEL, "value": value})

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.001,), daemon=True)
            thread.start()
            try:
                yield (
                    server.server_address,
                    facts,
                    lambda: db.execute("SELECT count(*) FROM orders").fetchone()[0],
                )
            finally:
                server.shutdown()
                thread.join()


def trial(row, outage, strategy, report, *, behind=(), decide=None, budget=BUDGET):
    with service(row.name, outage, behind) as (address, facts, count):

        def request(method, path):
            with closing(HTTPConnection(*address, timeout=5)) as http:
                headers = (
                    {"Idempotency-Key": "intent-7"}
                    if strategy == "keyed" and method == "POST"
                    else {}
                )
                http.request(method, path, headers=headers)
                response = http.getresponse()
                return response.status, json.loads(response.read())

        def observe(key, fresh=False):
            status, body = request("GET", ("/current/" if fresh else "/") + key)
            if status == 503:
                return body["snapshot"], None
            if status != 200:
                raise RuntimeError(status)
            return body["snapshot"], body["value"]

        try:
            request("POST", "/orders")
        except RemoteDisconnected:
            pass
        else:
            raise RuntimeError("expected loss of the first response")
        # Ground truth is for the harness only. Neither policy receives it.
        actual = facts()
        if "".join(str(actual[k]) for k in MODEL.reads) != row.bits:
            raise RuntimeError("SQL data and contract disagree")
        if decide is not None:
            trace = decide(observe)
        elif strategy == "resilient":
            trace = run_resilient(
                MODEL,
                "retry",
                report["policy"],
                observe,
                failures=1,
                cost=report["costs"]["hidden"],
                snapshot=LABEL,
                budget=budget,
            )
        elif strategy == "nominal":
            trace = run_session(NOMINAL, observe, snapshot=LABEL, budget=budget)
        elif strategy in ("blind", "keyed"):
            trace = dict(next={"repeat": True}, events=[], spent=0)
        else:
            raise ValueError(strategy)
        repeated = trace["next"] in ({"act": "allow"}, {"repeat": True})
        if repeated and request("POST", "/orders")[0] != 200:
            raise RuntimeError("retry failed")
        return dict(
            case=row.name,
            outage=outage,
            strategy=strategy,
            events=trace["events"],
            spent=trace["spent"],
            decision=trace["next"],
            retried=repeated,
            orders=count(),
        )


def experiment():
    report = resilience(MODEL, "retry", failures=1, budget=BUDGET)
    runs = []
    summary = {}
    for strategy in ("blind", "keyed", "nominal", "resilient"):
        trials = [
            trial(row, outage, strategy, report)
            for row in MODEL.cases
            for outage in (None, *MODEL.reads)
        ]
        runs.extend(trials)
        results = Counter(t["orders"] for t in trials)
        summary[strategy] = dict(
            one=results[1],
            duplicate=results[2],
            missing=results[0],
            stopped=sum("stop" in t["decision"] for t in trials),
            max_spent=max(t["spent"] for t in trials),
        )
    return dict(budget=BUDGET, prices=report["costs"], summary=summary, runs=runs)


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2))
