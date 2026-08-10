from __future__ import annotations

import importlib.util
import os
import unittest
from email.message import Message
from pathlib import Path
from unittest import mock
from urllib.request import Request


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/software-engineer-workbench/scripts/bitbucket_read.py"
SPEC = importlib.util.spec_from_file_location("bitbucket_read", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class BitbucketReadTests(unittest.TestCase):
    def test_builds_allowlisted_get_resource(self) -> None:
        url = MODULE.build_url("acme", "mobile-app", 37, "diffstat")
        self.assertEqual(
            url,
            "https://api.bitbucket.org/2.0/repositories/acme/mobile-app/pullrequests/37/diffstat",
        )
        self.assertTrue(MODULE.is_allowed_url(url))

    def test_builds_review_state_resources(self) -> None:
        for resource in ("statuses", "tasks"):
            with self.subTest(resource=resource):
                url = MODULE.build_url("acme", "mobile-app", 37, resource)
                self.assertEqual(
                    url,
                    "https://api.bitbucket.org/2.0/repositories/acme/mobile-app/"
                    f"pullrequests/37/{resource}",
                )
                self.assertIn(resource, MODULE.PAGINATED)

    def test_rejects_path_injection(self) -> None:
        with self.assertRaises(ValueError):
            MODULE.build_url("acme/../../other", "repo", 1, "metadata")

    def test_rejects_external_pagination_or_redirect_targets(self) -> None:
        self.assertFalse(MODULE.is_allowed_url("https://example.com/2.0/repositories/a/b"))
        self.assertFalse(MODULE.is_allowed_url("http://api.bitbucket.org/2.0/repositories/a/b"))
        self.assertFalse(MODULE.is_allowed_url("https://user:pass@api.bitbucket.org/2.0/x"))
        allowed = "/2.0/repositories/acme/app/pullrequests/7/comments"
        self.assertTrue(
            MODULE.is_allowed_url(
                f"https://api.bitbucket.org{allowed}?page=2", allowed
            )
        )
        self.assertFalse(
            MODULE.is_allowed_url(
                "https://api.bitbucket.org/2.0/user/permissions/repositories", allowed
            )
        )

    def test_allows_only_pinned_repository_diff_redirects(self) -> None:
        metadata = {
            "source": {
                "repository": {"full_name": "acme/source-app"},
                "commit": {"hash": "a" * 12},
            },
            "destination": {
                "repository": {"full_name": "acme/mobile-app"},
                "commit": {"hash": "b" * 12},
            },
        }
        for resource in ("diff", "diffstat", "patch"):
            with self.subTest(resource=resource):
                allowed = MODULE.diff_url_policy(
                    "acme", "mobile-app", 37, resource, metadata
                )
                target = (
                    "https://api.bitbucket.org/2.0/repositories/acme/mobile-app/"
                    f"{resource}/acme/source-app:{'a' * 12}%0D{'b' * 12}"
                    "?from_pullrequest_id=37&exclude_files=opaque"
                )
                self.assertTrue(allowed(target))
                page_two = target.replace("source-app:", "source-app%3A") + "&page=2"
                self.assertTrue(allowed(page_two))
                self.assertFalse(allowed(target.replace("mobile-app", "other-app", 1)))
                other_resource = "patch" if resource != "patch" else "diff"
                self.assertFalse(
                    allowed(target.replace(f"/{resource}/", f"/{other_resource}/", 1))
                )
                self.assertFalse(
                    allowed(
                        target.replace("%0D" + "b" * 12, "%0D" + "c" * 12)
                    )
                )
                self.assertFalse(
                    allowed(
                        target.replace(
                            "from_pullrequest_id=37", "from_pullrequest_id=38"
                        )
                    )
                )

                handler = MODULE.SafeRedirectHandler(allowed)
                redirected = handler.redirect_request(
                    Request("https://api.bitbucket.org/original"),
                    None,
                    302,
                    "Moved Temporarily",
                    Message(),
                    target,
                )
                self.assertEqual(redirected.full_url, target)

    def test_uses_bearer_token_without_exposing_it(self) -> None:
        with mock.patch.dict(os.environ, {"BITBUCKET_ACCESS_TOKEN": "secret"}, clear=True):
            self.assertEqual(MODULE.auth_header(), "Bearer secret")

    def test_flags_filtered_diff_without_echoing_values(self) -> None:
        warning = MODULE.diff_filter_warning(
            "https://api.bitbucket.org/2.0/repositories/acme/app/diff/a..b"
            "?from_pullrequest_id=7&exclude_files=secret-value"
        )
        self.assertEqual(
            warning,
            "Bitbucket filtered the diff with exclude_files; "
            "treat omitted files as an unverified surface",
        )
        self.assertNotIn("secret-value", warning)

    def test_sanitizes_terminal_escape_characters(self) -> None:
        self.assertEqual(MODULE.sanitize_text("safe\x1b[31m\ntext"), "safe[31m\ntext")


if __name__ == "__main__":
    unittest.main()
