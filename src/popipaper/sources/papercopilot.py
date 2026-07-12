from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable

from popipaper.core.config import LEGACY_PROJECT_ROOT, PROJECT_ROOT
from popipaper.core.models import Paper, normalize_title, stable_hash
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


PAPERCOPILOT_DATA_DIR = PROJECT_ROOT / "data" / "papercopilot"
LEGACY_PAPERCOPILOT_DATA_DIR = LEGACY_PROJECT_ROOT / "data" / "paper_search" / "papercopilot"
REJECT_STATUSES = {"reject", "withdraw", "desk reject", "desk-reject", "rejected", "withdrawn"}
ACCEPT_SIGNALS = ("poster", "spotlight", "oral", "accept", "accepted", "conditional", "technical")
VENUE_PREFIXES = {
    "aaai": "aaai",
    "acl": "acl",
    "emnlp": "emnlp",
    "iclr": "iclr",
    "icml": "icml",
    "kdd": "kdd",
    "sigkdd": "kdd",
    "neurips": "nips",
    "nips": "nips",
    "the web conference": "www",
    "web conference": "www",
    "www": "www",
}


@dataclass(frozen=True)
class PaperCopilotDataset:
    name: str
    path: Path
    size_bytes: int
    row_count: int | None = None


def data_dirs() -> list[Path]:
    dirs = [PAPERCOPILOT_DATA_DIR]
    if LEGACY_PAPERCOPILOT_DATA_DIR not in dirs:
        dirs.append(LEGACY_PAPERCOPILOT_DATA_DIR)
    return dirs


def list_datasets(*, count_rows: bool = False) -> list[PaperCopilotDataset]:
    seen: set[str] = set()
    datasets: list[PaperCopilotDataset] = []
    for directory in data_dirs():
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.json")):
            if path.name in seen:
                continue
            seen.add(path.name)
            row_count = len(_read_json(path)) if count_rows else None
            datasets.append(
                PaperCopilotDataset(
                    name=path.stem,
                    path=path,
                    size_bytes=path.stat().st_size,
                    row_count=row_count,
                )
            )
    return datasets


def resolve_dataset_path(dataset: str) -> Path:
    name = dataset.removesuffix(".json")
    for directory in data_dirs():
        path = directory / f"{name}.json"
        if path.exists():
            return path
    searched = ", ".join(str(path) for path in data_dirs())
    raise FileNotFoundError(f"PaperCopilot dataset not found: {dataset}. Searched: {searched}")


def load_papers(
    dataset: str,
    *,
    keywords: Iterable[str] = (),
    accepted_only: bool = True,
    include_empty_status: bool = True,
    limit: int | None = None,
) -> list[Paper]:
    """Compatibility wrapper around :class:`PaperCopilotSource`.

    Existing CLI callers still receive workspace ``Paper`` objects, while all
    source-specific filtering and coverage behavior lives in the adapter.
    """
    path = resolve_dataset_path(dataset)
    venue, year = parse_dataset_name(path.stem)
    result = PaperCopilotSource(data_directories=[path.parent]).search(
        SearchRequest(
            keywords=tuple(keywords),
            scopes=(VenueYear(venue=venue, year=year),),
            limit=limit,
            accepted_only=accepted_only,
            include_unknown_status=include_empty_status,
        )
    )
    return result.to_papers()


def paper_from_raw(raw: dict[str, object], *, dataset: str, venue: str, year: str) -> Paper:
    title = str(raw.get("title") or "").strip()
    source_id = str(raw.get("id") or raw.get("pid") or "").strip()
    authors = _split_authors(str(raw.get("author") or ""))
    pdf_url = str(raw.get("pdf") or "").strip()
    site = str(raw.get("site") or "").strip()
    openreview = str(raw.get("openreview") or "").strip()
    url = openreview or site or str(raw.get("project") or "").strip()
    raw_compact = {
        "dataset": dataset,
        "id": source_id,
        "status": str(raw.get("status") or ""),
        "track": str(raw.get("track") or ""),
        "primary_area": str(raw.get("primary_area") or ""),
        "keywords": str(raw.get("keywords") or ""),
        "tldr": str(raw.get("tldr") or ""),
        "github": str(raw.get("github") or ""),
        "openreview": openreview,
        "site": site,
        "pdf": pdf_url,
        "rating_avg": raw.get("rating_avg", ""),
        "confidence_avg": raw.get("confidence_avg", ""),
    }
    return Paper(
        paper_id=f"papercopilot:{dataset}:{source_id or _title_hash(title)}",
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        abstract=str(raw.get("abstract") or ""),
        url=url,
        pdf_url=pdf_url,
        source="papercopilot",
        discovered_by=f"papercopilot:{dataset}",
        fields_of_study=[],
        raw=raw_compact,
    )


def is_accepted(raw: dict[str, object], *, include_empty_status: bool) -> bool:
    status = str(raw.get("status") or "").strip().casefold()
    if not status:
        return include_empty_status
    if status in REJECT_STATUSES:
        return False
    return any(signal in status for signal in ACCEPT_SIGNALS)


def parse_dataset_name(name: str) -> tuple[str, str]:
    match = re.match(r"([a-z]+)(\d{4})$", name.casefold())
    if not match:
        return name, ""
    venue_raw, year = match.groups()
    venue = {
        "nips": "NeurIPS",
        "iclr": "ICLR",
        "icml": "ICML",
        "www": "WWW",
        "kdd": "KDD",
        "aaai": "AAAI",
        "acl": "ACL",
        "emnlp": "EMNLP",
    }.get(venue_raw, venue_raw.upper())
    return venue, year


def _matches_keywords(raw: dict[str, object], keywords: list[str]) -> bool:
    haystack = "\n".join(
        str(raw.get(key) or "")
        for key in ("title", "abstract", "track", "primary_area", "keywords", "tldr")
    ).casefold()
    return any(keyword in haystack for keyword in keywords)


def _split_authors(value: str) -> list[str]:
    return [part.strip() for part in re.split(r";|\band\b", value) if part.strip()]


def _read_json(path: Path) -> list[object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def _title_hash(title: str) -> str:
    import hashlib

    return hashlib.sha1(title.casefold().encode("utf-8")).hexdigest()[:12]


class PaperCopilotSource(SearchSource):
    """Deterministic venue/year search over local PaperCopilot datasets."""

    def __init__(self, *, data_directories: Iterable[str | Path] | None = None) -> None:
        self.data_directories = tuple(Path(path) for path in (data_directories or data_dirs()))

    @property
    def name(self) -> str:
        return "papercopilot"

    @property
    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            title_search=True,
            keyword_search=True,
            venue_year_search=True,
            identifier_lookup=frozenset({"papercopilot"}),
            exhaustive_venue_coverage=True,
            provides_abstracts=True,
            provides_pdf_candidates=True,
        )

    def available_scopes(self) -> tuple[VenueYear, ...]:
        seen: set[str] = set()
        scopes: list[VenueYear] = []
        for directory in self.data_directories:
            if not directory.exists():
                continue
            for path in sorted(directory.glob("*.json")):
                if path.stem in seen:
                    continue
                seen.add(path.stem)
                venue, year = parse_dataset_name(path.stem)
                scopes.append(VenueYear(venue=venue, year=year))
        return tuple(scopes)

    def plan(self, target: SearchTarget, policy: SearchPolicy) -> SourceSearchPlan:
        available = {dataset_name_for_scope(scope) for scope in self.available_scopes()}
        covered = tuple(scope for scope in target.scopes if dataset_name_for_scope(scope) in available)
        missing = tuple(scope for scope in target.scopes if dataset_name_for_scope(scope) not in available)
        request = target.to_request(policy)
        if policy.mode == "exhaustive":
            request = replace(request, query="", keywords=())
        queries = tuple(
            SourceQuery(
                query_id="papercopilot-" + stable_hash(dataset_name_for_scope(scope), length=12),
                source=self.name,
                kind="local_dataset_snapshot",
                query_text=dataset_name_for_scope(scope),
                filters={
                    "content_terms": request.search_terms,
                    "accepted_only": request.accepted_only,
                    "include_unknown_status": request.include_unknown_status,
                },
                expected_scopes=(scope,),
                coverage_intent="exhaustive" if policy.mode == "exhaustive" else "filtered_snapshot",
                max_results=request.limit,
                target_version=target.version,
            )
            for scope in covered
        )
        diagnostics = tuple(
            SearchDiagnostic(
                code="dataset_missing",
                level="warning",
                scope=scope,
                message=f"PaperCopilot dataset is not available: {dataset_name_for_scope(scope)}",
            )
            for scope in missing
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
                covered_scopes=covered,
                missing_scopes=missing,
                complete=not missing and policy.mode == "exhaustive" and request.limit is None,
            ),
            diagnostics=diagnostics,
        )

    def search(self, request: SearchRequest) -> SearchResult:
        requested_scopes = _unique_scopes(request.scopes)
        if not requested_scopes:
            diagnostic = SearchDiagnostic(
                code="venue_year_required",
                level="warning",
                message="PaperCopilot requires at least one explicit venue/year scope.",
            )
            return SearchResult(
                source=self.name,
                coverage=SearchCoverage(complete=False),
                diagnostics=(diagnostic,),
            )

        covered: list[VenueYear] = []
        missing: list[VenueYear] = []
        diagnostics: list[SearchDiagnostic] = []
        papers: list[PaperMeta] = []
        raw_count = 0
        filtered_count = 0

        for scope in requested_scopes:
            dataset = dataset_name_for_scope(scope)
            path = self._resolve_dataset(dataset)
            if path is None:
                missing.append(scope)
                diagnostics.append(
                    SearchDiagnostic(
                        code="dataset_missing",
                        level="warning",
                        scope=scope,
                        message=f"PaperCopilot dataset is not available: {dataset}.json",
                        details={"dataset": dataset},
                    )
                )
                continue

            covered.append(scope)
            rows = _read_json(path)
            raw_count += len(rows)
            venue, year = parse_dataset_name(path.stem)
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                if request.accepted_only and not is_accepted(
                    raw,
                    include_empty_status=request.include_unknown_status,
                ):
                    continue
                if request.title and not _title_matches(str(raw.get("title") or ""), request.title):
                    continue
                if request.search_terms and not _matches_keywords(
                    raw,
                    [term.casefold() for term in request.search_terms],
                ):
                    continue

                filtered_count += 1
                if request.limit is not None and len(papers) >= request.limit:
                    continue
                paper = paper_from_raw(raw, dataset=path.stem, venue=venue, year=year)
                if paper.title:
                    papers.append(_paper_meta_from_papercopilot(paper))

        truncated = request.limit is not None and filtered_count > len(papers)
        if truncated:
            diagnostics.append(
                SearchDiagnostic(
                    code="result_truncated",
                    message=f"PaperCopilot matched {filtered_count} records and returned the first {len(papers)}.",
                    details={"matched": filtered_count, "returned": len(papers)},
                )
            )
        coverage = SearchCoverage(
            requested_scopes=requested_scopes,
            covered_scopes=tuple(covered),
            missing_scopes=tuple(missing),
            complete=not missing and not truncated,
        )
        return SearchResult(
            source=self.name,
            papers=tuple(papers),
            coverage=coverage,
            diagnostics=tuple(diagnostics),
            raw_count=raw_count,
            filtered_count=filtered_count,
            truncated=truncated,
        )

    def _resolve_dataset(self, dataset: str) -> Path | None:
        for directory in self.data_directories:
            path = directory / f"{dataset}.json"
            if path.exists():
                return path
        return None


def dataset_name_for_scope(scope: VenueYear) -> str:
    normalized = " ".join(scope.venue.casefold().replace("-", " ").split())
    prefix = VENUE_PREFIXES.get(normalized)
    if not prefix:
        prefix = re.sub(r"[^a-z0-9]+", "", normalized)
    return f"{prefix}{scope.year}"


def _paper_meta_from_papercopilot(paper: Paper) -> PaperMeta:
    raw = paper.raw if isinstance(paper.raw, dict) else {}
    keywords = _split_keywords(str(raw.get("keywords") or ""))
    return PaperMeta.from_paper(
        paper,
        source_record_id=paper.paper_id,
        keywords=keywords,
    )


def _split_keywords(value: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in re.split(r"[,;|]", value) if part.strip())


def _title_matches(candidate: str, requested: str) -> bool:
    left = normalize_title(candidate)
    right = normalize_title(requested)
    return bool(left and right and (left == right or left in right or right in left))


def _unique_scopes(scopes: Iterable[VenueYear]) -> tuple[VenueYear, ...]:
    seen: set[tuple[str, str]] = set()
    result: list[VenueYear] = []
    for scope in scopes:
        key = (scope.venue.casefold(), scope.year)
        if key not in seen:
            seen.add(key)
            result.append(scope)
    return tuple(result)
