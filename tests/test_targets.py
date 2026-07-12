from __future__ import annotations

import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from popipaper.core.models import Paper
from popipaper.core.workspace import Workspace
from popipaper.llm.screen import screen_workspace, target_rule_screen_paper
from popipaper.sources.arxiv import ArxivPage, ArxivSource
from popipaper.sources.base import VenueYear
from popipaper.sources.dblp import DblpSource
from popipaper.sources.coordinator import SearchCoordinator
from popipaper.sources.openalex import OpenAlexSource
from popipaper.sources.papercopilot import PaperCopilotSource
from popipaper.sources.targets import (
    ConceptGroup,
    ScreeningCriterion,
    ScreeningTarget,
    SearchPolicy,
    SearchTarget,
    render_screening_prompt,
)


class TargetModelTests(unittest.TestCase):
    def test_search_target_round_trip_preserves_semantics_and_hash(self) -> None:
        target = SearchTarget(
            target_id="generative-rec",
            topic="generative recommendation",
            research_question="Which systems generate item identifiers?",
            required_concepts=(
                ConceptGroup(
                    concept_id="identifier",
                    label="Item identifier",
                    phrases=("semantic ID", "item identifier"),
                    required=True,
                ),
            ),
            excluded_concepts=(
                ConceptGroup(
                    concept_id="explanation",
                    label="Explanation only",
                    phrases=("recommendation explanation",),
                ),
            ),
            scopes=(VenueYear("KDD", "2025"),),
            subject_categories=("cs.IR", "cs.LG"),
            submitted_years=("2025",),
            version=2,
        )

        restored = SearchTarget.from_dict(asdict(target))

        self.assertEqual(restored, target)
        self.assertEqual(restored.content_hash, target.content_hash)
        self.assertIn("semantic ID", restored.positive_terms)
        self.assertIn("recommendation explanation", restored.excluded_terms)

    def test_screening_prompt_is_versioned_and_criterion_driven(self) -> None:
        target = ScreeningTarget(
            target_id="sid-screen",
            topic="generative recommendation",
            research_question="Does the model generate item identifiers?",
            inclusion_criteria=(
                ScreeningCriterion(
                    criterion_id="generation",
                    label="Generation objective",
                    description="The objective generates an item token or semantic ID.",
                    required=True,
                    positive_signals=("semantic ID", "item token"),
                ),
            ),
            exclusion_criteria=(
                ScreeningCriterion(
                    criterion_id="explanation-only",
                    label="Explanation only",
                    description="The model only generates recommendation explanations.",
                    negative_signals=("explanation only",),
                ),
            ),
            score_bands={5: "core", 0: "unknown"},
            version=3,
        )

        prompt = render_screening_prompt(target)

        self.assertEqual(prompt.target_version, 3)
        self.assertIn("generation", prompt.system_prompt)
        self.assertIn("explanation-only", prompt.system_prompt)
        self.assertIn("included", prompt.response_schema)
        self.assertEqual(len(prompt.prompt_hash), 16)


class SourcePlanningTests(unittest.TestCase):
    def test_coordinator_plan_uses_papercopilot_first_and_marks_fallbacks_conditional(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "iclr2025.json").write_text("[]", encoding="utf-8")
            coordinator = SearchCoordinator(
                [
                    PaperCopilotSource(data_directories=[tmp]),
                    DblpSource(),
                    OpenAlexSource(),
                ]
            )
            target = SearchTarget(
                target_id="scoped-plan",
                topic="ranking",
                scopes=(VenueYear("ICLR", "2025"), VenueYear("KDD", "2025")),
            )

            plans = coordinator.plan(target, policy=SearchPolicy(mode="exhaustive"))

        self.assertEqual([plan.source for plan in plans], ["papercopilot", "dblp", "openalex"])
        self.assertEqual(plans[0].expected_coverage.covered_scopes, (VenueYear("ICLR", "2025"),))
        self.assertEqual(plans[1].request.scopes, (VenueYear("KDD", "2025"),))
        self.assertTrue(plans[1].conditional)
        self.assertTrue(plans[2].conditional)

    def test_arxiv_plan_compiles_multiple_field_queries_without_joined_exact_phrase(self) -> None:
        target = SearchTarget(
            target_id="arxiv-plan",
            topic="generative recommendation",
            required_concepts=(
                ConceptGroup(
                    concept_id="sid",
                    label="Semantic identifiers",
                    phrases=("semantic ID",),
                    required=True,
                ),
            ),
            excluded_concepts=(
                ConceptGroup(
                    concept_id="explanation",
                    label="Explanation",
                    phrases=("explanation only",),
                ),
            ),
            subject_categories=("cs.IR", "cs.LG"),
            submitted_years=("2025",),
        )
        source = ArxivSource(client=FakeTargetArxivClient())

        plan = source.plan(
            target,
            SearchPolicy(max_results_per_source=50, page_size=10),
        )

        query_texts = [query.query_text for query in plan.queries]
        self.assertGreaterEqual(len(query_texts), 3)
        self.assertTrue(any('ti:"generative recommendation"' in value for value in query_texts))
        self.assertTrue(
            any(
                'ti:"generative recommendation"' in value
                and 'ti:"semantic ID"' in value
                and " AND " in value
                for value in query_texts
            )
        )
        self.assertTrue(all("cat:cs.IR" in value and "cat:cs.LG" in value for value in query_texts))
        self.assertTrue(all("submittedDate:[202501010000 TO 202512312359]" in value for value in query_texts))
        self.assertTrue(all("ANDNOT" in value for value in query_texts))
        self.assertFalse(any('all:"generative recommendation semantic ID"' in value for value in query_texts))
        self.assertTrue(all(query.page_size == 10 for query in plan.queries))

    def test_arxiv_execute_paginates_to_deduplicated_budget(self) -> None:
        client = FakeTargetArxivClient()
        source = ArxivSource(client=client)
        target = SearchTarget(target_id="ranking", topic="ranking")
        plan = source.plan(
            target,
            SearchPolicy(max_results_per_source=3, page_size=2),
        )

        result = source.execute(plan)

        self.assertEqual([paper.title for paper in result.papers], ["Ranking Paper 1", "Ranking Paper 2", "Ranking Paper 3"])
        self.assertEqual([(row["start"], row["max_results"]) for row in client.calls], [(0, 2), (2, 1)])
        self.assertTrue(result.truncated)
        self.assertIn("result_truncated", [item.code for item in result.diagnostics])

    def test_arxiv_execute_allocates_first_page_across_query_variants(self) -> None:
        client = FakeTargetArxivClient()
        source = ArxivSource(client=client)
        target = SearchTarget(
            target_id="fair-plan",
            topic="generative recommendation",
            required_concepts=(
                ConceptGroup(
                    concept_id="sid",
                    label="Semantic ID",
                    phrases=("semantic ID",),
                    required=True,
                ),
            ),
        )
        plan = source.plan(target, SearchPolicy(max_results_per_source=2, page_size=10))

        source.execute(plan)

        first_round = client.calls[: len(plan.queries)]
        self.assertEqual([row["start"] for row in first_round], [0] * len(plan.queries))
        self.assertEqual(len({row["query_text"] for row in first_round}), len(plan.queries))

    def test_papercopilot_exhaustive_plan_disables_content_prefilter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "nips2025.json").write_text("[]", encoding="utf-8")
            source = PaperCopilotSource(data_directories=[tmp])
            target = SearchTarget(
                target_id="nips",
                topic="recommendation",
                scopes=(VenueYear("NeurIPS", "2025"),),
            )

            exhaustive = source.plan(target, SearchPolicy(mode="exhaustive"))
            balanced = source.plan(target, SearchPolicy(mode="balanced"))

        self.assertEqual(exhaustive.request.search_terms, ())
        self.assertEqual(exhaustive.queries[0].coverage_intent, "exhaustive")
        self.assertEqual(balanced.request.query, "recommendation")
        self.assertEqual(balanced.queries[0].query_text, "nips2025")

    def test_dblp_plan_exposes_audited_query_and_post_filters(self) -> None:
        target = SearchTarget(
            target_id="kdd",
            topic="recommendation",
            scopes=(VenueYear("KDD", "2025"), VenueYear("Unknown", "2025")),
        )

        plan = DblpSource().plan(target, SearchPolicy(mode="exhaustive"))

        self.assertEqual(len(plan.queries), 1)
        self.assertEqual(plan.queries[0].query_text, "venue:KDD$ year:2025$")
        self.assertEqual(plan.queries[0].filters["key_prefix"], "conf/kdd/")
        self.assertEqual(plan.expected_coverage.missing_scopes, (VenueYear("Unknown", "2025"),))


class TargetScreeningTests(unittest.TestCase):
    def test_target_rule_screen_records_criteria_and_applies_exclusion(self) -> None:
        target = ScreeningTarget(
            target_id="screen",
            topic="generative recommendation",
            research_question="Does it generate recommended items?",
            inclusion_criteria=(
                ScreeningCriterion(
                    criterion_id="topic",
                    label="Topic",
                    description="Generative recommendation is central.",
                    required=True,
                    positive_signals=("generative recommendation",),
                ),
            ),
            exclusion_criteria=(
                ScreeningCriterion(
                    criterion_id="explanation-only",
                    label="Explanation only",
                    description="Only explanations are generated.",
                    negative_signals=("explanation only",),
                ),
            ),
            score_bands={5: "core", 2: "weak", 0: "unknown"},
        )
        paper = Paper(
            paper_id="title:excluded",
            title="Generative Recommendation",
            abstract="This is an explanation only system for producing textual justifications.",
        )

        decision = target_rule_screen_paper(paper, target)

        self.assertLessEqual(decision.score, 2)
        self.assertFalse(decision.included)
        self.assertEqual(decision.target_id, "screen")
        self.assertEqual({row["criterion_id"] for row in decision.criteria}, {"topic", "explanation-only"})

    def test_screen_workspace_persists_target_and_versioned_run(self) -> None:
        target = ScreeningTarget.from_topic(
            "causal recommendation",
            keywords=("counterfactual ranking",),
            target_id="causal-screen",
        )
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("target-screen", root=Path(tmp))
            workspace.upsert_papers(
                [
                    Paper(
                        paper_id="title:causal",
                        title="Causal Recommendation",
                        abstract="Counterfactual ranking for causal recommendation.",
                    )
                ]
            )
            decisions = screen_workspace(workspace, target=target)
            status = workspace.status()

        self.assertEqual(decisions[0].target_id, "causal-screen")
        self.assertEqual(status["screening_run_count"], 1)
        self.assertTrue(status["screening_target_exists"])

    def test_structured_llm_exclusion_can_lower_a_high_rule_score(self) -> None:
        target = ScreeningTarget.from_topic(
            "generative recommendation",
            target_id="hybrid-screen",
        )
        llm = FakeScreeningLlm()
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace.create("hybrid-screen", root=Path(tmp))
            workspace.upsert_papers(
                [
                    Paper(
                        paper_id="title:high-rule",
                        title="Generative Recommendation",
                        abstract="A generative recommendation system that appears lexically central.",
                    )
                ]
            )
            with (
                patch(
                    "popipaper.llm.screen.Settings.from_env",
                    return_value=SimpleNamespace(llm_api_key="test", llm_model="test-model"),
                ),
                patch("popipaper.llm.screen.LLMClient", return_value=llm),
            ):
                decision = screen_workspace(workspace, target=target, use_llm=True)[0]

        self.assertEqual(decision.score, 1)
        self.assertFalse(decision.included)
        self.assertEqual(decision.decision_source, "rules+llm")
        self.assertEqual(decision.model, "test-model")


class FakeTargetArxivClient:
    polite_delay = 0.0

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def search_query(
        self,
        query_text: str,
        *,
        start: int,
        max_results: int,
        sort_by: str,
        sort_order: str,
    ) -> ArxivPage:
        self.calls.append(
            {
                "query_text": query_text,
                "start": start,
                "max_results": max_results,
                "sort_by": sort_by,
                "sort_order": sort_order,
            }
        )
        papers = [self._paper(index) for index in range(start + 1, min(start + max_results, 3) + 1)]
        return ArxivPage(
            papers=tuple(papers),
            total_results=5,
            start=start,
            items_per_page=len(papers),
        )

    def get_by_id(self, arxiv_id: str) -> Paper | None:
        return None

    @staticmethod
    def _paper(index: int) -> Paper:
        return Paper(
            paper_id=f"arxiv:2501.0000{index}",
            title=f"Ranking Paper {index}",
            abstract="A complete ranking abstract.",
            arxiv_id=f"2501.0000{index}",
            pdf_url=f"https://arxiv.org/pdf/2501.0000{index}",
            source="arxiv",
        )


class FakeScreeningLlm:
    def chat_json(self, *, system_prompt: str, user_prompt: str):
        return {
            "score": 1,
            "label": "irrelevant",
            "included": False,
            "category": "other",
            "reason": "The apparent match is excluded by the target rubric.",
            "evidence": "abstract evidence",
            "matched_terms": ["generative recommendation"],
            "criteria": [
                {
                    "criterion_id": "topic-match",
                    "matched": False,
                    "confidence": 0.9,
                    "evidence": "abstract evidence",
                    "reason": "Different task.",
                }
            ],
        }


if __name__ == "__main__":
    unittest.main()
