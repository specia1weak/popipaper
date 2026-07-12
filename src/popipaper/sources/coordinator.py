from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

from popipaper.sources.base import PaperMeta, SearchRequest, SearchResult, SearchSource, VenueYear
from popipaper.sources.catalog import PaperMetaCatalog


SOURCE_ALIASES = {
    "pc": "papercopilot",
    "paper-copilot": "papercopilot",
    "paper_copilot": "papercopilot",
    "s2": "semantic_scholar",
    "semantic-scholar": "semantic_scholar",
    "oa": "openalex",
}


@dataclass(frozen=True)
class SourceExecution:
    source: str
    result: SearchResult


@dataclass(frozen=True)
class CoordinatedSearchResult:
    request: SearchRequest
    papers: tuple[PaperMeta, ...]
    executions: tuple[SourceExecution, ...]
    unresolved_scopes: tuple[VenueYear, ...]
    routing_mode: str

    @property
    def source_names(self) -> tuple[str, ...]:
        return tuple(execution.source for execution in self.executions)


class SearchCoordinator:
    """Route a search request across sources without hiding coverage gaps."""

    def __init__(self, sources: Iterable[SearchSource]) -> None:
        self.sources = {source.name: source for source in sources}

    def search(
        self,
        request: SearchRequest,
        *,
        source_names: Iterable[str] = ("auto",),
    ) -> CoordinatedSearchResult:
        requested_names = tuple(_source_name(value) for value in source_names)
        if not requested_names or requested_names == ("auto",):
            return self._auto_search(request)
        unknown = [name for name in requested_names if name not in self.sources]
        if unknown:
            raise ValueError(f"Unknown search source(s): {', '.join(unknown)}")
        catalog = PaperMetaCatalog()
        executions: list[SourceExecution] = []
        unresolved = set(request.scopes)
        for name in requested_names:
            result = self.sources[name].search(request)
            executions.append(SourceExecution(source=name, result=result))
            catalog.upsert_many(result.papers)
            if result.coverage.complete:
                unresolved.difference_update(result.coverage.covered_scopes)
            unresolved.update(result.coverage.missing_scopes)
        return CoordinatedSearchResult(
            request=request,
            papers=catalog.papers,
            executions=tuple(executions),
            unresolved_scopes=_ordered_scopes(unresolved, request.scopes),
            routing_mode="explicit",
        )

    def _auto_search(self, request: SearchRequest) -> CoordinatedSearchResult:
        catalog = PaperMetaCatalog()
        executions: list[SourceExecution] = []
        if request.scopes:
            unresolved = list(dict.fromkeys(request.scopes))
            unresolved = self._run_scoped_source(
                "papercopilot",
                request,
                unresolved,
                executions,
                catalog,
            )
            unresolved = self._run_scoped_source(
                "dblp",
                request,
                unresolved,
                executions,
                catalog,
            )
            if unresolved:
                self._run_scoped_source(
                    "openalex",
                    request,
                    unresolved,
                    executions,
                    catalog,
                    final_online_fallback=True,
                )
            return CoordinatedSearchResult(
                request=request,
                papers=catalog.papers,
                executions=tuple(executions),
                unresolved_scopes=tuple(unresolved),
                routing_mode="auto",
            )

        if request.identifiers:
            self._run("semantic_scholar", request, executions, catalog)
        elif request.title:
            result = self._run("semantic_scholar", request, executions, catalog)
            if result is None or not result.papers:
                result = self._run("openalex", request, executions, catalog)
            if result is None or not result.papers:
                self._run("arxiv", request, executions, catalog)
        elif request.query or request.keywords:
            self._run("openalex", request, executions, catalog)
            self._run("semantic_scholar", request, executions, catalog)
        else:
            raise ValueError("Search requires venue/year scopes, a title, a query, keywords, or identifiers.")
        return CoordinatedSearchResult(
            request=request,
            papers=catalog.papers,
            executions=tuple(executions),
            unresolved_scopes=(),
            routing_mode="auto",
        )

    def _run_scoped_source(
        self,
        name: str,
        request: SearchRequest,
        scopes: list[VenueYear],
        executions: list[SourceExecution],
        catalog: PaperMetaCatalog,
        *,
        final_online_fallback: bool = False,
    ) -> list[VenueYear]:
        if not scopes or name not in self.sources:
            return scopes
        scoped_request = replace(request, scopes=tuple(scopes))
        result = self._run(name, scoped_request, executions, catalog)
        if result is None:
            return scopes
        if final_online_fallback:
            return scopes

        unresolved = list(result.coverage.missing_scopes)
        fallback_codes = {"dblp_search_cap_reached", "pagination_incomplete", "source_error"}
        for diagnostic in result.diagnostics:
            if diagnostic.code in fallback_codes and diagnostic.scope and diagnostic.scope not in unresolved:
                unresolved.append(diagnostic.scope)
        return _ordered_scopes(unresolved, scopes)

    def _run(
        self,
        name: str,
        request: SearchRequest,
        executions: list[SourceExecution],
        catalog: PaperMetaCatalog,
    ) -> SearchResult | None:
        source = self.sources.get(name)
        if source is None:
            return None
        result = source.search(request)
        executions.append(SourceExecution(source=name, result=result))
        catalog.upsert_many(result.papers)
        return result


def _source_name(value: str) -> str:
    normalized = str(value).strip().casefold().replace(" ", "_")
    return SOURCE_ALIASES.get(normalized, normalized)


def _ordered_scopes(scopes: Iterable[VenueYear], reference: Iterable[VenueYear]) -> tuple[VenueYear, ...]:
    scope_set = set(scopes)
    ordered = [scope for scope in reference if scope in scope_set]
    ordered.extend(scope for scope in scope_set if scope not in ordered)
    return tuple(ordered)
