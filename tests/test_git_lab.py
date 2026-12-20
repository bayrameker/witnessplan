# SPDX-License-Identifier: AGPL-3.0-only
import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.git_lab import run, trial

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("git"), "requires local Git")
class GitLabTests(unittest.TestCase):
    def test_recorded_schedules(self):
        results = run()
        self.assertEqual(
            results, json.loads((ROOT / "docs/results/git.json").read_text())
        )
        self.assertEqual([x["scenario"] for x in results if x["marker"]], ["approved"])
        self.assertEqual(
            [x["scenario"] for x in results if x["transaction"] == "changed"],
            ["target_moved", "approval_revoked"],
        )

    def test_missing_is_not_a_negative(self):
        r = trial("lookup_offline")
        self.assertEqual(r["verdict"], "unresolved")
        self.assertTrue(r["presence_rule"])
        self.assertFalse(r["marker"])

    def test_inherited_git_settings_are_ignored(self):
        with patch.dict(
            "os.environ",
            {
                "GIT_DIR": "/does-not-exist",
                "GIT_WORK_TREE": "/does-not-exist",
                "GIT_CONFIG_COUNT": "invalid",
            },
        ):
            self.assertTrue(trial("approved")["marker"])
