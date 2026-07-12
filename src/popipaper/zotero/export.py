from __future__ import annotations

import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from popipaper.core.jsonio import write_csv, write_json
from popipaper.core.models import Paper, ScreeningDecision
from popipaper.core.workspace import Workspace


def export_zotero_artifacts(workspace: Workspace, *, min_score: int = 3) -> dict[str, Path]:
    selected = _selected_papers(workspace, min_score=min_score)
    ris_path = workspace.zotero_dir / f"{workspace.name}.ris"
    bib_path = workspace.zotero_dir / f"{workspace.name}.bib"
    csv_path = workspace.zotero_dir / f"{workspace.name}.csv"

    ris_path.write_text("\n".join(_paper_to_ris(workspace, paper, decision) for paper, decision in selected), encoding="utf-8")
    bib_path.write_text("\n\n".join(_paper_to_bibtex(paper, decision) for paper, decision in selected) + ("\n" if selected else ""), encoding="utf-8")
    write_csv(
        csv_path,
        [_paper_to_csv_row(paper, decision) for paper, decision in selected],
        [
            "paper_id",
            "score",
            "label",
            "category",
            "title",
            "authors",
            "year",
            "venue",
            "doi",
            "arxiv_id",
            "s2_id",
            "url",
            "pdf_url",
            "reason",
            "matched_terms",
        ],
    )
    sync_results_path = workspace.zotero_dir / "zotero_sync_results.json"
    if not sync_results_path.exists():
        write_json(
            sync_results_path,
            {
                "status": "not_attempted",
                "message": "Zotero local sync was not requested. Import the RIS/BibTeX files manually or run `popipaper zotero sync`.",
                "exported_count": len(selected),
                "files": {
                    "ris": str(ris_path),
                    "bibtex": str(bib_path),
                    "csv": str(csv_path),
                },
            },
        )
    workspace.log(f"Zotero-ready artifacts exported: {len(selected)} papers.")
    return {"ris": ris_path, "bibtex": bib_path, "csv": csv_path, "sync_results": sync_results_path}


def _selected_papers(workspace: Workspace, *, min_score: int) -> list[tuple[Paper, ScreeningDecision]]:
    papers = workspace.load_papers()
    decisions = workspace.load_screenings()
    selected: list[tuple[Paper, ScreeningDecision]] = []
    for paper_id, decision in decisions.items():
        paper = papers.get(paper_id)
        if paper and decision.score >= min_score:
            selected.append((paper, decision))
    return sorted(selected, key=lambda item: (-item[1].score, item[0].title))


def _paper_to_ris(workspace: Workspace, paper: Paper, decision: ScreeningDecision) -> str:
    lines = ["TY  - CP"]
    lines.append(f"TI  - {paper.title}")
    for author in paper.authors:
        lines.append(f"AU  - {author}")
    if paper.year:
        lines.append(f"PY  - {paper.year}")
    if paper.venue:
        lines.append(f"T2  - {paper.venue}")
    if paper.doi:
        lines.append(f"DO  - {paper.doi}")
    if paper.url:
        lines.append(f"UR  - {paper.url}")
    if paper.abstract:
        lines.append(f"AB  - {paper.abstract}")
    lines.append(f"KW  - popipaper:{workspace.name}")
    lines.append(f"KW  - popipaper-score:{decision.score}")
    lines.append(f"KW  - {decision.category}")
    if decision.reason:
        lines.append(f"N1  - {decision.reason}")
    lines.append("ER  - ")
    return "\n".join(lines) + "\n"


def _paper_to_bibtex(paper: Paper, decision: ScreeningDecision) -> str:
    entry_type = "article" if "journal" in paper.venue.casefold() else "inproceedings"
    fields: dict[str, str] = {
        "title": paper.title,
        "author": " and ".join(paper.authors),
        "year": paper.year,
        "url": paper.url,
        "doi": paper.doi,
        "abstract": paper.abstract,
        "note": f"PopiPaper score={decision.score}; category={decision.category}; reason={decision.reason}",
    }
    if paper.venue:
        fields["booktitle" if entry_type == "inproceedings" else "journal"] = paper.venue
    lines = [f"@{entry_type}{{{_bibtex_key(paper)},"]
    for field, value in fields.items():
        if value:
            lines.append(f"  {field} = {{{_bibtex_escape(value)}}},")
    if lines[-1].endswith(","):
        lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    return "\n".join(lines)


def _paper_to_csv_row(paper: Paper, decision: ScreeningDecision) -> dict[str, Any]:
    return {
        "paper_id": paper.paper_id,
        "score": decision.score,
        "label": decision.label,
        "category": decision.category,
        "title": paper.title,
        "authors": "; ".join(paper.authors),
        "year": paper.year,
        "venue": paper.venue,
        "doi": paper.doi,
        "arxiv_id": paper.arxiv_id,
        "s2_id": paper.s2_id,
        "url": paper.url,
        "pdf_url": paper.pdf_url,
        "reason": decision.reason,
        "matched_terms": "; ".join(decision.matched_terms),
    }


def _bibtex_key(paper: Paper) -> str:
    first_author = paper.authors[0].split()[-1] if paper.authors else "paper"
    year = paper.year or "nd"
    first_word = paper.title.split()[0] if paper.title.split() else "paper"
    raw = f"{first_author}{year}{first_word}"
    return re.sub(r"[^A-Za-z0-9_:-]+", "", raw).lower() or "paper"


def _bibtex_escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
