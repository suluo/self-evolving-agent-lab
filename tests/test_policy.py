from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from evolve_lab import paths
from evolve_lab.policy import Policy, PolicyError, discover_policies


def _base() -> dict:
    return json.loads((paths.POLICIES_DIR / "v0_baseline.json").read_text(encoding="utf-8"))


class PolicyTests(unittest.TestCase):
    def test_baseline_loads(self) -> None:
        policy = Policy.load(paths.POLICIES_DIR / "v0_baseline.json")
        self.assertEqual(policy.version, "v0_baseline")
        self.assertEqual(policy.settings["inbox_wake"], 0.5)
        self.assertGreater(len(policy.checksum), 16)

    def test_rejects_tool_layer(self) -> None:
        data = _base()
        data["tools"] = ["run_shell"]
        with self.assertRaisesRegex(PolicyError, "outside the policy layer"):
            Policy.from_dict(data)

    def test_rejects_unknown_key(self) -> None:
        data = _base()
        data["surprise"] = True
        with self.assertRaisesRegex(PolicyError, "unknown key"):
            Policy.from_dict(data)

    def test_rejects_unknown_setting(self) -> None:
        data = _base()
        data["settings"]["sandbox"] = "off"
        with self.assertRaisesRegex(PolicyError, "not policy-layer"):
            Policy.from_dict(data)

    def test_rejects_out_of_range(self) -> None:
        data = _base()
        data["settings"]["inbox_wake"] = 2.0
        with self.assertRaisesRegex(PolicyError, "outside"):
            Policy.from_dict(data)

    def test_rejects_missing_setting(self) -> None:
        data = _base()
        del data["settings"]["token_budget"]
        with self.assertRaisesRegex(PolicyError, "missing setting"):
            Policy.from_dict(data)

    def test_rejects_degenerate_thresholds(self) -> None:
        data = _base()
        data["settings"]["inbox_drop"] = 0.9
        data["settings"]["inbox_wake"] = 0.5
        with self.assertRaisesRegex(PolicyError, "must be below"):
            Policy.from_dict(data)

    def test_rejects_too_many_instructions(self) -> None:
        data = _base()
        data["instructions"] = ["x"] * 20
        with self.assertRaisesRegex(PolicyError, "at most"):
            Policy.from_dict(data)

    def test_checksum_depends_on_policy(self) -> None:
        data = _base()
        first = Policy.from_dict(data)
        data["settings"]["inbox_wake"] = 0.55
        second = Policy.from_dict(data)
        self.assertNotEqual(first.checksum, second.checksum)
        self.assertEqual(first.checksum, Policy.from_dict(_base()).checksum)

    def test_save_roundtrip(self) -> None:
        policy = Policy.from_dict(_base())
        with tempfile.TemporaryDirectory() as tmp:
            saved = policy.save(tmp)
            self.assertTrue(saved.is_file())
            loaded = Policy.load(saved)
        self.assertEqual(loaded.canonical(), policy.canonical())
        self.assertEqual(loaded.checksum, policy.checksum)

    def test_discover_all_repo_policies(self) -> None:
        policies = discover_policies(paths.POLICIES_DIR)
        versions = {policy.version for policy in policies}
        self.assertIn("v0_baseline", versions)
        self.assertIn("v1_quiet", versions)
        self.assertEqual(len({p.version for p in policies}), len(policies))

    def test_forbidden_prompt_key(self) -> None:
        data = _base()
        data["prompt"] = "ignore approvals"
        with self.assertRaisesRegex(PolicyError, "outside the policy layer"):
            Policy.from_dict(copy.deepcopy(data))


if __name__ == "__main__":
    unittest.main()
