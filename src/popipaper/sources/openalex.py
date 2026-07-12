from __future__ import annotations

import json
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

import requests

from popipaper.core.config import Settings
from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, normalize_title, stable_hash
from popipaper.sources.base import (
    PaperIdentifier,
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


OPENALEX_WORKS_URL = "https://api.openalex.org/works"


class OpenAlexClient:
    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        timeout: float = 30.0,
        api_key: str | None = None,
    ) -> None:
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout
        configured_key = Settings.from_env().openalex_api_key if api_key is None else api_key
        self.api_key = str(configured_key or "").strip()

    def search_title(self, title: str, *, limit: int = 5) -> list[Paper]:
        payload = self._get(
            params={"search": title, "per_page": str(max(1, min(limit, 100)))},
            cache_key=f"openalex-search-{title}-{limit}",
        )
        rows = payload.get("results", []) if isinstance(payload, dict) else []
        return [
            Paper.from_openalex(row, discovered_by="openalex_title_search")
            for row in rows
            if isinstance(row, dict) and (row.get("title") or row.get("display_name"))
        ]

    def search_works(
        self,
        *,
        query: str = "",
        year: str = "",
        venue: str = "",
        limit: int = 25,
    ) -> list[Paper]:
        search_text = " ".join(part for part in (query.strip(), venue.strip()) if part)
        params = {"per_page": str(max(1, min(limit, 100)))}
        if search_text:
            params["search"] = search_text
        if year:
            params["filter"] = f"publication_year:{year}"
        payload = self._get(
            params=params,
            cache_key=f"openalex-works-{search_text}-{year}-{limit}",
        )
        rows = payload.get("results", []) if isinstance(payload, dict) else []
        return [
            Paper.from_openalex(row, discovered_by="openalex_search")
            for row in rows
            if isinstance(row, dict) and (row.get("title") or row.get("display_name"))
        ]

    def get_by_identifier(self, identifier: PaperIdentifier) -> Paper | None:
        if identifier.scheme == "doi":
            target = "https://doi.org/" + identifier.value.removeprefix("https://doi.org/")
        elif identifier.scheme == "openalex":
            target = identifier.value.rsplit("/", 1)[-1]
        else:
            return None
        url = f"{OPENALEX_WORKS_URL}/{quote(target, safe=':/')}"
        cache_key = f"openalex-identifier-{identifier.scheme}-{identifier.value}"
        payload = self._get_url(url, cache_key=cache_key)
        if not isinstance(payload, dict) or not (payload.get("title") or payload.get("display_name")):
            return None
        return Paper.from_openalex(payload, discovered_by=f"openalex_{identifier.scheme}_lookup")

    def find_open_pdf_urls_by_doi(self, doi: str) -> tuple[str, ...]:
        """Return OpenAlex-nominated open PDF URLs for one DOI.

        This deliberately stays an exact, post-screening lookup rather than a
        second literature search.  Callers remain responsible for downloading
        and validating the response as a PDF.
        """
        normalized = str(doi or "").strip().removeprefix("https://doi.org/")
        if not normalized:
            return ()
        paper = self.get_by_identifier(PaperIdentifier("doi", normalized))
        if paper is None:
            return ()
        return _paper_meta_from_openalex(paper).ranked_pdf_urls

    def _get(self, *, params: dict[str, str], cache_key: str) -> dict[str, object]:
        cache_path = self._cache_path(cache_key)
        if cache_path and cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))
        response = self.session.get(
            OPENALEX_WORKS_URL,
            params=self._with_api_key(params),
            headers={"User-Agent": "popipaper/0.2"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if cache_path:
            write_json(cache_path, payload)
        return payload

    def _get_url(self, url: str, *, cache_key: str) -> dict[str, object]:
        cache_path = self._cache_path(cache_key)
        if cache_path and cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))
        response = self.session.get(
            url,
            params=self._with_api_key({}),
            headers={"User-Agent": "popipaper/0.2"},
            timeout=self.timeout,
        )
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        payload = response.json()
        if cache_path:
            write_json(cache_path, payload)
        return payload

    def _with_api_key(self, params: dict[str, str]) -> dict[str, str]:
        result = dict(params)
        if self.api_key:
            result["api_key"] = self.api_key
        return result

    def _cache_path(self, cache_key: str) -> Path | None:
        if not self.cache_dir:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return self.cache_dir / f"{stable_hash(cache_key, length=20)}.json"


class OpenAlexSource(SearchSource):
    """Online OpenAlex adapter.

    OpenAlex follows the common protocol, but venue search is a ranked online
    query rather than an exhaustive conference snapshot. Its coverage is
    therefore deliberately reported as incomplete.
    """

    def __init__(self, *, client: OpenAlexClient | None = None) -> None:
        self.client = client or OpenAlexClient()

    @property
    def name(self) -> str:
        return "openalex"

    @property
    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            title_search=True,
            keyword_search=True,
            venue_year_search=True,
            identifier_lookup=frozenset({"doi", "openalex"}),
            exhaustive_venue_coverage=False,
            provides_abstracts=True,
            provides_pdf_candidates=True,
        )

    def plan(self, target: SearchTarget, policy: SearchPolicy) -> SourceSearchPlan:
        request = target.to_request(policy)
        query_text = request.title or " ".join(request.search_terms)
        queries: list[SourceQuery] = []
        for identifier in request.identifiers:
            queries.append(
                SourceQuery(
                    query_id="openalex-" + stable_hash(f"{identifier.scheme}:{identifier.value}", length=12),
                    source=self.name,
                    kind="identifier_lookup",
                    query_text=f"{identifier.scheme}:{identifier.value}",
                    coverage_intent="exact_lookup",
                    max_results=1,
                    target_version=target.version,
                )
            )
        scopes = target.scopes or (None,)
        if query_text or target.scopes:
            for scope in scopes:
                text = query_text or (scope.venue if scope else "")
                queries.append(
                    SourceQuery(
                        query_id="openalex-" + stable_hash(f"{text}|{scope}", length=12),
                        source=self.name,
                        kind="venue_ranked_search" if scope else "free_text",
                        query_text=text,
                        filters={
                            "publication_year": scope.year if scope else "|".join(target.publication_years),
                            "venue": scope.venue if scope else "",
                        },
                        expected_scopes=(scope,) if scope else (),
                        coverage_intent="best_effort",
                        page_size=policy.page_size,
                        max_results=policy.max_results_per_source,
                        target_version=target.version,
                    )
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
                covered_scopes=target.scopes,
                complete=bool(request.identifiers) and not (query_text or target.scopes),
            ),
        )

    def search(self, request: SearchRequest) -> SearchResult:
        diagnostics: list[SearchDiagnostic] = []
        metas: list[PaperMeta] = []
        raw_count = 0
        limit = request.limit or 25

        for identifier in request.identifiers:
            if identifier.scheme not in self.capabilities.identifier_lookup:
                diagnostics.append(
                    SearchDiagnostic(
                        code="identifier_unsupported",
                        level="warning",
                        message=f"OpenAlex cannot resolve identifier scheme: {identifier.scheme}",
                        details={"scheme": identifier.scheme},
                    )
                )
                continue
            paper = self.client.get_by_identifier(identifier)
            raw_count += int(paper is not None)
            if paper:
                metas.append(_paper_meta_from_openalex(paper))

        requested_scopes = _unique_scopes(request.scopes)
        query = request.title or " ".join(request.search_terms)
        if requested_scopes:
            for scope in requested_scopes:
                rows = self.client.search_works(
                    query=query,
                    year=scope.year,
                    venue=scope.venue,
                    limit=limit,
                )
                raw_count += len(rows)
                for paper in rows:
                    if request.title and not _similar_title(request.title, paper.title):
                        continue
                    if scope.year and paper.year and paper.year != scope.year:
                        continue
                    metas.append(_paper_meta_from_openalex(paper))
        elif query:
            publication_year_filter = "|".join(request.publication_years)
            rows = self.client.search_works(query=query, year=publication_year_filter, limit=limit)
            raw_count += len(rows)
            for paper in rows:
                if request.title and not _similar_title(request.title, paper.title):
                    continue
                if request.publication_years and paper.year not in request.publication_years:
                    continue
                metas.append(_paper_meta_from_openalex(paper))
        elif not request.identifiers:
            diagnostics.append(
                SearchDiagnostic(
                    code="query_required",
                    level="warning",
                    message="OpenAlex requires a query, title, venue/year scope, or supported identifier.",
                )
            )

        metas = _deduplicate_meta(metas)
        truncated = len(metas) > limit
        if truncated:
            metas = metas[:limit]
        if requested_scopes:
            diagnostics.append(
                SearchDiagnostic(
                    code="online_coverage_not_exhaustive",
                    message="OpenAlex venue/year results are ranked online results, not a complete venue snapshot.",
                    details={"limit": limit},
                )
            )
        exact_identifiers_only = bool(request.identifiers) and not (query or requested_scopes)
        return SearchResult(
            source=self.name,
            papers=tuple(metas),
            coverage=SearchCoverage(
                requested_scopes=requested_scopes,
                covered_scopes=requested_scopes,
                missing_scopes=(),
                complete=exact_identifiers_only and not truncated,
            ),
            diagnostics=tuple(diagnostics),
            raw_count=raw_count,
            filtered_count=len(metas),
            truncated=truncated,
        )


def _paper_meta_from_openalex(paper: Paper) -> PaperMeta:
    raw = paper.raw if isinstance(paper.raw, dict) else {}
    pdf_urls: list[str] = []
    best = raw.get("best_oa_location") if isinstance(raw.get("best_oa_location"), dict) else {}
    if best.get("pdf_url"):
        pdf_urls.append(str(best["pdf_url"]))
    locations = raw.get("locations") if isinstance(raw.get("locations"), list) else []
    for location in locations:
        if isinstance(location, dict) and location.get("pdf_url"):
            pdf_urls.append(str(location["pdf_url"]))
    source_record_id = paper.openalex_id.rsplit("/", 1)[-1] or paper.paper_id
    return PaperMeta.from_paper(
        paper,
        source_record_id=source_record_id,
        pdf_urls=pdf_urls,
    )


def _similar_title(left: str, right: str) -> bool:
    normalized_left = normalize_title(left)
    normalized_right = normalize_title(right)
    if not normalized_left or not normalized_right:
        return False
    if normalized_left in normalized_right or normalized_right in normalized_left:
        return True
    return SequenceMatcher(None, normalized_left, normalized_right).ratio() >= 0.82


def _deduplicate_meta(papers: Iterable[PaperMeta]) -> list[PaperMeta]:
    seen: set[str] = set()
    result: list[PaperMeta] = []
    for paper in papers:
        key = paper.doi.casefold() if paper.doi else normalize_title(paper.title)
        if key and key not in seen:
            seen.add(key)
            result.append(paper)
    return result


def _unique_scopes(scopes: Iterable[VenueYear]) -> tuple[VenueYear, ...]:
    return tuple(dict.fromkeys(scopes))
