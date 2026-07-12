from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from popipaper.core.workspace import Workspace
from popipaper.core.models import Paper, ScreeningDecision
from popipaper.core.jsonio import write_json
from popipaper.literature.quickscan_report import generate_quickscan_report
from popipaper.literature.search_pipeline import (
    load_paper_meta_catalog,
    run_workspace_enrichment,
    run_workspace_search,
    save_paper_meta_catalog,
)
from popipaper.sources.base import (
    PaperMeta,
    SearchCoverage,
    SearchDiagnostic,
    SearchRequest,
    SearchResult,
    SearchSource,
    SourceCapabilities,
    VenueYear,
)
from popipaper.sources.catalog import PaperMetaCatalog
from popipaper.sources.coordinator import CoordinatedSearchResult, SearchCoordinator, SourceExecution
from popipaper.sources.enrichment import EnrichmentResult


class PaperMetaCatalogTests(unittest.TestCase):
    def test_catalog_merges_sources_and_preserves_primary_recall_source(self) -> None:
        papercopilot = PaperMeta(
            source="papercopilot",
            source_record_id="iclr2025:abc",
            title="A Unified Ranking Model",
            year="2025",
            venue="ICLR",
            pdf_urls=("https://openreview.net/pdf?id=abc",),
            discovered_by=("papercopilot:iclr2025",),
            source_metadata={"status": "Poster"},
        )
        semantic_scholar = PaperMeta(
            source="semantic_scholar",
            source_record_id="s2-id",
            title="A Unified Ranking Model",
            year="2025",
            abstract="This is a complete abstract supplied by Semantic Scholar for the same paper.",
            pdf_urls=("https://arxiv.org/pdf/2501.00001",),
            s2_id="s2-id",
            arxiv_id="2501.00001",
            discovered_by=("semantic_scholar_title_search",),
            source_metadata={"paperId": "s2-id"},
        )
        catalog = PaperMetaCatalog([papercopilot, semantic_scholar])

        self.assertEqual(len(catalog), 1)
        merged = catalog.papers[0]
        self.assertEqual(merged.source, "papercopilot")
        self.assertEqual(merged.venue, "ICLR")
        self.assertTrue(merged.abstract)
        self.assertEqual(merged.s2_id, "s2-id")
        self.assertEqual(len(merged.pdf_urls), 2)
        records = merged.source_metadata.get("source_records", [])
        self.assertEqual({row["source"] for row in records}, {"papercopilot", "semantic_scholar"})

    def test_catalog_does_not_merge_same_title_far_apart_in_time(self) -> None:
        catalog = PaperMetaCatalog(
            [
                PaperMeta(source="dblp", source_record_id="one", title="Generic Model", year="2018"),
                PaperMeta(source="dblp", source_record_id="two", title="Generic Model", year="2025"),
            ]
        )
        self.assertEqual(len(catalog), 2)


class SearchCoordinatorTests(unittest.TestCase):
    def test_auto_routing_uses_papercopilot_then_dblp_for_missing_scope(self) -> None:
        iclr = VenueYear("ICLR", "2025")
        kdd = VenueYear("KDD", "2025")
        pc = StaticSource(
            "papercopilot",
            SearchResult(
                source="papercopilot",
                papers=(PaperMeta(source="papercopilot", source_record_id="pc", title="PC Paper"),),
                coverage=SearchCoverage(
                    requested_scopes=(iclr, kdd),
                    covered_scopes=(iclr,),
                    missing_scopes=(kdd,),
                    complete=False,
                ),
            ),
        )
        dblp = StaticSource(
            "dblp",
            SearchResult(
                source="dblp",
                papers=(PaperMeta(source="dblp", source_record_id="db", title="DBLP Paper"),),
                coverage=SearchCoverage(
                    requested_scopes=(kdd,),
                    covered_scopes=(kdd,),
                    complete=True,
                ),
            ),
        )
        openalex = StaticSource("openalex", SearchResult(source="openalex"))
        coordinator = SearchCoordinator([pc, dblp, openalex])
        result = coordinator.search(SearchRequest(scopes=(iclr, kdd)))

        self.assertEqual(result.source_names, ("papercopilot", "dblp"))
        self.assertEqual(result.unresolved_scopes, ())
        self.assertEqual(pc.requests[0].scopes, (iclr, kdd))
        self.assertEqual(dblp.requests[0].scopes, (kdd,))
        self.assertEqual(openalex.requests, [])

    def test_auto_routing_exposes_large_dblp_scope_and_calls_openalex(self) -> None:
        scope = VenueYear("NeurIPS", "2026")
        pc = StaticSource(
            "papercopilot",
            SearchResult(
                source="papercopilot",
                coverage=SearchCoverage(requested_scopes=(scope,), missing_scopes=(scope,), complete=False),
            ),
        )
        dblp = StaticSource(
            "dblp",
            SearchResult(
                source="dblp",
                coverage=SearchCoverage(requested_scopes=(scope,), covered_scopes=(scope,), complete=False),
                diagnostics=(
                    SearchDiagnostic(
                        code="dblp_search_cap_reached",
                        message="cap",
                        scope=scope,
                    ),
                ),
            ),
        )
        openalex = StaticSource(
            "openalex",
            SearchResult(
                source="openalex",
                coverage=SearchCoverage(requested_scopes=(scope,), covered_scopes=(scope,), complete=False),
            ),
        )
        result = SearchCoordinator([pc, dblp, openalex]).search(SearchRequest(scopes=(scope,)))
        self.assertEqual(result.source_names, ("papercopilot", "dblp", "openalex"))
        self.assertEqual(result.unresolved_scopes, (scope,))


class WorkspaceSearchPipelineTests(unittest.TestCase):
    def test_search_run_persists_meta_plan_csv_and_legacy_paper(self) -> None:
        request = SearchRequest(scopes=(VenueYear("ICLR", "2025"),), query="ranking")
        paper = PaperMeta(
            source="papercopilot",
            source_record_id="iclr2025:abc",
            title="Workspace Search Paper",
            year="2025",
            venue="ICLR",
            abstract="A complete abstract for workspace persistence testing.",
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
        fake_coordinator = FakeCoordinator(coordinated)
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("pipeline-test", root=Path(tmp))
            with patch(
                "popipaper.literature.search_pipeline.build_search_coordinator",
                return_value=fake_coordinator,
            ):
                result = run_workspace_search(workspace, request)
            self.assertTrue(result.paper_meta_path.exists())
            self.assertTrue(result.search_csv_path.exists())
            self.assertTrue(result.source_plan_path.exists())
            self.assertEqual(workspace.status()["paper_meta_count"], 1)
            self.assertEqual(len(workspace.load_papers()), 1)
            self.assertEqual(workspace.status()["search_run_count"], 1)

    def test_repeated_search_updates_catalog_without_duplicate_papers(self) -> None:
        request = SearchRequest(scopes=(VenueYear("ICLR", "2025"),))
        paper = PaperMeta(
            source="papercopilot",
            source_record_id="iclr2025:repeat",
            title="Repeatable Workspace Search",
            year="2025",
            venue="ICLR",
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
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("repeat-search", root=Path(tmp))
            with patch(
                "popipaper.literature.search_pipeline.build_search_coordinator",
                return_value=FakeCoordinator(coordinated),
            ):
                run_workspace_search(workspace, request)
                run_workspace_search(workspace, request)
            status = workspace.status()

        self.assertEqual(status["paper_meta_count"], 1)
        self.assertEqual(status["paper_count"], 1)
        self.assertEqual(status["search_run_count"], 2)

    def test_quickscan_report_distinguishes_request_limit_from_source_gap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("report-test", topic="ranking", root=Path(tmp))
            paper = Paper(
                paper_id="title:report",
                title="A Reported Paper",
                year="2025",
                venue="ICLR",
                abstract="A complete abstract for the generated quickscan report.",
                source="papercopilot",
                discovered_by="papercopilot:iclr2025",
            )
            workspace.upsert_papers([paper])
            workspace.upsert_screenings(
                [
                    ScreeningDecision(
                        paper_id=paper.paper_id,
                        score=4,
                        label="relevant",
                        category="ranking",
                        reason="Matches the topic.",
                    )
                ]
            )
            write_json(
                workspace.source_plan_path,
                {
                    "routing_mode": "auto",
                    "found_count": 1,
                    "unresolved_scopes": [],
                    "sources": [
                        {
                            "source": "papercopilot",
                            "paper_count": 1,
                            "coverage": {
                                "complete": False,
                                "covered_scopes": [{"venue": "ICLR", "year": "2025"}],
                                "missing_scopes": [],
                            },
                            "diagnostics": [
                                {"code": "result_truncated", "level": "warning"}
                            ],
                        }
                    ],
                },
            )
            report = generate_quickscan_report(workspace).read_text(encoding="utf-8")

        self.assertIn("coverage=covered; request-limited", report)
        self.assertIn("A Reported Paper", report)

    def test_enrichment_persists_and_resume_skips_completed_abstract(self) -> None:
        source = PaperMeta(
            source="dblp",
            source_record_id="conf/kdd/Resume25",
            title="Resumable Abstract Enrichment",
            year="2025",
            venue="KDD",
            doi="10.1000/resume",
        )
        fake_enricher = ResumeEnricher()
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("enrichment-resume", root=Path(tmp))
            save_paper_meta_catalog(workspace, PaperMetaCatalog([source]))
            with (
                patch("popipaper.literature.search_pipeline.SemanticScholarClient", return_value=object()),
                patch("popipaper.literature.search_pipeline.SemanticScholarEnricher", return_value=fake_enricher),
            ):
                first = run_workspace_enrichment(workspace)
                second = run_workspace_enrichment(workspace)
            catalog = load_paper_meta_catalog(workspace)
            status = workspace.status()

        self.assertEqual(first.requested_count, 1)
        self.assertEqual(first.enriched_count, 1)
        self.assertEqual(second.requested_count, 0)
        self.assertEqual(len(fake_enricher.calls), 2)
        self.assertEqual([len(call) for call in fake_enricher.calls], [1, 0])
        self.assertTrue(catalog.papers[0].abstract)
        self.assertEqual(status["enrichment_run_count"], 2)


class StaticSource(SearchSource):
    def __init__(self, name: str, result: SearchResult) -> None:
        self._name = name
        self.result = result
        self.requests: list[SearchRequest] = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities()

    def search(self, request: SearchRequest) -> SearchResult:
        self.requests.append(request)
        return self.result


class FakeCoordinator:
    def __init__(self, result: CoordinatedSearchResult) -> None:
        self.result = result

    def search(
        self,
        request: SearchRequest,
        *,
        source_names=("auto",),
        target=None,
        policy=None,
    ) -> CoordinatedSearchResult:
        return self.result


class ResumeEnricher:
    def __init__(self) -> None:
        self.calls: list[list[PaperMeta]] = []

    def enrich_many(self, papers, *, force=False):
        values = list(papers)
        self.calls.append(values)
        return [
            EnrichmentResult(
                paper=replace(
                    paper,
                    abstract="A complete Semantic Scholar abstract persisted for resume testing.",
                    s2_id="resume-s2-id",
                ),
                status="enriched",
                match_method="batch_doi",
                changed_fields=("abstract", "s2_id"),
            )
            for paper in values
        ]


if __name__ == "__main__":
    unittest.main()
