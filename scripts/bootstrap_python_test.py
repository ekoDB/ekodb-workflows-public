#!/usr/bin/env python3
"""Bootstrap uses the selected interpreter and rejects a stale venv before pip."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class BootstrapPython(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bootstrap-python-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copyfile(ROOT / "Makefile", self.root / "Makefile")
        (self.root / "requirements-dev.txt").write_text("")

    def bootstrap(self):
        return subprocess.run(
            ["make", "bootstrap", "PYTHON=" + sys.executable],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_fresh_environment_uses_selected_python(self):
        result = self.bootstrap()
        self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run(
            [
                str(self.root / ".venv/bin/python"),
                "-c",
                "import sys; print(sys.version_info[:3])",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), str(sys.version_info[:3]))

    def test_stale_environment_fails_before_install(self):
        python = self.root / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        log = self.root / "calls"
        python.write_text(
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> '" + str(log) + "'\necho '(0, 0, 0)'\n"
        )
        python.chmod(0o755)
        pip = python.with_name("pip")
        pip.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> '" + str(log) + "'\n")
        pip.chmod(0o755)
        result = self.bootstrap()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Existing .venv uses", result.stderr)
        self.assertNotIn("-m pip", log.read_text())


if __name__ == "__main__":
    unittest.main()
