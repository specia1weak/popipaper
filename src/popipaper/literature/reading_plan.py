from __future__ import annotations

import csv
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from popipaper.core.jsonio import read_json, write_csv
from popipaper.core.models import Paper, ScreeningDecision, now_iso
from popipaper.core.workspace import Workspace


READING_INDEX_FIELDS = [
    "paper_id",
    "title",
    "authors",
    "year",
    "venue",
    "score",
    "category",
    "priority",
    "status",
    "tags",
    "source_url",
    "pdf_url",
    "zotero_item_key",
    "pdf_child_count",
    "screening_reason",
    "assigned_agent",
    "agent_task_path",
    "notes_path",
    "summary_path",
    "last_updated",
]

CATEGORY_ORDER = {
    "SR-0-survey-eval": 0,
    "SR-1-markov-mf": 1,
    "SR-2-rnn-session": 2,
    "SR-3-cnn": 3,
    "SR-4-transformer-id": 4,
    "SR-5-side-context-multimodal": 5,
    "SR-6-graph-session": 6,
    "SR-7-ssl-contrastive": 7,
    "SR-8-retrieval-multi-interest": 8,
    "SR-9-generative-diffusion-sid": 9,
    "CTR-A-sequence-aware-ranking": 10,
    "CTR-B-feature-sequence-unified-ranking": 11,
    "unified architecture": 0,
    "feature-sequence fusion": 1,
    "feature interaction": 2,
    "sequence modeling": 3,
    "scaling": 4,
    "background": 5,
}


@dataclass(frozen=True)
class ReadingPlanResult:
    workspace: Path
    reading_dir: Path
    index_path: Path
    state_path: Path
    planned_count: int
    blocked_count: int
    agent_tasks_dir: Path
    notes_dir: Path


def create_reading_plan(
    workspace: Workspace,
    *,
    min_score: int = 4,
    limit: int | None = None,
    overwrite_templates: bool = False,
) -> ReadingPlanResult:
    workspace.ensure()
    reading_dir = workspace.path / "reading"
    notes_dir = reading_dir / "notes" / "single"
    summaries_dir = reading_dir / "notes" / "summaries"
    agent_tasks_dir = reading_dir / "agent_tasks"
    synthesis_dir = reading_dir / "synthesis"
    for path in (notes_dir, summaries_dir, agent_tasks_dir, synthesis_dir):
        path.mkdir(parents=True, exist_ok=True)

    papers = workspace.load_papers()
    decisions = workspace.load_screenings()
    zotero_pdf = read_json(workspace.zotero_dir / "zotero_pdf_verification.json", default={}) or {}
    zotero_by_paper_id = {
        row.get("paper_id"): row
        for row in zotero_pdf.get("rows", [])
        if isinstance(row, dict) and row.get("paper_id")
    }

    selected = [
        (papers[paper_id], decision)
        for paper_id, decision in decisions.items()
        if paper_id in papers and decision.score >= min_score
    ]
    selected.sort(key=lambda item: (-item[1].score, CATEGORY_ORDER.get(item[1].category, 99), item[0].title))
    if limit is not None:
        selected = selected[:limit]

    existing_rows = _read_existing_index(reading_dir / "index.csv")
    existing_by_id = {row.get("paper_id", ""): row for row in existing_rows}
    rows: list[dict[str, Any]] = []
    now = now_iso()
    for paper, decision in selected:
        safe_id = safe_paper_id(paper.paper_id, paper.title)
        zotero_row = zotero_by_paper_id.get(paper.paper_id, {})
        pdf_count = int(zotero_row.get("pdf_child_count") or 0) if zotero_row else 0
        existing = existing_by_id.get(paper.paper_id, {})
        status = existing.get("status") or ("TODO" if pdf_count > 0 or paper.pdf_url else "BLOCKED")
        priority = existing.get("priority") or _priority(decision.score)
        agent_task_path = agent_tasks_dir / f"{safe_id}.md"
        notes_path = notes_dir / f"{safe_id}.md"
        summary_path = summaries_dir / f"{safe_id}.md"
        row = {
            "paper_id": paper.paper_id,
            "title": paper.title,
            "authors": "; ".join(paper.authors),
            "year": paper.year,
            "venue": paper.venue,
            "score": decision.score,
            "category": decision.category,
            "priority": priority,
            "status": status,
            "tags": _tags_for(paper, decision),
            "source_url": paper.url,
            "pdf_url": paper.pdf_url,
            "zotero_item_key": zotero_row.get("item_key", ""),
            "pdf_child_count": pdf_count,
            "screening_reason": decision.reason,
            "assigned_agent": existing.get("assigned_agent", ""),
            "agent_task_path": str(agent_task_path),
            "notes_path": str(notes_path),
            "summary_path": str(summary_path),
            "last_updated": now,
        }
        rows.append(row)
        if overwrite_templates or not agent_task_path.exists():
            agent_task_path.write_text(_agent_task_template(workspace, paper, decision, row), encoding="utf-8")
        if overwrite_templates or not notes_path.exists():
            notes_path.write_text(_note_template(paper, decision, row), encoding="utf-8")
        if overwrite_templates or not summary_path.exists():
            summary_path.write_text(_summary_template(paper, decision), encoding="utf-8")

    index_path = write_csv(reading_dir / "index.csv", rows, READING_INDEX_FIELDS)
    _ensure_synthesis_placeholders(synthesis_dir)
    state_path = reading_dir / "state.md"
    blocked_count = sum(1 for row in rows if row["status"] == "BLOCKED")
    state_path.write_text(_state_content(workspace, rows, blocked_count), encoding="utf-8")
    workspace.log(f"Reading plan generated: {len(rows)} papers, blocked={blocked_count}.")
    return ReadingPlanResult(
        workspace=workspace.path,
        reading_dir=reading_dir,
        index_path=index_path,
        state_path=state_path,
        planned_count=len(rows),
        blocked_count=blocked_count,
        agent_tasks_dir=agent_tasks_dir,
        notes_dir=notes_dir,
    )


def reading_status(workspace: Workspace) -> dict[str, Any]:
    index_path = workspace.path / "reading" / "index.csv"
    rows = _read_existing_index(index_path)
    status_counts = Counter(row.get("status", "") for row in rows)
    priority_counts = Counter(row.get("priority", "") for row in rows)
    return {
        "workspace": str(workspace.path),
        "index_path": str(index_path),
        "exists": index_path.exists(),
        "paper_count": len(rows),
        "status_counts": dict(sorted(status_counts.items())),
        "priority_counts": dict(sorted(priority_counts.items())),
    }


def safe_paper_id(paper_id: str, title: str) -> str:
    raw = paper_id or title
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-").lower()
    if safe and len(safe) <= 90:
        return safe
    title_part = re.sub(r"[^A-Za-z0-9._-]+", "-", title).strip("-").lower()[:70]
    return title_part or "paper"


def _priority(score: int) -> str:
    if score >= 5:
        return "MUST_READ"
    if score >= 4:
        return "HIGH"
    if score >= 3:
        return "BACKGROUND"
    return "LOW"


def _tags_for(paper: Paper, decision: ScreeningDecision) -> str:
    tags = ["popipaper-reading", decision.category, decision.label]
    if "hyformer" in paper.title.casefold():
        tags.append("seed")
    if paper.year:
        tags.append(f"year:{paper.year}")
    return "; ".join(tag for tag in tags if tag)


def _research_goal(workspace: Workspace) -> str:
    topic = str(workspace.metadata.get("topic") or "").strip()
    if topic:
        return topic
    return "序列推荐分类、代表论文阅读与 CTR/ranking 边界梳理"


def _information_goals(workspace: Workspace) -> list[str]:
    goal = _research_goal(workspace).casefold()
    if "sequential recommendation" in goal or "序列推荐" in goal:
        return [
            "1. 判断论文属于哪类序列推荐：Markov/MF、RNN/session、CNN、Transformer、side/context/multimodal、graph、SSL/contrastive、retrieval/multi-interest、generative/diffusion/SID，或 CTR/ranking adjacent。",
            "2. 明确任务设定：next-item/top-K sequential recommendation、session-based recommendation、retrieval/matching、generative recommendation，还是 impression-level CTR/ranking。",
            "3. 精确说明输入、输出、训练目标、负采样/候选集构造和评价指标。",
            "4. 梳理模型如何表示用户历史序列：hidden state、attention、item graph、contrastive view、diffusion denoising、semantic ID、multi-interest embedding 等。",
            "5. 判断它是否学习相似度 embedding / item distribution / semantic ID generation / calibrated CTR probability，避免混淆 SR 与 CTR。",
            "6. 梳理数据集、baseline、指标和消融，判断实验是否支撑核心主张。",
            "7. 提取对用户后续研究的价值：与 HyFormer-like CTR 统一建模、SID/语义 ID、多场景推荐、长序列建模的关系。",
        ]
    return [
        "1. 判断它是 HyFormer 前置谱系、同波统一架构，还是 HyFormer 后续扩展。",
        "2. 判断它是否同时处理 non-sequential feature interaction 和 behavior sequence modeling。",
        "3. 精确说明特征交互发生在输入 token 化、早期 cross、Transformer 内部、late fusion、loss 侧还是 serving 侧。",
        "4. 判断它是否只是 concat，还是有显式机制让非序列特征与序列特征交互。",
        "5. 提取对多场景推荐、场景 token、SID/语义 ID、dense/sparse field 统一表达的启发。",
        "6. 梳理数据集、baseline、指标和消融，判断实验是否支撑核心主张。",
        "7. 给出复现价值、工程风险和综述价值。",
    ]


def _read_existing_index(index_path: Path) -> list[dict[str, str]]:
    if not index_path.exists():
        return []
    with index_path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _agent_task_template(
    workspace: Workspace,
    paper: Paper,
    decision: ScreeningDecision,
    row: dict[str, Any],
) -> str:
    return "\n".join(
        [
            "# 论文阅读子 Agent 任务包",
            "",
            "Role:",
            "你是论文阅读子 Agent。你将在干净上下文中工作，只负责阅读指定论文并输出结构化结果。",
            "",
            "Objective:",
            f"围绕“{_research_goal(workspace)}”判断这篇论文的真实贡献、方法机制、实验强度、分类位置和可借鉴价值。",
            "",
            "User profile:",
            "- 用户研究方向：推荐系统、多场景推荐、序列行为建模、特征交叉、语义 ID / SID。",
            "- 用户当前任务：构建序列推荐分类谱系，并区分纯序列推荐、检索/生成式推荐与 CTR/ranking 中的行为序列建模。",
            "- 用户已有基础：具备工程实现能力，理解推荐系统、CTR、序列推荐和深度学习基础概念。",
            "- 用户可能薄弱的部分：复杂工业模型的数据流、特征交互位置、实验设计边界、贡献与工程 trick 的区别。",
            "- 用户阅读用途：判断是否值得精读、复现、引用、纳入综述或用于方法设计。",
            "- 用户希望输出的深度：方法和实验必须精确，背景可以概括。",
            "- 用户偏好的语言：中文为主，关键英文术语保留原文。",
            "",
            "Paper material:",
            f"- Workspace: `{workspace.path}`",
            f"- Title: {paper.title}",
            f"- Authors: {'; '.join(paper.authors)}",
            f"- Year: {paper.year}",
            f"- Venue: {paper.venue}",
            f"- URL: {paper.url}",
            f"- PDF URL from metadata: {paper.pdf_url}",
            f"- Zotero item key: {row.get('zotero_item_key', '')}",
            f"- Zotero PDF child count: {row.get('pdf_child_count', '')}",
            f"- Screening score/category: {decision.score} / {decision.category}",
            f"- Screening reason: {decision.reason}",
            "",
            "Information goals:",
            *_information_goals(workspace),
            "",
            "Do not use:",
            "- 不要使用主线程未提供的上下文。",
            "- 不要泛泛总结。",
            "- 不要把没有证据的推断写成事实。",
            "- 不要替管理 Agent 做多篇论文综述。",
            "",
            "Output contract:",
            "按 `docs/paper-reading-protocol.md` 的“单篇论文输出模板”输出。",
            "",
            "Stop conditions:",
            "- 读完指定论文并完成结构化输出。",
            "- 如果 PDF/网页无法访问，明确报告无法访问的位置和需要补充的材料。",
            "",
            "Save target:",
            f"- Long note: `{row.get('notes_path', '')}`",
            f"- Summary: `{row.get('summary_path', '')}`",
            "",
        ]
    )


def _note_template(paper: Paper, decision: ScreeningDecision, row: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"# {paper.title}",
            "",
            "## Reading State",
            "",
            f"- Paper ID: `{paper.paper_id}`",
            f"- Status: {row.get('status', '')}",
            f"- Priority: {row.get('priority', '')}",
            f"- Screening: {decision.score} / {decision.category}",
            f"- Zotero item: `{row.get('zotero_item_key', '')}`",
            f"- Zotero PDF child count: {row.get('pdf_child_count', '')}",
            "",
            "## Metadata",
            "",
            f"- Authors: {'; '.join(paper.authors)}",
            f"- Year: {paper.year}",
            f"- Venue: {paper.venue}",
            f"- URL: {paper.url}",
            f"- PDF URL: {paper.pdf_url}",
            "",
            "## Screening Reason",
            "",
            decision.reason,
            "",
            "## 子 Agent 阅读结果",
            "",
            "<等待子 Agent 输出>",
            "",
        ]
    )


def _summary_template(paper: Paper, decision: ScreeningDecision) -> str:
    return "\n".join(
        [
            f"# {paper.title} 压缩摘要",
            "",
            f"- Paper ID: `{paper.paper_id}`",
            f"- Screening: {decision.score} / {decision.category}",
            "",
            "## 核心贡献",
            "",
            "## 方法要点",
            "",
            "## 实验证据",
            "",
            "## 与用户项目的关系",
            "",
            "## 局限与风险",
            "",
            "## 后续动作",
            "",
        ]
    )


def _state_content(workspace: Workspace, rows: list[dict[str, Any]], blocked_count: int) -> str:
    priority_counts = Counter(str(row.get("priority", "")) for row in rows)
    status_counts = Counter(str(row.get("status", "")) for row in rows)
    top_rows = rows[:12]
    lines = [
        "# Paper Reading State",
        "",
        "## Context Snapshot",
        "",
        f"- Workspace: `{workspace.path}`",
        f"- Research goal: {_research_goal(workspace)}",
        f"- Planned papers: {len(rows)}",
        f"- Blocked papers: {blocked_count}",
        "- Current paper: none",
        "- Current stage: planning",
        "- Next action: assign the first TODO/MUST_READ paper to a clean-context reading sub-agent.",
        "",
        "## Status Counts",
        "",
    ]
    for status, count in sorted(status_counts.items()):
        lines.append(f"- {status or '(empty)'}: {count}")
    lines.extend(["", "## Priority Counts", ""])
    for priority, count in sorted(priority_counts.items()):
        lines.append(f"- {priority or '(empty)'}: {count}")
    lines.extend(
        [
            "",
            "## Next Reading Queue",
            "",
            "| priority | status | score | category | title | task |",
            "|---|---|---:|---|---|---|",
        ]
    )
    for row in top_rows:
        lines.append(
            "| {priority} | {status} | {score} | {category} | {title} | `{task}` |".format(
                priority=_md(row.get("priority", "")),
                status=_md(row.get("status", "")),
                score=_md(row.get("score", "")),
                category=_md(row.get("category", "")),
                title=_md(row.get("title", "")),
                task=row.get("agent_task_path", ""),
            )
        )
    lines.extend(
        [
            "",
            "## Protocol Reminder",
            "",
            "- 管理 Agent 不直接阅读论文正文。",
            "- 子 Agent 必须使用 `agent_tasks/` 中的任务包。",
            "- 单篇完整输出保存到 `notes/single/`。",
            "- 压缩摘要保存到 `notes/summaries/`。",
            "- 只有已读并审查过的论文才能进入 `synthesis/`。",
            "",
        ]
    )
    return "\n".join(lines)


def _ensure_synthesis_placeholders(synthesis_dir: Path) -> None:
    placeholders = {
        "literature-map.md": "# Literature Map\n\n只纳入已由子 Agent 阅读并归档的结论。\n",
        "method-comparison.md": "# Method Comparison\n\n",
        "experiment-map.md": "# Experiment Map\n\n",
    }
    for filename, content in placeholders.items():
        path = synthesis_dir / filename
        if not path.exists():
            path.write_text(content, encoding="utf-8")


def _md(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()
