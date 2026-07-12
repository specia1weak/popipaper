from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from popipaper.core.models import Paper, ScreeningDecision
from popipaper.core.workspace import Workspace
from popipaper.literature.pdf_materialize import _materialize_one, materialize_workspace_pdfs
from popipaper.sources.base import PaperMeta


class PdfCandidateTests(unittest.TestCase):
    def test_workspace_only_resolves_dois_for_selected_papers(self) -> None:
        selected = Paper(paper_id="doi:10.1000/selected", title="Selected", doi="10.1000/selected")
        rejected = Paper(paper_id="doi:10.1000/rejected", title="Rejected", doi="10.1000/rejected")
        openalex = FakeOpenAlexClient(())
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("selection-test", root=Path(tmp))
            workspace.upsert_papers([selected, rejected])
            workspace.upsert_screenings(
                [
                    _decision(selected),
                    ScreeningDecision(
                        paper_id=rejected.paper_id,
                        score=2,
                        label="irrelevant",
                        category="test",
                        reason="test",
                    ),
                ]
            )

            result = materialize_workspace_pdfs(
                workspace,
                min_score=4,
                use_zotero=False,
                request_delay=0,
                openalex_client=openalex,
            )

        self.assertEqual(openalex.dois, ["10.1000/selected"])
        self.assertEqual(result.selected_count, 1)
        self.assertEqual(result.missing_count, 1)

    def test_paper_meta_ranks_direct_arxiv_pdf_above_doi_landing_page(self) -> None:
        meta = PaperMeta(
            source="semantic_scholar",
            source_record_id="s2",
            title="Candidate Ranking",
            pdf_urls=(
                "https://doi.org/10.1000/example",
                "https://example.test/download.pdf",
                "https://arxiv.org/pdf/2501.00001",
            ),
        )
        self.assertEqual(meta.primary_pdf_url, "https://arxiv.org/pdf/2501.00001")
        self.assertEqual(meta.ranked_pdf_urls[-1], "https://doi.org/10.1000/example")

    def test_materializer_falls_through_invalid_candidate_to_valid_pdf(self) -> None:
        paper = Paper(paper_id="title:test", title="Candidate Fallback", year="2025")
        decision = ScreeningDecision(
            paper_id=paper.paper_id,
            score=4,
            label="relevant",
            category="test",
            reason="test",
        )
        session = CandidateSession()
        with tempfile.TemporaryDirectory() as tmp:
            result = _materialize_one(
                paper=paper,
                decision=decision,
                pdf_dir=Path(tmp),
                client=object(),
                http_session=session,
                use_zotero=False,
                download=True,
                force=False,
                pdf_candidates=(
                    "https://bad.test/landing",
                    "https://good.test/paper.pdf",
                ),
            )

        self.assertEqual(result["kind"], "manifest")
        self.assertEqual(result["data"]["source_path"], "https://good.test/paper.pdf")
        self.assertEqual(session.urls, ["https://bad.test/landing", "https://good.test/paper.pdf"])

    def test_doi_only_paper_uses_openalex_open_pdf_fallback(self) -> None:
        paper = Paper(
            paper_id="doi:10.1000/open",
            title="OpenAlex DOI Fallback",
            year="2025",
            doi="10.1000/open",
        )
        decision = _decision(paper)
        openalex = FakeOpenAlexClient(("https://repository.test/open.pdf",))
        session = CandidateSession()
        with tempfile.TemporaryDirectory() as tmp:
            result = _materialize_one(
                paper=paper,
                decision=decision,
                pdf_dir=Path(tmp),
                client=object(),
                http_session=session,
                use_zotero=False,
                download=True,
                force=False,
                openalex_client=openalex,
            )

        self.assertEqual(result["kind"], "manifest")
        self.assertEqual(result["data"]["source_kind"], "openalex_doi")
        self.assertEqual(openalex.dois, ["10.1000/open"])
        self.assertEqual(session.urls, ["https://repository.test/open.pdf"])

    def test_existing_arxiv_pdf_does_not_call_openalex(self) -> None:
        paper = Paper(
            paper_id="arxiv:2501.00001",
            title="Existing Direct PDF",
            year="2025",
            doi="10.1000/also-has-doi",
            arxiv_id="2501.00001",
        )
        openalex = FakeOpenAlexClient(("https://repository.test/unused.pdf",))
        session = CandidateSession()
        with tempfile.TemporaryDirectory() as tmp:
            result = _materialize_one(
                paper=paper,
                decision=_decision(paper),
                pdf_dir=Path(tmp),
                client=object(),
                http_session=session,
                use_zotero=False,
                download=True,
                force=False,
                pdf_candidates=("https://arxiv.org/pdf/2501.00001",),
                openalex_client=openalex,
            )

        self.assertEqual(result["kind"], "manifest")
        self.assertEqual(openalex.dois, [])
        self.assertEqual(session.urls, ["https://arxiv.org/pdf/2501.00001"])

    def test_openalex_without_pdf_preserves_manual_download_handoff(self) -> None:
        paper = Paper(
            paper_id="doi:10.1000/closed",
            title="Manual Download Needed",
            authors=["Ada Lovelace"],
            year="2024",
            venue="TestConf",
            doi="10.1000/closed",
        )
        openalex = FakeOpenAlexClient(())
        with tempfile.TemporaryDirectory() as tmp:
            result = _materialize_one(
                paper=paper,
                decision=_decision(paper),
                pdf_dir=Path(tmp),
                client=object(),
                http_session=CandidateSession(),
                use_zotero=False,
                download=True,
                force=False,
                openalex_client=openalex,
            )

        self.assertEqual(result["kind"], "missing")
        self.assertEqual(result["data"]["manual_doi_url"], "https://doi.org/10.1000/closed")
        self.assertEqual(result["data"]["authors"], "Ada Lovelace")
        self.assertIn("found no open PDF", result["data"]["failure_reason"])

    def test_failed_openalex_candidate_keeps_error_and_missing_handoff(self) -> None:
        paper = Paper(
            paper_id="doi:10.1000/broken",
            title="Broken Open PDF",
            doi="10.1000/broken",
        )
        openalex = FakeOpenAlexClient(("https://bad.test/open.pdf",))
        with tempfile.TemporaryDirectory() as tmp:
            result = _materialize_one(
                paper=paper,
                decision=_decision(paper),
                pdf_dir=Path(tmp),
                client=object(),
                http_session=CandidateSession(),
                use_zotero=False,
                download=True,
                force=False,
                openalex_client=openalex,
            )

        self.assertEqual(result["kind"], "error")
        self.assertEqual(result["missing"]["manual_doi_url"], "https://doi.org/10.1000/broken")
        self.assertEqual(result["data"]["openalex_lookup"], "resolved")
        self.assertEqual(result["data"]["pdf_candidates"], ["https://bad.test/open.pdf"])


class CandidateSession:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        if "bad.test" in url:
            return CandidateResponse(b"<html>not a pdf</html>", "text/html")
        return CandidateResponse(b"%PDF-1.7\nvalid", "application/pdf")


class CandidateResponse:
    status_code = 200

    def __init__(self, content: bytes, content_type: str) -> None:
        self.content = content
        self.headers = {"content-type": content_type}

    def raise_for_status(self) -> None:
        return None


class FakeOpenAlexClient:
    def __init__(self, urls: tuple[str, ...]) -> None:
        self.urls = urls
        self.dois: list[str] = []

    def find_open_pdf_urls_by_doi(self, doi: str) -> tuple[str, ...]:
        self.dois.append(doi)
        return self.urls


def _decision(paper: Paper) -> ScreeningDecision:
    return ScreeningDecision(
        paper_id=paper.paper_id,
        score=4,
        label="relevant",
        category="test",
        reason="test",
    )


if __name__ == "__main__":
    unittest.main()
