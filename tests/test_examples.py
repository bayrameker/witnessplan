# SPDX-License-Identifier: AGPL-3.0-only
"""Keep the documentation, legacy entry points and recorded results executable."""

import subprocess
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree

import witnessplan
import witnessplan_antt
import witnessplan_check
import witnessplan_session
from examples.figures import ASSETS, figures
from witnessplan.antt import emit

ROOT = Path(__file__).resolve().parents[1]


class ExampleTests(unittest.TestCase):
    def test_diagrams_are_current(self):
        for name, svg in figures().items():
            self.assertEqual(svg.encode(), (ASSETS / name).read_bytes())
            self.assertEqual(
                ElementTree.fromstring(svg).tag, "{http://www.w3.org/2000/svg}svg"
            )

    def test_readme_reproduction(self):
        run = subprocess.run(
            [sys.executable, "-m", "examples.reproduce"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertIn(run.stdout, (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_legacy_imports(self):
        self.assertIs(witnessplan_session.run_session, witnessplan.run_session)
        self.assertIs(witnessplan_antt.emit, emit)
        self.assertIs(witnessplan_check.verify, witnessplan.verify)

    def test_legacy_script(self):
        cmd = ["compile", "examples/dispatch.wp", "--optimal"]

        def run(*entry):
            return subprocess.check_output([sys.executable, *entry, *cmd], cwd=ROOT)

        self.assertEqual(run("witnessplan.py"), run("-m", "witnessplan"))
