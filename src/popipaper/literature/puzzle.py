from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from popipaper.core.workspace import Workspace
from popipaper.llm.screen import screen_workspace
from popipaper.literature.citation_graph import (
    HYFORMER_ARXIV_ID,
    HYFORMER_TITLE,
    add_curated_topic_anchors,
    add_seed_references,
    expand_forward_citations,
    resolve_seed,
)
from popipaper.literature.report import generate_hyformer_report
from popipaper.zotero.export import export_zotero_artifacts


@dataclass(frozen=True)
class WorkflowResult:
    workspace: Path
    report_path: Path
    zotero_dir: Path
    paper_count: int
    edge_count: int
    screening_count: int


def run_hyformer_puzzle(
    *,
    workspace_name: str = "hyformer-unified-modeling",
    max_first_hop: int = 40,
    max_second_hop_per_paper: int = 8,
    reference_limit: int = 60,
    use_llm: bool = False,
) -> WorkflowResult:
    workspace = Workspace.create(workspace_name, topic="non-sequential + sequence feature unified modeling")
    resolve_seed(workspace, title=HYFORMER_TITLE, arxiv_id=HYFORMER_ARXIV_ID)
    expand_forward_citations(
        workspace,
        depth=2,
        max_first_hop=max_first_hop,
        max_second_hop_per_paper=max_second_hop_per_paper,
    )
    add_seed_references(workspace, limit=reference_limit)
    add_curated_topic_anchors(workspace)
    screen_workspace(workspace, use_llm=use_llm)
    export_zotero_artifacts(workspace, min_score=3)
    report_path = generate_hyformer_report(workspace)
    status = workspace.status()
    return WorkflowResult(
        workspace=workspace.path,
        report_path=report_path,
        zotero_dir=workspace.zotero_dir,
        paper_count=int(status["paper_count"]),
        edge_count=int(status["edge_count"]),
        screening_count=int(status["screening_count"]),
    )
