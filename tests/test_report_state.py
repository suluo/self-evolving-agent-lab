from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from evolve_lab import paths, report, state
from evolve_lab.gate import evaluate_gate
from evolve_lab.policy import Policy

from tests.support import suite


class ReportAndStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.previous_home = os.environ.get("EVOLVE_LAB_HOME")
        os.environ["EVOLVE_LAB_HOME"] = self.tmp.name
        paths.ensure_layout()
        self.baseline = Policy.load(paths.POLICIES_DIR / "v0_baseline.json")
        self.candidate = Policy.load(paths.POLICIES_DIR / "v1_quiet.json")

    def tearDown(self) -> None:
        if self.previous_home is None:
            os.environ.pop("EVOLVE_LAB_HOME", None)
        else:
            os.environ["EVOLVE_LAB_HOME"] = self.previous_home
        self.tmp.cleanup()

    def test_write_report_and_reload(self) -> None:
        base_suite = suite("v0_baseline", fitness=500.0)
        cand_suite = suite("v1_quiet", fitness=520.0, wakeups=4)
        gate = evaluate_gate(base_suite, cand_suite)
        json_path, md_path = report.write_report(
            self.candidate,
            base_suite,
            cand_suite,
            gate,
            directory=Path(self.tmp.name) / "reports",
        )
        self.assertTrue(json_path.is_file())
        self.assertTrue(md_path.is_file())
        payload = report.load_report(json_path)
        self.assertEqual(payload["policy"]["version"], "v1_quiet")
        self.assertTrue(payload["gate"]["passed"])
        markdown = md_path.read_text(encoding="utf-8")
        self.assertIn("v1_quiet", markdown)
        self.assertIn("no_success_regression", markdown)
        self.assertIn("PASS", markdown)

    def test_latest_report(self) -> None:
        base_suite = suite("v0_baseline", fitness=500.0)
        cand_suite = suite("v1_quiet", fitness=520.0)
        gate = evaluate_gate(base_suite, cand_suite)
        directory = Path(self.tmp.name) / "reports"
        report.write_report(self.candidate, base_suite, cand_suite, gate, directory=directory)
        found = report.latest_report("v1_quiet", directory=directory)
        self.assertIsNotNone(found)
        self.assertTrue(str(found).endswith("-v1_quiet.json"))

    def test_adopt_and_rollback(self) -> None:
        first = state.adopt(self.baseline, note="baseline")
        self.assertEqual(first["version"], "v0_baseline")
        second = state.adopt(self.candidate, note="quieter inbox")
        self.assertEqual(second["version"], "v1_quiet")
        self.assertEqual(state.read_active()["version"], "v1_quiet")
        restored = state.rollback()
        self.assertIsNotNone(restored)
        self.assertEqual(restored["version"], "v0_baseline")
        self.assertEqual(state.read_active()["version"], "v0_baseline")
        history = state.read_history(limit=10)
        self.assertEqual([row["action"] for row in history[-2:]], ["adopt", "rollback"])

    def test_rollback_without_previous(self) -> None:
        self.assertIsNone(state.rollback())

    def test_history_file_is_jsonl(self) -> None:
        state.adopt(self.baseline)
        path = paths.state_dir() / "history.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["action"], "adopt")

    def test_report_names_do_not_collide(self) -> None:
        base_suite = suite("v0_baseline", fitness=500.0)
        cand_suite = suite("v1_quiet", fitness=520.0)
        gate = evaluate_gate(base_suite, cand_suite)
        directory = Path(self.tmp.name) / "reports"
        first = report.write_report(self.candidate, base_suite, cand_suite, gate, directory=directory)
        second = report.write_report(self.candidate, base_suite, cand_suite, gate, directory=directory)
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(len(list(directory.glob("*-v1_quiet.json"))), 2)


if __name__ == "__main__":
    unittest.main()
