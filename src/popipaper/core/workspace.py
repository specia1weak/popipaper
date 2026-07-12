from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from .config import WORKSPACE_ROOT, sanitize_name
from .jsonio import read_json, read_jsonl, write_csv, write_json, write_jsonl
from .models import CitationEdge, Paper, ScreeningDecision, normalize_title, now_iso


class Workspace:
    def __init__(self, name: str, *, root: Path = WORKSPACE_ROOT) -> None:
        self.name = sanitize_name(name)
        self.root = Path(root)
        self.path = self.root / self.name

    @classmethod
    def create(cls, name: str, *, topic: str = "", root: Path = WORKSPACE_ROOT) -> "Workspace":
        workspace = cls(name, root=root)
        workspace.ensure()
        metadata = workspace.metadata
        if not metadata:
            metadata = {
                "name": workspace.name,
                "topic": topic,
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
        else:
            metadata["updated_at"] = now_iso()
            if topic and not metadata.get("topic"):
                metadata["topic"] = topic
        write_json(workspace.metadata_path, metadata)
        workspace.log(f"Workspace ready: {workspace.name}")
        return workspace

    def ensure(self) -> None:
        for path in (
            self.state_dir,
            self.raw_dir / "semantic_scholar",
            self.raw_dir / "openalex",
            self.raw_dir / "arxiv",
            self.raw_dir / "dblp",
            self.candidates_dir,
            self.zotero_dir,
            self.reports_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    @property
    def metadata_path(self) -> Path:
        return self.path / "workspace.json"

    @property
    def metadata(self) -> dict[str, Any]:
        return read_json(self.metadata_path, default={}) or {}

    @property
    def state_dir(self) -> Path:
        return self.path / "state"

    @property
    def raw_dir(self) -> Path:
        return self.path / "raw"

    @property
    def candidates_dir(self) -> Path:
        return self.path / "candidates"

    @property
    def zotero_dir(self) -> Path:
        return self.path / "zotero"

    @property
    def reports_dir(self) -> Path:
        return self.path / "reports"

    @property
    def seed_path(self) -> Path:
        return self.state_dir / "seed.json"

    @property
    def papers_path(self) -> Path:
        return self.state_dir / "papers.jsonl"

    @property
    def paper_meta_path(self) -> Path:
        return self.state_dir / "paper_meta.jsonl"

    @property
    def source_plan_path(self) -> Path:
        return self.state_dir / "source_plan.json"

    @property
    def search_runs_path(self) -> Path:
        return self.state_dir / "search_runs.jsonl"

    @property
    def enrichment_runs_path(self) -> Path:
        return self.state_dir / "enrichment_runs.jsonl"

    @property
    def research_objective_path(self) -> Path:
        return self.state_dir / "research_objective.json"

    @property
    def search_target_path(self) -> Path:
        return self.state_dir / "search_target.json"

    @property
    def search_policy_path(self) -> Path:
        return self.state_dir / "search_policy.json"

    @property
    def screening_target_path(self) -> Path:
        return self.state_dir / "screening_target.json"

    @property
    def screening_runs_path(self) -> Path:
        return self.state_dir / "screening_runs.jsonl"

    @property
    def prompt_runs_path(self) -> Path:
        return self.state_dir / "prompt_runs.jsonl"

    @property
    def edges_path(self) -> Path:
        return self.state_dir / "edges.jsonl"

    @property
    def screening_path(self) -> Path:
        return self.state_dir / "screening.jsonl"

    @property
    def run_log_path(self) -> Path:
        return self.state_dir / "run_log.md"

    def log(self, message: str) -> None:
        self.ensure()
        prefix = f"- {now_iso()} "
        existing = self.run_log_path.read_text(encoding="utf-8") if self.run_log_path.exists() else "# Run Log\n\n"
        self.run_log_path.write_text(existing.rstrip() + "\n" + prefix + message + "\n", encoding="utf-8")

    def set_seed(self, paper: Paper) -> None:
        self.ensure()
        write_json(self.seed_path, asdict(paper))
        self.upsert_papers([paper])
        self.log(f"Seed set: {paper.title}")

    def get_seed(self) -> Paper | None:
        data = read_json(self.seed_path, default=None)
        return Paper.from_dict(data) if isinstance(data, dict) else None

    def load_papers(self) -> dict[str, Paper]:
        papers: dict[str, Paper] = {}
        title_index: dict[str, str] = {}
        for row in read_jsonl(self.papers_path):
            paper = Paper.from_dict(row)
            existing_id = title_index.get(normalize_title(paper.title))
            if existing_id and existing_id in papers:
                merged = papers[existing_id].merge(paper)
                papers.pop(existing_id, None)
                papers[merged.paper_id] = merged
                title_index[normalize_title(merged.title)] = merged.paper_id
            else:
                papers[paper.paper_id] = paper
                title_index[normalize_title(paper.title)] = paper.paper_id
        return papers

    def upsert_papers(self, papers: list[Paper]) -> None:
        self.ensure()
        existing = self.load_papers()
        title_index = {normalize_title(paper.title): paper_id for paper_id, paper in existing.items()}
        for paper in papers:
            title_key = normalize_title(paper.title)
            target_id = paper.paper_id
            if target_id in existing:
                existing[target_id] = existing[target_id].merge(paper)
            elif title_key and title_key in title_index:
                old_id = title_index[title_key]
                merged = existing[old_id].merge(paper)
                existing.pop(old_id, None)
                existing[merged.paper_id] = merged
                title_index[title_key] = merged.paper_id
            else:
                existing[target_id] = paper
                if title_key:
                    title_index[title_key] = target_id
        write_jsonl(self.papers_path, [asdict(paper) for paper in sorted(existing.values(), key=lambda item: item.title)])

    def load_edges(self) -> list[CitationEdge]:
        return [CitationEdge.from_dict(row) for row in read_jsonl(self.edges_path)]

    def upsert_edges(self, edges: list[CitationEdge]) -> None:
        self.ensure()
        existing = {edge.key: edge for edge in self.load_edges()}
        for edge in edges:
            if edge.source_id and edge.target_id:
                existing[edge.key] = edge
        write_jsonl(self.edges_path, [asdict(edge) for edge in sorted(existing.values(), key=lambda item: (item.hop, item.source_id, item.target_id))])

    def load_screenings(self) -> dict[str, ScreeningDecision]:
        return {
            decision.paper_id: decision
            for decision in (ScreeningDecision.from_dict(row) for row in read_jsonl(self.screening_path))
        }

    def upsert_screenings(self, decisions: list[ScreeningDecision]) -> None:
        self.ensure()
        existing = self.load_screenings()
        for decision in decisions:
            existing[decision.paper_id] = decision
        write_jsonl(self.screening_path, [asdict(decision) for decision in sorted(existing.values(), key=lambda item: (-item.score, item.paper_id))])

    def write_candidate_csv(self) -> Path:
        papers = self.load_papers()
        decisions = self.load_screenings()
        rows: list[dict[str, Any]] = []
        for paper in papers.values():
            decision = decisions.get(paper.paper_id)
            rows.append(
                {
                    "paper_id": paper.paper_id,
                    "score": decision.score if decision else "",
                    "label": decision.label if decision else "",
                    "category": decision.category if decision else "",
                    "included": decision.included if decision and decision.included is not None else "",
                    "target_id": decision.target_id if decision else "",
                    "target_version": decision.target_version if decision else "",
                    "target_hash": decision.target_hash if decision else "",
                    "title": paper.title,
                    "authors": "; ".join(paper.authors),
                    "year": paper.year,
                    "venue": paper.venue,
                    "citation_count": paper.citation_count if paper.citation_count is not None else "",
                    "reference_count": paper.reference_count if paper.reference_count is not None else "",
                    "doi": paper.doi,
                    "arxiv_id": paper.arxiv_id,
                    "s2_id": paper.s2_id,
                    "url": paper.url,
                    "pdf_url": paper.pdf_url,
                    "reason": decision.reason if decision else "",
                    "matched_terms": "; ".join(decision.matched_terms) if decision else "",
                    "discovered_by": paper.discovered_by,
                }
            )
        return write_csv(
            self.candidates_dir / "screened_papers.csv",
            sorted(rows, key=lambda row: (-(int(row["score"]) if str(row["score"]).isdigit() else -1), str(row["title"]))),
            [
                "paper_id",
                "score",
                "label",
                "category",
                "included",
                "target_id",
                "target_version",
                "target_hash",
                "title",
                "authors",
                "year",
                "venue",
                "citation_count",
                "reference_count",
                "doi",
                "arxiv_id",
                "s2_id",
                "url",
                "pdf_url",
                "reason",
                "matched_terms",
                "discovered_by",
            ],
        )

    def status(self) -> dict[str, Any]:
        seed = self.get_seed()
        report_paths = sorted(self.reports_dir.glob("*.md")) if self.reports_dir.exists() else []
        report_path = report_paths[-1] if report_paths else self.reports_dir / "quickscan_report.md"
        return {
            "name": self.name,
            "path": str(self.path),
            "exists": self.path.exists(),
            "seed": seed.title if seed else "",
            "paper_count": len(self.load_papers()),
            "paper_meta_count": len(read_jsonl(self.paper_meta_path)),
            "search_run_count": len(read_jsonl(self.search_runs_path)),
            "enrichment_run_count": len(read_jsonl(self.enrichment_runs_path)),
            "screening_run_count": len(read_jsonl(self.screening_runs_path)),
            "prompt_run_count": len(read_jsonl(self.prompt_runs_path)),
            "research_objective_exists": self.research_objective_path.exists(),
            "search_target_exists": self.search_target_path.exists(),
            "screening_target_exists": self.screening_target_path.exists(),
            "edge_count": len(self.load_edges()),
            "screening_count": len(self.load_screenings()),
            "report_exists": report_path.exists(),
            "report_count": len(report_paths),
            "report_path": str(report_path),
        }
