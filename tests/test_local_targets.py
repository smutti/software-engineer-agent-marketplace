from __future__ import annotations

import tempfile
import subprocess
import unittest
from pathlib import Path
from types import ModuleType


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (
    ROOT
    / "plugins/software-engineer-workbench/skills/implement-engineering-ticket"
    / "scripts/validate_local_targets.py"
)
MODULE = ModuleType("validate_local_targets")
MODULE.__file__ = str(SCRIPT)
exec(compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"), MODULE.__dict__)


class LocalTargetValidationTests(unittest.TestCase):
    def test_accepts_existing_and_new_paths_inside_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            existing = root / "src/existing.py"
            existing.write_text("pass\n", encoding="utf-8")
            self.assertEqual(
                MODULE.validate_target(root, "src/existing.py"),
                existing.resolve(),
            )
            self.assertEqual(
                MODULE.validate_target(root, "src/new/nested.py"),
                (root / "src/new/nested.py").resolve(),
            )

    def test_rejects_absolute_dot_segment_and_glob_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for value in (
                "/tmp/outside",
                "../outside",
                "src/../outside",
                "src//outside",
                "src/",
                "src/**",
            ):
                with self.subTest(value=value):
                    with self.assertRaises(ValueError):
                        MODULE.validate_target(root, value)

    def test_rejects_symlink_traversal_even_when_target_is_inside(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root.parent / f"{root.name}-outside"
            outside.mkdir()
            try:
                (root / "inside").mkdir()
                (root / "outside-link").symlink_to(outside, target_is_directory=True)
                (root / "inside-link").symlink_to(
                    root / "inside", target_is_directory=True
                )
                for value in ("outside-link/file.txt", "inside-link/file.txt"):
                    with self.subTest(value=value):
                        with self.assertRaisesRegex(
                            ValueError, "traverses a symbolic link or junction"
                        ):
                            MODULE.validate_target(root, value)
            finally:
                outside.rmdir()

    def test_staging_mode_rejects_directory_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src/owned.py").write_text("pass\n", encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "staging target must be a concrete file path"
            ):
                MODULE.validate_target(root, "src", reject_directory=True)
            self.assertEqual(
                MODULE.validate_target(
                    root, "src/owned.py", reject_directory=True
                ),
                (root / "src/owned.py").resolve(),
            )
            self.assertEqual(
                MODULE.validate_target(
                    root, "src/deleted.py", reject_directory=True
                ),
                (root / "src/deleted.py").resolve(),
            )

    def test_staging_target_cannot_expand_to_deleted_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "src").mkdir()
            first = root / "src/first.py"
            second = root / "src/second.py"
            first.write_text("first\n", encoding="utf-8")
            second.write_text("second\n", encoding="utf-8")
            subprocess.run(
                ["git", "-C", str(root), "add", "--", "src/first.py", "src/second.py"],
                check=True,
            )
            first.unlink()
            second.unlink()
            (root / "src").rmdir()
            with self.assertRaisesRegex(
                ValueError, "staging target expands to multiple index paths"
            ):
                MODULE.validate_staging_target(root, "src")
            self.assertEqual(
                MODULE.validate_staging_target(root, "src/first.py"),
                first.resolve(),
            )

    def test_staging_target_rejects_unmerged_index_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            target = root / "owned.txt"
            target.write_text("working tree\n", encoding="utf-8")
            ours = subprocess.run(
                ["git", "-C", str(root), "hash-object", "-w", "--stdin"],
                input=b"ours\n",
                check=True,
                capture_output=True,
            ).stdout.strip().decode()
            theirs = subprocess.run(
                ["git", "-C", str(root), "hash-object", "-w", "--stdin"],
                input=b"theirs\n",
                check=True,
                capture_output=True,
            ).stdout.strip().decode()
            subprocess.run(
                ["git", "-C", str(root), "update-index", "--index-info"],
                input=(
                    f"100644 {ours} 2\towned.txt\n"
                    f"100644 {theirs} 3\towned.txt\n"
                ).encode(),
                check=True,
            )
            with self.assertRaisesRegex(
                ValueError, "staging target has unresolved index entries"
            ):
                MODULE.validate_staging_target(root, "owned.txt")


if __name__ == "__main__":
    unittest.main()
