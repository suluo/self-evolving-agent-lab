from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

from evolve_lab import cli, paths


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.previous_home = os.environ.get("EVOLVE_LAB_HOME")
        os.environ["EVOLVE_LAB_HOME"] = self.tmp.name

    def tearDown(self) -> None:
        if self.previous_home is None:
            os.environ.pop("EVOLVE_LAB_HOME", None)
        else:
            os.environ["EVOLVE_LAB_HOME"] = self.previous_home
        self.tmp.cleanup()

    def test_list_policies(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["list"])
        self.assertEqual(code, 0)
        output = buffer.getvalue()
        self.assertIn("v0_baseline", output)
        self.assertIn("v1_quiet", output)

    def test_init_creates_layout(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["init"])
        self.assertEqual(code, 0)
        self.assertTrue(paths.lab_home().is_dir())
        self.assertTrue(paths.reports_dir().is_dir())

    def test_doctor_without_smoke(self) -> None:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["doctor"])
        self.assertEqual(code, 0)
        self.assertIn("policies: 4", buffer.getvalue())

    def test_unknown_policy_exits(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(["eval", "--policy", "does-not-exist"])

    def test_invalid_policy_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "v9_bad.json"
            bad.write_text('{"version": "v9_bad", "settings": {}}', encoding="utf-8")
            buffer = io.StringIO()
            with contextlib.redirect_stderr(buffer):
                code = cli.main(["eval", "--policy", str(bad)])
            self.assertEqual(code, 2)
            self.assertIn("policy error", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
