from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Any, Iterable

from popipaper.core.models import Paper, normalize_title
from popipaper.sources.base import PaperMeta
from popipaper.sources.semantic_scholar import SemanticScholarClient


@dataclass(frozen=True)
class EnrichmentDiagnostic:
    code: str
    message: str
    level: str = "info"
    details: dict[str, Any] | None = None


@dataclass(frozen=True)
class EnrichmentResult:
    paper: PaperMeta
    status: str
    match_method: str = ""
    matched_title: str = ""
    title_similarity: float = 0.0
    changed_fields: tuple[str, ...] = ()
    diagnostics: tuple[EnrichmentDiagnostic, ...] = ()


class MetadataEnricher(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def enrich(self, paper: PaperMeta, *, force: bool = False) -> EnrichmentResult:
        raise NotImplementedError


class SemanticScholarEnricher(MetadataEnricher):
    """Fill missing abstracts and identifiers using Semantic Scholar.

    Identifier lookup is preferred. Title fallback searches multiple records
    and requires title, year, and (when available) author agreement before an
    abstract can be attached to the source record.
    """

    def __init__(
        self,
        *,
        client: SemanticScholarClient | None = None,
        min_title_similarity: float = 0.90,
        max_year_distance: int = 1,
    ) -> None:
        self.client = client or SemanticScholarClient(request_delay=1.0)
        self.min_title_similarity = min_title_similarity
        self.max_year_distance = max_year_distance

    @property
    def name(self) -> str:
        return "semantic_scholar"

    def enrich(self, paper: PaperMeta, *, force: bool = False) -> EnrichmentResult:
        if not force and not _abstract_missing(paper.abstract):
            return _skipped_result(paper)

        diagnostics: list[EnrichmentDiagnostic] = []
        candidate: Paper | None = None
        match_method = ""

        identifier, method = _best_identifier(paper)
        if identifier:
            try:
                exact = self.client.get_paper(identifier)
            except Exception as exc:
                diagnostics.append(
                    EnrichmentDiagnostic(
                        code="identifier_lookup_failed",
                        level="warning",
                        message=f"Semantic Scholar identifier lookup failed: {exc}",
                        details={"identifier": identifier},
                    )
                )
            else:
                if exact is not None:
                    similarity = _title_similarity(paper.title, exact.title)
                    if similarity >= 0.70:
                        candidate = exact
                        match_method = method
                    else:
                        diagnostics.append(
                            EnrichmentDiagnostic(
                                code="identifier_title_mismatch",
                                level="warning",
                                message="The identifier result title does not agree with the source title.",
                                details={
                                    "source_title": paper.title,
                                    "matched_title": exact.title,
                                    "similarity": similarity,
                                },
                            )
                        )

        if candidate is None:
            return self._enrich_by_title(paper, diagnostics=diagnostics)
        return _result_from_candidate(paper, candidate, method=match_method, diagnostics=diagnostics)

    def enrich_many(self, papers: Iterable[PaperMeta], *, force: bool = False) -> list[EnrichmentResult]:
        items = list(papers)
        results: list[EnrichmentResult | None] = [None] * len(items)
        batch_indices: list[int] = []
        identifiers: list[str] = []
        methods: list[str] = []

        for index, paper in enumerate(items):
            if not force and not _abstract_missing(paper.abstract):
                results[index] = _skipped_result(paper)
                continue
            identifier, method = _best_identifier(paper)
            if identifier:
                batch_indices.append(index)
                identifiers.append(identifier)
                methods.append(method)

        batch_error = ""
        if identifiers:
            try:
                candidates = self.client.get_papers(identifiers)
            except Exception as exc:
                batch_error = str(exc)
                candidates = [None] * len(identifiers)
            for position, (index, identifier, method) in enumerate(
                zip(batch_indices, identifiers, methods)
            ):
                candidate = candidates[position] if position < len(candidates) else None
                paper = items[index]
                diagnostics: list[EnrichmentDiagnostic] = []
                if batch_error:
                    diagnostics.append(
                        EnrichmentDiagnostic(
                            code="batch_identifier_lookup_failed",
                            level="warning",
                            message=f"Semantic Scholar batch identifier lookup failed: {batch_error}",
                            details={"identifier": identifier},
                        )
                    )
                if candidate is not None and _title_similarity(paper.title, candidate.title) >= 0.70:
                    results[index] = _result_from_candidate(
                        paper,
                        candidate,
                        method=f"batch_{method}",
                        diagnostics=diagnostics,
                    )
                else:
                    if candidate is not None:
                        diagnostics.append(
                            EnrichmentDiagnostic(
                                code="identifier_title_mismatch",
                                level="warning",
                                message="The batch identifier result title does not agree with the source title.",
                                details={"identifier": identifier},
                            )
                        )
                    results[index] = self._enrich_by_title(paper, diagnostics=diagnostics)

        for index, result in enumerate(results):
            if result is None:
                results[index] = self._enrich_by_title(items[index], diagnostics=[])
        return [result for result in results if result is not None]

    def _enrich_by_title(
        self,
        paper: PaperMeta,
        *,
        diagnostics: list[EnrichmentDiagnostic],
    ) -> EnrichmentResult:
        try:
            candidates = self.client.search_title(paper.title, limit=5)
        except Exception as exc:
            return EnrichmentResult(
                paper=paper,
                status="error",
                diagnostics=tuple(
                    diagnostics
                    + [
                        EnrichmentDiagnostic(
                            code="title_search_failed",
                            level="error",
                            message=f"Semantic Scholar title search failed: {exc}",
                        )
                    ]
                ),
            )
        candidate = self._select_title_match(paper, candidates)
        if candidate is None:
            diagnostics.append(
                EnrichmentDiagnostic(
                    code="no_confident_match",
                    level="warning",
                    message="Semantic Scholar returned no candidate that passed identity checks.",
                )
            )
            return EnrichmentResult(
                paper=paper,
                status="not_found",
                match_method="title",
                diagnostics=tuple(diagnostics),
            )
        return _result_from_candidate(paper, candidate, method="title", diagnostics=diagnostics)

    def _select_title_match(self, source: PaperMeta, candidates: Iterable[Paper]) -> Paper | None:
        ranked: list[tuple[tuple[float, int, float], Paper]] = []
        for candidate in candidates:
            similarity = _title_similarity(source.title, candidate.title)
            if similarity < self.min_title_similarity:
                continue
            year_agreement = _year_agreement(source.year, candidate.year, self.max_year_distance)
            if year_agreement < 0:
                continue
            author_overlap = _author_overlap(source.authors, candidate.authors)
            if source.authors and candidate.authors and author_overlap <= 0:
                continue
            ranked.append(((similarity, year_agreement, author_overlap), candidate))
        if not ranked:
            return None
        ranked.sort(key=lambda item: item[0], reverse=True)
        return ranked[0][1]


def _best_identifier(paper: PaperMeta) -> tuple[str, str]:
    if paper.s2_id:
        return paper.s2_id, "s2_id"
    if paper.doi:
        return f"DOI:{paper.doi}", "doi"
    if paper.arxiv_id:
        return f"ARXIV:{paper.arxiv_id}", "arxiv_id"
    return "", ""


def _skipped_result(paper: PaperMeta) -> EnrichmentResult:
    return EnrichmentResult(
        paper=paper,
        status="skipped",
        diagnostics=(
            EnrichmentDiagnostic(
                code="abstract_already_present",
                message="The source record already has a usable abstract.",
            ),
        ),
    )


def _result_from_candidate(
    source: PaperMeta,
    candidate: Paper,
    *,
    method: str,
    diagnostics: list[EnrichmentDiagnostic],
) -> EnrichmentResult:
    similarity = _title_similarity(source.title, candidate.title)
    enriched, changed_fields = _merge_semantic_scholar(source, candidate, method=method)
    if _abstract_missing(candidate.abstract):
        diagnostics.append(
            EnrichmentDiagnostic(
                code="matched_without_abstract",
                level="warning",
                message="The matched Semantic Scholar record has no usable abstract.",
            )
        )
    return EnrichmentResult(
        paper=enriched,
        status="enriched" if changed_fields else "unchanged",
        match_method=method,
        matched_title=candidate.title,
        title_similarity=similarity,
        changed_fields=changed_fields,
        diagnostics=tuple(diagnostics),
    )


def _merge_semantic_scholar(source: PaperMeta, candidate: Paper, *, method: str) -> tuple[PaperMeta, tuple[str, ...]]:
    changes: dict[str, Any] = {}
    changed_fields: list[str] = []

    if _abstract_missing(source.abstract) and not _abstract_missing(candidate.abstract):
        changes["abstract"] = candidate.abstract
        changed_fields.append("abstract")
    for field_name in ("doi", "arxiv_id", "s2_id"):
        if not getattr(source, field_name) and getattr(candidate, field_name):
            changes[field_name] = getattr(candidate, field_name)
            changed_fields.append(field_name)
    if not source.url and candidate.url:
        changes["url"] = candidate.url
        changed_fields.append("url")

    pdf_urls = list(source.pdf_urls)
    if candidate.pdf_url and candidate.pdf_url not in pdf_urls:
        pdf_urls.append(candidate.pdf_url)
    if candidate.arxiv_id:
        arxiv_pdf = f"https://arxiv.org/pdf/{candidate.arxiv_id}"
        if arxiv_pdf not in pdf_urls:
            pdf_urls.append(arxiv_pdf)
    if tuple(pdf_urls) != source.pdf_urls:
        changes["pdf_urls"] = tuple(pdf_urls)
        changed_fields.append("pdf_urls")

    discovered_by = list(source.discovered_by)
    marker = f"semantic_scholar_enrichment:{method}"
    if marker not in discovered_by:
        discovered_by.append(marker)
        changes["discovered_by"] = tuple(discovered_by)

    source_metadata = dict(source.source_metadata)
    enrichments = dict(source_metadata.get("enrichments") or {})
    enrichments["semantic_scholar"] = candidate.raw
    source_metadata["enrichments"] = enrichments
    changes["source_metadata"] = source_metadata

    return replace(source, **changes), tuple(changed_fields)


def _abstract_missing(value: str) -> bool:
    normalized = " ".join(str(value or "").split())
    return len(normalized) < 20 or normalized.casefold() in {
        "none",
        "nan",
        "no abstract",
        "no abstract available",
    }


def needs_abstract(value: str) -> bool:
    """Return whether an abstract should be sent to an enrichment source."""
    return _abstract_missing(value)


def _title_similarity(left: str, right: str) -> float:
    return SequenceMatcher(None, normalize_title(left), normalize_title(right)).ratio()


def _year_agreement(left: str, right: str, max_distance: int) -> int:
    if not left or not right:
        return 0
    try:
        distance = abs(int(left) - int(right))
    except ValueError:
        return 0
    return 1 if distance <= max_distance else -1


def _author_overlap(left: Iterable[str], right: Iterable[str]) -> float:
    left_names = {_author_key(value) for value in left if _author_key(value)}
    right_names = {_author_key(value) for value in right if _author_key(value)}
    if not left_names or not right_names:
        return 0.0
    return len(left_names & right_names) / len(left_names | right_names)


def _author_key(value: str) -> str:
    parts = re_words(value)
    return parts[-1] if parts else ""


def re_words(value: str) -> list[str]:
    return [part for part in "".join(char if char.isalnum() else " " for char in value.casefold()).split() if part]
