from __future__ import annotations

import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

import requests

from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, normalize_title, stable_paper_id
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


ARXIV_API = "https://export.arxiv.org/api/query"


class ArxivClient:
    def __init__(self, *, cache_dir: str | Path | None = None, timeout: float = 30.0) -> None:
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout

    def get_by_id(self, arxiv_id: str) -> Paper | None:
        normalized = arxiv_id.strip().removeprefix("arxiv:").removesuffix(".pdf")
        cache_path = self.cache_dir / f"arxiv-{normalized.replace('/', '-')}.json" if self.cache_dir else None
        if cache_path and cache_path.exists():
            import json

            data = json.loads(cache_path.read_text(encoding="utf-8"))
            return Paper.from_dict(data)
        response = self.session.get(
            ARXIV_API,
            params={"id_list": normalized},
            headers={"User-Agent": "popipaper/0.2"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        root = ET.fromstring(response.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entry = root.find("atom:entry", ns)
        if entry is None:
            return None
        paper = _entry_to_paper(entry, normalized)
        if cache_path:
            write_json(cache_path, paper)
        return paper

    def search(
        self,
        *,
        query: str = "",
        title: str = "",
        year: str = "",
        limit: int = 25,
    ) -> list[Paper]:
        clauses: list[str] = []
        if title:
            clauses.append(f'ti:"{_escape_query(title)}"')
        elif query:
            clauses.append(f'all:"{_escape_query(query)}"')
        if year:
            clauses.append(f"submittedDate:[{year}01010000 TO {year}12312359]")
        if not clauses:
            return []
        response = self.session.get(
            ARXIV_API,
            params={
                "search_query": " AND ".join(clauses),
                "start": "0",
                "max_results": str(max(1, limit)),
                "sortBy": "relevance",
            },
            headers={"User-Agent": "popipaper/0.2"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        root = ET.fromstring(response.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        papers: list[Paper] = []
        for entry in root.findall("atom:entry", ns):
            arxiv_id = _entry_arxiv_id(entry)
            if arxiv_id:
                papers.append(_entry_to_paper(entry, arxiv_id))
        return papers


def _entry_to_paper(entry: ET.Element, arxiv_id: str) -> Paper:
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    title = " ".join((entry.findtext("atom:title", default="", namespaces=ns) or "").split())
    abstract = " ".join((entry.findtext("atom:summary", default="", namespaces=ns) or "").split())
    published = entry.findtext("atom:published", default="", namespaces=ns) or ""
    authors = [
        " ".join((author.findtext("atom:name", default="", namespaces=ns) or "").split())
        for author in entry.findall("atom:author", ns)
    ]
    pdf_url = ""
    for link in entry.findall("atom:link", ns):
        if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
            pdf_url = link.attrib.get("href", "")
            break
    return Paper(
        paper_id=stable_paper_id(arxiv_id=arxiv_id, title=title),
        title=title,
        authors=[author for author in authors if author],
        year=published[:4],
        venue="arXiv",
        abstract=abstract,
        url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=pdf_url or f"https://arxiv.org/pdf/{arxiv_id}",
        arxiv_id=arxiv_id,
        source="arxiv",
        discovered_by="arxiv_id",
        raw={},
    )


class ArxivSource(SearchSource):
    """arXiv adapter for ID lookup and preprint search.

    arXiv has no trustworthy formal-conference field. Formal venue scopes are
    reported as unsupported instead of being silently treated as arXiv venue
    coverage.
    """

    def __init__(self, *, client: ArxivClient | None = None) -> None:
        self.client = client or ArxivClient()

    @property
    def name(self) -> str:
        return "arxiv"

    @property
    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            title_search=True,
            keyword_search=True,
            venue_year_search=False,
            identifier_lookup=frozenset({"arxiv"}),
            exhaustive_venue_coverage=False,
            provides_abstracts=True,
            provides_pdf_candidates=True,
        )

    def search(self, request: SearchRequest) -> SearchResult:
        diagnostics: list[SearchDiagnostic] = []
        metas: list[PaperMeta] = []
        raw_count = 0
        limit = request.limit or 25

        for identifier in request.identifiers:
            if identifier.scheme != "arxiv":
                diagnostics.append(
                    SearchDiagnostic(
                        code="identifier_unsupported",
                        level="warning",
                        message=f"arXiv cannot resolve identifier scheme: {identifier.scheme}",
                        details={"scheme": identifier.scheme},
                    )
                )
                continue
            paper = self.client.get_by_id(identifier.value)
            raw_count += int(paper is not None)
            if paper:
                metas.append(_paper_meta_from_arxiv(paper))

        requested_scopes = _unique_scopes(request.scopes)
        supported_scopes: list[VenueYear] = []
        missing_scopes: list[VenueYear] = []
        for scope in requested_scopes:
            if _is_arxiv_venue(scope.venue):
                supported_scopes.append(scope)
            else:
                missing_scopes.append(scope)
                diagnostics.append(
                    SearchDiagnostic(
                        code="formal_venue_unsupported",
                        level="warning",
                        scope=scope,
                        message="arXiv cannot guarantee formal conference/year coverage.",
                    )
                )

        query = " ".join(request.search_terms)
        if supported_scopes:
            for scope in supported_scopes:
                rows = self.client.search(
                    query=query,
                    title=request.title,
                    year=scope.year,
                    limit=limit,
                )
                raw_count += len(rows)
                metas.extend(_filtered_meta(rows, request.title))
        elif not requested_scopes and (query or request.title):
            rows = self.client.search(query=query, title=request.title, limit=limit)
            raw_count += len(rows)
            metas.extend(_filtered_meta(rows, request.title))
        elif not request.identifiers and not requested_scopes:
            diagnostics.append(
                SearchDiagnostic(
                    code="query_required",
                    level="warning",
                    message="arXiv requires a title, query, keyword, or arXiv identifier.",
                )
            )

        metas = _deduplicate_meta(metas)
        truncated = len(metas) > limit
        if truncated:
            metas = metas[:limit]
        if supported_scopes:
            diagnostics.append(
                SearchDiagnostic(
                    code="online_coverage_not_exhaustive",
                    message="arXiv search results are limited online results, not a complete formal venue snapshot.",
                    details={"limit": limit},
                )
            )
        exact_identifiers_only = bool(request.identifiers) and not (request.title or query or requested_scopes)
        return SearchResult(
            source=self.name,
            papers=tuple(metas),
            coverage=SearchCoverage(
                requested_scopes=requested_scopes,
                covered_scopes=tuple(supported_scopes),
                missing_scopes=tuple(missing_scopes),
                complete=exact_identifiers_only and not missing_scopes,
            ),
            diagnostics=tuple(diagnostics),
            raw_count=raw_count,
            filtered_count=len(metas),
            truncated=truncated,
        )


def _paper_meta_from_arxiv(paper: Paper) -> PaperMeta:
    return PaperMeta.from_paper(
        paper,
        source_record_id=paper.arxiv_id or paper.paper_id,
    )


def _filtered_meta(papers: Iterable[Paper], title: str) -> list[PaperMeta]:
    result: list[PaperMeta] = []
    for paper in papers:
        if title and not _similar_title(title, paper.title):
            continue
        result.append(_paper_meta_from_arxiv(paper))
    return result


def _entry_arxiv_id(entry: ET.Element) -> str:
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    value = entry.findtext("atom:id", default="", namespaces=ns) or ""
    return value.rsplit("/abs/", 1)[-1].strip()


def _escape_query(value: str) -> str:
    return " ".join(value.replace('"', " ").split())


def _is_arxiv_venue(value: str) -> bool:
    return normalize_title(value) in {"arxiv", "cornell university arxiv"}


def _similar_title(left: str, right: str) -> bool:
    normalized_left = normalize_title(left)
    normalized_right = normalize_title(right)
    if normalized_left in normalized_right or normalized_right in normalized_left:
        return True
    return SequenceMatcher(None, normalized_left, normalized_right).ratio() >= 0.82


def _deduplicate_meta(papers: Iterable[PaperMeta]) -> list[PaperMeta]:
    result: list[PaperMeta] = []
    seen: set[str] = set()
    for paper in papers:
        key = paper.arxiv_id.casefold() or normalize_title(paper.title)
        if key and key not in seen:
            seen.add(key)
            result.append(paper)
    return result


def _unique_scopes(scopes: Iterable[VenueYear]) -> tuple[VenueYear, ...]:
    return tuple(dict.fromkeys(scopes))
