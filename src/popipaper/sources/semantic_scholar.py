from __future__ import annotations

import json
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

import requests

from popipaper.core.config import Settings
from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, normalize_title, stable_hash
from popipaper.sources.base import (
    PaperMeta,
    SearchCoverage,
    SearchDiagnostic,
    SearchRequest,
    SearchResult,
    SearchSource,
    SourceCapabilities,
)
from popipaper.sources.targets import SearchPolicy, SearchTarget, SourceQuery, SourceSearchPlan


BASE_URL = "https://api.semanticscholar.org/graph/v1"
PAPER_FIELDS = ",".join(
    [
        "paperId",
        "externalIds",
        "title",
        "abstract",
        "year",
        "venue",
        "authors",
        "url",
        "openAccessPdf",
        "citationCount",
        "referenceCount",
        "fieldsOfStudy",
        "publicationTypes",
    ]
)
CITING_FIELDS = ",".join(
    [
        "contexts",
        "intents",
        "isInfluential",
        "citingPaper.paperId",
        "citingPaper.externalIds",
        "citingPaper.title",
        "citingPaper.abstract",
        "citingPaper.year",
        "citingPaper.venue",
        "citingPaper.authors",
        "citingPaper.url",
        "citingPaper.openAccessPdf",
        "citingPaper.citationCount",
        "citingPaper.referenceCount",
        "citingPaper.fieldsOfStudy",
    ]
)
REFERENCE_FIELDS = ",".join(
    [
        "contexts",
        "intents",
        "isInfluential",
        "citedPaper.paperId",
        "citedPaper.externalIds",
        "citedPaper.title",
        "citedPaper.abstract",
        "citedPaper.year",
        "citedPaper.venue",
        "citedPaper.authors",
        "citedPaper.url",
        "citedPaper.openAccessPdf",
        "citedPaper.citationCount",
        "citedPaper.referenceCount",
        "citedPaper.fieldsOfStudy",
    ]
)


class SemanticScholarError(RuntimeError):
    pass


class SemanticScholarClient:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        cache_dir: str | Path | None = None,
        timeout: float = 30.0,
        request_delay: float = 0.2,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout
        self.request_delay = request_delay

    def resolve_title(self, title: str, *, min_similarity: float = 0.82) -> Paper | None:
        candidates = self.search_title(title, limit=5)
        if not candidates:
            return None
        ranked = sorted(
            candidates,
            key=lambda paper: _title_similarity(title, paper.title),
            reverse=True,
        )
        best = ranked[0]
        if _title_similarity(title, best.title) >= min_similarity:
            return best
        return best if normalize_title(title) in normalize_title(best.title) or normalize_title(best.title) in normalize_title(title) else None

    def search_title(self, title: str, *, limit: int = 5, year: str = "") -> list[Paper]:
        params = {"query": title, "limit": str(limit), "fields": PAPER_FIELDS}
        if year:
            params["year"] = year
        payload = self._get(
            "/paper/search",
            params=params,
            cache_key=f"search-title-{title}-{limit}-{year}",
        )
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        return [
            Paper.from_semantic_scholar(row, discovered_by="semantic_scholar_title_search")
            for row in rows
            if isinstance(row, dict) and row.get("title")
        ]

    def get_paper(self, paper_id: str) -> Paper | None:
        source_id = strip_s2_prefix(paper_id)
        payload = self._get(
            f"/paper/{quote(source_id, safe=':')}",
            params={"fields": PAPER_FIELDS},
            cache_key=f"paper-{source_id}",
        )
        if not isinstance(payload, dict) or not payload.get("title"):
            return None
        return Paper.from_semantic_scholar(payload, discovered_by="semantic_scholar_detail")

    def get_papers(self, paper_ids: Iterable[str], *, batch_size: int = 500) -> list[Paper | None]:
        identifiers = [strip_s2_prefix(str(paper_id).strip()) for paper_id in paper_ids if str(paper_id).strip()]
        papers: list[Paper | None] = []
        for start in range(0, len(identifiers), max(1, min(batch_size, 500))):
            batch = identifiers[start : start + max(1, min(batch_size, 500))]
            payload = self._post(
                "/paper/batch",
                params={"fields": PAPER_FIELDS},
                json_body={"ids": batch},
                cache_key="paper-batch-" + "|".join(batch),
            )
            rows = payload if isinstance(payload, list) else []
            for row in rows:
                if isinstance(row, dict) and row.get("title"):
                    papers.append(Paper.from_semantic_scholar(row, discovered_by="semantic_scholar_batch_detail"))
                else:
                    papers.append(None)
            if len(rows) < len(batch):
                papers.extend([None] * (len(batch) - len(rows)))
        return papers

    def get_citations(self, paper_id: str, *, limit: int = 100) -> list[Paper]:
        source_id = strip_s2_prefix(paper_id)
        papers: list[Paper] = []
        offset = 0
        while len(papers) < limit:
            page_limit = min(100, limit - len(papers))
            payload = self._get(
                f"/paper/{quote(source_id, safe=':')}/citations",
                params={"fields": CITING_FIELDS, "limit": str(page_limit), "offset": str(offset)},
                cache_key=f"citations-{source_id}-{offset}-{page_limit}",
            )
            data = payload.get("data", []) if isinstance(payload, dict) else []
            for item in data:
                if not isinstance(item, dict):
                    continue
                citing = item.get("citingPaper")
                if isinstance(citing, dict) and citing.get("title"):
                    raw = dict(citing)
                    raw["_citation_contexts"] = item.get("contexts", [])
                    raw["_citation_intents"] = item.get("intents", [])
                    raw["_is_influential_citation"] = item.get("isInfluential", False)
                    papers.append(Paper.from_semantic_scholar(raw, discovered_by=f"cites:{paper_id}"))
                    if len(papers) >= limit:
                        break
            next_offset = payload.get("next") if isinstance(payload, dict) else None
            if next_offset is None or not data:
                break
            try:
                offset = int(next_offset)
            except (TypeError, ValueError):
                break
        return papers

    def get_references(self, paper_id: str, *, limit: int = 100) -> list[Paper]:
        source_id = strip_s2_prefix(paper_id)
        papers: list[Paper] = []
        offset = 0
        while len(papers) < limit:
            page_limit = min(100, limit - len(papers))
            payload = self._get(
                f"/paper/{quote(source_id, safe=':')}/references",
                params={"fields": REFERENCE_FIELDS, "limit": str(page_limit), "offset": str(offset)},
                cache_key=f"references-{source_id}-{offset}-{page_limit}",
            )
            data = payload.get("data", []) if isinstance(payload, dict) else []
            for item in data:
                if not isinstance(item, dict):
                    continue
                cited = item.get("citedPaper")
                if isinstance(cited, dict) and cited.get("title"):
                    raw = dict(cited)
                    raw["_reference_contexts"] = item.get("contexts", [])
                    raw["_reference_intents"] = item.get("intents", [])
                    raw["_is_influential_reference"] = item.get("isInfluential", False)
                    papers.append(Paper.from_semantic_scholar(raw, discovered_by=f"referenced_by:{paper_id}"))
                    if len(papers) >= limit:
                        break
            next_offset = payload.get("next") if isinstance(payload, dict) else None
            if next_offset is None or not data:
                break
            try:
                offset = int(next_offset)
            except (TypeError, ValueError):
                break
        return papers

    def _get(self, path: str, *, params: dict[str, str], cache_key: str) -> dict[str, object]:
        cache_path = self._cache_path(cache_key)
        if cache_path and cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))

        headers = {"User-Agent": "popipaper/0.2"}
        if self.settings.semantic_scholar_api_key:
            headers["x-api-key"] = self.settings.semantic_scholar_api_key

        url = f"{BASE_URL}/{path.lstrip('/')}"
        for attempt in range(3):
            response = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            if response.status_code == 429 and attempt < 2:
                time.sleep(_retry_after(response, attempt))
                continue
            if response.status_code >= 500 and attempt < 2:
                time.sleep(2.0 + attempt)
                continue
            if not response.ok:
                raise SemanticScholarError(f"Semantic Scholar HTTP {response.status_code}: {response.text[:500]}")
            payload = response.json()
            if cache_path:
                write_json(cache_path, payload)
            if self.request_delay > 0:
                time.sleep(self.request_delay)
            return payload
        raise SemanticScholarError(f"Semantic Scholar request failed after retries: {url}")

    def _post(
        self,
        path: str,
        *,
        params: dict[str, str],
        json_body: dict[str, object],
        cache_key: str,
    ) -> object:
        cache_path = self._cache_path(cache_key)
        if cache_path and cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))

        headers = {"User-Agent": "popipaper/0.2"}
        if self.settings.semantic_scholar_api_key:
            headers["x-api-key"] = self.settings.semantic_scholar_api_key
        url = f"{BASE_URL}/{path.lstrip('/')}"
        for attempt in range(3):
            response = self.session.post(
                url,
                params=params,
                json=json_body,
                headers=headers,
                timeout=self.timeout,
            )
            if response.status_code == 429 and attempt < 2:
                time.sleep(_retry_after(response, attempt))
                continue
            if response.status_code >= 500 and attempt < 2:
                time.sleep(2.0 + attempt)
                continue
            if not response.ok:
                raise SemanticScholarError(f"Semantic Scholar HTTP {response.status_code}: {response.text[:500]}")
            payload = response.json()
            if cache_path:
                write_json(cache_path, payload)
            if self.request_delay > 0:
                time.sleep(self.request_delay)
            return payload
        raise SemanticScholarError(f"Semantic Scholar request failed after retries: {url}")

    def _cache_path(self, cache_key: str) -> Path | None:
        if not self.cache_dir:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return self.cache_dir / f"{stable_hash(cache_key, length=20)}.json"


def strip_s2_prefix(value: str) -> str:
    return value.removeprefix("s2:")


def _title_similarity(left: str, right: str) -> float:
    return SequenceMatcher(None, normalize_title(left), normalize_title(right)).ratio()


def _retry_after(response: requests.Response, attempt: int) -> float:
    retry_after = response.headers.get("retry-after")
    if retry_after:
        try:
            return min(60.0, max(1.0, float(retry_after)))
        except ValueError:
            pass
    return min(30.0, 3.0 * (attempt + 1))


class SemanticScholarSource(SearchSource):
    """Semantic Scholar adapter for title/query search and ID enrichment."""

    IDENTIFIER_PREFIXES = {
        "arxiv": "ARXIV:",
        "doi": "DOI:",
        "pubmed": "PMID:",
        "corpusid": "CorpusID:",
        "s2": "",
    }

    def __init__(self, *, client: SemanticScholarClient | None = None) -> None:
        self.client = client or SemanticScholarClient()

    @property
    def name(self) -> str:
        return "semantic_scholar"

    @property
    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            title_search=True,
            keyword_search=True,
            venue_year_search=False,
            identifier_lookup=frozenset(self.IDENTIFIER_PREFIXES),
            exhaustive_venue_coverage=False,
            provides_abstracts=True,
            provides_pdf_candidates=True,
        )

    def plan(self, target: SearchTarget, policy: SearchPolicy) -> SourceSearchPlan:
        request = target.to_request(policy)
        queries: list[SourceQuery] = []
        for identifier in request.identifiers:
            prefix = self.IDENTIFIER_PREFIXES.get(identifier.scheme, "")
            queries.append(
                SourceQuery(
                    query_id="s2-" + stable_hash(f"{identifier.scheme}:{identifier.value}", length=12),
                    source=self.name,
                    kind="identifier_lookup",
                    query_text=prefix + identifier.value,
                    coverage_intent="exact_lookup",
                    max_results=1,
                    target_version=target.version,
                )
            )
        query_text = request.title or " ".join(request.search_terms)
        if query_text and not target.scopes:
            queries.append(
                SourceQuery(
                    query_id="s2-" + stable_hash(query_text, length=12),
                    source=self.name,
                    kind="title" if request.title else "free_text",
                    query_text=query_text,
                    coverage_intent="best_effort",
                    filters={"publication_years": target.publication_years},
                    page_size=policy.page_size,
                    max_results=policy.max_results_per_source,
                    target_version=target.version,
                )
            )
        diagnostics = tuple(
            SearchDiagnostic(
                code="formal_venue_unsupported",
                level="warning",
                scope=scope,
                message="Semantic Scholar cannot compile complete formal venue/year coverage.",
            )
            for scope in target.scopes
        )
        return SourceSearchPlan(
            source=self.name,
            target_id=target.target_id,
            target_version=target.version,
            target_hash=target.content_hash,
            request=request,
            queries=tuple(queries),
            expected_coverage=SearchCoverage(
                requested_scopes=target.scopes,
                missing_scopes=target.scopes,
                complete=bool(request.identifiers) and not (query_text or target.scopes),
            ),
            diagnostics=diagnostics,
        )

    def search(self, request: SearchRequest) -> SearchResult:
        diagnostics: list[SearchDiagnostic] = []
        metas: list[PaperMeta] = []
        raw_count = 0
        limit = request.limit or 25

        for identifier in request.identifiers:
            prefix = self.IDENTIFIER_PREFIXES.get(identifier.scheme)
            if prefix is None:
                diagnostics.append(
                    SearchDiagnostic(
                        code="identifier_unsupported",
                        level="warning",
                        message=f"Semantic Scholar cannot resolve identifier scheme: {identifier.scheme}",
                        details={"scheme": identifier.scheme},
                    )
                )
                continue
            paper = self.client.get_paper(prefix + identifier.value)
            raw_count += int(paper is not None)
            if paper:
                metas.append(_paper_meta_from_semantic_scholar(paper))

        if request.scopes:
            diagnostics.extend(
                SearchDiagnostic(
                    code="formal_venue_unsupported",
                    level="warning",
                    scope=scope,
                    message="Semantic Scholar cannot guarantee complete formal conference/year coverage.",
                )
                for scope in request.scopes
            )

        query = request.title or " ".join(request.search_terms)
        if query and not request.scopes:
            year_filters = request.publication_years or ("",)
            for year in year_filters:
                rows = self.client.search_title(query, limit=limit, year=year)
                raw_count += len(rows)
                for paper in rows:
                    if request.title and _title_similarity(request.title, paper.title) < 0.82:
                        continue
                    if request.publication_years and paper.year not in request.publication_years:
                        continue
                    metas.append(_paper_meta_from_semantic_scholar(paper))
        elif not request.identifiers and not request.scopes:
            diagnostics.append(
                SearchDiagnostic(
                    code="query_required",
                    level="warning",
                    message="Semantic Scholar requires a title, query, keyword, or supported identifier.",
                )
            )

        metas = _deduplicate_meta(metas)
        truncated = len(metas) > limit
        if truncated:
            metas = metas[:limit]
        exact_identifiers_only = bool(request.identifiers) and not (query or request.scopes)
        return SearchResult(
            source=self.name,
            papers=tuple(metas),
            coverage=SearchCoverage(
                requested_scopes=tuple(request.scopes),
                covered_scopes=(),
                missing_scopes=tuple(request.scopes),
                complete=exact_identifiers_only and not truncated,
            ),
            diagnostics=tuple(diagnostics),
            raw_count=raw_count,
            filtered_count=len(metas),
            truncated=truncated,
        )


def _paper_meta_from_semantic_scholar(paper: Paper) -> PaperMeta:
    pdf_urls: list[str] = []
    if paper.pdf_url:
        pdf_urls.append(paper.pdf_url)
    if paper.arxiv_id:
        pdf_urls.append(f"https://arxiv.org/pdf/{paper.arxiv_id}")
    return PaperMeta.from_paper(
        paper,
        source_record_id=paper.s2_id or paper.paper_id,
        pdf_urls=pdf_urls,
    )


def _deduplicate_meta(papers: Iterable[PaperMeta]) -> list[PaperMeta]:
    result: list[PaperMeta] = []
    seen: set[str] = set()
    for paper in papers:
        key = paper.s2_id or normalize_title(paper.title)
        if key and key not in seen:
            seen.add(key)
            result.append(paper)
    return result
