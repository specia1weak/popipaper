from __future__ import annotations

import re
from dataclasses import asdict, replace
from pathlib import Path
from typing import Iterable

from popipaper.core.config import PROMPT_ROOT, Settings
from popipaper.core.jsonio import read_json, read_jsonl, write_json, write_jsonl
from popipaper.core.models import Paper, ScreeningDecision, now_iso, stable_hash
from popipaper.core.workspace import Workspace
from popipaper.llm.client import LLMClient
from popipaper.sources.targets import PromptSpec, ScreeningTarget, render_screening_prompt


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
    target: ScreeningTarget | None = None,
) -> list[ScreeningDecision]:
    papers = list(workspace.load_papers().values())
    selected_keywords = tuple(str(value).strip() for value in keywords if str(value).strip())
    if target is None and not topic.strip() and not selected_keywords:
        stored_target = read_json(workspace.screening_target_path, default=None)
        if isinstance(stored_target, dict):
            target = ScreeningTarget.from_dict(stored_target)
    effective_topic = (target.topic if target else topic).strip() or str(workspace.metadata.get("topic") or "").strip()
    generic_mode = bool(target or topic.strip() or selected_keywords)
    if target is None and generic_mode:
        target = ScreeningTarget.from_topic(
            effective_topic,
            keywords=selected_keywords,
            target_id=workspace.name,
        )
    if target is not None:
        write_json(workspace.screening_target_path, asdict(target))
    decisions: list[ScreeningDecision] = []
    llm_client: LLMClient | None = None
    system_prompt = ""
    prompt_spec: PromptSpec | None = None
    settings = Settings.from_env()
    if use_llm and settings.llm_api_key:
        llm_client = LLMClient()
        if prompt_file:
            system_prompt = Path(prompt_file).read_text(encoding="utf-8")
            prompt_spec = PromptSpec(
                template_id="custom-file",
                template_version="1",
                system_prompt=system_prompt,
                response_schema={},
                target_id=target.target_id if target else "legacy-hyformer",
                target_version=target.version if target else 1,
                prompt_hash=stable_hash(system_prompt, length=16),
            )
        elif target is not None:
            prompt_spec = render_screening_prompt(target)
            system_prompt = prompt_spec.system_prompt
        elif generic_mode:
            system_prompt = _generic_screen_prompt(effective_topic, selected_keywords)
        else:
            system_prompt = (PROMPT_ROOT / "unified_modeling_screen.md").read_text(encoding="utf-8")
        if prompt_spec is None:
            prompt_spec = PromptSpec(
                template_id="legacy-hyformer",
                template_version="1",
                system_prompt=system_prompt,
                response_schema={},
                target_id=target.target_id if target else "legacy-hyformer",
                target_version=target.version if target else 1,
                prompt_hash=stable_hash(system_prompt, length=16),
            )

    for paper in papers:
        decision = (
            target_rule_screen_paper(paper, target)
            if target is not None
            else generic_rule_screen_paper(paper, topic=effective_topic, keywords=selected_keywords)
            if generic_mode
            else rule_screen_paper(paper)
        )
        if llm_client and decision.score >= min_rule_score_for_llm:
            try:
                llm_decision = llm_screen_paper(
                    paper,
                    llm_client=llm_client,
                    system_prompt=system_prompt,
                    target=target,
                    prompt_spec=prompt_spec,
                    model=settings.llm_model,
                )
                if target is not None and (llm_decision.included is not None or llm_decision.criteria):
                    decision = replace(llm_decision, decision_source="rules+llm")
                elif llm_decision.score >= decision.score:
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
                        target_id=decision.target_id,
                        target_version=decision.target_version,
                        target_hash=decision.target_hash,
                        included=decision.included,
                        criteria=decision.criteria,
                        model=settings.llm_model,
                        prompt_hash=prompt_spec.prompt_hash if prompt_spec else "",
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
                    target_id=decision.target_id,
                    target_version=decision.target_version,
                    target_hash=decision.target_hash,
                    included=decision.included,
                    criteria=decision.criteria,
                    model=settings.llm_model,
                    prompt_hash=prompt_spec.prompt_hash if prompt_spec else "",
                )
        decisions.append(decision)

    workspace.upsert_screenings(decisions)
    workspace.write_candidate_csv()
    run_record = {
        "run_id": f"screen-{now_iso().replace(':', '')}-{stable_hash(str(len(decisions)), length=8)}",
        "created_at": now_iso(),
        "target_id": target.target_id if target else "legacy-hyformer",
        "target_version": target.version if target else 1,
        "target_hash": target.content_hash if target else "",
        "paper_count": len(papers),
        "decision_count": len(decisions),
        "decision_sources": _decision_source_counts(decisions),
        "use_llm": bool(llm_client),
        "model": settings.llm_model if llm_client else "",
        "prompt_hash": prompt_spec.prompt_hash if prompt_spec else "",
        "decisions": [asdict(decision) for decision in decisions],
    }
    screening_runs = read_jsonl(workspace.screening_runs_path)
    screening_runs.append(run_record)
    write_jsonl(workspace.screening_runs_path, screening_runs)
    if prompt_spec is not None:
        prompt_runs = read_jsonl(workspace.prompt_runs_path)
        prompt_runs.append(
            {
                "created_at": now_iso(),
                "template_id": prompt_spec.template_id,
                "template_version": prompt_spec.template_version,
                "target_id": prompt_spec.target_id,
                "target_version": prompt_spec.target_version,
                "prompt_hash": prompt_spec.prompt_hash,
                "model": settings.llm_model,
            }
        )
        write_jsonl(workspace.prompt_runs_path, prompt_runs)
    workspace.log(
        f"Screened {len(decisions)} papers for "
        + (f"topic={effective_topic or ','.join(selected_keywords)}." if generic_mode else "unified feature-sequence modeling.")
    )
    return decisions


def target_rule_screen_paper(paper: Paper, target: ScreeningTarget) -> ScreeningDecision:
    base = generic_rule_screen_paper(
        paper,
        topic=target.topic,
        keywords=target.positive_signals,
    )
    text = f"{paper.title}\n{paper.abstract}".casefold()
    criteria: list[dict[str, object]] = []
    required_unknown = False
    for criterion in target.inclusion_criteria:
        signals = criterion.positive_signals
        matches = [signal for signal in signals if signal.casefold() in text]
        matched = bool(matches) if signals else None
        if criterion.required and matched is not True:
            required_unknown = True
        criteria.append(
            {
                "criterion_id": criterion.criterion_id,
                "matched": matched,
                "confidence": 0.75 if matched else 0.0 if matched is False else 0.25,
                "evidence": "; ".join(matches),
                "reason": "Matched configured signals." if matches else "No configured signal was found in metadata.",
            }
        )

    exclusions: list[str] = []
    for criterion in target.exclusion_criteria:
        signals = criterion.negative_signals or criterion.positive_signals
        matches = [signal for signal in signals if signal.casefold() in text]
        matched = bool(matches) if signals else None
        if matched:
            exclusions.append(criterion.label)
        criteria.append(
            {
                "criterion_id": criterion.criterion_id,
                "matched": matched,
                "confidence": 0.8 if matched else 0.0 if matched is False else 0.25,
                "evidence": "; ".join(matches),
                "reason": "Matched an exclusion signal." if matches else "No exclusion signal was found in metadata.",
            }
        )

    if exclusions:
        base = replace(
            base,
            score=min(base.score, 2),
            label="weak" if base.score else "unknown",
            reason=base.reason + " Matched exclusion criteria: " + ", ".join(exclusions) + ".",
        )
    included: bool | None
    if not paper.abstract:
        included = None
    elif exclusions:
        included = False
    elif base.score >= 4 and not required_unknown:
        included = True
    elif base.score <= 1:
        included = False
    else:
        included = None
    return replace(
        base,
        target_id=target.target_id,
        target_version=target.version,
        target_hash=target.content_hash,
        included=included,
        criteria=criteria,
    )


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


def llm_screen_paper(
    paper: Paper,
    *,
    llm_client: LLMClient,
    system_prompt: str,
    target: ScreeningTarget | None = None,
    prompt_spec: PromptSpec | None = None,
    model: str = "",
) -> ScreeningDecision:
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
    criteria = [dict(item) for item in data.get("criteria") or () if isinstance(item, dict)]
    included_value = data.get("included")
    return ScreeningDecision(
        paper_id=paper.paper_id,
        score=max(0, min(5, score)),
        label=str(data.get("label") or "unknown"),
        category=str(data.get("category") or "other"),
        reason=str(data.get("reason") or ""),
        evidence=str(data.get("evidence") or ""),
        matched_terms=[str(item) for item in data.get("matched_terms", [])] if isinstance(data.get("matched_terms"), list) else [],
        decision_source="llm",
        target_id=target.target_id if target else "",
        target_version=target.version if target else 1,
        target_hash=target.content_hash if target else "",
        included=included_value if isinstance(included_value, bool) else None,
        criteria=criteria,
        model=model,
        prompt_hash=prompt_spec.prompt_hash if prompt_spec else "",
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
    target = ScreeningTarget.from_topic(topic, keywords=keywords)
    return render_screening_prompt(target).system_prompt


def _decision_source_counts(decisions: Iterable[ScreeningDecision]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for decision in decisions:
        counts[decision.decision_source] = counts.get(decision.decision_source, 0) + 1
    return counts


def _unique(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = str(value).strip()
        if normalized and normalized.casefold() not in seen:
            seen.add(normalized.casefold())
            result.append(normalized)
    return result
