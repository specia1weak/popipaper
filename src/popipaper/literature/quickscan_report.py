from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from popipaper.core.jsonio import read_json
from popipaper.core.models import Paper, now_iso
from popipaper.core.workspace import Workspace


def generate_quickscan_report(workspace: Workspace, *, limit: int = 50) -> Path:
    papers = workspace.load_papers()
    decisions = workspace.load_screenings()
    ranked = sorted(
        (
            (papers[paper_id], decision)
            for paper_id, decision in decisions.items()
            if paper_id in papers
        ),
        key=lambda item: (-item[1].score, item[0].year, item[0].title),
    )
    source_plan = read_json(workspace.source_plan_path, default={}) or {}
    objective = read_json(workspace.research_objective_path, default={}) or {}
    search_target = read_json(workspace.search_target_path, default={}) or {}
    screening_target = read_json(workspace.screening_target_path, default={}) or {}
    score_counts = Counter(decision.score for _, decision in ranked)
    source_counts = Counter(
        source
        for paper in papers.values()
        for source in _paper_sources(paper)
    )
    abstract_count = sum(bool(paper.abstract) for paper in papers.values())
    pdf_count = sum(bool(paper.pdf_url) for paper in papers.values())
    lines = [
        f"# Quickscan Report: {workspace.name}",
        "",
        f"- Generated: `{now_iso()}`",
        f"- Topic: {workspace.metadata.get('topic') or '-'}",
        f"- Papers in workspace: {len(papers)}",
        f"- With abstracts: {abstract_count}/{len(papers)}",
        f"- With a primary PDF candidate: {pdf_count}/{len(papers)}",
        f"- Screened: {len(ranked)}",
        f"- Score distribution: {_counter_text(score_counts)}",
        f"- Source lineage: {_counter_text(source_counts)}",
        "",
        "## Research Targets",
        "",
        *_target_lines(objective, search_target, screening_target),
        "",
        "## Source Coverage",
        "",
        *_source_plan_lines(source_plan),
        "",
        "## Ranked Papers",
        "",
        "| Score | Year | Venue | Title | Category | Abstract | PDF |",
        "| ---: | --- | --- | --- | --- | ---: | ---: |",
    ]
    for paper, decision in ranked[:limit]:
        lines.append(
            "| "
            + " | ".join(
                [
                    str(decision.score),
                    _cell(paper.year),
                    _cell(paper.venue),
                    _paper_link(paper),
                    _cell(decision.category),
                    "yes" if paper.abstract else "no",
                    "yes" if paper.pdf_url else "no",
                ]
            )
            + " |"
        )
    if not ranked:
        lines.append("| - | - | - | No screening results yet | - | - | - |")

    lines.extend(["", "## Screening Notes", ""])
    for paper, decision in ranked[: min(limit, 20)]:
        lines.extend(
            [
                f"### {decision.score}/5 — {paper.title}",
                "",
                f"- Category: `{decision.category}`",
                f"- Source: `{paper.discovered_by or paper.source}`",
                f"- Reason: {decision.reason}",
                f"- Evidence: {decision.evidence or _abstract_excerpt(paper) or '-'}",
                f"- DOI / arXiv / S2: `{paper.doi or '-'}` / `{paper.arxiv_id or '-'}` / `{paper.s2_id or '-'}`",
                "",
            ]
        )

    lines.extend(
        [
            "## Artifacts",
            "",
            f"- Search results: `{workspace.candidates_dir / 'search_results.csv'}`",
            f"- Screening results: `{workspace.candidates_dir / 'screened_papers.csv'}`",
            f"- Source plan: `{workspace.source_plan_path}`",
            f"- Paper metadata: `{workspace.paper_meta_path}`",
            f"- Zotero artifacts: `{workspace.zotero_dir}`",
            "",
        ]
    )
    path = workspace.reports_dir / "quickscan_report.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    workspace.log(f"Quickscan report generated: {path}")
    return path


def _source_plan_lines(plan: dict[str, Any]) -> list[str]:
    if not plan:
        return ["- No source plan has been recorded."]
    lines = [
        f"- Routing mode: `{plan.get('routing_mode') or '-'}`",
        f"- Found in latest search: {plan.get('found_count', 0)}",
        f"- Unresolved scopes: {len(plan.get('unresolved_scopes') or [])}",
    ]
    for source in plan.get("sources") or []:
        diagnostics = source.get("diagnostics") or []
        warnings = [item.get("code") for item in diagnostics if item.get("level") in {"warning", "error"}]
        source_plan = source.get("plan") or {}
        lines.append(
            f"- `{source.get('source')}`: papers={source.get('paper_count', 0)}, "
            f"coverage={_coverage_label(source)}, "
            f"planned_queries={len(source_plan.get('queries') or [])}, "
            f"diagnostics={', '.join(str(item) for item in warnings) or '-'}"
        )
    return lines


def _target_lines(
    objective: dict[str, Any],
    search_target: dict[str, Any],
    screening_target: dict[str, Any],
) -> list[str]:
    if not any((objective, search_target, screening_target)):
        return ["- No versioned target has been recorded."]
    lines = [
        f"- Objective: `{objective.get('objective_id') or '-'}` v{objective.get('version') or 1}",
        f"- Research question: {objective.get('research_question') or '-'}",
        f"- Search target: `{search_target.get('target_id') or '-'}` v{search_target.get('version') or 1}",
        f"- Screening target: `{screening_target.get('target_id') or '-'}` v{screening_target.get('version') or 1}",
        f"- Inclusion criteria: {len(screening_target.get('inclusion_criteria') or [])}",
        f"- Exclusion criteria: {len(screening_target.get('exclusion_criteria') or [])}",
    ]
    return lines


def _coverage_label(source: dict[str, Any]) -> str:
    coverage = source.get("coverage") or {}
    diagnostics = source.get("diagnostics") or []
    codes = {str(item.get("code") or "") for item in diagnostics}
    if coverage.get("missing_scopes"):
        return "missing scopes"
    if codes & {"dblp_search_cap_reached", "pagination_incomplete", "source_error"}:
        return "incomplete"
    if codes == {"result_truncated"} or (
        "result_truncated" in codes and not codes & {"dblp_search_cap_reached", "pagination_incomplete", "source_error"}
    ):
        return "covered; request-limited"
    if coverage.get("complete"):
        return "complete"
    if coverage.get("covered_scopes"):
        return "covered; non-exhaustive"
    return "not established"


def _paper_sources(paper: Paper) -> list[str]:
    sources = [part.strip() for part in paper.discovered_by.split(";") if part.strip()]
    return [part.split(":", 1)[0] for part in sources] or [paper.source or "unknown"]


def _paper_link(paper: Paper) -> str:
    title = _cell(paper.title)
    return f"[{title}]({paper.url})" if paper.url else title


def _abstract_excerpt(paper: Paper) -> str:
    abstract = " ".join(paper.abstract.split())
    return abstract[:300]


def _cell(value: Any) -> str:
    return str(value or "-").replace("|", "\\|").replace("\n", " ")


def _counter_text(value: Counter) -> str:
    return ", ".join(f"{key}={count}" for key, count in sorted(value.items(), key=lambda item: str(item[0]))) or "-"
