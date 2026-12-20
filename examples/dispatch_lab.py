# SPDX-License-Identifier: AGPL-3.0-only
"""Controlled HTTP 504 schedules. Each trial gets a fresh SQLite ledger."""

import argparse
from contextlib import contextmanager, closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sqlite3
from threading import Thread

from witnessplan import parse
from witnessplan_session import run_session

MODEL = parse(Path(__file__).with_name("dispatch.wp").read_text())
REVISED = parse(Path(__file__).with_name("dispatch_stale.wp").read_text())
SCENARIOS = dict(
    delayed_index="use_receipt", never_accepted="retry", still_in_flight="wait"
)
SNAPSHOT = "job-7.v1"


@contextmanager
def service(scenario, *, keyed=False, offline=False, stale=False):
    """Only the handler changes the ledger. A request to /settle releases pending work."""
    if scenario not in SCENARIOS:
        raise ValueError("unknown scenario")
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as db:
        db.execute("CREATE TABLE jobs (request_key TEXT UNIQUE)")
        posts = 0
        pending = False

        def commit():
            with db:
                # A NULL key accepts duplicates. The keyed control reuses one intent.
                db.execute(
                    "INSERT OR IGNORE INTO jobs VALUES (?)",
                    ("job-7" if keyed else None,),
                )

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, data):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                nonlocal posts, pending
                if self.path == "/settle":
                    if pending:
                        commit()
                        pending = False
                    rows = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
                    return self.reply(200, dict(rows=rows, posts=posts))
                if self.path != "/jobs":
                    return self.reply(404, {})
                posts += 1
                if posts == 1:
                    if scenario == "delayed_index":
                        commit()
                    pending = scenario == "still_in_flight"
                    return self.reply(504, {})
                commit()
                return self.reply(200, {})

            def do_GET(self):
                if self.path == "/lookup_hit":
                    value = 0
                elif self.path == "/attempt_closed":
                    value = int(not pending)
                elif self.path in ("/receipt_exists", "/audit_receipt"):
                    if self.path == "/receipt_exists":
                        if offline:
                            return self.reply(503, {})
                        if stale:
                            return self.reply(200, dict(snapshot=SNAPSHOT, value=0))
                    value = db.execute("SELECT EXISTS(SELECT 1 FROM jobs)").fetchone()[
                        0
                    ]
                else:
                    return self.reply(404, {})
                self.reply(200, dict(snapshot=SNAPSHOT, value=value))

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.005,), daemon=True)
            thread.start()
            try:
                yield server.server_address
            finally:
                server.shutdown()
                thread.join()


def request(address, method, path, expected=200):
    with closing(HTTPConnection(*address, timeout=5)) as client:
        client.request(method, path)
        response = client.getresponse()
        data = json.loads(response.read())
        if response.status != expected:
            if response.status == 503 and method == "GET":
                return None
            raise RuntimeError(f"unexpected HTTP {response.status}")
        return data


def decide(address, budget=15, model=MODEL):
    def observe(key):
        reply = request(address, "GET", "/" + key)
        if reply is None:
            return SNAPSHOT, None
        return reply["snapshot"], reply["value"]

    return run_session(model, observe, snapshot=SNAPSHOT, budget=budget)


def trial(scenario, strategy, *, offline=False, budget=15, stale=False, model=MODEL):
    if strategy not in ("retry", "skip", "keyed", "plan"):
        raise ValueError("unknown strategy")
    with service(
        scenario, keyed=strategy == "keyed", offline=offline, stale=stale
    ) as address:
        request(address, "POST", "/jobs", 504)
        miss = request(address, "GET", "/lookup_hit")
        if miss["value"] != 0:
            raise RuntimeError("expected an empty lookup")
        # The common initial lookup is outside the session budget.
        trace = decide(address, budget, model) if strategy == "plan" else None
        if strategy in ("retry", "keyed") or (
            trace and trace["next"] == {"act": "retry"}
        ):
            request(address, "POST", "/jobs")
        # The harness advances the original operation after the application decides.
        result = request(address, "POST", "/settle")
        return dict(scenario=scenario, strategy=strategy, trace=trace, **result)


def matrix(repeat):
    expected = {
        "retry": [2, 1, 2],
        "skip": [1, 0, 1],
        "keyed": [1, 1, 1],
        "plan": [1, 1, 1],
    }
    results = {}
    for strategy, control in expected.items():
        for _ in range(repeat):
            trials = [trial(s, strategy) for s in SCENARIOS]
            rows = [t["rows"] for t in trials]
            if rows != control or any(
                t["trace"] and t["trace"]["next"] != {"act": SCENARIOS[t["scenario"]]}
                for t in trials
            ):
                raise RuntimeError(f"unexpected {strategy} results {rows}")
        results[strategy] = rows
    return dict(repeats=repeat, scenarios=list(SCENARIOS), rows_per_trial=results)


def stale_control():
    results = {}
    for name, model in [("original", MODEL), ("revised", REVISED)]:
        t = trial("delayed_index", "plan", stale=True, model=model)
        trace = t["trace"]
        results[name] = dict(
            rows=t["rows"],
            action=trace["next"]["act"],
            spent=trace["spent"],
            reads=[e["read"] for e in trace["events"]],
        )
    return results


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repeat", type=int, default=1)
    cli.add_argument(
        "--trace", action="store_true", help="emit one delayed-index session with a 503"
    )
    args = cli.parse_args()
    if args.repeat < 1 or (args.trace and args.repeat != 1):
        cli.error("use a positive count or --trace alone")
    output = (
        trial("delayed_index", "plan", offline=True)["trace"]
        if args.trace
        else dict(**matrix(args.repeat), stale_receipt=stale_control())
    )
    print(json.dumps(output, indent=2))
