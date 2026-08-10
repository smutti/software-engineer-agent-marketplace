#!/usr/bin/env python3
"""Read allowlisted Bitbucket Cloud pull-request resources."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any


API_ORIGIN = "https://api.bitbucket.org"
API_PREFIX = "/2.0/"
IDENTIFIER = re.compile(r"^[A-Za-z0-9._-]+$")
COMMIT_HASH = re.compile(r"^[0-9A-Fa-f]{7,64}$")
RESOURCES = {
    "metadata": "",
    "comments": "/comments",
    "activity": "/activity",
    "statuses": "/statuses",
    "tasks": "/tasks",
    "diffstat": "/diffstat",
    "diff": "/diff",
    "patch": "/patch",
}
PAGINATED = {"comments", "activity", "statuses", "tasks", "diffstat"}
TEXT_RESOURCES = {"diff", "patch"}
DIFF_RESOURCES = {"diff", "diffstat", "patch"}
UrlPolicy = Callable[[str], bool]


def validate_identifier(label: str, value: str) -> str:
    if not IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid {label}: use letters, digits, dot, underscore, or hyphen")
    return value


def build_url(workspace: str, repository: str, pr_id: int, resource: str) -> str:
    workspace = validate_identifier("workspace", workspace)
    repository = validate_identifier("repository", repository)
    if pr_id <= 0:
        raise ValueError("pull-request ID must be positive")
    suffix = RESOURCES[resource]
    return (
        f"{API_ORIGIN}{API_PREFIX}repositories/{workspace}/{repository}"
        f"/pullrequests/{pr_id}{suffix}"
    )


def is_allowed_url(url: str, expected_path: str | None = None) -> bool:
    parsed = urllib.parse.urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.netloc == "api.bitbucket.org"
        and parsed.path.startswith(API_PREFIX)
        and (expected_path is None or parsed.path == expected_path)
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
    )


def pull_request_revisions(
    value: Any, workspace: str, repository: str
) -> tuple[str, str, str]:
    try:
        source_repository = value["source"]["repository"]["full_name"]
        source_hash = value["source"]["commit"]["hash"]
        destination_repository = value["destination"]["repository"]["full_name"]
        destination_hash = value["destination"]["commit"]["hash"]
    except (KeyError, TypeError) as exc:
        raise RuntimeError("Bitbucket metadata omitted pull-request revisions") from exc

    if not all(
        isinstance(item, str)
        for item in (
            source_repository,
            source_hash,
            destination_repository,
            destination_hash,
        )
    ):
        raise RuntimeError("Bitbucket returned invalid pull-request revisions")
    source_parts = source_repository.split("/")
    if len(source_parts) != 2:
        raise RuntimeError("Bitbucket returned an invalid source repository")
    validate_identifier("source workspace", source_parts[0])
    validate_identifier("source repository", source_parts[1])
    if destination_repository != f"{workspace}/{repository}":
        raise RuntimeError("Bitbucket pull request targets a different repository")
    if not COMMIT_HASH.fullmatch(source_hash) or not COMMIT_HASH.fullmatch(destination_hash):
        raise RuntimeError("Bitbucket returned an invalid commit hash")
    return source_repository, source_hash, destination_hash


def diff_url_policy(
    workspace: str,
    repository: str,
    pr_id: int,
    resource: str,
    metadata: Any,
) -> UrlPolicy:
    if resource not in DIFF_RESOURCES:
        raise ValueError(f"unsupported diff resource: {resource}")
    source_repository, source_hash, destination_hash = pull_request_revisions(
        metadata, workspace, repository
    )
    prefix = f"{API_PREFIX}repositories/{workspace}/{repository}/{resource}/"
    pinned_specs = {
        f"{source_repository}:{source_hash}\r{destination_hash}",
        f"{source_repository}:{source_hash}..{destination_hash}",
        f"{source_hash}..{destination_hash}",
    }
    source_only = f"{source_repository}:{source_hash}"

    def allowed(url: str) -> bool:
        if not is_allowed_url(url):
            return False
        parsed = urllib.parse.urlsplit(url)
        if not parsed.path.startswith(prefix):
            return False
        spec = urllib.parse.unquote(parsed.path[len(prefix) :])
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        pr_values = query.get("from_pullrequest_id")
        if pr_values is not None and pr_values != [str(pr_id)]:
            return False
        return spec in pinned_specs or (
            spec == source_only and pr_values == [str(pr_id)]
        )

    return allowed


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    max_repeats = 2
    max_redirections = 3

    def __init__(self, allowed_url: UrlPolicy):
        super().__init__()
        self.allowed_url = allowed_url

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not self.allowed_url(newurl):
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                "blocked redirect outside Bitbucket API",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def auth_header() -> str:
    access_token = os.environ.get("BITBUCKET_ACCESS_TOKEN")
    if access_token:
        return f"Bearer {access_token}"
    email = os.environ.get("BITBUCKET_EMAIL")
    api_token = os.environ.get("BITBUCKET_API_TOKEN")
    if not email or not api_token:
        raise RuntimeError(
            "set BITBUCKET_ACCESS_TOKEN or both BITBUCKET_EMAIL and BITBUCKET_API_TOKEN"
        )
    encoded = base64.b64encode(f"{email}:{api_token}".encode()).decode()
    return f"Basic {encoded}"


def fetch(
    opener: urllib.request.OpenerDirector,
    url: str,
    authorization: str,
    max_bytes: int,
    allowed_url: UrlPolicy,
    accept: str = "application/json",
) -> tuple[bytes, str, str]:
    if not allowed_url(url):
        raise ValueError("blocked URL outside Bitbucket API")
    request = urllib.request.Request(
        url,
        method="GET",
        headers={"Accept": accept, "Authorization": authorization},
    )
    with opener.open(request, timeout=30) as response:
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise RuntimeError(f"response exceeded {max_bytes} bytes")
        content_type = response.headers.get_content_type()
        return body, content_type, response.geturl()


def sanitize_text(value: str) -> str:
    return "".join(char for char in value if char in "\n\t" or ord(char) >= 32)


def diff_filter_warning(url: str) -> str | None:
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    filters = sorted({"exclude_files", "path"} & query.keys())
    if not filters:
        return None
    return (
        "Bitbucket filtered the diff with "
        f"{', '.join(filters)}; treat omitted files as an unverified surface"
    )


def fetch_resource(
    workspace: str,
    repository: str,
    pr_id: int,
    resource: str,
    max_bytes: int,
    max_pages: int,
) -> Any:
    url = build_url(workspace, repository, pr_id, resource)
    expected_path = urllib.parse.urlsplit(url).path
    authorization = auth_header()
    allowed_url: UrlPolicy = lambda candidate: is_allowed_url(
        candidate, expected_path
    )

    if resource in DIFF_RESOURCES:
        metadata_url = build_url(workspace, repository, pr_id, "metadata")
        metadata_path = urllib.parse.urlsplit(metadata_url).path
        metadata_policy: UrlPolicy = lambda candidate: is_allowed_url(
            candidate, metadata_path
        )
        metadata_opener = urllib.request.build_opener(
            SafeRedirectHandler(metadata_policy)
        )
        metadata_body, _, _ = fetch(
            metadata_opener,
            metadata_url,
            authorization,
            max_bytes,
            metadata_policy,
        )
        metadata = json.loads(metadata_body)
        repository_diff_policy = diff_url_policy(
            workspace, repository, pr_id, resource, metadata
        )
        original_policy = allowed_url

        def combined_policy(candidate: str) -> bool:
            return original_policy(candidate) or repository_diff_policy(candidate)

        allowed_url = combined_policy

    opener = urllib.request.build_opener(SafeRedirectHandler(allowed_url))

    if resource in TEXT_RESOURCES:
        body, _, final_url = fetch(
            opener,
            url,
            authorization,
            max_bytes,
            allowed_url,
            accept="text/plain",
        )
        warning = diff_filter_warning(final_url)
        if warning:
            print(f"WARNING: {warning}", file=sys.stderr)
        return sanitize_text(body.decode("utf-8", errors="replace"))

    pages: list[dict[str, Any]] = []
    for _ in range(max_pages):
        body, _, final_url = fetch(
            opener, url, authorization, max_bytes, allowed_url
        )
        if not pages and resource in DIFF_RESOURCES:
            warning = diff_filter_warning(final_url)
            if warning:
                print(f"WARNING: {warning}", file=sys.stderr)
        value = json.loads(body)
        if not isinstance(value, dict):
            raise RuntimeError("Bitbucket returned a non-object JSON response")
        pages.append(value)
        next_url = value.get("next") if resource in PAGINATED else None
        if not next_url:
            break
        if not isinstance(next_url, str) or not allowed_url(next_url):
            raise RuntimeError("blocked unsafe Bitbucket pagination URL")
        url = next_url
    else:
        raise RuntimeError(f"pagination exceeded {max_pages} pages")

    if len(pages) == 1:
        return pages[0]
    merged = dict(pages[0])
    merged["values"] = [item for page in pages for item in page.get("values", [])]
    merged.pop("next", None)
    merged["pagesFetched"] = len(pages)
    return merged


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--pr-id", required=True, type=int)
    parser.add_argument("--resource", choices=sorted(RESOURCES), default="metadata")
    parser.add_argument("--max-bytes", type=int, default=1_000_000)
    parser.add_argument("--max-pages", type=int, default=10)
    args = parser.parse_args()

    if not 1 <= args.max_bytes <= 5_000_000:
        parser.error("--max-bytes must be between 1 and 5000000")
    if not 1 <= args.max_pages <= 50:
        parser.error("--max-pages must be between 1 and 50")

    try:
        result = fetch_resource(
            args.workspace,
            args.repository,
            args.pr_id,
            args.resource,
            args.max_bytes,
            args.max_pages,
        )
    except (ValueError, RuntimeError, urllib.error.URLError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if isinstance(result, str):
        print(result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
