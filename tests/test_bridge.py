# SPDX-License-Identifier: AGPL-3.0-only
import unittest

from examples.from_a2a import COMPLETED, decide


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.report = dict(
            end="eof",
            outcome="match",
            final_state=COMPLETED,
            observed_terminal=COMPLETED,
            expected=1,
            missing_indexes=[],
            unexpected=0,
            repeats=0,
        )

    def test_completed_alone_does_not_decide(self):
        self.assertEqual(decide(self.report), {"act": "deliver"})
        self.report.update(outcome="mismatch", missing_indexes=[0])
        self.assertEqual(decide(self.report), {"act": "reconcile"})

    def test_incomplete_or_conflicting(self):
        for update in (
            dict(end="timeout"),
            dict(observed_terminal=None),
            dict(expected=True),
            dict(missing_indexes=[0]),
            dict(repeats=1),
            dict(outcome="mismatch", missing_indexes=[1]),
        ):
            self.assertIn("stop", decide({**self.report, **update}))
