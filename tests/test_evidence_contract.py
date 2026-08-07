from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).parents[1] / "scripts" / "run_evidence_loop.py"
SPEC = importlib.util.spec_from_file_location("run_evidence_loop", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def _valid_analysis() -> dict[str, object]:
    metrics = {
        "row_count": 3,
        "crm_identity_coverage": 3,
        "distinct_customers": 2,
        "gross_revenue": "194.49",
        "average_customer_ltv": "97.25",
    }
    return {
        "status": "READY_FOR_APPROVAL",
        "decision": {
            "outcome": "PROPOSE_MIGRATION",
            "risk_level": "HIGH",
            "publication_allowed": True,
        },
        "context": {
            "owner": "Maya, Data Platform",
            "glossary_term": "Customer Identifier",
            "runbook_document": "Northstar runbook",
            "field_lineage": {"customer_id": ["stg_orders"]},
        },
        "evidence_manifest": [
            {"tool": tool}
            for tool in (
                "list_schema_fields",
                "get_lineage",
                "get_entities",
                "search_documents",
            )
        ],
        "precedents": [{"title": "CRM identity migration precedent"}],
        "simulation": {
            "baseline": {"metrics": metrics, "passes_identity_invariants": True},
            "generated": {"metrics": metrics.copy(), "passes_identity_invariants": True},
            "unsafe": {
                "metrics": {
                    **metrics,
                    "crm_identity_coverage": 0,
                    "distinct_customers": 3,
                    "average_customer_ltv": "64.83",
                },
                "passes_identity_invariants": False,
            },
        },
        "safety_case": {
            "case_hash": "a" * 64,
            "artifact_hashes": [{"name": str(index)} for index in range(6)],
        },
    }


class EvidenceContractTests(unittest.TestCase):
    def test_complete_analysis_is_eligible_for_controlled_publication(self) -> None:
        MODULE._validate_analysis(_valid_analysis())

    def test_missing_official_mcp_tool_blocks_publication(self) -> None:
        analysis = _valid_analysis()
        analysis["evidence_manifest"] = analysis["evidence_manifest"][:-1]

        with self.assertRaisesRegex(RuntimeError, "official MCP tool"):
            MODULE._validate_analysis(analysis)

    def test_unsafe_control_must_demonstrate_zero_crm_coverage(self) -> None:
        analysis = _valid_analysis()
        analysis["simulation"]["unsafe"]["metrics"]["crm_identity_coverage"] = 1

        with self.assertRaisesRegex(RuntimeError, "not zero"):
            MODULE._validate_analysis(analysis)


if __name__ == "__main__":
    unittest.main()
