from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from popipaper.core.config import PROJECT_ROOT, WORKSPACE_ROOT, Settings, environment_status, mask_secret
from popipaper.core.jsonio import to_jsonable
from popipaper.core.workspace import Workspace
from popipaper.cli.research import add_research_parsers, execute_research_command
from popipaper.literature.citation_graph import expand_forward_citations, resolve_seed
from popipaper.literature.pdf_materialize import materialize_workspace_pdfs
from popipaper.literature.quickscan_report import generate_quickscan_report
from popipaper.literature.puzzle import run_hyformer_puzzle
from popipaper.literature.reading_plan import create_reading_plan, reading_status
from popipaper.literature.report import generate_hyformer_report
from popipaper.llm.screen import screen_workspace
from popipaper.sources.papercopilot import list_datasets, load_papers as load_papercopilot_papers
from popipaper.zotero.client import ZoteroLocalClient, sync_workspace_to_zotero
from popipaper.zotero.export import export_zotero_artifacts


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="popipaper",
        description="Workspace-first literature discovery, screening, PDF retrieval, and Zotero delivery.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("doctor", help="Print configuration, environment, source, and Zotero diagnostics.")

    workspace_parser = subparsers.add_parser("workspace", help="Workspace lifecycle commands.")
    workspace_sub = workspace_parser.add_subparsers(dest="workspace_command", required=True)
    workspace_init = workspace_sub.add_parser("init", help="Create or resume a workspace.")
    workspace_init.add_argument("name")
    workspace_init.add_argument("--topic", default="")
    workspace_status = workspace_sub.add_parser("status", help="Print workspace status.")
    workspace_status.add_argument("name")

    seed_parser = subparsers.add_parser("seed", help="Seed paper commands.")
    seed_sub = seed_parser.add_subparsers(dest="seed_command", required=True)
    seed_resolve = seed_sub.add_parser("resolve", help="Resolve a seed paper into a workspace.")
    seed_resolve.add_argument("workspace")
    seed_resolve.add_argument("--title", required=True)
    seed_resolve.add_argument("--arxiv-id", default="")

    citation_parser = subparsers.add_parser("citations", help="Citation graph commands.")
    citation_sub = citation_parser.add_subparsers(dest="citation_command", required=True)
    citation_expand = citation_sub.add_parser("expand", help="Expand forward citation graph.")
    citation_expand.add_argument("workspace")
    citation_expand.add_argument("--depth", type=int, default=2)
    citation_expand.add_argument("--max-first-hop", type=int, default=40)
    citation_expand.add_argument("--max-second-hop-per-paper", type=int, default=8)

    screen_parser = subparsers.add_parser(
        "screen",
        help="Screen workspace papers for a topic (or use the legacy HyFormer profile).",
    )
    screen_parser.add_argument("workspace")
    screen_parser.add_argument("--use-llm", action="store_true")
    screen_parser.add_argument("--prompt-file", type=Path)
    screen_parser.add_argument("--topic", default="", help="Generic screening topic; omit for the legacy HyFormer profile.")
    screen_parser.add_argument("--keyword", action="append", default=[], help="Generic screening keyword; repeat as needed.")

    papercopilot_parser = subparsers.add_parser("papercopilot", help="Offline PaperCopilot dataset commands.")
    papercopilot_sub = papercopilot_parser.add_subparsers(dest="papercopilot_command", required=True)
    papercopilot_list = papercopilot_sub.add_parser("list", help="List local PaperCopilot JSON datasets.")
    papercopilot_list.add_argument("--count-rows", action="store_true")
    papercopilot_import = papercopilot_sub.add_parser("import", help="Import PaperCopilot papers into a workspace.")
    papercopilot_import.add_argument("workspace")
    papercopilot_import.add_argument("--dataset", action="append", required=True, help="Dataset name such as iclr2026 or nips2025.")
    papercopilot_import.add_argument("--keyword", action="append", default=[], help="Case-insensitive keyword filter.")
    papercopilot_import.add_argument("--include-rejected", action="store_true", help="Do not filter reject/withdraw statuses.")
    papercopilot_import.add_argument("--exclude-empty-status", action="store_true", help="Treat empty status as not accepted.")
    papercopilot_import.add_argument("--limit", type=int)

    papers_parser = subparsers.add_parser("papers", help="Workspace-local paper file commands.")
    papers_sub = papers_parser.add_subparsers(dest="papers_command", required=True)
    papers_materialize = papers_sub.add_parser(
        "materialize",
        help="Copy/download selected paper PDFs into workspace/papers/pdfs.",
    )
    papers_materialize.add_argument("workspace")
    papers_materialize.add_argument("--min-score", type=int, default=4)
    papers_materialize.add_argument("--limit", type=int)
    papers_materialize.add_argument(
        "--output-dir",
        type=Path,
        help="PDF output directory. Relative paths are resolved under the workspace.",
    )
    papers_materialize.add_argument("--force", action="store_true", help="Overwrite existing local PDFs.")
    papers_materialize.add_argument(
        "--no-zotero",
        action="store_true",
        help="Skip Zotero attachment lookup and only use paper PDF URLs.",
    )
    papers_materialize.add_argument(
        "--no-download",
        action="store_true",
        help="Do not download from PDF URLs; only copy existing Zotero attachments.",
    )

    zotero_parser = subparsers.add_parser("zotero", help="Zotero export and local sync commands.")
    zotero_sub = zotero_parser.add_subparsers(dest="zotero_command", required=True)
    zotero_sub.add_parser("status", help="Check local Zotero availability.")
    zotero_export = zotero_sub.add_parser("export", help="Export RIS/BibTeX/CSV artifacts.")
    zotero_export.add_argument("workspace")
    zotero_export.add_argument("--min-score", type=int, default=3)
    zotero_sync = zotero_sub.add_parser("sync", help="Try syncing selected papers to local Zotero.")
    zotero_sync.add_argument("workspace")
    zotero_sync.add_argument("--min-score", type=int, default=3)
    zotero_sync.add_argument("--limit", type=int)
    zotero_sync.add_argument("--force", action="store_true")
    zotero_sync.add_argument("--no-pdf", action="store_true", help="Do not try to attach PDFs during Zotero sync.")
    zotero_sync.add_argument(
        "--reimport-missing-pdf",
        action="store_true",
        help="If an existing Zotero item has no PDF and a PDF URL can be resolved, create a new PDF-bearing item.",
    )

    report_parser = subparsers.add_parser(
        "report",
        help="Generate a generic quickscan report or the legacy HyFormer report.",
    )
    report_parser.add_argument("workspace")
    report_parser.add_argument("--quickscan", action="store_true", help="Generate a generic quickscan report.")

    reading_parser = subparsers.add_parser("reading", help="Reading protocol and queue commands.")
    reading_sub = reading_parser.add_subparsers(dest="reading_command", required=True)
    reading_plan = reading_sub.add_parser("plan", help="Create reading index, state, notes, and sub-agent task files.")
    reading_plan.add_argument("workspace")
    reading_plan.add_argument("--min-score", type=int, default=4)
    reading_plan.add_argument("--limit", type=int)
    reading_plan.add_argument("--overwrite-templates", action="store_true")
    reading_status_parser = reading_sub.add_parser("status", help="Print reading queue status.")
    reading_status_parser.add_argument("workspace")

    workflow_parser = subparsers.add_parser("workflow", help="End-to-end workflows.")
    workflow_sub = workflow_parser.add_subparsers(dest="workflow_command", required=True)
    hyformer = workflow_sub.add_parser("hyformer-puzzle", help="Run the HyFormer unified-modeling acceptance workflow.")
    hyformer.add_argument("--workspace", default="hyformer-unified-modeling")
    hyformer.add_argument("--max-first-hop", type=int, default=40)
    hyformer.add_argument("--max-second-hop-per-paper", type=int, default=8)
    hyformer.add_argument("--reference-limit", type=int, default=60)
    hyformer.add_argument("--use-llm", action="store_true")

    add_research_parsers(subparsers)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command in {"search", "enrich", "sources", "plan", "target", "quickscan", "fetch"}:
        try:
            _print_json(execute_research_command(args))
        except ValueError as exc:
            parser.error(str(exc))
        return 0

    if args.command == "doctor":
        return _doctor()

    if args.command == "workspace":
        if args.workspace_command == "init":
            workspace = Workspace.create(args.name, topic=args.topic)
            _print_json(workspace.status())
            return 0
        if args.workspace_command == "status":
            workspace = Workspace(args.name)
            _print_json(workspace.status())
            return 0

    if args.command == "seed":
        workspace = Workspace.create(args.workspace)
        seed = resolve_seed(workspace, title=args.title, arxiv_id=args.arxiv_id)
        _print_json(asdict(seed))
        return 0

    if args.command == "citations":
        workspace = Workspace.create(args.workspace)
        result = expand_forward_citations(
            workspace,
            depth=args.depth,
            max_first_hop=args.max_first_hop,
            max_second_hop_per_paper=args.max_second_hop_per_paper,
        )
        _print_json(result)
        return 0

    if args.command == "screen":
        workspace = Workspace.create(args.workspace)
        decisions = screen_workspace(
            workspace,
            use_llm=args.use_llm,
            prompt_file=args.prompt_file,
            topic=args.topic,
            keywords=args.keyword,
        )
        _print_json({"screened": len(decisions), "candidate_csv": str(workspace.candidates_dir / "screened_papers.csv")})
        return 0

    if args.command == "papercopilot":
        if args.papercopilot_command == "list":
            datasets = list_datasets(count_rows=args.count_rows)
            _print_json(
                [
                    {
                        "name": dataset.name,
                        "path": str(dataset.path),
                        "size_mb": round(dataset.size_bytes / (1024 * 1024), 2),
                        "row_count": dataset.row_count,
                    }
                    for dataset in datasets
                ]
            )
            return 0
        if args.papercopilot_command == "import":
            workspace = Workspace.create(args.workspace)
            imported_by_dataset: dict[str, int] = {}
            all_papers = []
            for dataset in args.dataset:
                papers = load_papercopilot_papers(
                    dataset,
                    keywords=args.keyword,
                    accepted_only=not args.include_rejected,
                    include_empty_status=not args.exclude_empty_status,
                    limit=args.limit,
                )
                imported_by_dataset[dataset] = len(papers)
                all_papers.extend(papers)
            workspace.upsert_papers(all_papers)
            workspace.log(
                "PaperCopilot import: "
                + ", ".join(f"{dataset}={count}" for dataset, count in imported_by_dataset.items())
            )
            _print_json(
                {
                    "workspace": str(workspace.path),
                    "datasets": imported_by_dataset,
                    "imported_total": len(all_papers),
                    "paper_count_after_import": len(workspace.load_papers()),
                    "keywords": args.keyword,
                    "accepted_only": not args.include_rejected,
                }
            )
            return 0

    if args.command == "zotero":
        if args.zotero_command == "status":
            _print_json(asdict(ZoteroLocalClient().status()))
            return 0
        workspace = Workspace.create(args.workspace)
        if args.zotero_command == "export":
            paths = export_zotero_artifacts(workspace, min_score=args.min_score)
            _print_json({key: str(path) for key, path in paths.items()})
            return 0
        if args.zotero_command == "sync":
            result = sync_workspace_to_zotero(
                workspace,
                min_score=args.min_score,
                limit=args.limit,
                force=args.force,
                attach_pdf=not args.no_pdf,
                reimport_missing_pdf=args.reimport_missing_pdf,
            )
            _print_json(result)
            return 0

    if args.command == "papers":
        workspace = Workspace.create(args.workspace)
        if args.papers_command == "materialize":
            result = materialize_workspace_pdfs(
                workspace,
                min_score=args.min_score,
                limit=args.limit,
                output_dir=args.output_dir,
                use_zotero=not args.no_zotero,
                download=not args.no_download,
                force=args.force,
            )
            _print_json(result)
            return 0

    if args.command == "report":
        workspace = Workspace.create(args.workspace)
        report_path = generate_quickscan_report(workspace) if args.quickscan else generate_hyformer_report(workspace)
        _print_json({"report_path": str(report_path)})
        return 0

    if args.command == "reading":
        workspace = Workspace.create(args.workspace)
        if args.reading_command == "plan":
            result = create_reading_plan(
                workspace,
                min_score=args.min_score,
                limit=args.limit,
                overwrite_templates=args.overwrite_templates,
            )
            _print_json(asdict(result))
            return 0
        if args.reading_command == "status":
            _print_json(reading_status(workspace))
            return 0

    if args.command == "workflow" and args.workflow_command == "hyformer-puzzle":
        result = run_hyformer_puzzle(
            workspace_name=args.workspace,
            max_first_hop=args.max_first_hop,
            max_second_hop_per_paper=args.max_second_hop_per_paper,
            reference_limit=args.reference_limit,
            use_llm=args.use_llm,
        )
        _print_json(asdict(result))
        return 0

    parser.error("Unsupported command.")
    return 2


def _doctor() -> int:
    env = environment_status()
    settings = Settings.from_env()
    zotero_status = ZoteroLocalClient().status()
    data: dict[str, Any] = {
        "project_root": str(PROJECT_ROOT),
        "workspace_root": str(WORKSPACE_ROOT),
        "env_file": str(env.path) if env.path else "",
        "env_file_exists": env.exists,
        "semantic_scholar_api_key": mask_secret(settings.semantic_scholar_api_key),
        "openalex_api_key": mask_secret(settings.openalex_api_key),
        "llm_api_key": mask_secret(settings.llm_api_key),
        "llm_base_url": settings.llm_base_url,
        "llm_model": settings.llm_model,
        "zotero": asdict(zotero_status),
    }
    _print_json(data)
    return 0


def _print_json(data: Any) -> None:
    print(json.dumps(to_jsonable(data), ensure_ascii=False, indent=2))
