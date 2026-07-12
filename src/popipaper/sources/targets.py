from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping

from popipaper.core.models import stable_hash
from popipaper.sources.base import (
    PaperIdentifier,
    SearchCoverage,
    SearchDiagnostic,
    SearchRequest,
    VenueYear,
)


@dataclass(frozen=True)
class ConceptGroup:
    concept_id: str
    label: str
    phrases: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    acronyms: tuple[str, ...] = ()
    description: str = ""
    required: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "concept_id", _slug(self.concept_id or self.label))
        object.__setattr__(self, "label", str(self.label).strip())
        object.__setattr__(self, "phrases", _strings(self.phrases))
        object.__setattr__(self, "aliases", _strings(self.aliases))
        object.__setattr__(self, "acronyms", _strings(self.acronyms))
        object.__setattr__(self, "description", str(self.description).strip())

    @property
    def terms(self) -> tuple[str, ...]:
        return _strings((*self.phrases, *self.aliases, *self.acronyms))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ConceptGroup":
        return cls(
            concept_id=str(data.get("concept_id") or data.get("label") or "concept"),
            label=str(data.get("label") or data.get("concept_id") or "Concept"),
            phrases=tuple(data.get("phrases") or ()),
            aliases=tuple(data.get("aliases") or ()),
            acronyms=tuple(data.get("acronyms") or ()),
            description=str(data.get("description") or ""),
            required=bool(data.get("required")),
        )


@dataclass(frozen=True)
class SearchTarget:
    target_id: str
    topic: str
    research_question: str = ""
    required_concepts: tuple[ConceptGroup, ...] = ()
    optional_concepts: tuple[ConceptGroup, ...] = ()
    excluded_concepts: tuple[ConceptGroup, ...] = ()
    scopes: tuple[VenueYear, ...] = ()
    submitted_years: tuple[str, ...] = ()
    publication_years: tuple[str, ...] = ()
    subject_categories: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    publication_types: tuple[str, ...] = ()
    seed_identifiers: tuple[PaperIdentifier, ...] = ()
    seed_titles: tuple[str, ...] = ()
    version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_id", _slug(self.target_id or self.topic or "search-target"))
        object.__setattr__(self, "topic", str(self.topic).strip())
        object.__setattr__(self, "research_question", str(self.research_question).strip())
        object.__setattr__(self, "required_concepts", tuple(self.required_concepts))
        object.__setattr__(self, "optional_concepts", tuple(self.optional_concepts))
        object.__setattr__(self, "excluded_concepts", tuple(self.excluded_concepts))
        object.__setattr__(self, "scopes", tuple(dict.fromkeys(self.scopes)))
        object.__setattr__(self, "submitted_years", _strings(self.submitted_years))
        object.__setattr__(self, "publication_years", _strings(self.publication_years))
        object.__setattr__(self, "subject_categories", _strings(self.subject_categories))
        object.__setattr__(self, "languages", _strings(self.languages))
        object.__setattr__(self, "publication_types", _strings(self.publication_types))
        object.__setattr__(self, "seed_identifiers", tuple(dict.fromkeys(self.seed_identifiers)))
        object.__setattr__(self, "seed_titles", _strings(self.seed_titles))
        if self.version <= 0:
            raise ValueError("SearchTarget.version must be positive")

    @property
    def positive_terms(self) -> tuple[str, ...]:
        groups = (*self.required_concepts, *self.optional_concepts)
        return _strings((self.topic, *(term for group in groups for term in group.terms)))

    @property
    def excluded_terms(self) -> tuple[str, ...]:
        return _strings(term for group in self.excluded_concepts for term in group.terms)

    @property
    def content_hash(self) -> str:
        return _content_hash(self)

    def to_request(self, policy: "SearchPolicy | None" = None) -> SearchRequest:
        policy = policy or SearchPolicy()
        terms = self.positive_terms
        title = self.seed_titles[0] if len(self.seed_titles) == 1 and not self.topic else ""
        return SearchRequest(
            query=self.topic,
            title=title,
            keywords=tuple(term for term in terms if term != self.topic),
            scopes=self.scopes,
            publication_years=self.publication_years,
            identifiers=self.seed_identifiers,
            limit=policy.max_results_per_source,
            accepted_only=policy.accepted_only,
            include_unknown_status=policy.include_unknown_status,
        )

    @classmethod
    def from_request(
        cls,
        request: SearchRequest,
        *,
        target_id: str = "",
        research_question: str = "",
    ) -> "SearchTarget":
        concepts = ()
        if request.keywords:
            concepts = (
                ConceptGroup(
                    concept_id="cli-keywords",
                    label="CLI keywords",
                    phrases=request.keywords,
                ),
            )
        return cls(
            target_id=target_id or request.query or request.title or "search-target",
            topic=request.query,
            research_question=research_question,
            optional_concepts=concepts,
            scopes=request.scopes,
            publication_years=request.publication_years or _strings(scope.year for scope in request.scopes),
            seed_identifiers=request.identifiers,
            seed_titles=(request.title,) if request.title else (),
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SearchTarget":
        return cls(
            target_id=str(data.get("target_id") or "search-target"),
            topic=str(data.get("topic") or ""),
            research_question=str(data.get("research_question") or ""),
            required_concepts=_concepts(data.get("required_concepts")),
            optional_concepts=_concepts(data.get("optional_concepts")),
            excluded_concepts=_concepts(data.get("excluded_concepts")),
            scopes=tuple(VenueYear(**item) for item in data.get("scopes") or () if isinstance(item, dict)),
            submitted_years=tuple(data.get("submitted_years") or ()),
            publication_years=tuple(data.get("publication_years") or ()),
            subject_categories=tuple(data.get("subject_categories") or ()),
            languages=tuple(data.get("languages") or ()),
            publication_types=tuple(data.get("publication_types") or ()),
            seed_identifiers=tuple(
                PaperIdentifier(**item) for item in data.get("seed_identifiers") or () if isinstance(item, dict)
            ),
            seed_titles=tuple(data.get("seed_titles") or ()),
            version=int(data.get("version") or 1),
        )


@dataclass(frozen=True)
class SearchPolicy:
    mode: str = "balanced"
    source_names: tuple[str, ...] = ("auto",)
    max_results_per_source: int | None = None
    max_total_results: int | None = None
    page_size: int = 100
    require_complete_scope: bool = False
    allow_online_fallback: bool = True
    allow_llm_expansion: bool = False
    enrich_missing_abstracts: bool = True
    resolve_pdf_candidates: bool = False
    accepted_only: bool = True
    include_unknown_status: bool = True

    def __post_init__(self) -> None:
        normalized_mode = str(self.mode).strip().casefold()
        if normalized_mode not in {"exhaustive", "balanced", "focused"}:
            raise ValueError("SearchPolicy.mode must be exhaustive, balanced, or focused")
        object.__setattr__(self, "mode", normalized_mode)
        object.__setattr__(self, "source_names", _strings(self.source_names) or ("auto",))
        if self.max_results_per_source is not None and self.max_results_per_source <= 0:
            raise ValueError("SearchPolicy.max_results_per_source must be positive")
        if self.max_total_results is not None and self.max_total_results <= 0:
            raise ValueError("SearchPolicy.max_total_results must be positive")
        if self.page_size <= 0:
            raise ValueError("SearchPolicy.page_size must be positive")

    @classmethod
    def from_request(
        cls,
        request: SearchRequest,
        *,
        source_names: Iterable[str] = ("auto",),
        mode: str = "balanced",
    ) -> "SearchPolicy":
        return cls(
            mode=mode,
            source_names=tuple(source_names) or ("auto",),
            max_results_per_source=request.limit,
            accepted_only=request.accepted_only,
            include_unknown_status=request.include_unknown_status,
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SearchPolicy":
        fields = cls.__dataclass_fields__
        values = {name: data[name] for name in fields if name in data}
        if "source_names" in values:
            raw_sources = values["source_names"]
            values["source_names"] = (raw_sources,) if isinstance(raw_sources, str) else tuple(raw_sources or ())
        return cls(**values)


@dataclass(frozen=True)
class ScreeningCriterion:
    criterion_id: str
    label: str
    description: str
    weight: float = 1.0
    required: bool = False
    positive_signals: tuple[str, ...] = ()
    negative_signals: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "criterion_id", _slug(self.criterion_id or self.label))
        object.__setattr__(self, "label", str(self.label).strip())
        object.__setattr__(self, "description", str(self.description).strip())
        object.__setattr__(self, "positive_signals", _strings(self.positive_signals))
        object.__setattr__(self, "negative_signals", _strings(self.negative_signals))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ScreeningCriterion":
        return cls(
            criterion_id=str(data.get("criterion_id") or data.get("label") or "criterion"),
            label=str(data.get("label") or data.get("criterion_id") or "Criterion"),
            description=str(data.get("description") or ""),
            weight=float(data.get("weight") or 1.0),
            required=bool(data.get("required")),
            positive_signals=tuple(data.get("positive_signals") or ()),
            negative_signals=tuple(data.get("negative_signals") or ()),
        )


@dataclass(frozen=True)
class ScreeningTarget:
    target_id: str
    topic: str
    research_question: str
    inclusion_criteria: tuple[ScreeningCriterion, ...]
    exclusion_criteria: tuple[ScreeningCriterion, ...] = ()
    score_bands: Mapping[int, str] = field(default_factory=dict)
    required_evidence_fields: tuple[str, ...] = ("title", "abstract")
    insufficient_metadata_policy: str = "unknown"
    version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_id", _slug(self.target_id or self.topic or "screening-target"))
        object.__setattr__(self, "topic", str(self.topic).strip())
        object.__setattr__(self, "research_question", str(self.research_question).strip())
        object.__setattr__(self, "inclusion_criteria", tuple(self.inclusion_criteria))
        object.__setattr__(self, "exclusion_criteria", tuple(self.exclusion_criteria))
        object.__setattr__(self, "score_bands", {int(key): str(value) for key, value in self.score_bands.items()})
        object.__setattr__(self, "required_evidence_fields", _strings(self.required_evidence_fields))
        if self.version <= 0:
            raise ValueError("ScreeningTarget.version must be positive")

    @property
    def positive_signals(self) -> tuple[str, ...]:
        return _strings(
            (
                self.topic,
                *(signal for item in self.inclusion_criteria for signal in item.positive_signals),
            )
        )

    @property
    def content_hash(self) -> str:
        return _content_hash(self)

    @classmethod
    def from_topic(
        cls,
        topic: str,
        *,
        keywords: Iterable[str] = (),
        target_id: str = "",
        research_question: str = "",
        inclusions: Iterable[str] = (),
        exclusions: Iterable[str] = (),
    ) -> "ScreeningTarget":
        signals = _strings((topic, *keywords))
        inclusion_rows = [
            ScreeningCriterion(
                criterion_id="topic-match",
                label="Target topic match",
                description=research_question or f"The paper directly addresses {topic}.",
                required=True,
                positive_signals=signals,
            )
        ]
        inclusion_rows.extend(
            ScreeningCriterion(
                criterion_id=f"include-{index}",
                label=f"Inclusion {index}",
                description=value,
            )
            for index, value in enumerate(_strings(inclusions), start=1)
        )
        exclusion_rows = tuple(
            ScreeningCriterion(
                criterion_id=f"exclude-{index}",
                label=f"Exclusion {index}",
                description=value,
                negative_signals=(value,),
            )
            for index, value in enumerate(_strings(exclusions), start=1)
        )
        return cls(
            target_id=target_id or topic or "screening-target",
            topic=topic,
            research_question=research_question or f"Is this paper directly relevant to {topic}?",
            inclusion_criteria=tuple(inclusion_rows),
            exclusion_criteria=exclusion_rows,
            score_bands=_default_score_bands(),
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ScreeningTarget":
        return cls(
            target_id=str(data.get("target_id") or "screening-target"),
            topic=str(data.get("topic") or ""),
            research_question=str(data.get("research_question") or ""),
            inclusion_criteria=tuple(
                ScreeningCriterion.from_dict(item)
                for item in data.get("inclusion_criteria") or ()
                if isinstance(item, dict)
            ),
            exclusion_criteria=tuple(
                ScreeningCriterion.from_dict(item)
                for item in data.get("exclusion_criteria") or ()
                if isinstance(item, dict)
            ),
            score_bands={int(key): str(value) for key, value in (data.get("score_bands") or {}).items()},
            required_evidence_fields=tuple(data.get("required_evidence_fields") or ("title", "abstract")),
            insufficient_metadata_policy=str(data.get("insufficient_metadata_policy") or "unknown"),
            version=int(data.get("version") or 1),
        )


@dataclass(frozen=True)
class ResearchObjective:
    objective_id: str
    name: str
    research_question: str
    background: str = ""
    desired_output: str = ""
    search_target: SearchTarget | None = None
    screening_target: ScreeningTarget | None = None
    version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "objective_id", _slug(self.objective_id or self.name))
        object.__setattr__(self, "name", str(self.name).strip())
        object.__setattr__(self, "research_question", str(self.research_question).strip())
        object.__setattr__(self, "background", str(self.background).strip())
        object.__setattr__(self, "desired_output", str(self.desired_output).strip())
        if self.version <= 0:
            raise ValueError("ResearchObjective.version must be positive")

    @property
    def content_hash(self) -> str:
        return _content_hash(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ResearchObjective":
        search = data.get("search_target")
        screening = data.get("screening_target")
        return cls(
            objective_id=str(data.get("objective_id") or "research-objective"),
            name=str(data.get("name") or "Research objective"),
            research_question=str(data.get("research_question") or ""),
            background=str(data.get("background") or ""),
            desired_output=str(data.get("desired_output") or ""),
            search_target=SearchTarget.from_dict(search) if isinstance(search, dict) else None,
            screening_target=ScreeningTarget.from_dict(screening) if isinstance(screening, dict) else None,
            version=int(data.get("version") or 1),
        )


@dataclass(frozen=True)
class SourceQuery:
    query_id: str
    source: str
    kind: str
    query_text: str = ""
    filters: Mapping[str, Any] = field(default_factory=dict)
    expected_scopes: tuple[VenueYear, ...] = ()
    coverage_intent: str = "best_effort"
    page_size: int = 100
    max_results: int | None = None
    generated_by: str = "deterministic"
    target_version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "query_id", str(self.query_id).strip())
        object.__setattr__(self, "source", str(self.source).strip())
        object.__setattr__(self, "kind", str(self.kind).strip())
        object.__setattr__(self, "query_text", str(self.query_text).strip())
        object.__setattr__(self, "filters", dict(self.filters))
        object.__setattr__(self, "expected_scopes", tuple(self.expected_scopes))


@dataclass(frozen=True)
class SourceSearchPlan:
    source: str
    target_id: str
    target_version: int
    target_hash: str
    request: SearchRequest
    queries: tuple[SourceQuery, ...]
    expected_coverage: SearchCoverage = field(default_factory=SearchCoverage)
    diagnostics: tuple[SearchDiagnostic, ...] = ()
    conditional: bool = False


@dataclass(frozen=True)
class PromptSpec:
    template_id: str
    template_version: str
    system_prompt: str
    response_schema: Mapping[str, Any]
    target_id: str
    target_version: int
    prompt_hash: str


def default_source_query(
    source: str,
    target: SearchTarget,
    policy: SearchPolicy,
) -> SourceQuery:
    terms = " ".join(target.positive_terms)
    kind = "identifier_lookup" if target.seed_identifiers else "title" if target.seed_titles else "venue_snapshot" if target.scopes else "free_text"
    return SourceQuery(
        query_id=f"{source}-{stable_hash(target.content_hash + kind, length=10)}",
        source=source,
        kind=kind,
        query_text=terms,
        expected_scopes=target.scopes,
        coverage_intent="exhaustive" if policy.mode == "exhaustive" else "best_effort",
        page_size=policy.page_size,
        max_results=policy.max_results_per_source,
        target_version=target.version,
    )


def render_screening_prompt(target: ScreeningTarget) -> PromptSpec:
    inclusions = "\n".join(
        f"- {item.criterion_id}: {item.description}"
        + (" (required)" if item.required else "")
        for item in target.inclusion_criteria
    ) or "- Directly addresses the target topic."
    exclusions = "\n".join(
        f"- {item.criterion_id}: {item.description}"
        for item in target.exclusion_criteria
    ) or "- None specified."
    bands = "\n".join(f"- {score}: {description}" for score, description in sorted(target.score_bands.items(), reverse=True))
    schema = {
        "score": "integer 0-5",
        "label": "core|strong|background|weak|irrelevant|unknown",
        "included": "true|false|null",
        "category": "short category",
        "reason": "short explanation",
        "evidence": "specific title or abstract evidence",
        "matched_terms": ["term"],
        "criteria": [
            {
                "criterion_id": "criterion id",
                "matched": "true|false|null",
                "confidence": "0.0-1.0",
                "evidence": "specific evidence",
                "reason": "criterion-level explanation",
            }
        ],
    }
    prompt = f"""You screen academic papers against a versioned research target.

Target topic: {target.topic}
Research question: {target.research_question}

Inclusion criteria:
{inclusions}

Exclusion criteria:
{exclusions}

Score bands:
{bands}

Return JSON only, following this schema:
{json.dumps(schema, ensure_ascii=False, indent=2)}

Use title and abstract evidence only. Do not infer relevance from venue alone.
Use score 0 and included=null when metadata is insufficient. A required inclusion
criterion that is clearly false prevents inclusion. A matched exclusion criterion
must be explained explicitly."""
    return PromptSpec(
        template_id="screening-target-v1",
        template_version="1",
        system_prompt=prompt,
        response_schema=schema,
        target_id=target.target_id,
        target_version=target.version,
        prompt_hash=stable_hash(prompt, length=16),
    )


def _concepts(value: Any) -> tuple[ConceptGroup, ...]:
    return tuple(ConceptGroup.from_dict(item) for item in value or () if isinstance(item, dict))


def _strings(values: Iterable[Any]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return tuple(result)


def _slug(value: str) -> str:
    text = "-".join(str(value or "").strip().casefold().replace("_", "-").split())
    return "".join(char for char in text if char.isalnum() or char == "-").strip("-") or "target"


def _content_hash(value: Any) -> str:
    return stable_hash(json.dumps(asdict(value), ensure_ascii=False, sort_keys=True, default=str), length=16)


def _default_score_bands() -> dict[int, str]:
    return {
        5: "Directly answers the research question.",
        4: "Strongly relevant and satisfies the central inclusion criteria.",
        3: "Useful methodological or conceptual background.",
        2: "Partially relevant but does not establish direct applicability.",
        1: "Superficial term overlap or a different task.",
        0: "Insufficient metadata to judge.",
    }
