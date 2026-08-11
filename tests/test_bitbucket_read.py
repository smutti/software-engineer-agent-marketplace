from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest import mock
from urllib.request import Request
from types import ModuleType


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (
    ROOT
    / "plugins/software-engineer-workbench/skills/review-pull-request"
    / "scripts/bitbucket_read.py"
)
MODULE = ModuleType("bitbucket_read")
MODULE.__file__ = str(SCRIPT)
exec(compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"), MODULE.__dict__)

UUID = "{12345678-1234-1234-1234-123456789abc}"
SOURCE_SHA = "a" * 40
DESTINATION_SHA = "b" * 40


def metadata(
    source_sha: str = SOURCE_SHA,
    destination_sha: str = DESTINATION_SHA,
    updated_on: str = "2026-08-11T10:00:00.000000+00:00",
) -> dict:
    return {
        "id": 37,
        "updated_on": updated_on,
        "links": {
            "self": {
                "href": "https://api.bitbucket.org/2.0/repositories/"
                "acme/mobile-app/pullrequests/37"
            }
        },
        "source": {
            "repository": {
                "full_name": "acme/source-app",
                "uuid": "{aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa}",
            },
            "commit": {"hash": source_sha},
        },
        "destination": {
            "repository": {"full_name": "acme/mobile-app", "uuid": UUID},
            "commit": {"hash": destination_sha},
        },
    }


def signature(value: dict | None = None) -> tuple[str, str, str, str, str]:
    return MODULE.pull_request_revisions(
        value or metadata(), "acme", "mobile-app", 37, UUID
    )


def pinned_url(resource: str = "diffstat", page: int | None = None) -> str:
    url = (
        "https://api.bitbucket.org/2.0/repositories/acme/mobile-app/"
        f"{resource}/acme/source-app:{SOURCE_SHA}%0D{DESTINATION_SHA}"
        "?from_pullrequest_id=37&topic=true"
    )
    return f"{url}&page={page}" if page is not None else url


class BitbucketReadTests(unittest.TestCase):
    def test_builds_allowlisted_get_resource(self) -> None:
        url = MODULE.build_url("acme", "mobile-app", 37, "diffstat")
        self.assertEqual(
            url,
            "https://api.bitbucket.org/2.0/repositories/acme/mobile-app/"
            "pullrequests/37/diffstat",
        )
        self.assertTrue(MODULE.is_allowed_url(url))

    def test_builds_review_state_resources(self) -> None:
        for resource in ("commits", "statuses", "tasks"):
            with self.subTest(resource=resource):
                url = MODULE.build_url("acme", "mobile-app", 37, resource)
                self.assertIn(resource, url)
                self.assertIn(resource, MODULE.PAGINATED)

    def test_commit_collection_must_include_the_observed_head(self) -> None:
        MODULE.validate_commit_collection(
            {"values": [{"hash": SOURCE_SHA}]}, SOURCE_SHA
        )
        with self.assertRaisesRegex(RuntimeError, "omitted the observed head"):
            MODULE.validate_commit_collection(
                {"values": [{"hash": "c" * 40}]}, SOURCE_SHA
            )
        with self.assertRaisesRegex(RuntimeError, "invalid hash"):
            MODULE.validate_commit_collection(
                {"values": [{"hash": "a" * 12}]}, SOURCE_SHA
            )

    def test_commit_resource_is_paginated_and_revision_checked(self) -> None:
        first = MODULE.build_url("acme", "mobile-app", 37, "commits")
        second = first + "?page=2&pagelen=1"
        responses = [
            (
                (
                    '{"size":2,"values":[{"hash":"'
                    + "c" * 40
                    + '"}],"next":"'
                    + second
                    + '"}'
                ).encode(),
                "application/json",
                first,
            ),
            (
                ('{"size":2,"values":[{"hash":"' + SOURCE_SHA + '"}]}').encode(),
                "application/json",
                second,
            ),
        ]
        with (
            mock.patch.object(MODULE, "auth_header", return_value="Bearer secret"),
            mock.patch.object(
                MODULE,
                "fetch_metadata",
                side_effect=[(metadata(), signature()), (metadata(), signature())],
            ),
            mock.patch.object(
                MODULE, "fetch", autospec=True, side_effect=responses
            ),
        ):
            result = MODULE.fetch_resource(
                "acme", "mobile-app", 37, "commits", 100_000, 10, UUID
            )
        self.assertEqual(result["pagesFetched"], 2)
        self.assertEqual(result["values"][-1]["hash"], SOURCE_SHA)

    def test_rejects_path_injection_and_dot_segments(self) -> None:
        for workspace, repository in (
            ("acme/../../other", "repo"),
            (".", "repo"),
            ("..", "repo"),
            ("acme", "."),
            ("acme", ".."),
        ):
            with self.subTest(workspace=workspace, repository=repository):
                with self.assertRaises(ValueError):
                    MODULE.build_url(workspace, repository, 1, "metadata")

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
        policy = MODULE.api_pagination_policy(allowed)
        self.assertTrue(policy(f"https://api.bitbucket.org{allowed}?page=2&pagelen=10"))
        self.assertFalse(policy(f"https://api.bitbucket.org{allowed}?page=2&fields=-values"))

    def test_allows_only_pinned_repository_diff_redirects(self) -> None:
        for resource in ("diff", "diffstat", "patch"):
            with self.subTest(resource=resource):
                allowed = MODULE.diff_url_policy(
                    "acme", "mobile-app", 37, resource, metadata(), UUID
                )
                target = pinned_url(resource)
                self.assertTrue(allowed(target))
                self.assertTrue(allowed(pinned_url(resource, page=2)))
                self.assertFalse(allowed(target.replace("mobile-app", "other-app", 1)))
                self.assertFalse(allowed(target.replace("topic=true", "topic=false")))
                self.assertFalse(allowed(target + "&unexpected=true"))
                self.assertFalse(
                    allowed(target.replace(DESTINATION_SHA, "c" * 40))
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

    def test_source_only_redirect_requires_documented_topic(self) -> None:
        allowed = MODULE.diff_url_policy(
            "acme", "mobile-app", 37, "diffstat", metadata(), UUID
        )
        source_only = (
            "https://api.bitbucket.org/2.0/repositories/acme/mobile-app/"
            f"diffstat/acme/source-app:{SOURCE_SHA}?from_pullrequest_id=37"
        )
        self.assertFalse(allowed(source_only))
        self.assertTrue(allowed(source_only + "&topic=true"))

    def test_rejects_short_hashes_and_uuid_mismatch(self) -> None:
        with self.assertRaises(RuntimeError):
            signature(metadata(source_sha="a" * 12))
        with self.assertRaises(RuntimeError):
            MODULE.pull_request_revisions(
                metadata(),
                "acme",
                "mobile-app",
                37,
                "{87654321-4321-4321-4321-cba987654321}",
            )
        with self.assertRaisesRegex(RuntimeError, "updated_on timestamp"):
            signature(metadata(updated_on="not-a-timestamp"))

    def test_diff_endpoint_must_redirect_to_pinned_resource(self) -> None:
        original = MODULE.build_url("acme", "mobile-app", 37, "diffstat")
        with (
            mock.patch.object(MODULE, "auth_header", return_value="Bearer secret"),
            mock.patch.object(
                MODULE,
                "fetch_metadata",
                side_effect=[(metadata(), signature()), (metadata(), signature())],
            ),
            mock.patch.object(
                MODULE,
                "fetch",
                autospec=True,
                return_value=(b'{"size":0,"values":[]}', "application/json", original),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "not revision-pinned"):
                MODULE.fetch_resource(
                    "acme", "mobile-app", 37, "diffstat", 100_000, 10, UUID
                )

    def test_pinned_diffstat_paginates_without_query_drift(self) -> None:
        first = pinned_url()
        second = pinned_url(page=2)
        responses = [
            (
                ('{"size":2,"values":[{"path":"a"}],"next":"' + second + '"}').encode(),
                "application/json",
                first,
            ),
            (b'{"size":2,"values":[{"path":"b"}]}', "application/json", second),
        ]
        with (
            mock.patch.object(MODULE, "auth_header", return_value="Bearer secret"),
            mock.patch.object(
                MODULE,
                "fetch_metadata",
                side_effect=[(metadata(), signature()), (metadata(), signature())],
            ),
            mock.patch.object(
                MODULE, "fetch", autospec=True, side_effect=responses
            ),
        ):
            result = MODULE.fetch_resource(
                "acme", "mobile-app", 37, "diffstat", 100_000, 10, UUID
            )
        self.assertEqual([item["path"] for item in result["values"]], ["a", "b"])
        self.assertEqual(result["pagesFetched"], 2)

    def test_pagination_rejects_bounce_back_and_query_drift(self) -> None:
        for next_url in (
            MODULE.build_url("acme", "mobile-app", 37, "diffstat"),
            pinned_url(page=2) + "&path=src",
        ):
            with self.subTest(next_url=next_url):
                body = ('{"size":2,"values":[{}],"next":"' + next_url + '"}').encode()
                with (
                    mock.patch.object(
                        MODULE, "auth_header", return_value="Bearer secret"
                    ),
                    mock.patch.object(
                        MODULE,
                        "fetch_metadata",
                        return_value=(metadata(), signature()),
                    ),
                    mock.patch.object(
                        MODULE,
                        "fetch",
                        autospec=True,
                        return_value=(body, "application/json", pinned_url()),
                    ),
                ):
                    with self.assertRaisesRegex(RuntimeError, "pagination URL"):
                        MODULE.fetch_resource(
                            "acme",
                            "mobile-app",
                            37,
                            "diffstat",
                            100_000,
                            10,
                            UUID,
                        )

    def test_detects_revision_change_during_fetch(self) -> None:
        changed = metadata(source_sha="c" * 40, updated_on="2026-08-11T10:01:00Z")
        with (
            mock.patch.object(MODULE, "auth_header", return_value="Bearer secret"),
            mock.patch.object(
                MODULE,
                "fetch_metadata",
                side_effect=[
                    (metadata(), signature()),
                    (changed, signature(changed)),
                ],
            ),
            mock.patch.object(
                MODULE,
                "fetch",
                autospec=True,
                return_value=(
                    b'{"values":[]}',
                    "application/json",
                    pinned_url(),
                ),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "changed during fetch"):
                MODULE.fetch_resource(
                    "acme", "mobile-app", 37, "diffstat", 100_000, 10, UUID
                )

    def test_stable_snapshot_rechecks_mutable_review_surfaces(self) -> None:
        stable_values = {
            "commits": {"values": [{"hash": SOURCE_SHA}]},
            "comments": {"values": [{"id": 1}]},
            "activity": {"values": [{"id": 2}]},
            "statuses": {"values": [{"key": "test"}]},
            "tasks": {"values": [{"id": 3}]},
            "diffstat": {"values": [{"new": {"path": "src/a.py"}}]},
            "diff": "diff body",
        }
        responses = [metadata()]
        responses.extend(stable_values[item] for item in MODULE.SNAPSHOT_RESOURCES)
        responses.extend(stable_values[item] for item in MODULE.STABILITY_RESOURCES)
        responses.append(metadata())
        with mock.patch.object(MODULE, "fetch_resource", side_effect=responses):
            result = MODULE.fetch_stable_snapshot(
                "acme", "mobile-app", 37, 100_000, 10, UUID
            )
        self.assertEqual(
            result["stabilityRecheck"], list(MODULE.STABILITY_RESOURCES)
        )

        changed = list(responses)
        recheck_start = 1 + len(MODULE.SNAPSHOT_RESOURCES)
        changed[recheck_start + MODULE.STABILITY_RESOURCES.index("comments")] = {
            "values": [{"id": 99}]
        }
        with mock.patch.object(MODULE, "fetch_resource", side_effect=changed):
            with self.assertRaisesRegex(RuntimeError, "comments changed"):
                MODULE.fetch_stable_snapshot(
                    "acme", "mobile-app", 37, 100_000, 10, UUID
                )

    def test_size_is_optional_but_must_match_when_present(self) -> None:
        self.assertEqual(MODULE.merge_pages([{"values": []}])["values"], [])
        with self.assertRaisesRegex(RuntimeError, "pagination incomplete"):
            MODULE.merge_pages([{"size": 2, "values": [{}]}])

    def test_duplicate_provider_json_fields_are_rejected(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "duplicate JSON field: size"):
            MODULE.read_json_object(b'{"size":1,"size":2,"values":[]}')

    def test_uses_bearer_token_without_exposing_it(self) -> None:
        with mock.patch.dict(os.environ, {"BITBUCKET_ACCESS_TOKEN": "secret"}, clear=True):
            self.assertEqual(MODULE.auth_header(), "Bearer secret")

    def test_flags_filtered_diff_without_echoing_values(self) -> None:
        warning = MODULE.diff_filter_warning(
            pinned_url("diff") + "&exclude_files=secret-value"
        )
        self.assertEqual(
            warning,
            "Bitbucket filtered the diff with exclude_files; "
            "treat omitted files as an unverified surface",
        )
        self.assertNotIn("secret-value", warning)

    def test_sanitizes_terminal_and_bidirectional_controls(self) -> None:
        unsafe = "safe\x1b[31m\u202eabc\ntext"
        self.assertEqual(MODULE.sanitize_text(unsafe), "safe[31mabc\ntext")
        value, changed = MODULE.sanitize_value({"body": unsafe})
        self.assertTrue(changed)
        self.assertEqual(value["body"], "safe[31mabc\ntext")

    def test_reader_runs_from_an_installed_path_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plugin install ") as tmp:
            installed = Path(tmp) / "Software Workbench" / "bitbucket_read.py"
            installed.parent.mkdir(parents=True)
            shutil.copy2(SCRIPT, installed)
            result = subprocess.run(
                ["python3", str(installed), "--help"],
                check=False,
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 0)
        self.assertIn("--repository-uuid", result.stdout)


if __name__ == "__main__":
    unittest.main()
