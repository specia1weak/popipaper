from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def normalize_title(value: str) -> str:
    return " ".join((value or "").casefold().strip().split())


def title_slug(value: str, *, max_length: int = 48) -> str:
    ascii_value = (value or "").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_value).strip("-").lower()
    return (slug or "paper")[:max_length].strip("-") or "paper"


def stable_hash(value: str, *, length: int = 12) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:length]


def stable_paper_id(
    *,
    s2_id: str | None = None,
    arxiv_id: str | None = None,
    doi: str | None = None,
    openalex_id: str | None = None,
    title: str = "",
) -> str:
    if s2_id:
        return f"s2:{s2_id}"
    if arxiv_id:
        return f"arxiv:{arxiv_id.lower()}"
    if doi:
        return f"doi:{doi.lower().removeprefix('https://doi.org/')}"
    if openalex_id:
        return f"openalex:{openalex_id.rsplit('/', 1)[-1]}"
    return f"title:{stable_hash(normalize_title(title) or title)}"


@dataclass(frozen=True)
class Paper:
    paper_id: str
    title: str
    authors: list[str] = field(default_factory=list)
    year: str = ""
    venue: str = ""
    abstract: str = ""
    url: str = ""
    pdf_url: str = ""
    doi: str = ""
    arxiv_id: str = ""
    s2_id: str = ""
    openalex_id: str = ""
    source: str = ""
    citation_count: int | None = None
    reference_count: int | None = None
    fields_of_study: list[str] = field(default_factory=list)
    discovered_by: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Paper":
        values = dict(data)
        for key in ("authors", "fields_of_study"):
            value = values.get(key)
            if value is None:
                values[key] = []
            elif isinstance(value, str):
                values[key] = [part.strip() for part in value.split(";") if part.strip()]
        raw = values.get("raw")
        if raw is None or not isinstance(raw, dict):
            values["raw"] = {}
        return cls(**{field_name: values.get(field_name, field.default) for field_name, field in cls.__dataclass_fields__.items()})

    @classmethod
    def from_semantic_scholar(cls, data: dict[str, Any], *, discovered_by: str = "") -> "Paper":
        external = data.get("externalIds") if isinstance(data.get("externalIds"), dict) else {}
        paper_id = str(data.get("paperId") or "")
        arxiv_id = str(external.get("ArXiv") or "")
        doi = str(external.get("DOI") or "")
        authors = [
            str(author.get("name") or "").strip()
            for author in data.get("authors", [])
            if isinstance(author, dict) and str(author.get("name") or "").strip()
        ]
        open_pdf = data.get("openAccessPdf") if isinstance(data.get("openAccessPdf"), dict) else {}
        title = str(data.get("title") or "").strip()
        fields = data.get("fieldsOfStudy")
        fields_of_study = [str(item) for item in fields] if isinstance(fields, list) else []
        url = str(data.get("url") or "")
        if not url and arxiv_id:
            url = f"https://arxiv.org/abs/{arxiv_id}"
        return cls(
            paper_id=stable_paper_id(s2_id=paper_id, arxiv_id=arxiv_id, doi=doi, title=title),
            title=title,
            authors=authors,
            year=str(data.get("year") or ""),
            venue=str(data.get("venue") or ""),
            abstract=str(data.get("abstract") or ""),
            url=url,
            pdf_url=str(open_pdf.get("url") or ""),
            doi=doi,
            arxiv_id=arxiv_id,
            s2_id=paper_id,
            source="semantic_scholar",
            citation_count=_int_or_none(data.get("citationCount")),
            reference_count=_int_or_none(data.get("referenceCount")),
            fields_of_study=fields_of_study,
            discovered_by=discovered_by,
            raw=data,
        )

    @classmethod
    def from_openalex(cls, data: dict[str, Any], *, discovered_by: str = "") -> "Paper":
        title = str(data.get("title") or data.get("display_name") or "").strip()
        authors: list[str] = []
        for authorship in data.get("authorships", []) if isinstance(data.get("authorships"), list) else []:
            author = authorship.get("author") if isinstance(authorship, dict) else None
            if isinstance(author, dict) and author.get("display_name"):
                authors.append(str(author["display_name"]))
        external = data.get("ids") if isinstance(data.get("ids"), dict) else {}
        doi = str(data.get("doi") or "").removeprefix("https://doi.org/")
        primary = data.get("primary_location") if isinstance(data.get("primary_location"), dict) else {}
        source = primary.get("source") if isinstance(primary.get("source"), dict) else {}
        best_oa = data.get("best_oa_location") if isinstance(data.get("best_oa_location"), dict) else {}
        openalex_id = str(data.get("id") or "")
        return cls(
            paper_id=stable_paper_id(
                doi=doi,
                openalex_id=openalex_id,
                title=title,
            ),
            title=title,
            authors=authors,
            year=str(data.get("publication_year") or ""),
            venue=str(source.get("display_name") or ""),
            abstract=_openalex_abstract(data.get("abstract_inverted_index")),
            url=str(data.get("doi") or external.get("openalex") or openalex_id or ""),
            pdf_url=str(best_oa.get("pdf_url") or ""),
            doi=doi,
            openalex_id=openalex_id,
            source="openalex",
            citation_count=_int_or_none(data.get("cited_by_count")),
            reference_count=None,
            fields_of_study=[],
            discovered_by=discovered_by,
            raw=data,
        )

    def merge(self, other: "Paper") -> "Paper":
        if normalize_title(self.title) != normalize_title(other.title) and self.paper_id != other.paper_id:
            return other
        return Paper(
            paper_id=self.paper_id if self.s2_id or self.paper_id.startswith("s2:") else other.paper_id,
            title=self.title or other.title,
            authors=self.authors or other.authors,
            year=self.year or other.year,
            venue=self.venue or other.venue,
            abstract=self.abstract or other.abstract,
            url=self.url or other.url,
            pdf_url=self.pdf_url or other.pdf_url,
            doi=self.doi or other.doi,
            arxiv_id=self.arxiv_id or other.arxiv_id,
            s2_id=self.s2_id or other.s2_id,
            openalex_id=self.openalex_id or other.openalex_id,
            source=self.source or other.source,
            citation_count=self.citation_count if self.citation_count is not None else other.citation_count,
            reference_count=self.reference_count if self.reference_count is not None else other.reference_count,
            fields_of_study=self.fields_of_study or other.fields_of_study,
            discovered_by="; ".join(part for part in sorted({self.discovered_by, other.discovered_by}) if part),
            raw=self.raw or other.raw,
        )


@dataclass(frozen=True)
class CitationEdge:
    source_id: str
    target_id: str
    relation: str
    hop: int
    source_api: str
    discovered_at: str = field(default_factory=now_iso)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CitationEdge":
        return cls(
            source_id=str(data.get("source_id") or ""),
            target_id=str(data.get("target_id") or ""),
            relation=str(data.get("relation") or "cites"),
            hop=int(data.get("hop") or 0),
            source_api=str(data.get("source_api") or ""),
            discovered_at=str(data.get("discovered_at") or now_iso()),
        )

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.source_id, self.target_id, self.relation)


@dataclass(frozen=True)
class ScreeningDecision:
    paper_id: str
    score: int
    label: str
    category: str
    reason: str
    evidence: str = ""
    matched_terms: list[str] = field(default_factory=list)
    decision_source: str = "rules"
    llm_error: str = ""
    created_at: str = field(default_factory=now_iso)
    target_id: str = ""
    target_version: int = 1
    target_hash: str = ""
    included: bool | None = None
    criteria: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    prompt_hash: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ScreeningDecision":
        matched_terms = data.get("matched_terms")
        if isinstance(matched_terms, str):
            matched_terms = [part.strip() for part in matched_terms.split(";") if part.strip()]
        if not isinstance(matched_terms, list):
            matched_terms = []
        return cls(
            paper_id=str(data.get("paper_id") or ""),
            score=int(data.get("score") or 0),
            label=str(data.get("label") or "unknown"),
            category=str(data.get("category") or "other"),
            reason=str(data.get("reason") or ""),
            evidence=str(data.get("evidence") or ""),
            matched_terms=[str(item) for item in matched_terms],
            decision_source=str(data.get("decision_source") or "rules"),
            llm_error=str(data.get("llm_error") or ""),
            created_at=str(data.get("created_at") or now_iso()),
            target_id=str(data.get("target_id") or ""),
            target_version=int(data.get("target_version") or 1),
            target_hash=str(data.get("target_hash") or ""),
            included=data.get("included") if isinstance(data.get("included"), bool) else None,
            criteria=[dict(item) for item in data.get("criteria") or () if isinstance(item, dict)],
            model=str(data.get("model") or ""),
            prompt_hash=str(data.get("prompt_hash") or ""),
        )


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _openalex_abstract(value: Any) -> str:
    if not isinstance(value, dict):
        return ""
    positioned: list[tuple[int, str]] = []
    for word, positions in value.items():
        if not isinstance(positions, list):
            continue
        for position in positions:
            try:
                positioned.append((int(position), str(word)))
            except (TypeError, ValueError):
                continue
    return " ".join(word for _, word in sorted(positioned))
