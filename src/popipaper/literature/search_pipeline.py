from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Iterable

from popipaper.core.jsonio import read_jsonl, write_csv, write_json, write_jsonl
from popipaper.core.models import now_iso, stable_hash
from popipaper.core.workspace import Workspace
from popipaper.sources.arxiv import ArxivClient, ArxivSource
from popipaper.sources.base import PaperMeta, SearchRequest
from popipaper.sources.catalog import PaperMetaCatalog
from popipaper.sources.coordinator import CoordinatedSearchResult, SearchCoordinator
from popipaper.sources.dblp import DblpClient, DblpSource
from popipaper.sources.enrichment import EnrichmentResult, SemanticScholarEnricher, needs_abstract
from popipaper.sources.openalex import OpenAlexClient, OpenAlexSource
from popipaper.sources.papercopilot import PaperCopilotSource
from popipaper.sources.semantic_scholar import SemanticScholarClient, SemanticScholarSource


SEARCH_RESULT_FIELDS = [
    "paper_id",
    "title",
    "authors",
    "year",
    "venue",
    "abstract_available",
    "abstract_chars",
    "doi",
    "arxiv_id",
    "s2_id",
    "openalex_id",
    "primary_source",
    "discovered_by",
    "pdf_candidate_count",
    "primary_pdf_url",
    "url",
]


@dataclass(frozen=True)
class WorkspaceSearchResult:
    workspace: Path
    run_id: str
    found_count: int
    catalog_count: int
    source_names: tuple[str, ...]
    unresolved_scopes: tuple[str, ...]
    paper_meta_path: Path
    search_csv_path: Path
    source_plan_path: Path


@dataclass(frozen=True)
class WorkspaceEnrichmentResult:
    workspace: Path
    run_id: str
    requested_count: int
    enriched_count: int
    skipped_count: int
    not_found_count: int
    error_count: int
    catalog_count: int
    paper_meta_path: Path
    search_csv_path: Path


def build_search_coordinator(workspace: Workspace) -> SearchCoordinator:
    workspace.ensure()
    return SearchCoordinator(
        [
            PaperCopilotSource(),
            DblpSource(client=DblpClient(cache_dir=workspace.raw_dir / "dblp")),
            OpenAlexSource(client=OpenAlexClient(cache_dir=workspace.raw_dir / "openalex")),
            SemanticScholarSource(
                client=SemanticScholarClient(cache_dir=workspace.raw_dir / "semantic_scholar")
            ),
            ArxivSource(client=ArxivClient(cache_dir=workspace.raw_dir / "arxiv")),
        ]
    )


def run_workspace_search(
    workspace: Workspace,
    request: SearchRequest,
    *,
    source_names: Iterable[str] = ("auto",),
) -> WorkspaceSearchResult:
    workspace.ensure()
    coordinator = build_search_coordinator(workspace)
    result = coordinator.search(request, source_names=source_names)
    catalog = load_paper_meta_catalog(workspace)
    catalog.upsert_many(result.papers)
    save_paper_meta_catalog(workspace, catalog)
    workspace.upsert_papers([paper.to_paper() for paper in catalog.papers])
    search_csv_path = write_search_results_csv(workspace, catalog.papers)

    run_id = _run_id("search", request)
    record = _search_run_record(run_id, result, catalog_count=len(catalog))
    _append_jsonl(workspace.search_runs_path, record)
    write_json(workspace.source_plan_path, record)
    workspace.log(
        f"Search run {run_id}: found={len(result.papers)}, catalog={len(catalog)}, "
        f"sources={','.join(result.source_names)}, unresolved={len(result.unresolved_scopes)}"
    )
    return WorkspaceSearchResult(
        workspace=workspace.path,
        run_id=run_id,
        found_count=len(result.papers),
        catalog_count=len(catalog),
        source_names=result.source_names,
        unresolved_scopes=tuple(scope.label for scope in result.unresolved_scopes),
        paper_meta_path=workspace.paper_meta_path,
        search_csv_path=search_csv_path,
        source_plan_path=workspace.source_plan_path,
    )


def run_workspace_enrichment(
    workspace: Workspace,
    *,
    limit: int | None = None,
    force: bool = False,
) -> WorkspaceEnrichmentResult:
    workspace.ensure()
    catalog = load_paper_meta_catalog(workspace)
    selected = [paper for paper in catalog.papers if force or needs_abstract(paper.abstract)]
    if limit is not None:
        selected = selected[:limit]
    client = SemanticScholarClient(
        cache_dir=workspace.raw_dir / "semantic_scholar",
        request_delay=1.0,
    )
    enricher = SemanticScholarEnricher(client=client)
    results = enricher.enrich_many(selected, force=force)
    for result in results:
        catalog.upsert(result.paper)
    save_paper_meta_catalog(workspace, catalog)
    workspace.upsert_papers([paper.to_paper() for paper in catalog.papers])
    search_csv_path = write_search_results_csv(workspace, catalog.papers)

    run_id = _run_id("enrich", {"limit": limit, "force": force, "selected": len(selected)})
    counts = _enrichment_counts(results)
    record = {
        "run_id": run_id,
        "created_at": now_iso(),
        "requested_count": len(selected),
        "catalog_count": len(catalog),
        "counts": counts,
        "results": [
            {
                "paper_id": result.paper.paper_id,
                "title": result.paper.title,
                "status": result.status,
                "match_method": result.match_method,
                "title_similarity": result.title_similarity,
                "changed_fields": result.changed_fields,
                "diagnostics": [asdict(item) for item in result.diagnostics],
            }
            for result in results
        ],
    }
    _append_jsonl(workspace.enrichment_runs_path, record)
    workspace.log(
        f"Enrichment run {run_id}: requested={len(selected)}, enriched={counts['enriched']}, "
        f"not_found={counts['not_found']}, errors={counts['error']}"
    )
    return WorkspaceEnrichmentResult(
        workspace=workspace.path,
        run_id=run_id,
        requested_count=len(selected),
        enriched_count=counts["enriched"],
        skipped_count=counts["skipped"],
        not_found_count=counts["not_found"],
        error_count=counts["error"],
        catalog_count=len(catalog),
        paper_meta_path=workspace.paper_meta_path,
        search_csv_path=search_csv_path,
    )


def load_paper_meta_catalog(workspace: Workspace) -> PaperMetaCatalog:
    rows = read_jsonl(workspace.paper_meta_path)
    if rows:
        return PaperMetaCatalog(PaperMeta.from_dict(row) for row in rows)
    legacy: list[PaperMeta] = []
    for paper in workspace.load_papers().values():
        meta = PaperMeta.from_paper(paper)
        if not meta.source:
            meta = replace(meta, source="legacy", source_record_id=paper.paper_id)
        legacy.append(meta)
    return PaperMetaCatalog(legacy)


def save_paper_meta_catalog(workspace: Workspace, catalog: PaperMetaCatalog) -> Path:
    write_jsonl(workspace.paper_meta_path, [asdict(paper) for paper in catalog.sorted_papers()])
    return workspace.paper_meta_path


def write_search_results_csv(workspace: Workspace, papers: Iterable[PaperMeta]) -> Path:
    rows = [
        {
            "paper_id": paper.paper_id,
            "title": paper.title,
            "authors": "; ".join(paper.authors),
            "year": paper.year,
            "venue": paper.venue,
            "abstract_available": bool(paper.abstract),
            "abstract_chars": len(paper.abstract),
            "doi": paper.doi,
            "arxiv_id": paper.arxiv_id,
            "s2_id": paper.s2_id,
            "openalex_id": paper.openalex_id,
            "primary_source": paper.source,
            "discovered_by": "; ".join(paper.discovered_by),
            "pdf_candidate_count": len(paper.pdf_urls),
            "primary_pdf_url": paper.primary_pdf_url,
            "url": paper.url,
        }
        for paper in papers
    ]
    return write_csv(
        workspace.candidates_dir / "search_results.csv",
        sorted(rows, key=lambda row: (str(row["venue"]), str(row["year"]), str(row["title"]))),
        SEARCH_RESULT_FIELDS,
    )


def _search_run_record(
    run_id: str,
    result: CoordinatedSearchResult,
    *,
    catalog_count: int,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": now_iso(),
        "routing_mode": result.routing_mode,
        "request": asdict(result.request),
        "found_count": len(result.papers),
        "catalog_count": catalog_count,
        "unresolved_scopes": [asdict(scope) for scope in result.unresolved_scopes],
        "sources": [
            {
                "source": execution.source,
                "paper_count": len(execution.result.papers),
                "raw_count": execution.result.raw_count,
                "filtered_count": execution.result.filtered_count,
                "truncated": execution.result.truncated,
                "coverage": asdict(execution.result.coverage),
                "diagnostics": [asdict(item) for item in execution.result.diagnostics],
            }
            for execution in result.executions
        ],
    }


def _enrichment_counts(results: Iterable[EnrichmentResult]) -> dict[str, int]:
    counts = {"enriched": 0, "skipped": 0, "not_found": 0, "error": 0, "unchanged": 0}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    return counts


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    rows = read_jsonl(path)
    rows.append(row)
    write_jsonl(path, rows)


def _run_id(prefix: str, value: Any) -> str:
    timestamp = now_iso()
    return f"{prefix}-{timestamp.replace(':', '').replace('+', '-')}-{stable_hash(repr(value), length=8)}"
