from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from popipaper.core.models import Paper
from popipaper.sources import PaperIdentifier, PaperMeta, SearchRequest, SearchSource, VenueYear
from popipaper.sources.arxiv import ArxivSource
from popipaper.sources.dblp import DblpClient, DblpSource, resolve_dblp_venue
from popipaper.sources.enrichment import SemanticScholarEnricher
from popipaper.sources.openalex import OpenAlexClient, OpenAlexSource
from popipaper.sources.papercopilot import PaperCopilotSource
from popipaper.sources.semantic_scholar import SemanticScholarSource


class SearchSourceContractTests(unittest.TestCase):
    def test_openalex_client_reads_api_key_from_environment(self) -> None:
        with patch.dict("os.environ", {"POPIPAPER_OPENALEX_API_KEY": "test-key"}):
            client = OpenAlexClient()

        self.assertEqual(
            client._with_api_key({"search": "retrieval"}),
            {"search": "retrieval", "api_key": "test-key"},
        )

    def test_dblp_client_uses_audited_exact_venue_year_query(self) -> None:
        client = DblpClient(polite_delay=0)
        session = RecordingSession()
        client.session = session
        venue = resolve_dblp_venue("KDD")
        self.assertIsNotNone(venue)

        hits, total, capped = client.search_venue_year(venue, "2025")

        self.assertEqual(hits, [])
        self.assertEqual(total, 0)
        self.assertFalse(capped)
        self.assertEqual(session.params["q"], "venue:KDD$ year:2025$")
        self.assertEqual(session.params["format"], "json")
        self.assertEqual(session.params["c"], "0")

    def test_papercopilot_resolves_aliases_filters_and_reports_coverage(self) -> None:
        rows = [
            {
                "id": "accepted",
                "title": "A Better Recommender",
                "abstract": "Recommendation with useful representations.",
                "author": "Ada Lovelace; Alan Turing",
                "status": "Poster",
                "keywords": "Recommendation, Ranking",
                "pdf": "https://example.test/accepted.pdf",
            },
            {
                "id": "rejected",
                "title": "Rejected Recommender",
                "abstract": "Recommendation paper.",
                "status": "Reject",
            },
            {
                "id": "unknown",
                "title": "Recommendation Without Status",
                "abstract": "A recommendation benchmark.",
                "status": "",
            },
            {
                "id": "technical",
                "title": "Technical Track Recommender",
                "abstract": "Recommendation from an accepted AAAI technical track paper.",
                "status": "Technical",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nips2025.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            source = PaperCopilotSource(data_directories=[tmp])
            request = SearchRequest.for_venues_and_years(
                venues=["NeurIPS", "ICLR"],
                years=[2025],
                keywords=["Recommendation"],
            )
            result = source.search(request)

        self.assertIsInstance(source, SearchSource)
        self.assertEqual([paper.title for paper in result.papers], [
            "A Better Recommender",
            "Recommendation Without Status",
            "Technical Track Recommender",
        ])
        self.assertEqual(result.papers[0].authors, ("Ada Lovelace", "Alan Turing"))
        self.assertEqual(result.papers[0].pdf_urls, ("https://example.test/accepted.pdf",))
        self.assertEqual(result.papers[0].to_paper().paper_id, "papercopilot:nips2025:accepted")
        self.assertEqual(result.coverage.covered_scopes, (VenueYear("NeurIPS", "2025"),))
        self.assertEqual(result.coverage.missing_scopes, (VenueYear("ICLR", "2025"),))
        self.assertFalse(result.coverage.complete)
        self.assertIn("dataset_missing", {item.code for item in result.diagnostics})

    def test_papercopilot_requires_explicit_venue_year_scope(self) -> None:
        source = PaperCopilotSource(data_directories=[])
        result = source.search(SearchRequest(query="recommendation"))
        self.assertFalse(result.coverage.complete)
        self.assertEqual(result.diagnostics[0].code, "venue_year_required")

    def test_openalex_emits_common_meta_and_all_pdf_candidates(self) -> None:
        client = FakeOpenAlexClient()
        source = OpenAlexSource(client=client)
        result = source.search(
            SearchRequest(
                query="recommendation",
                scopes=(VenueYear("ICLR", "2025"),),
                limit=10,
            )
        )

        self.assertIsInstance(source, SearchSource)
        self.assertTrue(source.capabilities.venue_year_search)
        self.assertFalse(source.capabilities.exhaustive_venue_coverage)
        self.assertEqual(len(result.papers), 1)
        self.assertEqual(result.papers[0].abstract, "An abstract from OpenAlex")
        self.assertEqual(
            result.papers[0].pdf_urls,
            ("https://repo.test/best.pdf", "https://repo.test/second.pdf"),
        )
        self.assertFalse(result.coverage.complete)
        self.assertIn("online_coverage_not_exhaustive", {item.code for item in result.diagnostics})

    def test_online_free_text_sources_apply_publication_year(self) -> None:
        request = SearchRequest(query="time series", publication_years=("2025",), limit=10)
        openalex_client = FakeOpenAlexClient()
        s2_client = FakeSemanticScholarClient()

        openalex_result = OpenAlexSource(client=openalex_client).search(request)
        s2_result = SemanticScholarSource(client=s2_client).search(request)

        self.assertEqual(openalex_client.search_calls[0]["year"], "2025")
        self.assertEqual(s2_client.search_calls[0], ("time series", "2025"))
        self.assertTrue(all(paper.year == "2025" for paper in openalex_result.papers))
        self.assertTrue(all(paper.year == "2025" for paper in s2_result.papers))

    def test_arxiv_rejects_formal_venue_scope_but_supports_arxiv_scope(self) -> None:
        client = FakeArxivClient()
        source = ArxivSource(client=client)
        unsupported = source.search(
            SearchRequest(query="ranking", scopes=(VenueYear("ICLR", "2025"),))
        )
        supported = source.search(
            SearchRequest(query="ranking", scopes=(VenueYear("arXiv", "2025"),))
        )

        self.assertIsInstance(source, SearchSource)
        self.assertFalse(source.capabilities.venue_year_search)
        self.assertEqual(unsupported.papers, ())
        self.assertEqual(unsupported.coverage.missing_scopes, (VenueYear("ICLR", "2025"),))
        self.assertEqual(supported.papers[0].arxiv_id, "2501.00001")
        self.assertEqual(supported.papers[0].primary_pdf_url, "https://arxiv.org/pdf/2501.00001")
        self.assertFalse(supported.coverage.complete)

    def test_semantic_scholar_adds_arxiv_as_a_pdf_candidate(self) -> None:
        source = SemanticScholarSource(client=FakeSemanticScholarClient())
        result = source.search(SearchRequest(title="Unified Ranking", limit=5))

        self.assertIsInstance(source, SearchSource)
        self.assertEqual(len(result.papers), 1)
        self.assertEqual(
            result.papers[0].pdf_urls,
            (
                "https://doi.org/10.1000/example",
                "https://arxiv.org/pdf/2501.00001",
            ),
        )
        self.assertEqual(result.papers[0].primary_pdf_url, "https://arxiv.org/pdf/2501.00001")
        self.assertEqual(result.papers[0].to_paper().paper_id, "s2:s2-paper-id")

    def test_openalex_abstract_inverted_index_is_reconstructed(self) -> None:
        paper = Paper.from_openalex(
            {
                "id": "https://openalex.org/W1",
                "display_name": "Example",
                "abstract_inverted_index": {
                    "OpenAlex": [0],
                    "abstract": [1],
                    "works": [2],
                },
            }
        )
        self.assertEqual(paper.abstract, "OpenAlex abstract works")

    def test_dblp_filters_key_year_and_publication_type(self) -> None:
        source = DblpSource(client=FakeDblpClient(total=4))
        result = source.search(
            SearchRequest(scopes=(VenueYear("SIGKDD", "2025"),))
        )

        self.assertIsInstance(source, SearchSource)
        self.assertFalse(source.capabilities.provides_abstracts)
        self.assertEqual(len(result.papers), 1)
        self.assertEqual(result.papers[0].title, "A Good KDD Paper")
        self.assertEqual(result.papers[0].abstract, "")
        self.assertEqual(result.papers[0].doi, "10.1000/kdd-paper")
        self.assertEqual(result.papers[0].authors, ("Ada Lovelace",))
        self.assertEqual(result.papers[0].source_record_id, "conf/kdd/Author25")
        self.assertTrue(result.coverage.complete)

    def test_dblp_reports_the_search_cap(self) -> None:
        source = DblpSource(client=FakeDblpClient(total=1201, search_cap_reached=True))
        result = source.search(SearchRequest(scopes=(VenueYear("KDD", "2025"),)))
        self.assertFalse(result.coverage.complete)
        self.assertIn("dblp_search_cap_reached", {item.code for item in result.diagnostics})

    def test_semantic_scholar_enricher_prefers_doi_and_preserves_dblp_fields(self) -> None:
        client = FakeEnrichmentClient()
        enricher = SemanticScholarEnricher(client=client)
        source = PaperMeta(
            source="dblp",
            source_record_id="conf/kdd/Author25",
            title="A Good KDD Paper",
            authors=("Ada Lovelace",),
            year="2025",
            venue="KDD",
            doi="10.1000/kdd-paper",
            discovered_by=("dblp:KDD:2025",),
        )
        result = enricher.enrich(source)

        self.assertEqual(client.get_calls, ["DOI:10.1000/kdd-paper"])
        self.assertEqual(client.search_calls, [])
        self.assertEqual(result.status, "enriched")
        self.assertEqual(result.match_method, "doi")
        self.assertEqual(result.paper.source, "dblp")
        self.assertEqual(result.paper.venue, "KDD")
        self.assertEqual(result.paper.abstract, "This is the correct Semantic Scholar abstract for the KDD paper.")
        self.assertEqual(result.paper.s2_id, "correct-s2-id")
        self.assertIn("https://arxiv.org/pdf/2501.00001", result.paper.pdf_urls)

    def test_semantic_scholar_enricher_checks_top_five_title_results(self) -> None:
        client = FakeEnrichmentClient(identifier_result=None)
        enricher = SemanticScholarEnricher(client=client)
        source = PaperMeta(
            source="dblp",
            source_record_id="conf/kdd/Author25",
            title="A Good KDD Paper",
            authors=("Ada Lovelace",),
            year="2025",
            venue="KDD",
        )
        result = enricher.enrich(source)

        self.assertEqual(result.status, "enriched")
        self.assertEqual(result.match_method, "title")
        self.assertEqual(result.matched_title, "A Good KDD Paper")
        self.assertEqual(result.paper.abstract, "This is the correct Semantic Scholar abstract for the KDD paper.")

    def test_semantic_scholar_enricher_skips_sources_with_abstracts(self) -> None:
        client = FakeEnrichmentClient()
        enricher = SemanticScholarEnricher(client=client)
        source = PaperMeta(
            source="arxiv",
            source_record_id="2501.00001",
            title="A Good KDD Paper",
            abstract="arXiv already provides a complete and useful abstract for this paper.",
        )
        result = enricher.enrich(source)
        self.assertEqual(result.status, "skipped")
        self.assertEqual(client.get_calls, [])
        self.assertEqual(client.search_calls, [])

    def test_semantic_scholar_enricher_batches_identifier_records(self) -> None:
        client = FakeEnrichmentClient()
        enricher = SemanticScholarEnricher(client=client)
        missing = PaperMeta(
            source="dblp",
            source_record_id="conf/kdd/Author25",
            title="A Good KDD Paper",
            authors=("Ada Lovelace",),
            year="2025",
            venue="KDD",
            doi="10.1000/kdd-paper",
        )
        complete = PaperMeta(
            source="arxiv",
            source_record_id="2501.00002",
            title="Another Paper",
            abstract="This arXiv record already contains a complete abstract and needs no enrichment.",
            arxiv_id="2501.00002",
        )
        results = enricher.enrich_many([missing, complete])

        self.assertEqual(client.batch_calls, [["DOI:10.1000/kdd-paper"]])
        self.assertEqual(client.get_calls, [])
        self.assertEqual(results[0].match_method, "batch_doi")
        self.assertTrue(results[0].paper.abstract)
        self.assertEqual(results[1].status, "skipped")

    def test_semantic_scholar_enricher_records_batch_failure_before_title_fallback(self) -> None:
        client = FailingBatchEnrichmentClient()
        source = PaperMeta(
            source="dblp",
            source_record_id="conf/kdd/Author25",
            title="A Good KDD Paper",
            authors=("Ada Lovelace",),
            year="2025",
            doi="10.1000/kdd-paper",
        )

        result = SemanticScholarEnricher(client=client).enrich_many([source])[0]

        self.assertEqual(result.match_method, "title")
        self.assertTrue(result.paper.abstract)
        self.assertIn("batch_identifier_lookup_failed", [item.code for item in result.diagnostics])


class FakeOpenAlexClient:
    def __init__(self) -> None:
        self.search_calls: list[dict[str, str]] = []

    def search_works(self, *, query: str, year: str = "", venue: str = "", limit: int = 25) -> list[Paper]:
        self.search_calls.append({"query": query, "year": year, "venue": venue})
        return [
            Paper(
                paper_id="doi:10.1000/openalex",
                title="Recommendation at ICLR",
                year=year or "2025",
                venue=venue or "ICLR",
                abstract="An abstract from OpenAlex",
                doi="10.1000/openalex",
                openalex_id="https://openalex.org/W1",
                source="openalex",
                discovered_by="openalex_search",
                raw={
                    "best_oa_location": {"pdf_url": "https://repo.test/best.pdf"},
                    "locations": [
                        {"pdf_url": "https://repo.test/best.pdf"},
                        {"pdf_url": "https://repo.test/second.pdf"},
                    ],
                },
            )
        ]

    def get_by_identifier(self, identifier: PaperIdentifier) -> Paper | None:
        return None


class FakeArxivClient:
    def get_by_id(self, arxiv_id: str) -> Paper | None:
        return self._paper(arxiv_id)

    def search(self, *, query: str = "", title: str = "", year: str = "", limit: int = 25) -> list[Paper]:
        return [self._paper("2501.00001")]

    @staticmethod
    def _paper(arxiv_id: str) -> Paper:
        return Paper(
            paper_id=f"arxiv:{arxiv_id}",
            title="Unified Ranking",
            year="2025",
            venue="arXiv",
            abstract="An arXiv abstract",
            url=f"https://arxiv.org/abs/{arxiv_id}",
            pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
            arxiv_id=arxiv_id,
            source="arxiv",
            discovered_by="arxiv_search",
        )


class FakeSemanticScholarClient:
    def __init__(self) -> None:
        self.search_calls: list[tuple[str, str]] = []

    def search_title(self, title: str, *, limit: int = 5, year: str = "") -> list[Paper]:
        self.search_calls.append((title, year))
        return [self._paper()]

    def get_paper(self, paper_id: str) -> Paper | None:
        return self._paper()

    @staticmethod
    def _paper() -> Paper:
        return Paper(
            paper_id="s2:s2-paper-id",
            title="Unified Ranking",
            year="2025",
            abstract="A Semantic Scholar abstract",
            pdf_url="https://doi.org/10.1000/example",
            arxiv_id="2501.00001",
            s2_id="s2-paper-id",
            source="semantic_scholar",
            discovered_by="semantic_scholar_title_search",
        )


class FakeDblpClient:
    def __init__(self, *, total: int, search_cap_reached: bool = False) -> None:
        self.total = total
        self.search_cap_reached = search_cap_reached

    def search_venue_year(self, venue, year: str, *, limit=None):
        hits = [
            {
                "info": {
                    "key": "conf/kdd/Author25",
                    "title": "A Good KDD Paper.",
                    "year": "2025",
                    "venue": "KDD",
                    "type": "Conference and Workshop Papers",
                    "authors": {"author": {"text": "Ada Lovelace"}},
                    "ee": "https://doi.org/10.1000/kdd-paper",
                    "url": "https://dblp.org/rec/conf/kdd/Author25",
                }
            },
            {
                "info": {
                    "key": "conf/other/Wrong25",
                    "title": "Wrong Venue",
                    "year": "2025",
                    "type": "Conference and Workshop Papers",
                }
            },
            {
                "info": {
                    "key": "conf/kdd/2025-1",
                    "title": "KDD Proceedings",
                    "year": "2025",
                    "type": "Editorship",
                }
            },
            {
                "info": {
                    "key": "conf/kdd/Old24",
                    "title": "Wrong Year",
                    "year": "2024",
                    "type": "Conference and Workshop Papers",
                }
            },
        ]
        return hits, self.total, self.search_cap_reached


class FakeEnrichmentClient:
    def __init__(self, *, identifier_result="default") -> None:
        self.identifier_result = self._correct() if identifier_result == "default" else identifier_result
        self.get_calls: list[str] = []
        self.search_calls: list[tuple[str, int]] = []
        self.batch_calls: list[list[str]] = []

    def get_paper(self, paper_id: str):
        self.get_calls.append(paper_id)
        return self.identifier_result

    def get_papers(self, paper_ids):
        values = list(paper_ids)
        self.batch_calls.append(values)
        return [self.identifier_result for _ in values]

    def search_title(self, title: str, *, limit: int = 5):
        self.search_calls.append((title, limit))
        return [
            Paper(
                paper_id="s2:wrong",
                title="A Different KDD Paper",
                authors=["Someone Else"],
                year="2025",
                abstract="This abstract must never be attached to the source paper.",
                s2_id="wrong",
                source="semantic_scholar",
            ),
            self._correct(),
        ]

    @staticmethod
    def _correct() -> Paper:
        return Paper(
            paper_id="s2:correct-s2-id",
            title="A Good KDD Paper",
            authors=["Ada Lovelace"],
            year="2025",
            venue="KDD",
            abstract="This is the correct Semantic Scholar abstract for the KDD paper.",
            pdf_url="https://example.test/s2-candidate",
            doi="10.1000/kdd-paper",
            arxiv_id="2501.00001",
            s2_id="correct-s2-id",
            source="semantic_scholar",
            raw={"paperId": "correct-s2-id"},
        )


class RecordingSession:
    def __init__(self) -> None:
        self.params: dict[str, str] = {}

    def get(self, url, *, params, headers, timeout):
        self.params = dict(params)
        return RecordingResponse()


class RecordingResponse:
    status_code = 200

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return {"result": {"hits": {"@total": "0", "hit": []}}}


class FailingBatchEnrichmentClient(FakeEnrichmentClient):
    def get_papers(self, paper_ids):
        self.batch_calls.append(list(paper_ids))
        raise RuntimeError("temporary batch outage")


if __name__ == "__main__":
    unittest.main()
