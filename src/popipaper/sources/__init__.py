"""External literature metadata sources."""

from popipaper.sources.base import (
    PaperIdentifier,
    PaperMeta,
    SearchCoverage,
    SearchDiagnostic,
    SearchRequest,
    SearchResult,
    SearchSource,
    SourceCapabilities,
    VenueYear,
)
from popipaper.sources.targets import (
    ConceptGroup,
    PromptSpec,
    ResearchObjective,
    ScreeningCriterion,
    ScreeningTarget,
    SearchPolicy,
    SearchTarget,
    SourceQuery,
    SourceSearchPlan,
)

__all__ = [
    "PaperIdentifier",
    "PaperMeta",
    "SearchCoverage",
    "SearchDiagnostic",
    "SearchRequest",
    "SearchResult",
    "SearchSource",
    "SourceCapabilities",
    "VenueYear",
    "ConceptGroup",
    "PromptSpec",
    "ResearchObjective",
    "ScreeningCriterion",
    "ScreeningTarget",
    "SearchPolicy",
    "SearchTarget",
    "SourceQuery",
    "SourceSearchPlan",
]
