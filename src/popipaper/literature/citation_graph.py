from __future__ import annotations

from dataclasses import asdict

from popipaper.core.models import CitationEdge, Paper, stable_paper_id
from popipaper.core.workspace import Workspace
from popipaper.sources.arxiv import ArxivClient
from popipaper.sources.openalex import OpenAlexClient
from popipaper.sources.semantic_scholar import SemanticScholarClient, SemanticScholarError


HYFORMER_TITLE = "HyFormer: Revisiting the Roles of Sequence Modeling and Feature Interaction in CTR Prediction"
HYFORMER_ARXIV_ID = "2601.12681"


CURATED_ANCHOR_TITLES = [
    "OneTrans: Unified Feature Interaction and Sequence Modeling with One Transformer in Industrial Recommender",
    "MixFormer: Co-Scaling Up Dense and Sequence in Industrial Recommenders",
    "TokenFormer: Unify the Multi-Field and Sequential Recommendation Worlds",
    "RankMixer: Scaling Up Ranking Models in Industrial Recommenders",
    "LONGER: Scaling Up Long Sequence Modeling in Industrial Recommenders",
    "UltraHSTU: Bending the Scaling Law Curve in Large-Scale Recommendation Systems",
    "Actions Speak Louder than Words: Trillion-Parameter Sequential Transducers for Generative Recommendations",
    "Deep Interest Network for Click-Through Rate Prediction",
    "Deep Interest Evolution Network for Click-Through Rate Prediction",
    "Behavior Sequence Transformer for E-commerce Recommendation in Alibaba",
    "CAN: Revisiting Feature Co-Action for Click-Through Rate Prediction",
    "DeepFM: A Factorization-Machine based Neural Network for CTR Prediction",
    "Deep & Cross Network for Ad Click Predictions",
    "AutoInt: Automatic Feature Interaction Learning via Self-Attentive Neural Networks",
    "Feature-level Deeper Self-Attention Network for Sequential Recommendation",
    "CARCA: Context and Attribute-Aware Next-Item Recommendation via Cross-Attention",
]


def resolve_seed(
    workspace: Workspace,
    *,
    title: str = HYFORMER_TITLE,
    arxiv_id: str = HYFORMER_ARXIV_ID,
) -> Paper:
    workspace.ensure()
    s2 = SemanticScholarClient(cache_dir=workspace.raw_dir / "semantic_scholar")
    arxiv = ArxivClient(cache_dir=workspace.raw_dir / "arxiv")

    seed: Paper | None = None
    try:
        seed = s2.resolve_title(title)
        if seed:
            workspace.log(f"Semantic Scholar seed resolved: {seed.paper_id}")
    except Exception as exc:
        workspace.log(f"Semantic Scholar seed resolve failed: {exc}")

    arxiv_seed: Paper | None = None
    try:
        arxiv_seed = arxiv.get_by_id(arxiv_id)
    except Exception as exc:
        workspace.log(f"arXiv seed resolve failed: {exc}")

    if seed and arxiv_seed:
        seed = seed.merge(arxiv_seed)
    elif arxiv_seed:
        seed = arxiv_seed

    if not seed:
        seed = Paper(
            paper_id=stable_paper_id(arxiv_id=arxiv_id, title=title),
            title=title,
            year="2026",
            venue="arXiv",
            url=f"https://arxiv.org/abs/{arxiv_id}",
            pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
            arxiv_id=arxiv_id,
            source="manual_seed",
            discovered_by="manual_hyformer_seed",
        )
        workspace.log("Seed created from built-in HyFormer metadata because external resolution failed.")

    workspace.set_seed(seed)
    return seed


def expand_forward_citations(
    workspace: Workspace,
    *,
    depth: int = 2,
    max_first_hop: int = 40,
    max_second_hop_per_paper: int = 8,
) -> dict[str, int]:
    seed = workspace.get_seed()
    if not seed:
        seed = resolve_seed(workspace)

    s2 = SemanticScholarClient(cache_dir=workspace.raw_dir / "semantic_scholar")
    papers: list[Paper] = []
    edges: list[CitationEdge] = []
    first_hop: list[Paper] = []

    if not seed.s2_id:
        try:
            resolved = s2.resolve_title(seed.title)
            if resolved:
                seed = resolved.merge(seed)
                workspace.set_seed(seed)
        except Exception as exc:
            workspace.log(f"Could not resolve seed to Semantic Scholar before citation expansion: {exc}")

    if seed.s2_id:
        try:
            first_hop = s2.get_citations(seed.paper_id, limit=max_first_hop)
            papers.extend(first_hop)
            edges.extend(
                CitationEdge(
                    source_id=paper.paper_id,
                    target_id=seed.paper_id,
                    relation="cites",
                    hop=1,
                    source_api="semantic_scholar",
                )
                for paper in first_hop
            )
            workspace.log(f"Forward citation hop 1 collected: {len(first_hop)}")
        except SemanticScholarError as exc:
            workspace.log(f"Forward citation hop 1 failed: {exc}")
        except Exception as exc:
            workspace.log(f"Forward citation hop 1 unexpected failure: {exc}")
    else:
        workspace.log("Forward citation expansion skipped: seed has no Semantic Scholar paperId.")

    second_hop_count = 0
    if depth >= 2:
        for paper in first_hop:
            if not paper.s2_id:
                continue
            try:
                citing = s2.get_citations(paper.paper_id, limit=max_second_hop_per_paper)
            except Exception as exc:
                workspace.log(f"Forward citation hop 2 failed for {paper.title}: {exc}")
                continue
            papers.extend(citing)
            second_hop_count += len(citing)
            edges.extend(
                CitationEdge(
                    source_id=candidate.paper_id,
                    target_id=paper.paper_id,
                    relation="cites",
                    hop=2,
                    source_api="semantic_scholar",
                )
                for candidate in citing
            )
        workspace.log(f"Forward citation hop 2 collected: {second_hop_count}")

    workspace.upsert_papers(papers)
    workspace.upsert_edges(edges)
    return {
        "first_hop": len(first_hop),
        "second_hop": second_hop_count,
        "edges": len(edges),
    }


def add_seed_references(workspace: Workspace, *, limit: int = 60) -> int:
    seed = workspace.get_seed()
    if not seed or not seed.s2_id:
        workspace.log("Seed references skipped: seed has no Semantic Scholar paperId.")
        return 0
    s2 = SemanticScholarClient(cache_dir=workspace.raw_dir / "semantic_scholar")
    try:
        references = s2.get_references(seed.paper_id, limit=limit)
    except Exception as exc:
        workspace.log(f"Seed reference expansion failed: {exc}")
        return 0
    workspace.upsert_papers(references)
    workspace.upsert_edges(
        [
            CitationEdge(
                source_id=seed.paper_id,
                target_id=paper.paper_id,
                relation="cites",
                hop=0,
                source_api="semantic_scholar_references",
            )
            for paper in references
        ]
    )
    workspace.log(f"Seed references collected: {len(references)}")
    return len(references)


def add_curated_topic_anchors(workspace: Workspace, *, titles: list[str] | None = None) -> int:
    seed = workspace.get_seed()
    s2 = SemanticScholarClient(cache_dir=workspace.raw_dir / "semantic_scholar")
    openalex = OpenAlexClient(cache_dir=workspace.raw_dir / "openalex")
    resolved: list[Paper] = []
    edges: list[CitationEdge] = []
    for title in titles or CURATED_ANCHOR_TITLES:
        paper = _resolve_anchor_title(title, s2=s2, openalex=openalex)
        resolved.append(paper)
        if seed:
            edges.append(
                CitationEdge(
                    source_id=paper.paper_id,
                    target_id=seed.paper_id,
                    relation="topic-anchor",
                    hop=99,
                    source_api="curated",
                )
            )
    workspace.upsert_papers(resolved)
    workspace.upsert_edges(edges)
    workspace.log(f"Curated topic anchors added: {len(resolved)}")
    return len(resolved)


def _resolve_anchor_title(title: str, *, s2: SemanticScholarClient, openalex: OpenAlexClient) -> Paper:
    try:
        paper = s2.resolve_title(title, min_similarity=0.76)
        if paper:
            return Paper(
                **{
                    **asdict(paper),
                    "discovered_by": f"{paper.discovered_by}; curated_topic_anchor",
                }
            )
    except Exception:
        pass

    try:
        candidates = openalex.search_title(title, limit=1)
        if candidates:
            paper = candidates[0]
            return Paper(
                **{
                    **asdict(paper),
                    "discovered_by": f"{paper.discovered_by}; curated_topic_anchor",
                }
            )
    except Exception:
        pass

    return Paper(
        paper_id=stable_paper_id(title=title),
        title=title,
        source="curated",
        discovered_by="curated_topic_anchor_unresolved",
    )
