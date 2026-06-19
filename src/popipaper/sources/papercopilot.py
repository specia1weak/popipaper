from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from popipaper.core.config import LEGACY_PROJECT_ROOT, PROJECT_ROOT
from popipaper.core.models import Paper


PAPERCOPILOT_DATA_DIR = PROJECT_ROOT / "data" / "papercopilot"
LEGACY_PAPERCOPILOT_DATA_DIR = LEGACY_PROJECT_ROOT / "data" / "paper_search" / "papercopilot"
REJECT_STATUSES = {"reject", "withdraw", "desk reject", "desk-reject", "rejected", "withdrawn"}
ACCEPT_SIGNALS = ("poster", "spotlight", "oral", "accept", "accepted", "conditional")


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
    path = resolve_dataset_path(dataset)
    venue, year = parse_dataset_name(path.stem)
    rows = _read_json(path)
    keyword_list = [keyword.casefold() for keyword in keywords if keyword]
    papers: list[Paper] = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        if accepted_only and not is_accepted(raw, include_empty_status=include_empty_status):
            continue
        if keyword_list and not _matches_keywords(raw, keyword_list):
            continue
        paper = paper_from_raw(raw, dataset=path.stem, venue=venue, year=year)
        if not paper.title:
            continue
        papers.append(paper)
        if limit is not None and len(papers) >= limit:
            break
    return papers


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
