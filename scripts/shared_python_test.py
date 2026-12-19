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
        self.assertRegex(step["uses"], r"^actions/setup-python@v\d+$")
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
        self.assertEqual(setup[0]["id"], "python")
        verify = next(
            s for s in steps if s.get("name") == "Verify the shared Python baseline"
        )
        self.assertEqual(
            verify["env"],
            {
                "SETUP_PYTHON_VERSION": "${{ steps.python.outputs.python-version }}",
                "SETUP_PYTHON_PATH": "${{ steps.python.outputs.python-path }}",
            },
        )
        self.assertIn("$(cat .python-version)", verify["run"])
        self.assertIn("platform.python_version()", verify["run"])
        pins = (ROOT / "requirements-dev.txt").read_text()
        self.assertIsNotNone(re.search(r"^PyYAML==6\.0\.4$", pins, re.MULTILINE))

    def test_action_refs_are_consistent(self):
        refs = {}
        for path in (ROOT / ".github").rglob("*.yml"):
            for action, ref in re.findall(
                r"\buses:\s+(actions/(?:checkout|setup-[\w-]+|(?:upload|download)-artifact))@(\S+)",
                path.read_text(),
            ):
                refs.setdefault(action, set()).add(ref)
        for action, versions in refs.items():
            self.assertEqual(len(versions), 1, f"{action} has mixed pins: {versions}")


if __name__ == "__main__":
    unittest.main()
