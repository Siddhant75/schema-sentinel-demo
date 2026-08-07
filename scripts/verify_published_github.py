"""Verify the real draft PR and every generated file against its safety case."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen


def _git_blob(commit_sha: str, path: str) -> bytes:
    process = subprocess.run(
        ["git", "show", f"{commit_sha}:{path}"],
        check=True,
        capture_output=True,
    )
    return process.stdout


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--published", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    published = json.loads(arguments.published.read_text(encoding="utf-8"))
    safety_case = published["safety_case"]
    publication = published["publication"]
    repository = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GITHUB_TOKEN"]
    pr_number = publication["pr_url"].rstrip("/").rsplit("/", 1)[-1]
    request = Request(
        f"https://api.github.com/repos/{repository}/pulls/{pr_number}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
        },
    )
    with urlopen(request, timeout=30) as response:
        pull = json.loads(response.read().decode("utf-8"))

    _require(pull["draft"] is True, "published pull request is not a draft")
    _require(pull["base"]["ref"] == "main", "draft PR does not target main")
    _require(pull["head"]["ref"] == publication["branch"], "draft PR branch differs")
    _require(pull["head"]["sha"] == publication["commit_sha"], "draft PR commit differs")
    _require(pull.get("body") == safety_case["artifacts"]["pr_body"], "draft PR body differs")

    case_id = safety_case["id"].replace("/", "-")
    paths = {
        "sql": "models/schema_sentinel/customer_identity_compat.sql",
        "dbt_test": "models/schema_sentinel/schema.yml",
        "markdown": f"docs/schema-sentinel/cases/{case_id}.md",
        "json": f".schema-sentinel/cases/{case_id}.json",
    }
    blobs = {
        name: _git_blob(publication["commit_sha"], path)
        for name, path in paths.items()
    }
    hashes = {item["name"]: item["sha256"] for item in safety_case["artifact_hashes"]}
    _require(_sha256(blobs["sql"]) == hashes["compatibility_sql"], "SQL hash differs")
    _require(_sha256(blobs["dbt_test"]) == hashes["dbt_test"], "dbt YAML hash differs")
    _require(blobs["json"] == _canonical_json(safety_case), "committed case JSON differs")
    case_without_hash = {key: value for key, value in safety_case.items() if key != "case_hash"}
    _require(
        _sha256(_canonical_json(case_without_hash)) == safety_case["case_hash"],
        "committed canonical case hash is invalid",
    )
    markdown = blobs["markdown"].decode("utf-8")
    for required in (
        safety_case["case_hash"],
        "## Evidence provenance",
        "## Counterfactual simulation",
        "## Generated artifact hashes",
        "## Migration plan",
        safety_case["artifacts"]["migration_plan"],
        "## Rollback plan",
        safety_case["artifacts"]["rollback_plan"],
        "## Impact report",
        safety_case["artifacts"]["impact_report"],
    ):
        _require(required in markdown, f"case Markdown is missing {required[:60]!r}")

    result = {
        "pr_url": publication["pr_url"],
        "draft": pull["draft"],
        "base_branch": pull["base"]["ref"],
        "head_branch": pull["head"]["ref"],
        "commit_sha": pull["head"]["sha"],
        "case_hash": safety_case["case_hash"],
        "generated_files": paths,
        "artifact_hashes_verified": ["compatibility_sql", "dbt_test"],
        "canonical_case_verified": True,
        "migration_documentation_verified": True,
    }
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print("GitHub draft PR, generated files, and canonical hashes are verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
