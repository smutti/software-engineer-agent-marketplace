#!/usr/bin/env python3
"""Read identity-pinned Bitbucket Cloud pull-request resources."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime
from typing import Any


API_ORIGIN = "https://api.bitbucket.org"
API_PREFIX = "/2.0/"
IDENTIFIER = re.compile(r"^[A-Za-z0-9._-]+$")
COMMIT_HASH = re.compile(r"^[0-9A-Fa-f]{40}$")
UUID_VALUE = r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}"
REPOSITORY_UUID = re.compile(rf"^(?:{UUID_VALUE}|\{{{UUID_VALUE}\}})$")
RESOURCES = {
    "metadata": "",
    "comments": "/comments",
    "activity": "/activity",
    "commits": "/commits",
    "statuses": "/statuses",
    "tasks": "/tasks",
    "diffstat": "/diffstat",
    "diff": "/diff",
    "patch": "/patch",
}
PAGINATED = {"comments", "activity", "commits", "statuses", "tasks", "diffstat"}
TEXT_RESOURCES = {"diff", "patch"}
DIFF_RESOURCES = {"diff", "diffstat", "patch"}
SNAPSHOT_RESOURCES = (
    "commits",
    "comments",
    "activity",
    "statuses",
    "tasks",
    "diffstat",
    "diff",
)
STABILITY_RESOURCES = ("commits", "comments", "activity", "statuses", "tasks")
DIFF_QUERY_KEYS = {
    "exclude_files",
    "from_pullrequest_id",
    "page",
    "pagelen",
    "path",
    "topic",
}
UrlPolicy = Callable[[str], bool]
RevisionSignature = tuple[str, str, str, str, str]


def validate_identifier(label: str, value: str) -> str:
    if value in {".", ".."} or not IDENTIFIER.fullmatch(value):
        raise ValueError(
            f"invalid {label}: use letters, digits, dot, underscore, or hyphen"
        )
    return value


def normalize_uuid(value: str) -> str:
    if not REPOSITORY_UUID.fullmatch(value):
        raise ValueError("repository UUID must be a canonical UUID")
    return value.strip("{}").lower()


def is_timestamp(value: str) -> bool:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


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
    value: Any,
    workspace: str,
    repository: str,
    pr_id: int,
    expected_repository_uuid: str | None,
) -> RevisionSignature:
    try:
        returned_pr_id = value["id"]
        self_url = value["links"]["self"]["href"]
        updated_on = value["updated_on"]
        source_repository = value["source"]["repository"]["full_name"]
        source_hash = value["source"]["commit"]["hash"]
        destination = value["destination"]["repository"]
        destination_repository = destination["full_name"]
        destination_uuid = destination["uuid"]
        destination_hash = value["destination"]["commit"]["hash"]
    except (KeyError, TypeError) as exc:
        raise RuntimeError(
            "Bitbucket metadata omitted pull-request identity or revisions"
        ) from exc

    string_values = (
        self_url,
        updated_on,
        source_repository,
        source_hash,
        destination_repository,
        destination_uuid,
        destination_hash,
    )
    if returned_pr_id != pr_id or not all(
        isinstance(item, str) and item for item in string_values
    ):
        raise RuntimeError("Bitbucket returned an invalid pull-request identity")
    if not is_timestamp(updated_on):
        raise RuntimeError("Bitbucket returned an invalid updated_on timestamp")

    metadata_path = urllib.parse.urlsplit(
        build_url(workspace, repository, pr_id, "metadata")
    ).path
    if not is_allowed_url(self_url, metadata_path):
        raise RuntimeError("Bitbucket returned a different pull-request URL")

    source_parts = source_repository.split("/")
    if len(source_parts) != 2:
        raise RuntimeError("Bitbucket returned an invalid source repository")
    validate_identifier("source workspace", source_parts[0])
    validate_identifier("source repository", source_parts[1])
    if destination_repository != f"{workspace}/{repository}":
        raise RuntimeError("Bitbucket pull request targets a different repository")
    if not COMMIT_HASH.fullmatch(source_hash) or not COMMIT_HASH.fullmatch(destination_hash):
        raise RuntimeError("Bitbucket returned an invalid commit hash")

    try:
        normalized_uuid = normalize_uuid(destination_uuid)
    except ValueError as exc:
        raise RuntimeError("Bitbucket returned an invalid repository UUID") from exc
    if expected_repository_uuid is not None:
        try:
            expected = normalize_uuid(expected_repository_uuid)
        except ValueError as exc:
            raise ValueError("invalid expected repository UUID") from exc
        if normalized_uuid != expected:
            raise RuntimeError("Bitbucket repository UUID changed")

    return (
        source_repository,
        source_hash.lower(),
        destination_hash.lower(),
        normalized_uuid,
        updated_on,
    )


def validate_page_number(query: dict[str, list[str]], key: str) -> bool:
    values = query.get(key)
    return values is None or (
        len(values) == 1 and values[0].isdigit() and int(values[0]) > 0
    )


def diff_url_policy(
    workspace: str,
    repository: str,
    pr_id: int,
    resource: str,
    metadata: Any,
    expected_repository_uuid: str,
) -> UrlPolicy:
    if resource not in DIFF_RESOURCES:
        raise ValueError(f"unsupported diff resource: {resource}")
    source_repository, source_hash, destination_hash, _, _ = pull_request_revisions(
        metadata,
        workspace,
        repository,
        pr_id,
        expected_repository_uuid,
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
        if set(query) - DIFF_QUERY_KEYS:
            return False
        if not validate_page_number(query, "page") or not validate_page_number(
            query, "pagelen"
        ):
            return False
        pr_values = query.get("from_pullrequest_id")
        if pr_values is not None and pr_values != [str(pr_id)]:
            return False
        topic_values = query.get("topic")
        if topic_values is not None and topic_values != ["true"]:
            return False
        return spec in pinned_specs or (
            spec == source_only
            and pr_values == [str(pr_id)]
            and topic_values == ["true"]
        )

    return allowed


def pinned_pagination_policy(first_url: str, base_policy: UrlPolicy) -> UrlPolicy:
    first = urllib.parse.urlsplit(first_url)
    first_query = urllib.parse.parse_qs(first.query, keep_blank_values=True)
    first_scope = {key: value for key, value in first_query.items() if key != "page"}

    def allowed(url: str) -> bool:
        if not base_policy(url):
            return False
        parsed = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        scope = {key: value for key, value in query.items() if key != "page"}
        return parsed.path == first.path and scope == first_scope

    return allowed


def api_pagination_policy(expected_path: str) -> UrlPolicy:
    def allowed(url: str) -> bool:
        if not is_allowed_url(url, expected_path):
            return False
        query = urllib.parse.parse_qs(
            urllib.parse.urlsplit(url).query,
            keep_blank_values=True,
        )
        return (
            not set(query) - {"page", "pagelen"}
            and validate_page_number(query, "page")
            and validate_page_number(query, "pagelen")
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
    return "".join(
        char
        for char in value
        if char in "\n\t" or unicodedata.category(char) not in {"Cc", "Cf"}
    )


def sanitize_value(value: Any) -> tuple[Any, bool]:
    if isinstance(value, str):
        sanitized = sanitize_text(value)
        return sanitized, sanitized != value
    if isinstance(value, list):
        changed = False
        items = []
        for item in value:
            sanitized, item_changed = sanitize_value(item)
            items.append(sanitized)
            changed = changed or item_changed
        return items, changed
    if isinstance(value, dict):
        changed = False
        result = {}
        for key, item in value.items():
            sanitized, item_changed = sanitize_value(item)
            result[key] = sanitized
            changed = changed or item_changed
        return result, changed
    return value, False


def diff_filter_warning(url: str) -> str | None:
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    filters = sorted({"exclude_files", "path"} & query.keys())
    if not filters:
        return None
    return (
        "Bitbucket filtered the diff with "
        f"{', '.join(filters)}; treat omitted files as an unverified surface"
    )


def read_json_object(body: bytes) -> dict[str, Any]:
    def reject_duplicates(pairs):  # type: ignore[no-untyped-def]
        result = {}
        for key, item in pairs:
            if key in result:
                raise RuntimeError(f"Bitbucket returned duplicate JSON field: {key}")
            result[key] = item
        return result

    value = json.loads(body, object_pairs_hook=reject_duplicates)
    if not isinstance(value, dict):
        raise RuntimeError("Bitbucket returned a non-object JSON response")
    return value


def fetch_metadata(
    workspace: str,
    repository: str,
    pr_id: int,
    authorization: str,
    max_bytes: int,
    expected_repository_uuid: str | None,
) -> tuple[dict[str, Any], RevisionSignature]:
    url = build_url(workspace, repository, pr_id, "metadata")
    path = urllib.parse.urlsplit(url).path
    policy: UrlPolicy = lambda candidate: is_allowed_url(candidate, path)
    opener = urllib.request.build_opener(SafeRedirectHandler(policy))
    body, _, final_url = fetch(opener, url, authorization, max_bytes, policy)
    if not policy(final_url):
        raise RuntimeError("Bitbucket metadata resolved outside the expected PR")
    metadata = read_json_object(body)
    signature = pull_request_revisions(
        metadata,
        workspace,
        repository,
        pr_id,
        expected_repository_uuid,
    )
    return metadata, signature


def merge_pages(pages: list[dict[str, Any]]) -> dict[str, Any]:
    first = dict(pages[0])
    values: list[Any] = []
    for page in pages:
        page_values = page.get("values")
        if not isinstance(page_values, list):
            raise RuntimeError("Bitbucket paginated response omitted values")
        values.extend(page_values)
    size = first.get("size")
    if size is not None and (
        isinstance(size, bool) or not isinstance(size, int) or size < 0
    ):
        raise RuntimeError("Bitbucket paginated response returned an invalid size")
    if isinstance(size, int) and len(values) != size:
        raise RuntimeError(
            f"Bitbucket pagination incomplete: expected {size} values, got {len(values)}"
        )
    first["values"] = values
    first.pop("next", None)
    first["pagesFetched"] = len(pages)
    return first


def validate_commit_collection(value: Any, expected_head: str) -> None:
    if not isinstance(value, dict) or not isinstance(value.get("values"), list):
        raise RuntimeError("Bitbucket commit collection omitted values")
    hashes: list[str] = []
    for item in value["values"]:
        commit_hash = item.get("hash") if isinstance(item, dict) else None
        if not isinstance(commit_hash, str) or not COMMIT_HASH.fullmatch(commit_hash):
            raise RuntimeError("Bitbucket commit collection returned an invalid hash")
        hashes.append(commit_hash.lower())
    if len(hashes) != len(set(hashes)):
        raise RuntimeError("Bitbucket commit collection returned duplicate hashes")
    if expected_head.lower() not in hashes:
        raise RuntimeError("Bitbucket commit collection omitted the observed head")


def fetch_resource(
    workspace: str,
    repository: str,
    pr_id: int,
    resource: str,
    max_bytes: int,
    max_pages: int,
    repository_uuid: str | None = None,
) -> Any:
    authorization = auth_header()

    if resource == "metadata":
        metadata, _ = fetch_metadata(
            workspace,
            repository,
            pr_id,
            authorization,
            max_bytes,
            repository_uuid,
        )
        return metadata
    if repository_uuid is None:
        raise ValueError("--repository-uuid is required after the metadata read")

    metadata_before, signature_before = fetch_metadata(
        workspace,
        repository,
        pr_id,
        authorization,
        max_bytes,
        repository_uuid,
    )
    url = build_url(workspace, repository, pr_id, resource)
    original_path = urllib.parse.urlsplit(url).path
    original_policy: UrlPolicy = lambda candidate: is_allowed_url(
        candidate, original_path
    )

    repository_policy: UrlPolicy | None = None
    request_policy = original_policy
    if resource in DIFF_RESOURCES:
        repository_policy = diff_url_policy(
            workspace,
            repository,
            pr_id,
            resource,
            metadata_before,
            repository_uuid,
        )

        def initial_policy(candidate: str) -> bool:
            return original_policy(candidate) or bool(
                repository_policy and repository_policy(candidate)
            )

        request_policy = initial_policy

    opener = urllib.request.build_opener(SafeRedirectHandler(request_policy))
    accept = "text/plain" if resource in TEXT_RESOURCES else "application/json"
    body, content_type, final_url = fetch(
        opener,
        url,
        authorization,
        max_bytes,
        request_policy,
        accept=accept,
    )

    if repository_policy is not None and not repository_policy(final_url):
        raise RuntimeError("Bitbucket diff response was not revision-pinned")

    warning = diff_filter_warning(final_url) if resource in DIFF_RESOURCES else None
    if warning:
        print(f"WARNING: {warning}", file=sys.stderr)

    if resource in TEXT_RESOURCES:
        if content_type not in {
            "text/plain",
            "text/x-diff",
            "text/x-patch",
        }:
            print(
                f"WARNING: unexpected diff content type {content_type}; "
                "treat the body as unverified text",
                file=sys.stderr,
            )
        decoded = body.decode("utf-8", errors="replace")
        if "\ufffd" in decoded:
            print(
                "WARNING: Bitbucket returned invalid UTF-8; treat replaced bytes as unverified",
                file=sys.stderr,
            )
        result = sanitize_text(decoded)
        if result != decoded:
            print(
                "WARNING: control or bidirectional formatting characters were removed",
                file=sys.stderr,
            )
    elif resource in PAGINATED:
        pages = [read_json_object(body)]
        page_policy = (
            pinned_pagination_policy(final_url, repository_policy)
            if repository_policy is not None
            else api_pagination_policy(original_path)
        )
        page_opener = urllib.request.build_opener(SafeRedirectHandler(page_policy))
        next_url = pages[0].get("next")
        while next_url:
            if len(pages) >= max_pages:
                raise RuntimeError(f"pagination exceeded {max_pages} pages")
            if not isinstance(next_url, str) or not page_policy(next_url):
                raise RuntimeError("blocked unsafe Bitbucket pagination URL")
            page_body, _, page_final_url = fetch(
                page_opener,
                next_url,
                authorization,
                max_bytes,
                page_policy,
            )
            if not page_policy(page_final_url):
                raise RuntimeError("Bitbucket pagination left the pinned resource")
            page = read_json_object(page_body)
            pages.append(page)
            next_url = page.get("next")
        result = merge_pages(pages)
    else:
        result = read_json_object(body)

    if resource == "commits":
        validate_commit_collection(result, signature_before[1])

    _, signature_after = fetch_metadata(
        workspace,
        repository,
        pr_id,
        authorization,
        max_bytes,
        repository_uuid,
    )
    if signature_after != signature_before:
        raise RuntimeError("Bitbucket pull-request identity or revisions changed during fetch")
    return result


def fetch_stable_snapshot(
    workspace: str,
    repository: str,
    pr_id: int,
    max_bytes: int,
    max_pages: int,
    repository_uuid: str | None,
) -> dict[str, Any]:
    if repository_uuid is None:
        raise ValueError("--repository-uuid is required for a stable snapshot")
    metadata_before = fetch_resource(
        workspace,
        repository,
        pr_id,
        "metadata",
        max_bytes,
        max_pages,
        repository_uuid,
    )
    resources = {
        resource: fetch_resource(
            workspace,
            repository,
            pr_id,
            resource,
            max_bytes,
            max_pages,
            repository_uuid,
        )
        for resource in SNAPSHOT_RESOURCES
    }
    rechecked = {
        resource: fetch_resource(
            workspace,
            repository,
            pr_id,
            resource,
            max_bytes,
            max_pages,
            repository_uuid,
        )
        for resource in STABILITY_RESOURCES
    }
    for resource, value in rechecked.items():
        if value != resources[resource]:
            raise RuntimeError(
                f"Bitbucket {resource} changed during snapshot collection"
            )
    metadata_after = fetch_resource(
        workspace,
        repository,
        pr_id,
        "metadata",
        max_bytes,
        max_pages,
        repository_uuid,
    )
    before_signature = pull_request_revisions(
        metadata_before, workspace, repository, pr_id, repository_uuid
    )
    after_signature = pull_request_revisions(
        metadata_after, workspace, repository, pr_id, repository_uuid
    )
    if after_signature != before_signature:
        raise RuntimeError("Bitbucket metadata changed during snapshot collection")
    return {
        "metadata": metadata_before,
        "resources": resources,
        "stabilityRecheck": list(STABILITY_RESOURCES),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--repository-uuid")
    parser.add_argument("--pr-id", required=True, type=int)
    parser.add_argument(
        "--resource", choices=sorted((*RESOURCES, "snapshot")), default="metadata"
    )
    parser.add_argument("--max-bytes", type=int, default=1_000_000)
    parser.add_argument("--max-pages", type=int, default=10)
    args = parser.parse_args()

    if not 1 <= args.max_bytes <= 5_000_000:
        parser.error("--max-bytes must be between 1 and 5000000")
    if not 1 <= args.max_pages <= 50:
        parser.error("--max-pages must be between 1 and 50")

    try:
        if args.resource == "snapshot":
            result = fetch_stable_snapshot(
                args.workspace,
                args.repository,
                args.pr_id,
                args.max_bytes,
                args.max_pages,
                args.repository_uuid,
            )
        else:
            result = fetch_resource(
                args.workspace,
                args.repository,
                args.pr_id,
                args.resource,
                args.max_bytes,
                args.max_pages,
                args.repository_uuid,
            )
    except (ValueError, RuntimeError, urllib.error.URLError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    safe_result, changed = sanitize_value(result)
    if changed and not isinstance(result, str):
        print(
            "WARNING: control or bidirectional formatting characters were removed",
            file=sys.stderr,
        )
    if isinstance(safe_result, str):
        print(safe_result)
    else:
        print(json.dumps(safe_result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
