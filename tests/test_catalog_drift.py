from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CatalogDriftTests(unittest.TestCase):
    def test_check_reports_both_stale_catalogs_and_remediation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "repository"
            shutil.copytree(
                ROOT,
                copy,
                ignore=shutil.ignore_patterns(
                    ".git",
                    "__pycache__",
                    "*.pyc",
                    ".venv",
                    ".env",
                    ".env.*",
                    "dist",
                    ".idea",
                    ".vscode",
                    ".DS_Store",
                ),
            )
            command = [
                sys.executable,
                str(copy / "scripts/render_catalogs.py"),
                "--root",
                str(copy),
                "--check",
            ]
            clean = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertEqual(clean.returncode, 0, clean.stderr)

            for relative in (
                ".agents/plugins/marketplace.json",
                ".claude-plugin/marketplace.json",
            ):
                path = copy / relative
                path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")

            stale = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertEqual(stale.returncode, 1)
            self.assertIn(".agents/plugins/marketplace.json", stale.stderr)
            self.assertIn(".claude-plugin/marketplace.json", stale.stderr)
            self.assertIn("run: python3 scripts/render_catalogs.py", stale.stderr)


if __name__ == "__main__":
    unittest.main()
