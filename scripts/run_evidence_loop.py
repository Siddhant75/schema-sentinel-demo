"""Create, validate, hash-acknowledge, and publish one Schema Sentinel case."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


RAW_ORDERS_URN = "urn:li:dataset:(urn:li:dataPlatform:postgres,raw_orders,PROD)"
REQUIRED_TOOLS = {
    "list_schema_fields",
    "get_lineage",
    "get_entities",
    "search_documents",
}


def _post(url: str, payload: dict[str, object]) -> dict[str, object]:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Schema Sentinel returned HTTP {error.code}: {body[:1000]}") from error


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _validate_analysis(run: dict[str, object]) -> None:
    decision = run["decision"]
    context = run["context"]
    simulation = run["simulation"]
    safety_case = run["safety_case"]
    _require(run["status"] == "READY_FOR_APPROVAL", "run is not ready for approval")
    _require(decision["outcome"] == "PROPOSE_MIGRATION", "policy did not propose a migration")
    _require(decision["risk_level"] == "HIGH", "identity break was not classified HIGH")
    _require(decision["publication_allowed"] is True, "policy blocked publication")
    _require(bool(context["owner"]), "dataset owner evidence is missing")
    _require(context["glossary_term"] == "Customer Identifier", "glossary evidence is missing")
    _require(bool(context["runbook_document"]), "runbook evidence is missing")
    _require(bool(context["field_lineage"]["customer_id"]), "field lineage evidence is missing")
    _require(
        {item["tool"] for item in run["evidence_manifest"]} == REQUIRED_TOOLS,
        "canonical evidence does not cite every official MCP tool",
    )
    _require(
        any("precedent" in item["title"].lower() for item in run["precedents"]),
        "precedent context is missing",
    )
    baseline = simulation["baseline"]
    generated = simulation["generated"]
    unsafe = simulation["unsafe"]
    _require(generated["metrics"] == baseline["metrics"], "generated bridge changed baseline metrics")
    _require(generated["passes_identity_invariants"] is True, "generated bridge failed invariants")
    _require(unsafe["passes_identity_invariants"] is False, "unsafe control unexpectedly passed")
    _require(unsafe["metrics"]["crm_identity_coverage"] == 0, "unsafe CRM coverage is not zero")
    _require(
        unsafe["metrics"]["distinct_customers"] != baseline["metrics"]["distinct_customers"],
        "unsafe customer cardinality did not change",
    )
    _require(
        unsafe["metrics"]["average_customer_ltv"] != baseline["metrics"]["average_customer_ltv"],
        "unsafe average LTV did not change",
    )
    _require(
        unsafe["metrics"]["gross_revenue"] == baseline["metrics"]["gross_revenue"],
        "control should preserve total revenue",
    )
    _require(len(safety_case["case_hash"]) == 64, "canonical case hash is invalid")
    _require(len(safety_case["artifact_hashes"]) == 6, "generated artifact hashes are incomplete")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--github-output", type=Path)
    arguments = parser.parse_args()
    arguments.output_dir.mkdir(parents=True, exist_ok=True)

    analysis = _post(
        f"{arguments.base_url}/api/runs",
        {
            "scenario_id": "identity-break",
            "proposal": {
                "source_dataset_urn": RAW_ORDERS_URN,
                "removed_field": "customer_id",
                "replacement_field": "shopper_id",
                "repository": arguments.repository,
            },
        },
    )
    _validate_analysis(analysis)
    (arguments.output_dir / "analysis.json").write_text(
        json.dumps(analysis, indent=2, sort_keys=True), encoding="utf-8"
    )

    run_id = analysis["id"]
    case_hash = analysis["safety_case"]["case_hash"]
    published = _post(
        f"{arguments.base_url}/api/runs/{run_id}/approve",
        {"acknowledged_case_hash": case_hash},
    )
    publication = published.get("publication") or {}
    _require(published["status"] == "PUBLISHED", "approval did not reach PUBLISHED")
    _require(publication.get("datahub_written") is True, "DataHub write-back did not complete")
    _require(publication.get("branch") == f"schema-sentinel/{run_id}", "unexpected PR branch")
    _require(bool(publication.get("pr_url")), "draft PR URL is missing")
    _require(len(publication.get("commit_sha", "")) == 40, "publication commit SHA is invalid")
    (arguments.output_dir / "published.json").write_text(
        json.dumps(published, indent=2, sort_keys=True), encoding="utf-8"
    )

    if arguments.github_output:
        with arguments.github_output.open("a", encoding="utf-8") as output:
            output.write(f"run_id={run_id}\n")
            output.write(f"case_hash={case_hash}\n")
            output.write(f"pr_url={publication['pr_url']}\n")
            output.write(f"branch={publication['branch']}\n")
            output.write(f"commit_sha={publication['commit_sha']}\n")
            output.write(f"case_path=.schema-sentinel/cases/{run_id}.json\n")
    print(f"Published immutable safety case {run_id} at {publication['pr_url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
