"""Wait for the seeded Northstar graph, then prove official stdio MCP retrieval."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from datahub.emitter.mce_builder import make_schema_field_urn
from datahub.ingestion.graph.client import DataHubGraph
from datahub.ingestion.graph.config import DatahubClientConfig
from datahub.metadata.schema_classes import UpstreamLineageClass
from mcp_server_datahub.tools.lineage import (
    AssetLineageAPI,
    AssetLineageDirective,
    _extract_lineage_columns_from_paths,
)

from schema_sentinel.context import context_provider_from_environment
from schema_sentinel.datahub_seed import OWNER, dataset_urn
from schema_sentinel.models import MigrationProposal, PolicyOutcome, RiskLevel
from schema_sentinel.policy import evaluate_policy


RAW_ORDERS_URN = "urn:li:dataset:(urn:li:dataPlatform:postgres,raw_orders,PROD)"
REQUIRED_TOOLS = {
    "list_schema_fields",
    "get_lineage",
    "get_entities",
    "search_documents",
}


def _wait_for_graph_boundary(graph: DataHubGraph, timeout_seconds: int) -> None:
    source_field = make_schema_field_urn(RAW_ORDERS_URN, "customer_id")
    stg_orders = dataset_urn("stg_orders")
    directive = AssetLineageDirective(
        urn=source_field,
        upstream=False,
        downstream=True,
        max_hops=3,
        extra_filters=None,
        max_results=50,
    )
    deadline = time.monotonic() + timeout_seconds
    last_missing: list[str] = []
    while time.monotonic() < deadline:
        missing: list[str] = []
        ownership = graph.get_ownership(RAW_ORDERS_URN)
        if ownership is None or OWNER not in [owner.owner for owner in ownership.owners]:
            missing.append("dataset owner")

        stored = graph.get_aspect(stg_orders, UpstreamLineageClass)
        if stored is None or not any(
            source_field in (edge.upstreams or [])
            for edge in (stored.fineGrainedLineages or [])
        ):
            missing.append("persisted field lineage")

        lineage = AssetLineageAPI(graph).get_lineage(directive)
        raw_results = lineage.get("downstreams", {}).get("searchResults", [])
        results = (
            _extract_lineage_columns_from_paths(raw_results)
            if isinstance(raw_results, list)
            else []
        )
        if not any(
            "customer_id" in result.get("lineageColumns", [])
            for result in results
            if isinstance(result, dict)
        ):
            missing.append("searchable downstream field lineage")

        if not missing:
            return
        if missing != last_missing:
            print(f"Waiting for DataHub graph boundary: {', '.join(missing)}", flush=True)
            last_missing = missing
        time.sleep(3)
    raise RuntimeError(
        "DataHub did not materialize the required graph boundary: "
        + ", ".join(last_missing)
    )


def _retrieve_official_context(proposal: MigrationProposal, attempts: int = 3):
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            provider = context_provider_from_environment(
                {**os.environ, "DATAHUB_MCP_TRANSPORT": "stdio"}
            )
            context = provider.get_context(proposal)
            decision = evaluate_policy(proposal, context)
            manifest = getattr(provider, "last_evidence_manifest", [])
            precedents = getattr(provider, "last_precedents", [])
            missing = []
            if not context.owner:
                missing.append("owner")
            if context.glossary_term != "Customer Identifier":
                missing.append("Customer Identifier glossary term")
            if not context.runbook_document:
                missing.append("runbook document")
            if not context.field_lineage.get("customer_id"):
                missing.append("customer_id field lineage")
            if {item.tool for item in manifest} != REQUIRED_TOOLS:
                missing.append("official MCP provenance")
            if not any("precedent" in item.title.lower() for item in precedents):
                missing.append("precedent document")
            if decision.outcome is not PolicyOutcome.PROPOSE_MIGRATION:
                missing.append("migration decision")
            if decision.risk_level is not RiskLevel.HIGH:
                missing.append("HIGH risk classification")
            if missing:
                raise RuntimeError("missing " + ", ".join(missing))
            return context, decision, manifest, precedents
        except Exception as error:  # bounded eventual-consistency retry
            last_error = error
            print(
                f"Official MCP evidence attempt {attempt}/{attempts} is not ready: "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            if attempt < attempts:
                time.sleep(5)
    raise RuntimeError("Official MCP never exposed the required evidence") from last_error


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--timeout", type=int, default=120)
    arguments = parser.parse_args()

    graph = DataHubGraph(DatahubClientConfig(server=os.environ["DATAHUB_GMS_URL"]))
    _wait_for_graph_boundary(graph, arguments.timeout)
    proposal = MigrationProposal(
        source_dataset_urn=RAW_ORDERS_URN,
        removed_field="customer_id",
        replacement_field="shopper_id",
        repository=arguments.repository,
    )
    context, decision, manifest, precedents = _retrieve_official_context(proposal)
    payload = {
        "dataset_urn": context.dataset_urn,
        "owner": context.owner,
        "glossary_term": context.glossary_term,
        "runbook_document": context.runbook_document,
        "field_lineage": context.field_lineage,
        "downstream_assets": context.downstream_assets,
        "precedents": [item.model_dump(mode="json") for item in precedents],
        "decision": {
            "outcome": decision.outcome.value,
            "risk_level": decision.risk_level.value if decision.risk_level else None,
            "policy_version": decision.policy_version,
        },
        "evidence": [
            {
                "id": item.id,
                "tool": item.tool,
                "source_urns": item.source_urns,
                "retrieved_at": item.retrieved_at.isoformat(),
                "query": item.query,
                "payload_sha256": item.payload_sha256,
            }
            for item in manifest
        ],
    }
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print("Official DataHub stdio MCP exposed every required Northstar evidence boundary.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
