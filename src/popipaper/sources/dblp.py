from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import requests

from popipaper.core.jsonio import write_json
from popipaper.core.models import normalize_title, stable_hash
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


DBLP_PUBLICATION_API = "https://dblp.org/search/publ/api"
DBLP_MAX_SEARCH_HITS = 1000


@dataclass(frozen=True)
class DblpVenue:
    name: str
    query_term: str
    key_prefix: str


DBLP_VENUES: dict[str, DblpVenue] = {}


def _venue_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).casefold())


def _register_venue(name: str, key_prefix: str, *aliases: str) -> None:
    venue = DblpVenue(name=name, query_term=name, key_prefix=key_prefix.casefold().rstrip("/") + "/")
    for alias in (name, *aliases):
        DBLP_VENUES[_venue_key(alias)] = venue


_register_venue("AAAI", "conf/aaai")
_register_venue("CIKM", "conf/cikm")
_register_venue("ICLR", "conf/iclr")
_register_venue("ICML", "conf/icml")
_register_venue("KDD", "conf/kdd", "SIGKDD")
_register_venue("NeurIPS", "conf/nips", "NIPS")
_register_venue("RecSys", "conf/recsys")
_register_venue("SIGIR", "conf/sigir")
_register_venue("WSDM", "conf/wsdm")
_register_venue("WWW", "conf/www", "The Web Conference", "Web Conference")


class DblpClient:
    def __init__(
        self,
        *,
        cache_dir: str | Path | None = None,
        timeout: float = 30.0,
        polite_delay: float = 1.0,
        page_size: int = DBLP_MAX_SEARCH_HITS,
    ) -> None:
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout
        self.polite_delay = max(0.0, polite_delay)
        self.page_size = max(1, min(page_size, DBLP_MAX_SEARCH_HITS))

    def search_venue_year(
        self,
        venue: DblpVenue,
        year: str,
        *,
        limit: int | None = None,
    ) -> tuple[list[dict[str, Any]], int, bool]:
        query = f"venue:{venue.query_term}$ year:{year}$"
        cache_key = f"dblp-{venue.key_prefix}-{year}-{limit or 'all'}"
        cache_path = self._cache_path(cache_key)
        if cache_path and cache_path.exists():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            return (
                list(cached.get("hits", [])),
                int(cached.get("total") or 0),
                bool(cached.get("search_cap_reached")),
            )

        hits: list[dict[str, Any]] = []
        offset = 0
        total = 0
        valid_count = 0
        while offset < DBLP_MAX_SEARCH_HITS:
            remaining = DBLP_MAX_SEARCH_HITS - offset
            if remaining <= 0:
                break
            requested_page_size = self.page_size
            if limit is not None:
                requested_page_size = min(requested_page_size, max(25, limit * 2))
            page_size = min(requested_page_size, remaining)
            payload = self._request(
                params={
                    "q": query,
                    "h": str(page_size),
                    "f": str(offset),
                    "c": "0",
                    "format": "json",
                }
            )
            hit_block = payload.get("result", {}).get("hits", {}) if isinstance(payload, dict) else {}
            total = _as_int(hit_block.get("@total"))
            page = _as_list(hit_block.get("hit"))
            hits.extend(item for item in page if isinstance(item, dict))
            valid_count += sum(
                _paper_meta_from_hit(item, venue=venue, requested_year=year) is not None
                for item in page
                if isinstance(item, dict)
            )
            if (
                not page
                or len(page) < page_size
                or len(hits) >= total
                or (limit is not None and valid_count >= limit)
            ):
                break
            offset += len(page)
            if self.polite_delay:
                time.sleep(self.polite_delay)

        search_cap_reached = total > DBLP_MAX_SEARCH_HITS
        if cache_path:
            write_json(
                cache_path,
                {
                    "query": query,
                    "total": total,
                    "search_cap_reached": search_cap_reached,
                    "hits": hits,
                },
            )
        return hits, total, search_cap_reached

    def _request(self, *, params: dict[str, str]) -> dict[str, Any]:
        last_error = ""
        for attempt in range(3):
            response = self.session.get(
                DBLP_PUBLICATION_API,
                params=params,
                headers={
                    "User-Agent": "PopiPaper/0.2 (DBLP metadata client)",
                    "Accept": "application/json",
                },
                timeout=self.timeout,
            )
            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"DBLP HTTP {response.status_code}"
                if attempt < 2:
                    time.sleep(min(30.0, 2.0 ** (attempt + 1)))
                    continue
            response.raise_for_status()
            return response.json()
        raise RuntimeError(last_error or "DBLP request failed")

    def _cache_path(self, cache_key: str) -> Path | None:
        if not self.cache_dir:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return self.cache_dir / f"{stable_hash(cache_key, length=20)}.json"


class DblpSource(SearchSource):
    """DBLP computer-science venue/year search adapter.

    DBLP intentionally does not provide abstracts. The adapter emits clean
    bibliographic ``PaperMeta`` records for a later metadata enricher.
    """

    def __init__(self, *, client: DblpClient | None = None) -> None:
        self.client = client or DblpClient()

    @property
    def name(self) -> str:
        return "dblp"

    @property
    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            title_search=False,
            keyword_search=False,
            venue_year_search=True,
            identifier_lookup=frozenset(),
            exhaustive_venue_coverage=False,
            provides_abstracts=False,
            provides_pdf_candidates=False,
        )

    def plan(self, target: SearchTarget, policy: SearchPolicy) -> SourceSearchPlan:
        supported: list[VenueYear] = []
        missing: list[VenueYear] = []
        diagnostics: list[SearchDiagnostic] = []
        queries: list[SourceQuery] = []
        for scope in target.scopes:
            venue = resolve_dblp_venue(scope.venue)
            if venue is None:
                missing.append(scope)
                diagnostics.append(
                    SearchDiagnostic(
                        code="venue_unsupported",
                        level="warning",
                        scope=scope,
                        message=f"No audited DBLP venue mapping is configured for: {scope.venue}",
                    )
                )
                continue
            supported.append(scope)
            query_text = f"venue:{venue.query_term}$ year:{scope.year}$"
            queries.append(
                SourceQuery(
                    query_id="dblp-" + stable_hash(query_text, length=12),
                    source=self.name,
                    kind="venue_bibliography",
                    query_text=query_text,
                    filters={"key_prefix": venue.key_prefix, "publication_type": "Conference and Workshop Papers"},
                    expected_scopes=(scope,),
                    coverage_intent="exhaustive_with_1000_hit_cap",
                    page_size=min(policy.page_size, DBLP_MAX_SEARCH_HITS),
                    max_results=policy.max_results_per_source,
                    target_version=target.version,
                )
            )
        return SourceSearchPlan(
            source=self.name,
            target_id=target.target_id,
            target_version=target.version,
            target_hash=target.content_hash,
            request=target.to_request(policy),
            queries=tuple(queries),
            expected_coverage=SearchCoverage(
                requested_scopes=target.scopes,
                covered_scopes=tuple(supported),
                missing_scopes=tuple(missing),
                complete=False,
            ),
            diagnostics=tuple(diagnostics),
        )

    def search(self, request: SearchRequest) -> SearchResult:
        requested_scopes = tuple(dict.fromkeys(request.scopes))
        diagnostics: list[SearchDiagnostic] = []
        covered: list[VenueYear] = []
        missing: list[VenueYear] = []
        papers: list[PaperMeta] = []
        raw_count = 0
        matched_count = 0
        incomplete = False

        if not requested_scopes:
            return SearchResult(
                source=self.name,
                coverage=SearchCoverage(complete=False),
                diagnostics=(
                    SearchDiagnostic(
                        code="venue_year_required",
                        level="warning",
                        message="DBLP requires at least one supported computer-science venue/year scope.",
                    ),
                ),
            )

        if request.query or request.title or request.keywords:
            diagnostics.append(
                SearchDiagnostic(
                    code="content_filter_deferred",
                    message="DBLPSource returns the venue/year bibliography; title/abstract filtering belongs after enrichment.",
                )
            )

        for scope in requested_scopes:
            venue = resolve_dblp_venue(scope.venue)
            if venue is None:
                missing.append(scope)
                diagnostics.append(
                    SearchDiagnostic(
                        code="venue_unsupported",
                        level="warning",
                        scope=scope,
                        message=f"No audited DBLP venue mapping is configured for: {scope.venue}",
                    )
                )
                continue
            try:
                hits, total, search_cap_reached = self.client.search_venue_year(
                    venue,
                    scope.year,
                    limit=request.limit,
                )
            except Exception as exc:
                missing.append(scope)
                incomplete = True
                diagnostics.append(
                    SearchDiagnostic(
                        code="source_error",
                        level="error",
                        scope=scope,
                        message=f"DBLP query failed: {exc}",
                    )
                )
                continue

            raw_count += len(hits)
            covered.append(scope)
            scope_papers = [
                meta
                for item in hits
                if (meta := _paper_meta_from_hit(item, venue=venue, requested_year=scope.year)) is not None
            ]
            matched_count += len(scope_papers)
            papers.extend(scope_papers[: request.limit] if request.limit is not None else scope_papers)

            limited = request.limit is not None and total > request.limit
            if search_cap_reached or limited:
                incomplete = True
                code = "dblp_search_cap_reached" if search_cap_reached else "result_truncated"
                message = (
                    f"DBLP reports {total} matches, above its {DBLP_MAX_SEARCH_HITS}-hit search cap."
                    if search_cap_reached
                    else f"DBLP reports {total} matches; the request limit is {request.limit}."
                )
                diagnostics.append(
                    SearchDiagnostic(
                        code=code,
                        level="warning",
                        scope=scope,
                        message=message,
                        details={"reported_total": total, "returned": len(hits)},
                    )
                )
            if total != len(hits) and not limited and not search_cap_reached:
                incomplete = True
                diagnostics.append(
                    SearchDiagnostic(
                        code="pagination_incomplete",
                        level="warning",
                        scope=scope,
                        message=f"DBLP reported {total} hits but returned {len(hits)}.",
                    )
                )

        papers = _deduplicate_meta(papers)
        coverage = SearchCoverage(
            requested_scopes=requested_scopes,
            covered_scopes=tuple(covered),
            missing_scopes=tuple(missing),
            complete=not missing and not incomplete,
        )
        return SearchResult(
            source=self.name,
            papers=tuple(papers),
            coverage=coverage,
            diagnostics=tuple(diagnostics),
            raw_count=raw_count,
            filtered_count=matched_count,
            truncated=incomplete,
        )


def resolve_dblp_venue(value: str) -> DblpVenue | None:
    return DBLP_VENUES.get(_venue_key(value))


def _paper_meta_from_hit(
    item: dict[str, Any],
    *,
    venue: DblpVenue,
    requested_year: str,
) -> PaperMeta | None:
    info = item.get("info") if isinstance(item.get("info"), dict) else {}
    key = str(info.get("key") or "").strip()
    if not key.casefold().startswith(venue.key_prefix):
        return None
    year = str(info.get("year") or "").strip()
    if requested_year and year != requested_year:
        return None
    publication_type = str(info.get("type") or "").strip()
    if publication_type and publication_type != "Conference and Workshop Papers":
        return None
    title = _clean_title(str(info.get("title") or ""))
    if not title:
        return None
    authors = _authors(info.get("authors"))
    electronic_editions = tuple(str(value).strip() for value in _as_list(info.get("ee")) if str(value).strip())
    doi = _extract_doi(info.get("doi"), electronic_editions)
    url = str(info.get("url") or f"https://dblp.org/rec/{key}").strip()
    return PaperMeta(
        source="dblp",
        source_record_id=key,
        title=title,
        authors=authors,
        year=year,
        venue=venue.name,
        abstract="",
        url=url,
        pdf_urls=(),
        doi=doi,
        discovered_by=(f"dblp:{venue.name}:{year}",),
        source_metadata={
            "dblp_key": key,
            "type": publication_type,
            "electronic_edition_urls": electronic_editions,
            "pages": str(info.get("pages") or ""),
            "volume": str(info.get("volume") or ""),
            "raw_info": info,
        },
    )


def _authors(value: Any) -> tuple[str, ...]:
    if not isinstance(value, dict):
        return ()
    authors: list[str] = []
    for item in _as_list(value.get("author")):
        if isinstance(item, dict):
            name = str(item.get("text") or "").strip()
        else:
            name = str(item or "").strip()
        if name:
            authors.append(re.sub(r"\s+\d{4}$", "", name).strip())
    return tuple(authors)


def _clean_title(value: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", value))
    return " ".join(text.split()).removesuffix(".").strip()


def _extract_doi(value: Any, electronic_editions: Iterable[str]) -> str:
    explicit = str(value or "").strip().removeprefix("https://doi.org/")
    if explicit:
        return explicit
    for url in electronic_editions:
        marker = "doi.org/"
        if marker in url.casefold():
            index = url.casefold().index(marker) + len(marker)
            return url[index:].strip()
    return ""


def _deduplicate_meta(papers: Iterable[PaperMeta]) -> list[PaperMeta]:
    result: list[PaperMeta] = []
    seen: set[str] = set()
    for paper in papers:
        key = paper.doi.casefold() if paper.doi else normalize_title(paper.title)
        if key and key not in seen:
            seen.add(key)
            result.append(paper)
    return result


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
