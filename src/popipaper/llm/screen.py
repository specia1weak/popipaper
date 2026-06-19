from __future__ import annotations

from pathlib import Path

from popipaper.core.config import PROMPT_ROOT, Settings
from popipaper.core.models import Paper, ScreeningDecision
from popipaper.core.workspace import Workspace
from popipaper.llm.client import LLMClient


UNIFIED_TERMS = [
    "hyformer",
    "onetrans",
    "mixformer",
    "tokenformer",
    "unified feature interaction",
    "unified feature",
    "one transformer",
    "single transformer",
    "joint modeling",
    "jointly model",
    "feature interaction and sequence",
    "sequence modeling and feature interaction",
    "multi-field and sequential",
]
FEATURE_TERMS = [
    "feature interaction",
    "feature crossing",
    "cross feature",
    "cross network",
    "deep & cross",
    "deepfm",
    "autoint",
    "multi-field",
    "dense feature",
    "sparse feature",
    "tabular",
    "ranking feature",
    "co-action",
]
SEQUENCE_TERMS = [
    "sequence modeling",
    "sequential recommendation",
    "behavior sequence",
    "user behavior",
    "long sequence",
    "interest evolution",
    "interest network",
    "hstU".lower(),
    "longer",
]
RANKING_TERMS = [
    "ctr prediction",
    "click-through rate",
    "ranking",
    "recommender",
    "recommendation",
    "industrial recommender",
]
LANDMARK_TERMS = [
    "deep interest network",
    "deep interest evolution network",
    "deepfm",
    "deep & cross network",
    "autoint",
    "can: revisiting feature co-action",
    "feature co-action",
    "carca",
    "fdsa",
    "rankmixer",
    "longer",
    "ultrahstu",
]


def screen_workspace(
    workspace: Workspace,
    *,
    use_llm: bool = False,
    prompt_file: str | Path | None = None,
    min_rule_score_for_llm: int = 2,
) -> list[ScreeningDecision]:
    papers = list(workspace.load_papers().values())
    decisions: list[ScreeningDecision] = []
    llm_client: LLMClient | None = None
    system_prompt = ""
    if use_llm and Settings.from_env().llm_api_key:
        llm_client = LLMClient()
        prompt_path = Path(prompt_file) if prompt_file else PROMPT_ROOT / "unified_modeling_screen.md"
        system_prompt = prompt_path.read_text(encoding="utf-8")

    for paper in papers:
        decision = rule_screen_paper(paper)
        if llm_client and decision.score >= min_rule_score_for_llm:
            try:
                llm_decision = llm_screen_paper(paper, llm_client=llm_client, system_prompt=system_prompt)
                if llm_decision.score >= decision.score:
                    decision = llm_decision
                else:
                    decision = ScreeningDecision(
                        paper_id=paper.paper_id,
                        score=decision.score,
                        label=decision.label,
                        category=decision.category,
                        reason=decision.reason + f" LLM gave lower score {llm_decision.score}: {llm_decision.reason}",
                        evidence=decision.evidence,
                        matched_terms=decision.matched_terms,
                        decision_source="rules+llm",
                    )
            except Exception as exc:
                decision = ScreeningDecision(
                    paper_id=paper.paper_id,
                    score=decision.score,
                    label=decision.label,
                    category=decision.category,
                    reason=decision.reason,
                    evidence=decision.evidence,
                    matched_terms=decision.matched_terms,
                    decision_source="rules",
                    llm_error=str(exc),
                )
        decisions.append(decision)

    workspace.upsert_screenings(decisions)
    workspace.write_candidate_csv()
    workspace.log(f"Screened {len(decisions)} papers for unified feature-sequence modeling.")
    return decisions


def rule_screen_paper(paper: Paper) -> ScreeningDecision:
    text = f"{paper.title}\n{paper.abstract}\n{paper.venue}\n{paper.discovered_by}".casefold()
    title = paper.title.casefold()
    matched = _matches(text, UNIFIED_TERMS + FEATURE_TERMS + SEQUENCE_TERMS + RANKING_TERMS + LANDMARK_TERMS)
    unified = _matches(text, UNIFIED_TERMS)
    feature = _matches(text, FEATURE_TERMS)
    sequence = _matches(text, SEQUENCE_TERMS)
    ranking = _matches(text, RANKING_TERMS)
    landmark = _matches(text, LANDMARK_TERMS)

    if "hyformer" in title:
        return ScreeningDecision(
            paper_id=paper.paper_id,
            score=5,
            label="core",
            category="unified architecture",
            reason="Seed paper: directly frames CTR prediction as sequence modeling plus feature interaction.",
            evidence=paper.title,
            matched_terms=matched,
        )
    if unified and (feature or sequence or ranking):
        return ScreeningDecision(
            paper_id=paper.paper_id,
            score=5,
            label="core",
            category="unified architecture",
            reason="Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling.",
            evidence=_evidence(paper),
            matched_terms=matched,
        )
    if feature and sequence and ranking:
        return ScreeningDecision(
            paper_id=paper.paper_id,
            score=4,
            label="strong",
            category="feature-sequence fusion",
            reason="Metadata contains both feature-interaction and sequence-modeling signals in a ranking/recommendation context.",
            evidence=_evidence(paper),
            matched_terms=matched,
        )
    if landmark and (feature or sequence or ranking):
        return ScreeningDecision(
            paper_id=paper.paper_id,
            score=3,
            label="background",
            category=_landmark_category(feature, sequence),
            reason="Recognized lineage/background paper for the unified modeling puzzle.",
            evidence=_evidence(paper),
            matched_terms=matched,
        )
    if (feature and ranking) or (sequence and ranking):
        return ScreeningDecision(
            paper_id=paper.paper_id,
            score=3,
            label="background",
            category="feature interaction" if feature else "sequence modeling",
            reason="Relevant CTR/ranking/recommendation paper that covers one side of the puzzle.",
            evidence=_evidence(paper),
            matched_terms=matched,
        )
    if feature or sequence or ranking:
        return ScreeningDecision(
            paper_id=paper.paper_id,
            score=2,
            label="weak",
            category="other",
            reason="Contains partial recommendation-system signals but not enough evidence for unified modeling.",
            evidence=_evidence(paper),
            matched_terms=matched,
        )
    return ScreeningDecision(
        paper_id=paper.paper_id,
        score=1 if paper.title else 0,
        label="irrelevant" if paper.title else "unknown",
        category="other",
        reason="No clear feature-interaction, sequence-modeling, CTR/ranking, or unified-architecture signal in metadata.",
        evidence=_evidence(paper),
        matched_terms=matched,
    )


def llm_screen_paper(paper: Paper, *, llm_client: LLMClient, system_prompt: str) -> ScreeningDecision:
    abstract = paper.abstract[:5000] if paper.abstract else ""
    user_prompt = "\n".join(
        [
            f"Title: {paper.title}",
            f"Authors: {'; '.join(paper.authors)}",
            f"Year: {paper.year}",
            f"Venue: {paper.venue}",
            f"Discovered by: {paper.discovered_by}",
            f"Abstract: {abstract}",
        ]
    )
    data = llm_client.chat_json(system_prompt=system_prompt, user_prompt=user_prompt)
    try:
        score = int(data.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    return ScreeningDecision(
        paper_id=paper.paper_id,
        score=max(0, min(5, score)),
        label=str(data.get("label") or "unknown"),
        category=str(data.get("category") or "other"),
        reason=str(data.get("reason") or ""),
        evidence=str(data.get("evidence") or ""),
        matched_terms=[str(item) for item in data.get("matched_terms", [])] if isinstance(data.get("matched_terms"), list) else [],
        decision_source="llm",
    )


def _matches(text: str, terms: list[str]) -> list[str]:
    found: list[str] = []
    for term in terms:
        normalized = term.casefold()
        if normalized in text and term not in found:
            found.append(term)
    return found


def _evidence(paper: Paper) -> str:
    abstract = " ".join(paper.abstract.split())
    if abstract:
        return f"{paper.title} :: {abstract[:260]}"
    return paper.title


def _landmark_category(feature: list[str], sequence: list[str]) -> str:
    if feature and sequence:
        return "feature-sequence fusion"
    if feature:
        return "feature interaction"
    if sequence:
        return "sequence modeling"
    return "background"
