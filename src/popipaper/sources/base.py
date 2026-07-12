from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from popipaper.core.models import Paper, stable_paper_id


@dataclass(frozen=True, order=True)
class VenueYear:
    """A venue/year slice requested from a literature source."""

    venue: str
    year: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "venue", str(self.venue).strip())
        object.__setattr__(self, "year", str(self.year).strip())

    @property
    def label(self) -> str:
        return f"{self.venue} {self.year}".strip()


@dataclass(frozen=True, order=True)
class PaperIdentifier:
    scheme: str
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "scheme", str(self.scheme).strip().casefold())
        object.__setattr__(self, "value", str(self.value).strip())


@dataclass(frozen=True)
class SearchRequest:
    """Source-neutral paper search request.

    ``scopes`` is explicit instead of storing separate venue and year lists, so
    callers can represent partial coverage without accidentally creating the
    wrong cartesian product. Use :meth:`for_venues_and_years` when a cartesian
    product is intended.
    """

    query: str = ""
    title: str = ""
    keywords: tuple[str, ...] = ()
    scopes: tuple[VenueYear, ...] = ()
    identifiers: tuple[PaperIdentifier, ...] = ()
    limit: int | None = None
    accepted_only: bool = True
    include_unknown_status: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "query", str(self.query).strip())
        object.__setattr__(self, "title", str(self.title).strip())
        object.__setattr__(self, "keywords", _string_tuple(self.keywords))
        object.__setattr__(self, "scopes", tuple(self.scopes))
        object.__setattr__(self, "identifiers", tuple(self.identifiers))
        if self.limit is not None and self.limit <= 0:
            raise ValueError("SearchRequest.limit must be positive when provided")

    @classmethod
    def for_venues_and_years(
        cls,
        *,
        venues: Iterable[str],
        years: Iterable[str | int],
        **kwargs: Any,
    ) -> "SearchRequest":
        scopes = tuple(
            VenueYear(venue=str(venue), year=str(year))
            for venue in venues
            for year in years
        )
        return cls(scopes=scopes, **kwargs)

    def identifier(self, scheme: str) -> str:
        normalized = scheme.strip().casefold()
        return next((item.value for item in self.identifiers if item.scheme == normalized), "")

    @property
    def search_terms(self) -> tuple[str, ...]:
        return _unique_strings((self.query, *self.keywords))


@dataclass(frozen=True)
class SourceCapabilities:
    title_search: bool = False
    keyword_search: bool = False
    venue_year_search: bool = False
    identifier_lookup: frozenset[str] = frozenset()
    exhaustive_venue_coverage: bool = False
    provides_abstracts: bool = False
    provides_pdf_candidates: bool = False


@dataclass(frozen=True)
class PaperMeta:
    """Common metadata emitted by every search source.

    A source may emit several candidate PDFs. Selecting and validating one of
    them belongs to the downstream PDF resolver, not to a search adapter.
    """

    source: str
    source_record_id: str
    title: str
    authors: tuple[str, ...] = ()
    year: str = ""
    venue: str = ""
    abstract: str = ""
    url: str = ""
    pdf_urls: tuple[str, ...] = ()
    doi: str = ""
    arxiv_id: str = ""
    s2_id: str = ""
    openalex_id: str = ""
    keywords: tuple[str, ...] = ()
    discovered_by: tuple[str, ...] = ()
    source_metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "source", str(self.source).strip())
        object.__setattr__(self, "source_record_id", str(self.source_record_id).strip())
        object.__setattr__(self, "title", str(self.title).strip())
        object.__setattr__(self, "authors", _string_tuple(self.authors))
        object.__setattr__(self, "year", str(self.year).strip())
        object.__setattr__(self, "venue", str(self.venue).strip())
        object.__setattr__(self, "abstract", str(self.abstract).strip())
        object.__setattr__(self, "url", str(self.url).strip())
        object.__setattr__(self, "pdf_urls", _unique_strings(self.pdf_urls))
        object.__setattr__(self, "doi", str(self.doi).strip().removeprefix("https://doi.org/"))
        object.__setattr__(self, "arxiv_id", str(self.arxiv_id).strip().removeprefix("arxiv:"))
        object.__setattr__(self, "s2_id", str(self.s2_id).strip().removeprefix("s2:"))
        object.__setattr__(self, "openalex_id", str(self.openalex_id).strip())
        object.__setattr__(self, "keywords", _string_tuple(self.keywords))
        object.__setattr__(self, "discovered_by", _unique_strings(self.discovered_by))
        object.__setattr__(self, "source_metadata", dict(self.source_metadata))

    @property
    def primary_pdf_url(self) -> str:
        return self.pdf_urls[0] if self.pdf_urls else ""

    @property
    def paper_id(self) -> str:
        if self.s2_id or self.arxiv_id or self.doi or self.openalex_id:
            return stable_paper_id(
                s2_id=self.s2_id,
                arxiv_id=self.arxiv_id,
                doi=self.doi,
                openalex_id=self.openalex_id,
                title=self.title,
            )
        if self.source and self.source_record_id:
            prefix = f"{self.source}:"
            return self.source_record_id if self.source_record_id.startswith(prefix) else prefix + self.source_record_id
        return stable_paper_id(title=self.title)

    def to_paper(self) -> Paper:
        return Paper(
            paper_id=self.paper_id,
            title=self.title,
            authors=list(self.authors),
            year=self.year,
            venue=self.venue,
            abstract=self.abstract,
            url=self.url,
            pdf_url=self.primary_pdf_url,
            doi=self.doi,
            arxiv_id=self.arxiv_id,
            s2_id=self.s2_id,
            openalex_id=self.openalex_id,
            source=self.source,
            fields_of_study=[],
            discovered_by="; ".join(self.discovered_by),
            raw=dict(self.source_metadata),
        )

    @classmethod
    def from_paper(
        cls,
        paper: Paper,
        *,
        source_record_id: str | None = None,
        pdf_urls: Iterable[str] = (),
        keywords: Iterable[str] = (),
    ) -> "PaperMeta":
        candidates = _unique_strings((paper.pdf_url, *pdf_urls))
        discovered_by = tuple(part.strip() for part in paper.discovered_by.split(";") if part.strip())
        return cls(
            source=paper.source,
            source_record_id=source_record_id or paper.paper_id,
            title=paper.title,
            authors=tuple(paper.authors),
            year=paper.year,
            venue=paper.venue,
            abstract=paper.abstract,
            url=paper.url,
            pdf_urls=candidates,
            doi=paper.doi,
            arxiv_id=paper.arxiv_id,
            s2_id=paper.s2_id,
            openalex_id=paper.openalex_id,
            keywords=tuple(keywords),
            discovered_by=discovered_by,
            source_metadata=paper.raw,
        )


@dataclass(frozen=True)
class SearchDiagnostic:
    code: str
    message: str
    level: str = "info"
    scope: VenueYear | None = None
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchCoverage:
    requested_scopes: tuple[VenueYear, ...] = ()
    covered_scopes: tuple[VenueYear, ...] = ()
    missing_scopes: tuple[VenueYear, ...] = ()
    complete: bool = False


@dataclass(frozen=True)
class SearchResult:
    source: str
    papers: tuple[PaperMeta, ...] = ()
    coverage: SearchCoverage = field(default_factory=SearchCoverage)
    diagnostics: tuple[SearchDiagnostic, ...] = ()
    raw_count: int = 0
    filtered_count: int = 0
    truncated: bool = False

    def to_papers(self) -> list[Paper]:
        return [meta.to_paper() for meta in self.papers]


class SearchSource(ABC):
    """Abstract interface implemented by every literature search source."""

    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def capabilities(self) -> SourceCapabilities:
        raise NotImplementedError

    @abstractmethod
    def search(self, request: SearchRequest) -> SearchResult:
        raise NotImplementedError


def _string_tuple(values: Iterable[Any]) -> tuple[str, ...]:
    return tuple(str(value).strip() for value in values if str(value).strip())


def _unique_strings(values: Iterable[Any]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return tuple(result)
