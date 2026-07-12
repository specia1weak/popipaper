from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from popipaper.cli.main import build_parser
from popipaper.cli.research import (
    execute_research_command,
    search_request_from_args,
    source_coverage,
    source_inventory,
)
from popipaper.core.models import Paper
from popipaper.core.jsonio import write_json
from popipaper.core.workspace import Workspace
from popipaper.llm.screen import screen_workspace
from popipaper.sources.base import PaperMeta, SearchCoverage, SearchResult, VenueYear
from popipaper.sources.coordinator import CoordinatedSearchResult, SourceExecution


class ResearchCliTests(unittest.TestCase):
    def test_search_parser_builds_cartesian_and_explicit_scopes(self) -> None:
        args = build_parser().parse_args(
            [
                "search",
                "demo",
                "--venue",
                "ICLR",
                "--year",
                "2025",
                "--scope",
                "KDD:2024",
                "--query",
                "recommendation",
                "--publication-year",
                "2025",
                "--keyword",
                "ranking",
                "--source",
                "auto",
                "--limit",
                "20",
            ]
        )
        request = search_request_from_args(args)
        self.assertEqual(
            request.scopes,
            (VenueYear("ICLR", "2025"), VenueYear("KDD", "2024")),
        )
        self.assertEqual(request.query, "recommendation")
        self.assertEqual(request.publication_years, ("2025",))
        self.assertEqual(request.keywords, ("ranking",))
        self.assertEqual(request.limit, 20)

    def test_search_parser_rejects_unpaired_venue_year(self) -> None:
        args = build_parser().parse_args(["search", "demo", "--venue", "ICLR"])
        with self.assertRaisesRegex(ValueError, "supplied together"):
            search_request_from_args(args)

    def test_source_coverage_prefers_local_dataset(self) -> None:
        rows = source_coverage(["ICLR", "KDD"], ["2025"])["scopes"]
        by_venue = {row["venue"]: row for row in rows}
        self.assertEqual(by_venue["ICLR"]["planned_primary_source"], "papercopilot")
        self.assertEqual(by_venue["KDD"]["planned_primary_source"], "dblp")

    def test_source_inventory_explains_dblp_semantic_scholar_pairing(self) -> None:
        inventory = source_inventory()
        roles = {row["name"]: row["role"] for row in inventory["sources"]}
        self.assertIn("no abstracts", roles["dblp"])
        self.assertIn("abstract enrichment", roles["semantic_scholar"])
        self.assertEqual(inventory["routing_order"]["venue_year"][:2], ["papercopilot", "dblp"])

    def test_quickscan_runs_search_screen_export_and_report_without_side_effect_flags(self) -> None:
        args = build_parser().parse_args(
            [
                "quickscan",
                "ignored-name",
                "--scope",
                "ICLR:2025",
                "--query",
                "ranking",
                "--topic",
                "ranking",
                "--no-enrich",
            ]
        )
        request = search_request_from_args(args)
        paper = PaperMeta(
            source="papercopilot",
            source_record_id="iclr2025:quickscan",
            title="Ranking Models for Recommendation",
            year="2025",
            venue="ICLR",
            abstract="We present a ranking model for recommendation systems and evaluate retrieval quality.",
        )
        coordinated = CoordinatedSearchResult(
            request=request,
            papers=(paper,),
            executions=(
                SourceExecution(
                    source="papercopilot",
                    result=SearchResult(
                        source="papercopilot",
                        papers=(paper,),
                        coverage=SearchCoverage(
                            requested_scopes=request.scopes,
                            covered_scopes=request.scopes,
                            complete=True,
                        ),
                    ),
                ),
            ),
            unresolved_scopes=(),
            routing_mode="auto",
        )
        coordinator = Mock()
        coordinator.search.return_value = coordinated

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("quickscan-e2e", root=Path(tmp))
            with (
                patch("popipaper.cli.research.Workspace.create", return_value=workspace),
                patch(
                    "popipaper.literature.search_pipeline.build_search_coordinator",
                    return_value=coordinator,
                ),
            ):
                result = execute_research_command(args)
            report_exists = Path(result["report"]).exists()
            ris_exists = Path(result["zotero_export"]["ris"]).exists()
            status = workspace.status()

        self.assertTrue(report_exists)
        self.assertTrue(ris_exists)
        self.assertEqual(status["paper_count"], 1)
        self.assertEqual(status["screening_count"], 1)
        self.assertNotIn("zotero_sync", result)
        self.assertNotIn("pdf_fetch", result)

    def test_target_bundle_drives_dry_run_plan_and_can_be_applied(self) -> None:
        bundle = {
            "objective": {
                "objective_id": "bundle-objective",
                "name": "Generative recommendation",
                "research_question": "Does the model generate semantic item identifiers?",
                "search_target": {
                    "target_id": "bundle-search",
                    "topic": "generative recommendation",
                    "required_concepts": [
                        {
                            "concept_id": "sid",
                            "label": "Semantic ID",
                            "phrases": ["semantic ID"],
                            "required": True,
                        }
                    ],
                    "subject_categories": ["cs.IR"],
                    "submitted_years": ["2025"],
                },
                "screening_target": {
                    "target_id": "bundle-screen",
                    "topic": "generative recommendation",
                    "research_question": "Does the model generate recommended item identifiers?",
                    "inclusion_criteria": [
                        {
                            "criterion_id": "generation",
                            "label": "Generation",
                            "description": "The objective generates item identifiers.",
                            "required": True,
                            "positive_signals": ["semantic ID"],
                        }
                    ],
                },
            },
            "search_policy": {
                "mode": "balanced",
                "source_names": ["arxiv"],
                "max_results_per_source": 20,
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle_path = root / "target.json"
            write_json(bundle_path, bundle)
            workspace = Workspace.create("bundle-workspace", root=root)
            plan_args = build_parser().parse_args(
                ["plan", "ignored", "--target-file", str(bundle_path)]
            )
            apply_args = build_parser().parse_args(
                ["target", "apply", "ignored", "--file", str(bundle_path)]
            )
            with patch("popipaper.cli.research.Workspace.create", return_value=workspace):
                plan_result = execute_research_command(plan_args)
                apply_result = execute_research_command(apply_args)
            status = workspace.status()

        self.assertEqual(plan_result["target"]["target_id"], "bundle-search")
        self.assertEqual([row["source"] for row in plan_result["plans"]], ["arxiv"])
        self.assertIn("cat:cs.IR", plan_result["plans"][0]["queries"][0]["query_text"])
        self.assertEqual(apply_result["objective_id"], "bundle-objective")
        self.assertTrue(status["research_objective_exists"])
        self.assertTrue(status["search_target_exists"])
        self.assertTrue(status["screening_target_exists"])


class GenericScreeningTests(unittest.TestCase):
    def test_generic_screen_uses_requested_topic_instead_of_hyformer_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("generic-screen", topic="counterfactual recommendation", root=Path(tmp))
            workspace.upsert_papers(
                [
                    Paper(
                        paper_id="title:core",
                        title="Counterfactual Recommendation with Causal User Modeling",
                        abstract="We study counterfactual recommendation and causal ranking objectives.",
                        source="test",
                    ),
                    Paper(
                        paper_id="title:other",
                        title="Image Segmentation with Convolutional Networks",
                        abstract="A computer vision segmentation method.",
                        source="test",
                    ),
                ]
            )
            decisions = screen_workspace(
                workspace,
                topic="counterfactual recommendation",
                keywords=["causal ranking"],
            )
        by_id = {decision.paper_id: decision for decision in decisions}
        self.assertGreaterEqual(by_id["title:core"].score, 4)
        self.assertEqual(by_id["title:other"].score, 1)
        self.assertEqual(by_id["title:core"].decision_source, "generic_rules")


if __name__ == "__main__":
    unittest.main()
