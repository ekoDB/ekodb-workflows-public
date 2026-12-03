#!/usr/bin/env python3
"""Default setup comes from the action bundle; explicit compatibility wins."""

import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


class SharedPython(unittest.TestCase):
    def test_action_uses_its_bundled_baseline(self):
        action_path = ROOT / ".github/actions/setup-python"
        action = yaml.safe_load((action_path / "action.yml").read_text())
        self.assertEqual(action["inputs"]["python-version"]["default"], "")
        step = action["runs"]["steps"][0]
        self.assertEqual(step["uses"], "actions/setup-python@v7")
        self.assertEqual(step["with"]["python-version"], "${{ inputs.python-version }}")
        version_file = step["with"]["python-version-file"]
        self.assertEqual(
            version_file, "${{ github.action_path }}/../../../.python-version"
        )
        bundled = (action_path / version_file.split("}}/", 1)[1]).resolve()
        self.assertEqual(bundled, ROOT / ".python-version")
        self.assertRegex(bundled.read_text(), r"^3\.\d+\.\d+\n$")
        for output in ("python-version", "python-path"):
            self.assertEqual(
                action["outputs"][output]["value"],
                "${{ steps.python.outputs." + output + " }}",
            )
        self.assertEqual(step["id"], "python")
        # A consumer file cannot enter the default resolution path: the
        # supplied file is an absolute action-bundle path, not workspace-relative.
        self.assertNotIn("github.workspace", version_file)

    def test_own_ci_exercises_the_composite_without_an_override(self):
        doc = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
        steps = doc["jobs"]["ci"]["steps"]
        setup = [s for s in steps if "setup-python" in s.get("uses", "")]
        self.assertEqual(len(setup), 1)
        self.assertEqual(setup[0]["uses"], "./.github/actions/setup-python")
        self.assertFalse(setup[0].get("with", {}).get("python-version"))
        pins = (ROOT / "requirements-dev.txt").read_text()
        self.assertIsNotNone(re.search(r"^PyYAML==6\.0\.4$", pins, re.MULTILINE))


if __name__ == "__main__":
    unittest.main()
