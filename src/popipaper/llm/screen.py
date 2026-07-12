from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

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
    topic: str = "",
    keywords: Iterable[str] = (),
) -> list[ScreeningDecision]:
    papers = list(workspace.load_papers().values())
    selected_keywords = tuple(str(value).strip() for value in keywords if str(value).strip())
    effective_topic = topic.strip() or str(workspace.metadata.get("topic") or "").strip()
    generic_mode = bool(topic.strip() or selected_keywords)
    decisions: list[ScreeningDecision] = []
    llm_client: LLMClient | None = None
    system_prompt = ""
    if use_llm and Settings.from_env().llm_api_key:
        llm_client = LLMClient()
        if prompt_file:
            system_prompt = Path(prompt_file).read_text(encoding="utf-8")
        elif generic_mode:
            system_prompt = _generic_screen_prompt(effective_topic, selected_keywords)
        else:
            system_prompt = (PROMPT_ROOT / "unified_modeling_screen.md").read_text(encoding="utf-8")

    for paper in papers:
        decision = (
            generic_rule_screen_paper(paper, topic=effective_topic, keywords=selected_keywords)
            if generic_mode
            else rule_screen_paper(paper)
        )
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
    workspace.log(
        f"Screened {len(decisions)} papers for "
        + (f"topic={effective_topic or ','.join(selected_keywords)}." if generic_mode else "unified feature-sequence modeling.")
    )
    return decisions


def generic_rule_screen_paper(
    paper: Paper,
    *,
    topic: str,
    keywords: Iterable[str] = (),
) -> ScreeningDecision:
    phrases = _screen_phrases(topic, keywords)
    title = paper.title.casefold()
    abstract = paper.abstract.casefold()
    combined = f"{title}\n{abstract}\n{paper.venue.casefold()}"
    phrase_matches = [phrase for phrase in phrases if phrase.casefold() in combined]
    title_matches = [phrase for phrase in phrases if phrase.casefold() in title]
    tokens = _topic_tokens(" ".join(phrases))
    title_token_matches = sorted(token for token in tokens if token in title)
    abstract_token_matches = sorted(token for token in tokens if token in abstract)
    covered = set(title_token_matches) | set(abstract_token_matches)
    token_coverage = len(covered) / len(tokens) if tokens else 0.0

    if not paper.title:
        score, label = 0, "unknown"
        reason = "Missing title; metadata is insufficient for screening."
    elif title_matches and token_coverage >= 0.75:
        score, label = 5, "core"
        reason = "Title directly matches the target topic and most target concepts are present in the metadata."
    elif title_matches or (phrase_matches and token_coverage >= 0.60):
        score, label = 4, "strong"
        reason = "Title or abstract contains a target phrase with strong supporting keyword coverage."
    elif token_coverage >= 0.50 or len(phrase_matches) >= 1:
        score, label = 3, "background"
        reason = "Metadata covers a substantial part of the target topic and is useful for follow-up screening."
    elif covered:
        score, label = 2, "weak"
        reason = "Metadata contains partial target signals but does not establish direct relevance."
    else:
        score, label = 1, "irrelevant"
        reason = "No target phrase or meaningful target-token coverage was found in title and abstract."

    matched = _unique([*phrase_matches, *title_token_matches, *abstract_token_matches])
    return ScreeningDecision(
        paper_id=paper.paper_id,
        score=score,
        label=label,
        category="target topic" if score >= 4 else "related background" if score == 3 else "other",
        reason=reason,
        evidence=_evidence(paper),
        matched_terms=matched,
        decision_source="generic_rules",
    )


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


def _screen_phrases(topic: str, keywords: Iterable[str]) -> tuple[str, ...]:
    phrases = [str(value).strip() for value in keywords if str(value).strip()]
    phrases.extend(part.strip() for part in re.split(r"[,;|/]+", topic) if part.strip())
    return tuple(_unique(phrases))


def _topic_tokens(value: str) -> set[str]:
    stopwords = {
        "a", "an", "and", "for", "in", "of", "on", "or", "the", "to", "with",
        "approach", "method", "methods", "model", "models", "system", "systems",
        "论文", "研究", "方法", "相关", "中的", "以及", "和", "与",
    }
    return {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9_-]{2,}|[\u4e00-\u9fff]{2,}", value.casefold())
        if token not in stopwords
    }


def _generic_screen_prompt(topic: str, keywords: Iterable[str]) -> str:
    keyword_text = ", ".join(keywords) or "(none supplied)"
    return f"""You screen academic papers for a research target.

Target topic: {topic or '(not supplied)'}
Target keywords: {keyword_text}

Return JSON only:
{{
  "score": 0,
  "label": "core|strong|background|weak|irrelevant|unknown",
  "category": "target topic|related background|other",
  "reason": "short Chinese explanation",
  "evidence": "specific title/abstract evidence",
  "matched_terms": ["term"]
}}

Score 5 for direct target papers, 4 for strongly related papers, 3 for useful background,
2 for partial relevance, 1 for irrelevant papers, and 0 when metadata is insufficient.
Do not infer relevance from venue alone. Base the decision on title and abstract evidence."""


def _unique(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = str(value).strip()
        if normalized and normalized.casefold() not in seen:
            seen.add(normalized.casefold())
            result.append(normalized)
    return result
