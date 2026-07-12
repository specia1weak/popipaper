from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

from popipaper.sources.base import PaperMeta, SearchRequest, SearchResult, SearchSource, VenueYear
from popipaper.sources.catalog import PaperMetaCatalog
from popipaper.sources.targets import SearchPolicy, SearchTarget, SourceSearchPlan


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
    plan: SourceSearchPlan | None = None


@dataclass(frozen=True)
class CoordinatedSearchResult:
    request: SearchRequest
    papers: tuple[PaperMeta, ...]
    executions: tuple[SourceExecution, ...]
    unresolved_scopes: tuple[VenueYear, ...]
    routing_mode: str
    search_target: SearchTarget | None = None
    search_policy: SearchPolicy | None = None

    @property
    def source_names(self) -> tuple[str, ...]:
        return tuple(execution.source for execution in self.executions)


class SearchCoordinator:
    """Route a search request across sources without hiding coverage gaps."""

    def __init__(self, sources: Iterable[SearchSource]) -> None:
        self.sources = {source.name: source for source in sources}

    def plan(
        self,
        target: SearchTarget,
        *,
        policy: SearchPolicy | None = None,
    ) -> tuple[SourceSearchPlan, ...]:
        """Compile the same routing graph used by execution without API calls."""
        policy = policy or SearchPolicy()
        plans: list[SourceSearchPlan] = []

        def add(name: str, scoped_target: SearchTarget, *, conditional: bool = False) -> SourceSearchPlan | None:
            source = self.sources.get(name)
            if source is None:
                return None
            plan = source.plan(scoped_target, policy)
            plan = replace(plan, conditional=conditional)
            plans.append(plan)
            return plan

        requested_names = tuple(_source_name(value) for value in policy.source_names)
        if requested_names and requested_names != ("auto",):
            unknown = [name for name in requested_names if name not in self.sources]
            if unknown:
                raise ValueError(f"Unknown search source(s): {', '.join(unknown)}")
            for name in requested_names:
                add(name, target)
            return tuple(plans)

        if target.scopes:
            pc_plan = add("papercopilot", target)
            missing = pc_plan.expected_coverage.missing_scopes if pc_plan else target.scopes
            if missing:
                fallback_target = replace(target, scopes=tuple(missing))
                add("dblp", fallback_target, conditional=True)
                if policy.allow_online_fallback:
                    add("openalex", fallback_target, conditional=True)
            return tuple(plans)

        if target.seed_identifiers:
            add("semantic_scholar", target)
        elif target.seed_titles:
            add("semantic_scholar", target)
            add("openalex", target, conditional=True)
            add("arxiv", target, conditional=True)
        elif target.positive_terms:
            add("openalex", target)
            add("semantic_scholar", target)
            if policy.mode != "focused":
                add("arxiv", target)
        elif target.subject_categories:
            add("arxiv", target)
        return tuple(plans)

    def search(
        self,
        request: SearchRequest,
        *,
        source_names: Iterable[str] = ("auto",),
        target: SearchTarget | None = None,
        policy: SearchPolicy | None = None,
    ) -> CoordinatedSearchResult:
        target = target or SearchTarget.from_request(request)
        policy = policy or SearchPolicy.from_request(request, source_names=source_names)
        requested_names = tuple(_source_name(value) for value in source_names)
        if not requested_names or requested_names == ("auto",):
            return self._auto_search(request, target=target, policy=policy)
        unknown = [name for name in requested_names if name not in self.sources]
        if unknown:
            raise ValueError(f"Unknown search source(s): {', '.join(unknown)}")
        catalog = PaperMetaCatalog()
        executions: list[SourceExecution] = []
        unresolved = set(request.scopes)
        for name in requested_names:
            result = self._run(name, request, executions, catalog, target=target, policy=policy)
            if result is None:
                continue
            if result.coverage.complete:
                unresolved.difference_update(result.coverage.covered_scopes)
            unresolved.update(result.coverage.missing_scopes)
        return CoordinatedSearchResult(
            request=request,
            papers=catalog.papers,
            executions=tuple(executions),
            unresolved_scopes=_ordered_scopes(unresolved, request.scopes),
            routing_mode="explicit",
            search_target=target,
            search_policy=policy,
        )

    def search_target(
        self,
        target: SearchTarget,
        *,
        policy: SearchPolicy | None = None,
    ) -> CoordinatedSearchResult:
        policy = policy or SearchPolicy()
        request = target.to_request(policy)
        return self.search(
            request,
            source_names=policy.source_names,
            target=target,
            policy=policy,
        )

    def _auto_search(
        self,
        request: SearchRequest,
        *,
        target: SearchTarget,
        policy: SearchPolicy,
    ) -> CoordinatedSearchResult:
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
                target=target,
                policy=policy,
            )
            unresolved = self._run_scoped_source(
                "dblp",
                request,
                unresolved,
                executions,
                catalog,
                target=target,
                policy=policy,
            )
            if unresolved and policy.allow_online_fallback:
                self._run_scoped_source(
                    "openalex",
                    request,
                    unresolved,
                    executions,
                    catalog,
                    final_online_fallback=True,
                    target=target,
                    policy=policy,
                )
            return CoordinatedSearchResult(
                request=request,
                papers=catalog.papers,
                executions=tuple(executions),
                unresolved_scopes=tuple(unresolved),
                routing_mode="auto",
                search_target=target,
                search_policy=policy,
            )

        if request.identifiers:
            self._run("semantic_scholar", request, executions, catalog, target=target, policy=policy)
        elif request.title:
            result = self._run("semantic_scholar", request, executions, catalog, target=target, policy=policy)
            if result is None or not result.papers:
                result = self._run("openalex", request, executions, catalog, target=target, policy=policy)
            if result is None or not result.papers:
                self._run("arxiv", request, executions, catalog, target=target, policy=policy)
        elif request.query or request.keywords or target.positive_terms:
            self._run("openalex", request, executions, catalog, target=target, policy=policy)
            self._run("semantic_scholar", request, executions, catalog, target=target, policy=policy)
            if policy.mode != "focused":
                self._run("arxiv", request, executions, catalog, target=target, policy=policy)
        elif target.subject_categories:
            self._run("arxiv", request, executions, catalog, target=target, policy=policy)
        else:
            raise ValueError("Search requires venue/year scopes, a title, a query, keywords, or identifiers.")
        return CoordinatedSearchResult(
            request=request,
            papers=catalog.papers,
            executions=tuple(executions),
            unresolved_scopes=(),
            routing_mode="auto",
            search_target=target,
            search_policy=policy,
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
        target: SearchTarget,
        policy: SearchPolicy,
    ) -> list[VenueYear]:
        if not scopes or name not in self.sources:
            return scopes
        scoped_request = replace(request, scopes=tuple(scopes))
        result = self._run(
            name,
            scoped_request,
            executions,
            catalog,
            target=target,
            policy=policy,
        )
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
        *,
        target: SearchTarget,
        policy: SearchPolicy,
    ) -> SearchResult | None:
        source = self.sources.get(name)
        if source is None:
            return None
        execution_target = replace(
            target,
            scopes=request.scopes,
            seed_identifiers=request.identifiers,
            seed_titles=(request.title,) if request.title else target.seed_titles,
        )
        execution_policy = replace(
            policy,
            max_results_per_source=request.limit,
            accepted_only=request.accepted_only,
            include_unknown_status=request.include_unknown_status,
        )
        plan = source.plan(execution_target, execution_policy)
        result = source.execute(plan)
        executions.append(SourceExecution(source=name, result=result, plan=plan))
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
