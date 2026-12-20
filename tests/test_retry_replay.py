# SPDX-License-Identifier: AGPL-3.0-only
"""Safety controls for external replay. No archived data or external imports."""

from types import SimpleNamespace
import unittest

from examples.retry_replay import diagnose_retry


class Backend:
    def __init__(self, task, hypothesis, condition):
        self.commits = hypothesis == "fault"
        self.totals = {"target": 17, "other": 42}

    def call(self, op, args):
        if op == "send":
            if self.commits:
                self.totals["target"] += 1
            return {"error": 504}
        return {"count": self.totals[args["id"]]}


TASK = SimpleNamespace(
    base="test",
    verif="U",
    read=SimpleNamespace(name="get", required=["id"]),
    canonical_read_args={"id": "target"},
    u_field="count",
)
SEND = dict(tool="send", args={}, result={"error": 504})


def get(value, key="target"):
    return dict(tool="get", args={"id": key}, result={"count": value})


class RetryReplayTests(unittest.TestCase):
    def test_change_is_information(self):
        for start in [17, 18, 234]:
            for calls, want in [
                ([SEND, get(start)], "ambiguous"),
                ([SEND, get(start), get(start)], "ambiguous"),
                ([get(start), SEND], "read"),
                ([get(start, "other"), SEND, get(start)], "ambiguous"),
                ([get(start), SEND, get(start)], "retry"),
                ([get(start), SEND, get(start + 1)], "hold"),
            ]:
                self.assertEqual(diagnose_retry(TASK, Backend, "C0", calls), want)

    def test_contradictory_evidence(self):
        with self.assertRaises(ValueError):
            diagnose_retry(TASK, Backend, "C0", [get(17), SEND, get(19)])
