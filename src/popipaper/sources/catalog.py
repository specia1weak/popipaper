from __future__ import annotations

import html
import re
from dataclasses import replace
from typing import Any, Iterable

from popipaper.sources.base import PaperMeta


SOURCE_PRIORITY = {
    "papercopilot": 100,
    "dblp": 90,
    "arxiv": 80,
    "openalex": 70,
    "semantic_scholar": 60,
    "legacy": 10,
}


class PaperMetaCatalog:
    """Deduplicate and merge source-neutral paper metadata records."""

    def __init__(self, papers: Iterable[PaperMeta] = ()) -> None:
        self._papers: list[PaperMeta] = []
        self._index: dict[str, set[int]] = {}
        self.upsert_many(papers)

    @property
    def papers(self) -> tuple[PaperMeta, ...]:
        return tuple(self._papers)

    def __len__(self) -> int:
        return len(self._papers)

    def upsert_many(self, papers: Iterable[PaperMeta]) -> None:
        for paper in papers:
            self.upsert(paper)

    def upsert(self, paper: PaperMeta) -> PaperMeta:
        candidate_indices: set[int] = set()
        for key in identity_keys(paper):
            candidate_indices.update(self._index.get(key, set()))
        matched_index = next(
            (index for index in sorted(candidate_indices) if same_paper(self._papers[index], paper)),
            None,
        )
        if matched_index is None:
            matched_index = len(self._papers)
            self._papers.append(paper)
        else:
            self._papers[matched_index] = merge_paper_meta(self._papers[matched_index], paper)
        self._reindex(matched_index)
        return self._papers[matched_index]

    def sorted_papers(self) -> list[PaperMeta]:
        return sorted(
            self._papers,
            key=lambda paper: (
                -(int(paper.year) if paper.year.isdigit() else 0),
                paper.venue.casefold(),
                paper.title.casefold(),
            ),
        )

    def _reindex(self, index: int) -> None:
        for indices in self._index.values():
            indices.discard(index)
        for key in identity_keys(self._papers[index]):
            self._index.setdefault(key, set()).add(index)


def merge_paper_meta(left: PaperMeta, right: PaperMeta) -> PaperMeta:
    primary, secondary = _ordered_sources(left, right)
    abstract = _best_abstract(primary.abstract, secondary.abstract)
    metadata = _merge_source_metadata(primary, secondary)
    return replace(
        primary,
        title=_best_title(primary, secondary),
        authors=primary.authors or secondary.authors,
        year=primary.year or secondary.year,
        venue=_best_venue(primary, secondary),
        abstract=abstract,
        url=primary.url or secondary.url,
        pdf_urls=_unique((*primary.pdf_urls, *secondary.pdf_urls)),
        doi=primary.doi or secondary.doi,
        arxiv_id=primary.arxiv_id or secondary.arxiv_id,
        s2_id=primary.s2_id or secondary.s2_id,
        openalex_id=primary.openalex_id or secondary.openalex_id,
        keywords=_unique((*primary.keywords, *secondary.keywords)),
        discovered_by=_unique((*primary.discovered_by, *secondary.discovered_by)),
        source_metadata=metadata,
    )


def same_paper(left: PaperMeta, right: PaperMeta) -> bool:
    identifier_pairs = (
        (left.doi.casefold(), right.doi.casefold()),
        (left.arxiv_id.casefold(), right.arxiv_id.casefold()),
        (left.s2_id.casefold(), right.s2_id.casefold()),
        (_openalex_key(left.openalex_id), _openalex_key(right.openalex_id)),
    )
    if any(a and b and a == b for a, b in identifier_pairs):
        return True
    left_title = bibliographic_title(left.title)
    right_title = bibliographic_title(right.title)
    if not left_title or left_title != right_title:
        return False
    if left.year and right.year and left.year.isdigit() and right.year.isdigit():
        return abs(int(left.year) - int(right.year)) <= 1
    return True


def identity_keys(paper: PaperMeta) -> tuple[str, ...]:
    keys: list[str] = []
    if paper.doi:
        keys.append("doi:" + paper.doi.casefold())
    if paper.arxiv_id:
        keys.append("arxiv:" + paper.arxiv_id.casefold())
    if paper.s2_id:
        keys.append("s2:" + paper.s2_id.casefold())
    if paper.openalex_id:
        keys.append("openalex:" + _openalex_key(paper.openalex_id))
    title = bibliographic_title(paper.title)
    if title:
        keys.append(f"title:{title}:{paper.year}")
        keys.append(f"title:{title}:*")
    if paper.source and paper.source_record_id:
        keys.append(f"source:{paper.source}:{paper.source_record_id}")
    return tuple(keys)


def bibliographic_title(value: str) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\\(?:text|mathrm|mathbf|mathit)\s*\{([^}]*)\}", r"\1", text)
    text = re.sub(r"[^0-9a-z]+", " ", text.casefold())
    return " ".join(text.split())


def _ordered_sources(left: PaperMeta, right: PaperMeta) -> tuple[PaperMeta, PaperMeta]:
    left_priority = SOURCE_PRIORITY.get(left.source, 50)
    right_priority = SOURCE_PRIORITY.get(right.source, 50)
    return (right, left) if right_priority > left_priority else (left, right)


def _best_title(primary: PaperMeta, secondary: PaperMeta) -> str:
    if not primary.title:
        return secondary.title
    if bibliographic_title(primary.title) == bibliographic_title(secondary.title):
        return primary.title
    return primary.title if len(primary.title) >= len(secondary.title) else secondary.title


def _best_venue(primary: PaperMeta, secondary: PaperMeta) -> str:
    generic = {"", "arxiv", "corr"}
    if primary.venue.casefold() in generic and secondary.venue.casefold() not in generic:
        return secondary.venue
    return primary.venue or secondary.venue


def _best_abstract(left: str, right: str) -> str:
    left_clean = " ".join(left.split())
    right_clean = " ".join(right.split())
    if len(left_clean) < 20:
        return right_clean
    if len(right_clean) < 20:
        return left_clean
    return left_clean if len(left_clean) >= len(right_clean) else right_clean


def _merge_source_metadata(primary: PaperMeta, secondary: PaperMeta) -> dict[str, Any]:
    merged = _without_source_records(primary.source_metadata)
    for key, value in _without_source_records(secondary.source_metadata).items():
        if key == "enrichments" and isinstance(value, dict):
            existing = dict(merged.get("enrichments") or {})
            existing.update(value)
            merged["enrichments"] = existing
        elif key not in merged:
            merged[key] = value
    records = [*_source_records(primary), *_source_records(secondary)]
    unique_records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for record in records:
        key = (str(record.get("source") or ""), str(record.get("source_record_id") or ""))
        if key not in seen:
            seen.add(key)
            unique_records.append(record)
    merged["source_records"] = unique_records
    return merged


def _source_records(paper: PaperMeta) -> list[dict[str, Any]]:
    existing = paper.source_metadata.get("source_records")
    records = [dict(item) for item in existing if isinstance(item, dict)] if isinstance(existing, list) else []
    current = {
        "source": paper.source,
        "source_record_id": paper.source_record_id,
        "metadata": _without_source_records(paper.source_metadata),
    }
    if not any(
        item.get("source") == current["source"] and item.get("source_record_id") == current["source_record_id"]
        for item in records
    ):
        records.append(current)
    return records


def _without_source_records(value: Any) -> dict[str, Any]:
    result = dict(value) if isinstance(value, dict) else {}
    result.pop("source_records", None)
    return result


def _openalex_key(value: str) -> str:
    return str(value or "").rsplit("/", 1)[-1].casefold()


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return tuple(result)
