from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from popipaper.core.jsonio import read_json
from popipaper.core.models import Paper, ScreeningDecision
from popipaper.core.workspace import Workspace


def generate_hyformer_report(workspace: Workspace) -> Path:
    seed = workspace.get_seed()
    papers = workspace.load_papers()
    edges = workspace.load_edges()
    decisions = workspace.load_screenings()
    top = sorted(
        ((paper, decisions.get(paper.paper_id)) for paper in papers.values()),
        key=lambda item: (-(item[1].score if item[1] else -1), item[0].title),
    )
    selected = [(paper, decision) for paper, decision in top if decision and decision.score >= 3]
    edge_counter = Counter(edge.hop for edge in edges)
    category_counter = Counter(decision.category for decision in decisions.values() if decision.score >= 3)
    sections = _group_selected(selected)
    zotero_sync = read_json(workspace.zotero_dir / "zotero_sync_results.json", default={}) or {}
    zotero_pdf_verification = read_json(workspace.zotero_dir / "zotero_pdf_verification.json", default={}) or {}

    lines: list[str] = []
    lines.extend(
        [
            "# HyFormer 引用扩展与统一建模拼图报告",
            "",
            "## 0. 结论先行",
            "",
            "本报告基于 PopiPaper v0 的 workspace 流程生成：从 HyFormer 作为 seed paper 出发，查询 Semantic Scholar 的前向引用和二跳前向引用，同时补充 seed references 与一组可追踪的领域锚点，最后用规则筛选构建“非序列特征交叉 + 序列特征建模 + 统一架构”的方法拼图。",
            "",
            "需要明确：这里的判断主要来自标题、摘要、公开元数据和引用关系，不等同于全文精读结论。后续如果要写论文综述或设计模型，应按 `docs/论文阅读协议.md` 对高优先级论文派发单篇精读。",
            "",
            "## 1. Seed Paper",
            "",
        ]
    )
    if seed:
        lines.extend(_paper_bullets(seed))
    else:
        lines.append("- 未找到 seed 论文。")

    lines.extend(
        [
            "",
            "## 2. Citation Expansion 结果",
            "",
            f"- Workspace: `{workspace.path}`",
            f"- Paper nodes: {len(papers)}",
            f"- Edges: {len(edges)}",
            f"- Hop 1 forward citations: {edge_counter.get(1, 0)}",
            f"- Hop 2 forward citations: {edge_counter.get(2, 0)}",
            f"- Seed references: {edge_counter.get(0, 0)}",
            f"- Curated topic-anchor edges: {edge_counter.get(99, 0)}",
            "",
        ]
    )
    if edge_counter.get(1, 0) == 0:
        lines.extend(
            [
                "注意：本次公开 API 没有返回 HyFormer 的前向引用，可能原因包括论文很新、Semantic Scholar 尚未建立引用关系、或 API 限流/覆盖不足。因此报告同时使用 seed references 和 curated anchors 补全方法谱系，相关条目都在 workspace 中可追踪。",
                "",
            ]
        )

    lines.extend(
        [
            "## 3. 高相关论文池",
            "",
            "| score | category | year | title | reason |",
            "|---:|---|---:|---|---|",
        ]
    )
    for paper, decision in selected[:40]:
        assert decision is not None
        lines.append(
            f"| {decision.score} | {_esc(decision.category)} | {_esc(paper.year)} | {_paper_link(paper)} | {_esc(decision.reason)} |"
        )
    if not selected:
        lines.append("|  |  |  | 未筛出 score>=3 的论文 |  |")

    lines.extend(
        [
            "",
            "## 4. 方法拼图",
            "",
            "### 4.1 非序列特征交叉 / Feature Interaction",
            "",
            "这一支解决的是 CTR/ranking 中多域稀疏特征、dense feature、cross feature 如何高效交互。它给 HyFormer 这类统一模型提供了非序列侧的基线：从显式交叉、FM 类二阶交叉、自注意力交叉，到工业场景里更可扩展的交叉模块。",
            "",
        ]
    )
    lines.extend(_section_table(sections, ["feature interaction"]))

    lines.extend(
        [
            "",
            "### 4.2 行为序列 / User Behavior Sequence",
            "",
            "这一支解决的是用户历史行为如何表达兴趣、演化和长期依赖。DIN/DIEN/BST/HSTU/LONGER 一类工作代表了从 attention interest 到长序列建模与大规模序列架构的演进。",
            "",
        ]
    )
    lines.extend(_section_table(sections, ["sequence modeling", "scaling"]))

    lines.extend(
        [
            "",
            "### 4.3 特征与序列融合 / Feature-Sequence Fusion",
            "",
            "这一支比简单 concat 更进一步：它关心非序列上下文、item/profile feature 与行为序列之间是否应发生早期交互、条件调制、cross-attention 或 co-action。它是从“双塔/拼接”走向统一架构的中间层。",
            "",
        ]
    )
    lines.extend(_section_table(sections, ["feature-sequence fusion"]))

    lines.extend(
        [
            "",
            "### 4.4 One-Transformer / Unified Architecture",
            "",
            "这一支是 HyFormer 验收目标的核心：用统一 token 化或统一 Transformer 同时处理非序列特征交互和序列建模，避免先各自编码再简单 concat 造成的交互不足。HyFormer、OneTrans、TokenFormer、MixFormer 属于后续需要重点精读的候选。",
            "",
        ]
    )
    lines.extend(_section_table(sections, ["unified architecture"]))

    lines.extend(
        [
            "",
            "## 5. 当前判断",
            "",
            "- SID/语义 ID 可以作为多场景推荐中的一种策略，但它更像 item/user/behavior 的离散语义表征层；要进入 HyFormer 这一类统一架构，关键是让 SID token 与 dense/sparse feature、behavior token 在足够早的位置发生可控交互，而不是只把 SID embedding concat 到底层表征。",
            "- 多场景推荐里可以把场景 ID、用户画像、item SID、行为序列、上下文 feature 都看作 token/field；统一架构的研究问题会变成 token 化方式、交互稀疏性、计算预算、跨场景共享与隔离如何同时成立。",
            "- HyFormer 的价值不只是“又用了 Transformer”，而是把推荐系统中长期分裂的两条链路合在同一个建模问题里：非序列特征交叉和序列兴趣建模。",
            "",
            "## 6. Zotero Artifacts",
            "",
            f"- RIS: `{workspace.zotero_dir / 'hyformer_unified_modeling.ris'}`",
            f"- BibTeX: `{workspace.zotero_dir / 'hyformer_unified_modeling.bib'}`",
            f"- CSV: `{workspace.zotero_dir / 'hyformer_unified_modeling.csv'}`",
            f"- Sync result: `{workspace.zotero_dir / 'zotero_sync_results.json'}`",
            f"- Sync status: {_zotero_sync_summary(zotero_sync)}",
            f"- PDF verification: `{workspace.zotero_dir / 'zotero_pdf_verification.json'}`",
            f"- PDF coverage: {_zotero_pdf_summary(zotero_pdf_verification)}",
            "",
            "如果本地 Zotero 没有运行，可以直接导入 RIS 或 BibTeX。`zotero_sync_results.json` 会记录本地同步是否可用。",
            "",
            "## 7. 后续精读建议",
            "",
            "优先按下面顺序派发子 Agent 精读：",
            "",
            "1. HyFormer：确认其统一 token/模块设计、实验设定和相对 feature interaction/sequence baseline 的贡献边界。",
            "2. OneTrans / TokenFormer / MixFormer：确认它们和 HyFormer 是否是同一统一路线，差异在 token 化、attention 结构、训练目标还是工业系统约束。",
            "3. RankMixer / LONGER / HSTU：分别补齐非序列高效交叉、长序列扩展、生成式/大规模序列建模侧的 scaling 线索。",
            "4. DIN / DIEN / CAN / DCN / DeepFM / AutoInt：作为谱系节点，不一定全篇精读，但要整理成方法对照表。",
            "",
            "## 8. 分类计数",
            "",
        ]
    )
    for category, count in sorted(category_counter.items()):
        lines.append(f"- {category}: {count}")

    lines.extend(
        [
            "",
            "## 9. 产物索引",
            "",
            f"- `state/seed.json`: seed 元数据",
            f"- `state/papers.jsonl`: 全部论文节点",
            f"- `state/edges.jsonl`: 引用和 topic-anchor 边",
            f"- `state/screening.jsonl`: 筛选结果",
            f"- `candidates/screened_papers.csv`: 可人工排序检查的候选表",
            f"- `state/run_log.md`: API 调用和降级日志",
            "",
        ]
    )

    path = workspace.reports_dir / "hyformer_unified_modeling_report.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    workspace.log(f"Report generated: {path}")
    return path


def _paper_bullets(paper: Paper) -> list[str]:
    return [
        f"- Title: {_paper_link(paper)}",
        f"- Authors: {_esc('; '.join(paper.authors))}",
        f"- Year/Venue: {_esc(paper.year)} / {_esc(paper.venue)}",
        f"- DOI/arXiv/S2: `{paper.doi or '-'}` / `{paper.arxiv_id or '-'}` / `{paper.s2_id or '-'}`",
        f"- Citation count from metadata: {paper.citation_count if paper.citation_count is not None else 'unknown'}",
    ]


def _group_selected(selected: list[tuple[Paper, ScreeningDecision | None]]) -> dict[str, list[tuple[Paper, ScreeningDecision]]]:
    grouped: dict[str, list[tuple[Paper, ScreeningDecision]]] = defaultdict(list)
    for paper, decision in selected:
        if decision:
            grouped[decision.category].append((paper, decision))
    return grouped


def _section_table(
    sections: dict[str, list[tuple[Paper, ScreeningDecision]]],
    categories: list[str],
) -> list[str]:
    rows = ["| score | year | title | matched terms |", "|---:|---:|---|---|"]
    items: list[tuple[Paper, ScreeningDecision]] = []
    for category in categories:
        items.extend(sections.get(category, []))
    items = sorted(items, key=lambda item: (-item[1].score, item[0].year, item[0].title))[:12]
    if not items:
        rows.append("|  |  | 暂无条目 |  |")
        return rows
    for paper, decision in items:
        rows.append(
            f"| {decision.score} | {_esc(paper.year)} | {_paper_link(paper)} | {_esc('; '.join(decision.matched_terms[:8]))} |"
        )
    return rows


def _paper_link(paper: Paper) -> str:
    title = _esc(paper.title)
    if paper.url:
        return f"[{title}]({paper.url})"
    return title


def _esc(value: object) -> str:
    text = str(value or "")
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _zotero_sync_summary(sync_result: dict[str, object]) -> str:
    if not sync_result:
        return "not attempted"
    status = str(sync_result.get("sync_status") or sync_result.get("status") or "unknown")
    imported = sync_result.get("imported")
    imported_with_pdf = sync_result.get("imported_with_pdf")
    reimported_with_pdf = sync_result.get("reimported_with_pdf")
    skipped = sync_result.get("skipped_existing")
    skipped_with_pdf = sync_result.get("skipped_existing_with_pdf")
    skipped_without_pdf = sync_result.get("skipped_existing_without_pdf")
    pdf_unavailable = sync_result.get("pdf_unavailable")
    pdf_failed = sync_result.get("pdf_failed")
    failed = sync_result.get("failed")
    if any(
        isinstance(value, list)
        for value in (
            imported,
            imported_with_pdf,
            reimported_with_pdf,
            skipped,
            skipped_with_pdf,
            skipped_without_pdf,
            pdf_unavailable,
            pdf_failed,
            failed,
        )
    ):
        return (
            f"{status}; imported={len(imported or [])}, imported_with_pdf={len(imported_with_pdf or [])}, "
            f"reimported_with_pdf={len(reimported_with_pdf or [])}, skipped_existing={len(skipped or [])}, "
            f"skipped_existing_with_pdf={len(skipped_with_pdf or [])}, "
            f"skipped_existing_without_pdf={len(skipped_without_pdf or [])}, "
            f"pdf_unavailable={len(pdf_unavailable or [])}, pdf_failed={len(pdf_failed or [])}, failed={len(failed or [])}"
        )
    return status


def _zotero_pdf_summary(verification: dict[str, object]) -> str:
    if not verification:
        return "not verified"
    selected_count = verification.get("selected_count", "?")
    with_pdf_count = verification.get("with_pdf_count", "?")
    without_pdf_count = verification.get("without_pdf_count", "?")
    missing = verification.get("without_pdf")
    if isinstance(missing, list) and missing:
        missing_titles = "; ".join(str(row.get("title", "")) for row in missing if isinstance(row, dict))
        return f"{with_pdf_count}/{selected_count} with PDF; {without_pdf_count} missing: {missing_titles}"
    return f"{with_pdf_count}/{selected_count} with PDF; {without_pdf_count} missing"
