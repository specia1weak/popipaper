from __future__ import annotations

import xml.etree.ElementTree as ET
import json
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

import requests

from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, normalize_title, stable_hash, stable_paper_id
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
from popipaper.sources.targets import SearchPolicy, SearchTarget, SourceQuery, SourceSearchPlan


ARXIV_API = "https://export.arxiv.org/api/query"
ARXIV_MAX_PAGE_SIZE = 2000
ARXIV_MAX_QUERY_RESULTS = 30000


@dataclass(frozen=True)
class ArxivPage:
    papers: tuple[Paper, ...]
    total_results: int
    start: int
    items_per_page: int


class ArxivClient:
    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        timeout: float = 30.0,
        polite_delay: float = 3.0,
    ) -> None:
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout
        self.polite_delay = max(0.0, polite_delay)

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
        page = self.search_query(
            " AND ".join(clauses),
            start=0,
            max_results=max(1, min(limit, ARXIV_MAX_PAGE_SIZE)),
            sort_by="relevance",
        )
        return list(page.papers)

    def search_query(
        self,
        query_text: str,
        *,
        start: int = 0,
        max_results: int = 100,
        sort_by: str = "relevance",
        sort_order: str = "descending",
    ) -> ArxivPage:
        page_size = max(1, min(int(max_results), ARXIV_MAX_PAGE_SIZE))
        cache_path = self._query_cache_path(query_text, start, page_size, sort_by, sort_order)
        if cache_path and cache_path.exists():
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            return ArxivPage(
                papers=tuple(Paper.from_dict(row) for row in payload.get("papers") or ()),
                total_results=int(payload.get("total_results") or 0),
                start=int(payload.get("start") or start),
                items_per_page=int(payload.get("items_per_page") or 0),
            )
        response = self.session.get(
            ARXIV_API,
            params={
                "search_query": query_text,
                "start": str(max(0, start)),
                "max_results": str(page_size),
                "sortBy": sort_by,
                "sortOrder": sort_order,
            },
            headers={"User-Agent": "popipaper/0.2"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        root = ET.fromstring(response.text)
        ns = {
            "atom": "http://www.w3.org/2005/Atom",
            "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
        }
        papers: list[Paper] = []
        for entry in root.findall("atom:entry", ns):
            arxiv_id = _entry_arxiv_id(entry)
            if arxiv_id:
                papers.append(_entry_to_paper(entry, arxiv_id))
        page = ArxivPage(
            papers=tuple(papers),
            total_results=_xml_int(root.findtext("opensearch:totalResults", default="0", namespaces=ns)),
            start=_xml_int(root.findtext("opensearch:startIndex", default=str(start), namespaces=ns)),
            items_per_page=_xml_int(
                root.findtext("opensearch:itemsPerPage", default=str(len(papers)), namespaces=ns)
            ),
        )
        if cache_path:
            write_json(
                cache_path,
                {
                    "query_text": query_text,
                    "total_results": page.total_results,
                    "start": page.start,
                    "items_per_page": page.items_per_page,
                    "papers": page.papers,
                },
            )
        return page

    def _query_cache_path(
        self,
        query_text: str,
        start: int,
        page_size: int,
        sort_by: str,
        sort_order: str,
    ) -> Path | None:
        if not self.cache_dir:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        key = stable_hash(
            f"{query_text}|{start}|{page_size}|{sort_by}|{sort_order}",
            length=20,
        )
        return self.cache_dir / f"arxiv-query-{key}.json"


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

    def plan(self, target: SearchTarget, policy: SearchPolicy) -> SourceSearchPlan:
        request = target.to_request(policy)
        diagnostics: list[SearchDiagnostic] = []
        formal_scopes = tuple(scope for scope in target.scopes if not _is_arxiv_venue(scope.venue))
        supported_scopes = tuple(scope for scope in target.scopes if _is_arxiv_venue(scope.venue))
        for scope in formal_scopes:
            diagnostics.append(
                SearchDiagnostic(
                    code="formal_venue_unsupported",
                    level="warning",
                    scope=scope,
                    message="arXiv cannot compile a complete formal venue/year search plan.",
                )
            )
        queries = _compile_arxiv_queries(target, policy)
        if queries and policy.max_results_per_source is None:
            diagnostics.append(
                SearchDiagnostic(
                    code="default_result_budget",
                    message="arXiv target search defaults to the top 25 deduplicated records.",
                    details={"default_limit": 25},
                )
            )
        return SourceSearchPlan(
            source=self.name,
            target_id=target.target_id,
            target_version=target.version,
            target_hash=target.content_hash,
            request=request,
            queries=queries,
            expected_coverage=SearchCoverage(
                requested_scopes=target.scopes,
                covered_scopes=supported_scopes,
                missing_scopes=formal_scopes,
                complete=bool(target.seed_identifiers) and not queries and not formal_scopes,
            ),
            diagnostics=tuple(diagnostics),
        )

    def execute(self, plan: SourceSearchPlan) -> SearchResult:
        if not plan.queries:
            return self.search(plan.request)

        diagnostics = list(plan.diagnostics)
        metas: list[PaperMeta] = []
        raw_count = 0
        result_budget = plan.request.limit or 25
        request_count = 0
        query_totals: dict[str, int] = {}
        truncated = False

        for identifier in plan.request.identifiers:
            if identifier.scheme != "arxiv":
                continue
            try:
                paper = self.client.get_by_id(identifier.value)
            except Exception as exc:
                diagnostics.append(
                    SearchDiagnostic(
                        code="identifier_lookup_failed",
                        level="warning",
                        message=f"arXiv identifier lookup failed: {exc}",
                        details={"identifier": identifier.value},
                    )
                )
                continue
            raw_count += int(paper is not None)
            if paper:
                metas.append(_paper_meta_from_arxiv(paper))

        states = [
            {"query": query, "start": 0, "returned": 0, "done": False}
            for query in plan.queries
        ]
        while len(metas) < result_budget:
            active = [state for state in states if not state["done"]]
            if not active:
                break
            made_request = False
            for active_index, state in enumerate(active):
                if len(metas) >= result_budget:
                    break
                query = state["query"]
                start = int(state["start"])
                if start >= ARXIV_MAX_QUERY_RESULTS:
                    state["done"] = True
                    continue
                remaining = result_budget - len(metas)
                remaining_queries = max(1, len(active) - active_index)
                fair_share = max(1, (remaining + remaining_queries - 1) // remaining_queries)
                page_size = min(query.page_size, fair_share, ARXIV_MAX_PAGE_SIZE)
                polite_delay = float(getattr(self.client, "polite_delay", 3.0))
                if request_count and polite_delay:
                    time.sleep(polite_delay)
                try:
                    page = self.client.search_query(
                        query.query_text,
                        start=start,
                        max_results=page_size,
                        sort_by=str(query.filters.get("sort_by") or "relevance"),
                        sort_order=str(query.filters.get("sort_order") or "descending"),
                    )
                except Exception as exc:
                    diagnostics.append(
                        SearchDiagnostic(
                            code="source_error",
                            level="error",
                            message=f"arXiv query {query.query_id} failed: {exc}",
                            details={"query_id": query.query_id, "query_text": query.query_text},
                        )
                    )
                    state["done"] = True
                    continue
                made_request = True
                request_count += 1
                query_totals[query.query_id] = page.total_results
                raw_count += len(page.papers)
                state["returned"] = int(state["returned"]) + len(page.papers)
                state["start"] = start + len(page.papers)
                metas.extend(
                    _paper_meta_from_arxiv(paper)
                    for paper in page.papers
                    if not plan.request.title or _similar_title(plan.request.title, paper.title)
                )
                metas = _deduplicate_meta(metas)
                if (
                    not page.papers
                    or len(page.papers) < page_size
                    or int(state["start"]) >= page.total_results
                    or int(state["start"]) >= ARXIV_MAX_QUERY_RESULTS
                ):
                    state["done"] = True
            if not made_request:
                break

        truncated = len(metas) >= result_budget or any(
            query_totals.get(state["query"].query_id, 0) > int(state["returned"])
            for state in states
        )

        if truncated:
            diagnostics.append(
                SearchDiagnostic(
                    code="result_truncated",
                    level="warning",
                    message="arXiv target search stopped at the configured deduplicated result budget.",
                    details={
                        "result_budget": result_budget,
                        "query_totals": query_totals,
                        "request_count": request_count,
                    },
                )
            )
        diagnostics.append(
            SearchDiagnostic(
                code="online_coverage_not_exhaustive",
                message="arXiv keyword search is metadata-field recall, not exhaustive semantic or formal-venue coverage.",
                details={"query_count": len(plan.queries), "request_count": request_count},
            )
        )
        return SearchResult(
            source=self.name,
            papers=tuple(metas[:result_budget]),
            coverage=plan.expected_coverage,
            diagnostics=tuple(diagnostics),
            raw_count=raw_count,
            filtered_count=min(len(metas), result_budget),
            truncated=truncated,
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


def _compile_arxiv_queries(target: SearchTarget, policy: SearchPolicy) -> tuple[SourceQuery, ...]:
    base_clauses: list[str] = []
    if target.subject_categories:
        categories = " OR ".join(f"cat:{_escape_query(value)}" for value in target.subject_categories)
        base_clauses.append(f"({categories})")

    exclusion_clause = ""
    excluded = target.excluded_terms[:8]
    if excluded:
        exclusion_clause = " ANDNOT (" + " OR ".join(
            f'ti:"{_escape_query(term)}" OR abs:"{_escape_query(term)}"'
            for term in excluded
        ) + ")"

    content_clauses: list[tuple[str, str]] = []
    for title in target.seed_titles:
        content_clauses.append(("title", f'ti:"{_escape_query(title)}"'))

    topic_clause = _arxiv_field_phrase(target.topic) if target.topic else ""
    if topic_clause:
        content_clauses.append(("topic-phrase", topic_clause))

    required_group_clauses = [
        "(" + " OR ".join(_arxiv_field_phrase(term) for term in group.terms[:8]) + ")"
        for group in target.required_concepts
        if group.terms
    ]
    core_parts = [value for value in (topic_clause, *required_group_clauses) if value]
    if required_group_clauses:
        content_clauses.append(("required-concepts", " AND ".join(core_parts)))

    optional_terms = [
        term
        for group in target.optional_concepts
        for term in group.terms
    ][:12]
    optional_anchor = " AND ".join(core_parts) if core_parts else ""
    for index, term in enumerate(optional_terms, start=1):
        optional_clause = _arxiv_field_phrase(term)
        content_clauses.append(
            (
                f"optional-{index}",
                f"{optional_anchor} AND {optional_clause}" if optional_anchor else optional_clause,
            )
        )

    topic_tokens = [part for part in normalize_title(target.topic).split() if len(part) >= 3]
    if len(topic_tokens) > 1:
        token_clause = " AND ".join(
            f"(ti:{_escape_query(token)} OR abs:{_escape_query(token)})"
            for token in topic_tokens[:6]
        )
        content_clauses.append(("topic-token-and", token_clause))

    unique_content: list[tuple[str, str]] = []
    seen_content: set[str] = set()
    for name, clause in content_clauses:
        normalized = " ".join(clause.split())
        if normalized not in seen_content:
            seen_content.add(normalized)
            unique_content.append((name, clause))
    content_clauses = unique_content[:48]

    if not content_clauses and base_clauses:
        content_clauses.append(("category", ""))
    if not content_clauses:
        return ()

    years = target.submitted_years or ("",)
    queries: list[SourceQuery] = []
    result_limit = policy.max_results_per_source or 25
    page_size = min(policy.page_size, ARXIV_MAX_PAGE_SIZE, result_limit)
    for clause_name, content_clause in content_clauses:
        for year in years:
            clauses = [value for value in (content_clause, *base_clauses) if value]
            if year:
                clauses.append(f"submittedDate:[{year}01010000 TO {year}12312359]")
            query_text = " AND ".join(clauses) + exclusion_clause
            query_id = "arxiv-" + stable_hash(f"{target.content_hash}|{clause_name}|{year}", length=12)
            queries.append(
                SourceQuery(
                    query_id=query_id,
                    source="arxiv",
                    kind="title" if clause_name == "title" else "metadata_boolean",
                    query_text=query_text,
                    filters={"sort_by": "relevance", "sort_order": "descending"},
                    expected_scopes=target.scopes,
                    coverage_intent="best_effort",
                    page_size=page_size,
                    max_results=result_limit,
                    target_version=target.version,
                )
            )
    return tuple(queries)


def _xml_int(value: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _arxiv_field_phrase(value: str) -> str:
    escaped = _escape_query(value)
    return f'(ti:"{escaped}" OR abs:"{escaped}")'
