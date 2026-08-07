"""Verify the additive Schema Sentinel write-back against live DataHub OSS."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from datahub.ingestion.graph.client import DataHubGraph
from datahub.ingestion.graph.config import DatahubClientConfig
from datahub.metadata.schema_classes import (
    DatasetPropertiesClass,
    GlobalTagsClass,
    InstitutionalMemoryClass,
)


OWNER = "urn:li:corpuser:maya-data-platform"
RISK_TAG = "urn:li:tag:SchemaSentinelHighRisk"
RUNBOOK_URL = "https://example.invalid/northstar/customer-identity-migration"


def _snapshot(graph: DataHubGraph, dataset_urn: str) -> dict[str, object]:
    properties = graph.get_aspect(dataset_urn, DatasetPropertiesClass)
    tags = graph.get_aspect(dataset_urn, GlobalTagsClass)
    memory = graph.get_aspect(dataset_urn, InstitutionalMemoryClass)
    ownership = graph.get_ownership(dataset_urn)
    return {
        "custom_properties": dict(properties.customProperties or {}) if properties else {},
        "tags": [item.tag for item in (tags.tags or [])] if tags else [],
        "memory_urls": [item.url for item in (memory.elements or [])] if memory else [],
        "owners": [item.owner for item in (ownership.owners or [])] if ownership else [],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--published", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=60)
    arguments = parser.parse_args()
    published = json.loads(arguments.published.read_text(encoding="utf-8"))
    safety_case = published["safety_case"]
    publication = published["publication"]
    dataset_urn = safety_case["proposal"]["source_dataset_urn"]
    expected = {
        "schema-sentinel.migration-risk": "HIGH",
        "schema-sentinel.case-hash": safety_case["case_hash"],
        "schema-sentinel.policy-version": safety_case["decision"]["policy_version"],
        "schema-sentinel.pr-url": publication["pr_url"],
        "schema-sentinel.commit-sha": publication["commit_sha"],
        "schema-sentinel.verification-status": "PENDING",
    }
    graph = DataHubGraph(DatahubClientConfig(server=os.environ["DATAHUB_GMS_URL"]))
    deadline = time.monotonic() + arguments.timeout
    snapshot: dict[str, object] = {}
    missing: list[str] = []
    while time.monotonic() < deadline:
        snapshot = _snapshot(graph, dataset_urn)
        properties = snapshot["custom_properties"]
        missing = [key for key, value in expected.items() if properties.get(key) != value]
        if properties.get("schema-sentinel.fixture") != "northstar":
            missing.append("seeded fixture property")
        if OWNER not in snapshot["owners"]:
            missing.append("seeded owner")
        if RISK_TAG not in snapshot["tags"]:
            missing.append("risk tag")
        if RUNBOOK_URL not in snapshot["memory_urls"]:
            missing.append("seeded runbook")
        if publication["pr_url"] not in snapshot["memory_urls"]:
            missing.append("safety-case institutional memory")
        if not missing:
            break
        time.sleep(2)
    if missing:
        raise RuntimeError("DataHub write-back verification failed: " + ", ".join(sorted(set(missing))))

    result = {
        "dataset_urn": dataset_urn,
        "case_hash": safety_case["case_hash"],
        "policy_version": safety_case["decision"]["policy_version"],
        "pr_url": publication["pr_url"],
        "commit_sha": publication["commit_sha"],
        "datahub_written": publication["datahub_written"],
        "risk_tag_present": RISK_TAG in snapshot["tags"],
        "seeded_owner_preserved": OWNER in snapshot["owners"],
        "seeded_runbook_preserved": RUNBOOK_URL in snapshot["memory_urls"],
        "custom_properties": {
            key: snapshot["custom_properties"][key]
            for key in sorted(snapshot["custom_properties"])
            if key.startswith("schema-sentinel.")
        },
    }
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print("DataHub contains the additive safety-case write-back and preserved seed metadata.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
