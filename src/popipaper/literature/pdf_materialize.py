from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import requests

from popipaper.core.jsonio import read_jsonl, write_csv, write_json
from popipaper.core.models import Paper, ScreeningDecision, normalize_title, stable_hash, title_slug
from popipaper.core.workspace import Workspace
from popipaper.sources.base import PaperMeta
from popipaper.sources.openalex import OpenAlexClient
from popipaper.zotero.client import ZoteroLocalClient, resolve_pdf_url


MANIFEST_FIELDS = [
    "paper_id",
    "score",
    "category",
    "title",
    "year",
    "zotero_item_key",
    "pdf_child_key",
    "status",
    "source_kind",
    "source_path",
    "local_pdf_path",
    "bytes",
]
MISSING_FIELDS = [
    "paper_id",
    "score",
    "category",
    "title",
    "authors",
    "year",
    "venue",
    "doi",
    "arxiv_id",
    "paper_url",
    "candidate_urls",
    "failure_reason",
    "reason",
    "zotero_item_key",
    "pdf_url",
    "manual_doi_url",
]


@dataclass(frozen=True)
class PdfMaterializeResult:
    workspace: str
    pdf_dir: Path
    eligible_count: int
    selected_count: int
    local_pdf_count: int
    copied_count: int
    downloaded_count: int
    existing_count: int
    missing_count: int
    error_count: int
    zotero_checked: bool
    zotero_available: bool
    manifest_path: Path
    missing_path: Path
    error_path: Path
    summary_path: Path


def materialize_workspace_pdfs(
    workspace: Workspace,
    *,
    min_score: int = 4,
    limit: int | None = None,
    output_dir: str | Path | None = None,
    use_zotero: bool = True,
    download: bool = True,
    force: bool = False,
    request_delay: float = 0.05,
    openalex_client: OpenAlexClient | None = None,
) -> PdfMaterializeResult:
    """Copy or download selected paper PDFs into a workspace-local directory."""

    selected = _selected_papers(workspace, min_score=min_score)
    eligible_count = len(selected)
    if limit is not None:
        selected = selected[:limit]

    papers_root = workspace.path / "papers"
    pdf_dir = _resolve_output_dir(workspace, output_dir)
    pdf_dir.mkdir(parents=True, exist_ok=True)

    client = ZoteroLocalClient()
    zotero_status = client.status() if use_zotero else None
    zotero_available = bool(
        zotero_status and zotero_status.connector_running and zotero_status.local_api_enabled
    )
    http_session = requests.Session()
    openalex = openalex_client or OpenAlexClient(cache_dir=workspace.raw_dir / "openalex")
    candidate_urls = _workspace_pdf_candidates(workspace)

    manifest_rows: list[dict[str, Any]] = []
    missing_rows: list[dict[str, Any]] = []
    error_rows: list[dict[str, Any]] = []

    for paper, decision in selected:
        row = _materialize_one(
            paper=paper,
            decision=decision,
            pdf_dir=pdf_dir,
            client=client,
            http_session=http_session,
            use_zotero=zotero_available,
            download=download,
            force=force,
            pdf_candidates=candidate_urls.get(normalize_title(paper.title), ()),
            openalex_client=openalex,
        )
        if row["kind"] == "manifest":
            manifest_rows.append(row["data"])
        elif row["kind"] == "missing":
            missing_rows.append(row["data"])
        else:
            error_rows.append(row["data"])
            missing_rows.append(row["missing"])
        if request_delay > 0:
            time.sleep(request_delay)

    manifest_path = papers_root / "paper_files.csv"
    missing_path = papers_root / "missing_pdfs.csv"
    error_path = papers_root / "pdf_copy_errors.json"
    summary_path = papers_root / "pdf_copy_summary.json"

    write_csv(
        manifest_path,
        sorted(manifest_rows, key=lambda item: (-int(item["score"]), str(item["title"]))),
        MANIFEST_FIELDS,
    )
    write_csv(
        missing_path,
        sorted(missing_rows, key=lambda item: (-int(item["score"]), str(item["title"]))),
        MISSING_FIELDS,
    )
    write_json(error_path, error_rows)

    result = PdfMaterializeResult(
        workspace=workspace.name,
        pdf_dir=pdf_dir,
        eligible_count=eligible_count,
        selected_count=len(selected),
        local_pdf_count=len(manifest_rows),
        copied_count=sum(1 for row in manifest_rows if row["status"] == "copied"),
        downloaded_count=sum(1 for row in manifest_rows if row["status"] == "downloaded"),
        existing_count=sum(1 for row in manifest_rows if row["status"] == "exists"),
        missing_count=len(missing_rows),
        error_count=len(error_rows),
        zotero_checked=use_zotero,
        zotero_available=zotero_available,
        manifest_path=manifest_path,
        missing_path=missing_path,
        error_path=error_path,
        summary_path=summary_path,
    )
    write_json(summary_path, result)
    workspace.log(
        "Workspace PDF files materialized: "
        f"selected={len(selected)}, local={len(manifest_rows)}, missing={len(missing_rows)}, "
        f"errors={len(error_rows)}, dir={pdf_dir}"
    )
    return result


def _selected_papers(workspace: Workspace, *, min_score: int) -> list[tuple[Paper, ScreeningDecision]]:
    papers = workspace.load_papers()
    decisions = workspace.load_screenings()
    selected: list[tuple[Paper, ScreeningDecision]] = []
    for paper_id, decision in decisions.items():
        paper = papers.get(paper_id)
        if paper and decision.score >= min_score:
            selected.append((paper, decision))
    return sorted(selected, key=lambda item: (-item[1].score, item[0].title))


def _resolve_output_dir(workspace: Workspace, output_dir: str | Path | None) -> Path:
    if output_dir is None:
        return workspace.path / "papers" / "pdfs"
    path = Path(output_dir)
    if not path.is_absolute():
        path = workspace.path / path
    return path


def _materialize_one(
    *,
    paper: Paper,
    decision: ScreeningDecision,
    pdf_dir: Path,
    client: ZoteroLocalClient,
    http_session: requests.Session,
    use_zotero: bool,
    download: bool,
    force: bool,
    pdf_candidates: tuple[str, ...] = (),
    openalex_client: OpenAlexClient | None = None,
) -> dict[str, Any]:
    dest = pdf_dir / _pdf_filename(paper, decision)
    pdf_urls = _unique_urls((*pdf_candidates, resolve_pdf_url(paper)))
    openalex_urls: tuple[str, ...] = ()
    openalex_lookup = ""
    zotero_item_key = ""
    pdf_child_key = ""
    zotero_error = ""

    if use_zotero:
        try:
            existing = client.find_exact_title(paper.title)
            if existing:
                zotero_item_key = str(existing.get("key") or "")
                pdf_children = client.get_pdf_children(zotero_item_key) if zotero_item_key else []
                if pdf_children:
                    pdf_child_key = str(pdf_children[0].get("key") or "")
                    source_path = client.get_attachment_file_path(pdf_child_key)
                    if source_path and source_path.exists() and _is_pdf(source_path):
                        status = _copy_pdf(source_path, dest, force=force)
                        return {
                            "kind": "manifest",
                            "data": _manifest_row(
                                paper,
                                decision,
                                zotero_item_key=zotero_item_key,
                                pdf_child_key=pdf_child_key,
                                status=status,
                                source_kind="zotero_attachment",
                                source_path=str(source_path),
                                dest=dest,
                            ),
                        }
                    zotero_error = f"Zotero attachment file is missing or not a PDF: {source_path}"
        except Exception as exc:
            zotero_error = str(exc)

    # Keep the fallback deliberately narrow: only exact DOI lookups for a
    # screened paper that does not already have a plausible direct PDF URL.
    if download and paper.doi and not _has_direct_pdf_url(pdf_urls) and openalex_client:
        try:
            openalex_urls = openalex_client.find_open_pdf_urls_by_doi(paper.doi)
            openalex_lookup = "resolved" if openalex_urls else "no_open_pdf"
            pdf_urls = _unique_urls((*openalex_urls, *pdf_urls))
        except Exception as exc:
            openalex_lookup = f"error: {exc}"

    pdf_url = pdf_urls[0] if pdf_urls else ""

    if download and pdf_urls:
        attempts: list[dict[str, str]] = []
        for candidate_url in pdf_urls:
            try:
                status = _download_pdf(http_session, candidate_url, dest, force=force)
                return {
                    "kind": "manifest",
                    "data": _manifest_row(
                        paper,
                        decision,
                        zotero_item_key=zotero_item_key,
                        pdf_child_key=pdf_child_key,
                        status=status,
                        source_kind="openalex_doi" if candidate_url in openalex_urls else "pdf_candidate",
                        source_path=candidate_url,
                        dest=dest,
                    ),
                }
            except Exception as exc:
                attempts.append({"url": candidate_url, "error": str(exc)})
        failure_reason = f"All {len(pdf_urls)} PDF candidates failed validation or download"
        error_data = {
            **_manual_handoff(paper, pdf_urls),
            "paper_id": paper.paper_id,
            "score": decision.score,
            "category": decision.category,
            "zotero_item_key": zotero_item_key,
            "pdf_child_key": pdf_child_key,
            "pdf_url": pdf_url,
            "pdf_candidates": list(pdf_urls),
            "zotero_error": zotero_error,
            "openalex_lookup": openalex_lookup,
            "attempts": attempts,
            "error": failure_reason,
        }
        return {
            "kind": "error",
            "data": error_data,
            "missing": _missing_row(
                paper,
                decision,
                reason=failure_reason,
                zotero_item_key=zotero_item_key,
                pdf_urls=pdf_urls,
            ),
        }

    reason = "No Zotero PDF child and no resolvable PDF URL"
    if zotero_error and not pdf_url:
        reason = f"{reason}; Zotero lookup issue: {zotero_error}"
    elif not download and pdf_url:
        reason = "PDF URL is available but direct downloading is disabled"
    elif openalex_lookup == "no_open_pdf":
        reason = f"{reason}; OpenAlex DOI lookup found no open PDF"
    elif openalex_lookup.startswith("error:"):
        reason = f"{reason}; OpenAlex DOI lookup failed: {openalex_lookup.removeprefix('error: ')}"
    return {
        "kind": "missing",
        "data": _missing_row(
            paper,
            decision,
            reason=reason,
            zotero_item_key=zotero_item_key,
            pdf_urls=pdf_urls,
        ),
    }


def _workspace_pdf_candidates(workspace: Workspace) -> dict[str, tuple[str, ...]]:
    """Load ranked candidates retained by the source-neutral metadata catalog."""
    result: dict[str, tuple[str, ...]] = {}
    for row in read_jsonl(workspace.paper_meta_path):
        meta = PaperMeta.from_dict(row)
        key = normalize_title(meta.title)
        if key:
            result[key] = _unique_urls((*result.get(key, ()), *meta.ranked_pdf_urls))
    return result


def _unique_urls(values: tuple[str, ...]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return tuple(result)


def _has_direct_pdf_url(values: tuple[str, ...]) -> bool:
    for value in values:
        parsed = urlparse(value)
        host = parsed.netloc.casefold()
        path = parsed.path.casefold()
        if host == "doi.org":
            continue
        if (
            path.endswith(".pdf")
            or "/pdf/" in path
            or path.endswith("/pdf")
            or (host == "openreview.net" and path == "/attachment")
            or ("ncbi.nlm.nih.gov" in host and "/pmc/" in path)
        ):
            return True
    return False


def _manual_handoff(paper: Paper, pdf_urls: tuple[str, ...]) -> dict[str, Any]:
    doi = paper.doi.strip().removeprefix("https://doi.org/")
    manual_doi_url = f"https://doi.org/{quote(doi, safe='/:;()')}" if doi else ""
    return {
        "title": paper.title,
        "authors": "; ".join(paper.authors),
        "year": paper.year,
        "venue": paper.venue,
        "doi": doi,
        "arxiv_id": paper.arxiv_id,
        "paper_url": paper.url or manual_doi_url,
        "candidate_urls": " | ".join(pdf_urls),
        "manual_doi_url": manual_doi_url,
    }


def _missing_row(
    paper: Paper,
    decision: ScreeningDecision,
    *,
    reason: str,
    zotero_item_key: str,
    pdf_urls: tuple[str, ...],
) -> dict[str, Any]:
    return {
        **_manual_handoff(paper, pdf_urls),
        "paper_id": paper.paper_id,
        "score": decision.score,
        "category": decision.category,
        "failure_reason": reason,
        "reason": reason,
        "zotero_item_key": zotero_item_key,
        "pdf_url": pdf_urls[0] if pdf_urls else "",
    }


def _pdf_filename(paper: Paper, decision: ScreeningDecision) -> str:
    slug = title_slug(paper.title, max_length=90)
    year = paper.year or "nd"
    suffix = stable_hash(paper.paper_id, length=8)
    return f"s{decision.score}_{year}_{slug}_{suffix}.pdf"


def _manifest_row(
    paper: Paper,
    decision: ScreeningDecision,
    *,
    zotero_item_key: str,
    pdf_child_key: str,
    status: str,
    source_kind: str,
    source_path: str,
    dest: Path,
) -> dict[str, Any]:
    return {
        "paper_id": paper.paper_id,
        "score": decision.score,
        "category": decision.category,
        "title": paper.title,
        "year": paper.year,
        "zotero_item_key": zotero_item_key,
        "pdf_child_key": pdf_child_key,
        "status": status,
        "source_kind": source_kind,
        "source_path": source_path,
        "local_pdf_path": str(dest),
        "bytes": dest.stat().st_size if dest.exists() else 0,
    }


def _copy_pdf(source: Path, dest: Path, *, force: bool) -> str:
    if dest.exists() and _is_pdf(dest) and not force:
        return "exists"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(f"{dest.suffix}.tmp")
    shutil.copy2(source, tmp_path)
    tmp_path.replace(dest)
    return "copied"


def _download_pdf(session: requests.Session, url: str, dest: Path, *, force: bool) -> str:
    if dest.exists() and _is_pdf(dest) and not force:
        return "exists"
    response = session.get(
        url,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=90,
        allow_redirects=True,
    )
    response.raise_for_status()
    content_type = response.headers.get("content-type", "").lower()
    content = response.content
    if not content.startswith(b"%PDF") and "pdf" not in content_type:
        raise RuntimeError(f"URL did not return a PDF. content-type={content_type}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(f"{dest.suffix}.tmp")
    tmp_path.write_bytes(content)
    tmp_path.replace(dest)
    return "downloaded"


def _is_pdf(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False
