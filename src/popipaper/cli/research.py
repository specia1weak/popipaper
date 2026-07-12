from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable

from popipaper.core.workspace import Workspace
from popipaper.literature.pdf_materialize import materialize_workspace_pdfs
from popipaper.literature.quickscan_report import generate_quickscan_report
from popipaper.literature.search_pipeline import run_workspace_enrichment, run_workspace_search
from popipaper.llm.screen import screen_workspace
from popipaper.sources import PaperIdentifier, SearchRequest, VenueYear
from popipaper.sources.dblp import DBLP_VENUES, resolve_dblp_venue
from popipaper.sources.papercopilot import PaperCopilotSource, dataset_name_for_scope, list_datasets
from popipaper.zotero.client import sync_workspace_to_zotero
from popipaper.zotero.export import export_zotero_artifacts


SEARCH_SOURCE_CHOICES = ("auto", "papercopilot", "dblp", "openalex", "semantic_scholar", "arxiv")


def add_research_parsers(subparsers: argparse._SubParsersAction) -> None:
    search = subparsers.add_parser(
        "search",
        help="Search papers with automatic source routing and persist them in a workspace.",
        description=(
            "Search venue/year slices or free text. In auto mode PopiPaper prefers local PaperCopilot datasets, "
            "falls back to DBLP for missing CS venues, and uses OpenAlex for unresolved online recall."
        ),
    )
    search.add_argument("workspace", help="Workspace name to create or resume.")
    _add_search_arguments(search)
    search.add_argument(
        "--no-enrich",
        action="store_true",
        help="Do not fill missing abstracts with Semantic Scholar after search.",
    )
    search.add_argument("--enrich-limit", type=_positive_int, help="Limit abstract enrichment in this run.")

    enrich = subparsers.add_parser(
        "enrich",
        help="Fill missing workspace abstracts and identifiers with Semantic Scholar.",
    )
    enrich.add_argument("workspace")
    enrich.add_argument("--limit", type=_positive_int)
    enrich.add_argument("--force", action="store_true", help="Re-resolve records even when an abstract exists.")

    sources = subparsers.add_parser("sources", help="Inspect search-source capabilities and local coverage.")
    sources_sub = sources.add_subparsers(dest="sources_command", required=True)
    sources_sub.add_parser("list", help="List sources, capabilities, and PaperCopilot dataset count.")
    coverage = sources_sub.add_parser("coverage", help="Show how venue/year scopes will be routed without searching.")
    coverage.add_argument("--venue", action="append", required=True)
    coverage.add_argument("--year", action="append", required=True)

    quickscan = subparsers.add_parser(
        "quickscan",
        help="Search, enrich, screen, export Zotero files, and optionally sync/fetch PDFs.",
    )
    quickscan.add_argument("workspace")
    _add_search_arguments(quickscan)
    quickscan.add_argument("--topic", default="", help="Screening topic; defaults to --query or the workspace topic.")
    quickscan.add_argument("--screen-keyword", action="append", default=[])
    quickscan.add_argument("--use-llm", action="store_true")
    quickscan.add_argument("--prompt-file", type=Path)
    quickscan.add_argument("--min-score", type=int, default=3)
    quickscan.add_argument("--no-enrich", action="store_true")
    quickscan.add_argument("--enrich-limit", type=_positive_int)
    quickscan.add_argument("--sync-zotero", action="store_true")
    quickscan.add_argument("--zotero-limit", type=_positive_int)
    quickscan.add_argument("--fetch-pdfs", action="store_true")
    quickscan.add_argument("--pdf-limit", type=_positive_int)

    fetch = subparsers.add_parser("fetch", help="Fetch selected PDFs into the workspace (shortcut for papers materialize).")
    fetch.add_argument("workspace")
    fetch.add_argument("--min-score", type=int, default=3)
    fetch.add_argument("--limit", type=_positive_int)
    fetch.add_argument("--output-dir", type=Path)
    fetch.add_argument("--force", action="store_true")
    fetch.add_argument("--no-zotero", action="store_true")
    fetch.add_argument("--no-download", action="store_true")


def execute_research_command(args: argparse.Namespace) -> Any:
    if args.command == "search":
        workspace = Workspace.create(args.workspace, topic=args.query or args.title)
        request = search_request_from_args(args)
        search_result = run_workspace_search(workspace, request, source_names=args.source)
        data: dict[str, Any] = {"search": asdict(search_result)}
        if not args.no_enrich:
            data["enrichment"] = asdict(
                run_workspace_enrichment(workspace, limit=args.enrich_limit)
            )
        data["workspace_status"] = workspace.status()
        return data

    if args.command == "enrich":
        workspace = Workspace.create(args.workspace)
        return asdict(run_workspace_enrichment(workspace, limit=args.limit, force=args.force))

    if args.command == "sources":
        if args.sources_command == "list":
            return source_inventory()
        return source_coverage(args.venue, args.year)

    if args.command == "quickscan":
        return _quickscan(args)

    if args.command == "fetch":
        workspace = Workspace.create(args.workspace)
        return asdict(
            materialize_workspace_pdfs(
                workspace,
                min_score=args.min_score,
                limit=args.limit,
                output_dir=args.output_dir,
                use_zotero=not args.no_zotero,
                download=not args.no_download,
                force=args.force,
            )
        )
    raise ValueError(f"Unsupported research command: {args.command}")


def search_request_from_args(args: argparse.Namespace) -> SearchRequest:
    scopes = _scopes(args.venue, args.year, args.scope)
    identifiers = tuple(
        PaperIdentifier(scheme, value)
        for scheme, value in (
            ("doi", args.doi),
            ("arxiv", args.arxiv_id),
            ("s2", args.s2_id),
        )
        if value
    )
    request = SearchRequest(
        query=args.query,
        title=args.title,
        keywords=tuple(args.keyword),
        scopes=scopes,
        identifiers=identifiers,
        limit=args.limit,
        accepted_only=not args.include_rejected,
        include_unknown_status=not args.exclude_unknown_status,
    )
    if not (request.scopes or request.query or request.title or request.keywords or request.identifiers):
        raise ValueError("Provide --venue/--year, --scope, --query, --title, or an identifier.")
    return request


def source_inventory() -> dict[str, Any]:
    pc_datasets = list_datasets(count_rows=False)
    return {
        "routing_order": {
            "venue_year": ["papercopilot", "dblp", "openalex"],
            "title": ["semantic_scholar", "openalex", "arxiv"],
            "free_text": ["openalex", "semantic_scholar"],
            "abstract_enrichment": ["semantic_scholar"],
        },
        "sources": [
            {
                "name": "papercopilot",
                "role": "complete local venue/year recall when a dataset exists",
                "local_dataset_count": len(pc_datasets),
                "datasets": [dataset.name for dataset in pc_datasets],
            },
            {
                "name": "dblp",
                "role": "CS venue/year bibliographic fallback; no abstracts; search capped at 1000",
                "venues": sorted({venue.name for venue in DBLP_VENUES.values()}),
            },
            {
                "name": "openalex",
                "role": "online free-text and unresolved venue/year recall; OA locations",
            },
            {
                "name": "semantic_scholar",
                "role": "title/identifier resolution, abstract enrichment, citation metadata",
            },
            {
                "name": "arxiv",
                "role": "arXiv identifier/title search and reliable preprint PDF",
            },
        ],
    }


def source_coverage(venues: Iterable[str], years: Iterable[str]) -> dict[str, Any]:
    scopes = SearchRequest.for_venues_and_years(venues=venues, years=years).scopes
    pc = PaperCopilotSource()
    available = {dataset_name_for_scope(scope) for scope in pc.available_scopes()}
    rows = []
    for scope in scopes:
        dataset = dataset_name_for_scope(scope)
        pc_available = dataset in available
        dblp_available = resolve_dblp_venue(scope.venue) is not None
        route = "papercopilot" if pc_available else "dblp" if dblp_available else "openalex"
        rows.append(
            {
                "venue": scope.venue,
                "year": scope.year,
                "papercopilot_dataset": dataset if pc_available else "",
                "dblp_mapping": resolve_dblp_venue(scope.venue).key_prefix if dblp_available else "",
                "planned_primary_source": route,
                "complete_expected": pc_available,
                "fallback": [] if pc_available else ["openalex"] if dblp_available else [],
            }
        )
    return {"scopes": rows}


def _quickscan(args: argparse.Namespace) -> dict[str, Any]:
    topic = args.topic or args.query or args.title
    workspace = Workspace.create(args.workspace, topic=topic)
    request = search_request_from_args(args)
    search_result = run_workspace_search(workspace, request, source_names=args.source)
    output: dict[str, Any] = {"search": asdict(search_result)}
    if not args.no_enrich:
        output["enrichment"] = asdict(
            run_workspace_enrichment(workspace, limit=args.enrich_limit)
        )
    decisions = screen_workspace(
        workspace,
        use_llm=args.use_llm,
        prompt_file=args.prompt_file,
        topic=topic,
        keywords=tuple([*args.keyword, *args.screen_keyword]),
    )
    output["screening"] = {
        "screened": len(decisions),
        "score_counts": _score_counts(decisions),
        "candidate_csv": str(workspace.candidates_dir / "screened_papers.csv"),
    }
    artifacts = export_zotero_artifacts(workspace, min_score=args.min_score)
    output["zotero_export"] = {key: str(path) for key, path in artifacts.items()}
    output["report"] = str(generate_quickscan_report(workspace))
    if args.sync_zotero:
        output["zotero_sync"] = sync_workspace_to_zotero(
            workspace,
            min_score=args.min_score,
            limit=args.zotero_limit,
        )
    if args.fetch_pdfs:
        output["pdf_fetch"] = asdict(
            materialize_workspace_pdfs(
                workspace,
                min_score=args.min_score,
                limit=args.pdf_limit,
            )
        )
    output["workspace_status"] = workspace.status()
    return output


def _add_search_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--venue", action="append", default=[], help="Venue; repeat for multiple venues.")
    parser.add_argument("--year", action="append", default=[], help="Year; repeat for multiple years.")
    parser.add_argument(
        "--scope",
        action="append",
        default=[],
        metavar="VENUE:YEAR",
        help="Explicit venue/year pair; repeat as needed.",
    )
    parser.add_argument("--query", default="", help="Free-text query or local PaperCopilot filter.")
    parser.add_argument("--title", default="", help="Exact paper title to resolve.")
    parser.add_argument("--keyword", action="append", default=[], help="Additional keyword; repeat as needed.")
    parser.add_argument("--doi", default="")
    parser.add_argument("--arxiv-id", default="")
    parser.add_argument("--s2-id", default="")
    parser.add_argument(
        "--source",
        action="append",
        choices=SEARCH_SOURCE_CHOICES,
        default=[],
        help="Source override; default is automatic routing.",
    )
    parser.add_argument("--limit", type=_positive_int, help="Per-source result limit.")
    parser.add_argument("--include-rejected", action="store_true")
    parser.add_argument("--exclude-unknown-status", action="store_true")


def _scopes(venues: Iterable[str], years: Iterable[str], explicit: Iterable[str]) -> tuple[VenueYear, ...]:
    venue_values = tuple(venues)
    year_values = tuple(years)
    if bool(venue_values) != bool(year_values):
        raise ValueError("--venue and --year must be supplied together; use --scope VENUE:YEAR for explicit pairs.")
    scopes = list(
        SearchRequest.for_venues_and_years(venues=venue_values, years=year_values).scopes
        if venue_values
        else ()
    )
    for value in explicit:
        if ":" not in value:
            raise ValueError(f"Invalid --scope {value!r}; expected VENUE:YEAR.")
        venue, year = value.rsplit(":", 1)
        if not venue.strip() or not year.strip():
            raise ValueError(f"Invalid --scope {value!r}; expected VENUE:YEAR.")
        scopes.append(VenueYear(venue, year))
    return tuple(dict.fromkeys(scopes))


def _score_counts(decisions: Iterable[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for decision in decisions:
        key = str(decision.score)
        counts[key] = counts.get(key, 0) + 1
    return counts


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return parsed
