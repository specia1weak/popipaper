from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from popipaper.core.models import Paper, ScreeningDecision
from popipaper.literature.pdf_materialize import _materialize_one
from popipaper.sources.base import PaperMeta


class PdfCandidateTests(unittest.TestCase):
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
                pdf_candidates=("https://bad.test/landing", "https://good.test/paper.pdf"),
            )

        self.assertEqual(result["kind"], "manifest")
        self.assertEqual(result["data"]["source_path"], "https://good.test/paper.pdf")
        self.assertEqual(session.urls, ["https://bad.test/landing", "https://good.test/paper.pdf"])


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


if __name__ == "__main__":
    unittest.main()
