from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate import NAME, SEMVER, parse_frontmatter, resolve_inside, validate_repository  # noqa: E402


class ValidationTests(unittest.TestCase):
    def test_repository_is_valid(self) -> None:
        self.assertEqual(validate_repository(ROOT), [])

    def test_identity_patterns(self) -> None:
        self.assertIsNotNone(NAME.fullmatch("example-capability"))
        self.assertIsNone(NAME.fullmatch("Example Capability"))
        self.assertIsNotNone(SEMVER.fullmatch("1.2.3"))
        self.assertIsNone(SEMVER.fullmatch("1.2"))

    def test_paths_cannot_escape_repository(self) -> None:
        self.assertIsNone(resolve_inside(ROOT, "../outside"))
        self.assertEqual(resolve_inside(ROOT, "plugins").name, "plugins")

    def test_skill_frontmatter(self) -> None:
        skill = ROOT / "plugins/example-capability/skills/example-workflow/SKILL.md"
        metadata = parse_frontmatter(skill)
        self.assertEqual(metadata["name"], "example-workflow")
        self.assertTrue(metadata["description"])


if __name__ == "__main__":
    unittest.main()
