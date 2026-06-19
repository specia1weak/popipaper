from __future__ import annotations

import json
import time
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote

import requests

from popipaper.core.config import Settings
from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, normalize_title, stable_hash


BASE_URL = "https://api.semanticscholar.org/graph/v1"
PAPER_FIELDS = ",".join(
    [
        "paperId",
        "externalIds",
        "title",
        "abstract",
        "year",
        "venue",
        "authors",
        "url",
        "openAccessPdf",
        "citationCount",
        "referenceCount",
        "fieldsOfStudy",
        "publicationTypes",
    ]
)
CITING_FIELDS = ",".join(
    [
        "contexts",
        "intents",
        "isInfluential",
        "citingPaper.paperId",
        "citingPaper.externalIds",
        "citingPaper.title",
        "citingPaper.abstract",
        "citingPaper.year",
        "citingPaper.venue",
        "citingPaper.authors",
        "citingPaper.url",
        "citingPaper.openAccessPdf",
        "citingPaper.citationCount",
        "citingPaper.referenceCount",
        "citingPaper.fieldsOfStudy",
    ]
)
REFERENCE_FIELDS = ",".join(
    [
        "contexts",
        "intents",
        "isInfluential",
        "citedPaper.paperId",
        "citedPaper.externalIds",
        "citedPaper.title",
        "citedPaper.abstract",
        "citedPaper.year",
        "citedPaper.venue",
        "citedPaper.authors",
        "citedPaper.url",
        "citedPaper.openAccessPdf",
        "citedPaper.citationCount",
        "citedPaper.referenceCount",
        "citedPaper.fieldsOfStudy",
    ]
)


class SemanticScholarError(RuntimeError):
    pass


class SemanticScholarClient:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        cache_dir: str | Path | None = None,
        timeout: float = 30.0,
        request_delay: float = 0.2,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout
        self.request_delay = request_delay

    def resolve_title(self, title: str, *, min_similarity: float = 0.82) -> Paper | None:
        candidates = self.search_title(title, limit=5)
        if not candidates:
            return None
        ranked = sorted(
            candidates,
            key=lambda paper: _title_similarity(title, paper.title),
            reverse=True,
        )
        best = ranked[0]
        if _title_similarity(title, best.title) >= min_similarity:
            return best
        return best if normalize_title(title) in normalize_title(best.title) or normalize_title(best.title) in normalize_title(title) else None

    def search_title(self, title: str, *, limit: int = 5) -> list[Paper]:
        payload = self._get(
            "/paper/search",
            params={"query": title, "limit": str(limit), "fields": PAPER_FIELDS},
            cache_key=f"search-title-{title}-{limit}",
        )
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        return [
            Paper.from_semantic_scholar(row, discovered_by="semantic_scholar_title_search")
            for row in rows
            if isinstance(row, dict) and row.get("title")
        ]

    def get_paper(self, paper_id: str) -> Paper | None:
        source_id = strip_s2_prefix(paper_id)
        payload = self._get(
            f"/paper/{quote(source_id, safe=':')}",
            params={"fields": PAPER_FIELDS},
            cache_key=f"paper-{source_id}",
        )
        if not isinstance(payload, dict) or not payload.get("title"):
            return None
        return Paper.from_semantic_scholar(payload, discovered_by="semantic_scholar_detail")

    def get_citations(self, paper_id: str, *, limit: int = 100) -> list[Paper]:
        source_id = strip_s2_prefix(paper_id)
        papers: list[Paper] = []
        offset = 0
        while len(papers) < limit:
            page_limit = min(100, limit - len(papers))
            payload = self._get(
                f"/paper/{quote(source_id, safe=':')}/citations",
                params={"fields": CITING_FIELDS, "limit": str(page_limit), "offset": str(offset)},
                cache_key=f"citations-{source_id}-{offset}-{page_limit}",
            )
            data = payload.get("data", []) if isinstance(payload, dict) else []
            for item in data:
                if not isinstance(item, dict):
                    continue
                citing = item.get("citingPaper")
                if isinstance(citing, dict) and citing.get("title"):
                    raw = dict(citing)
                    raw["_citation_contexts"] = item.get("contexts", [])
                    raw["_citation_intents"] = item.get("intents", [])
                    raw["_is_influential_citation"] = item.get("isInfluential", False)
                    papers.append(Paper.from_semantic_scholar(raw, discovered_by=f"cites:{paper_id}"))
                    if len(papers) >= limit:
                        break
            next_offset = payload.get("next") if isinstance(payload, dict) else None
            if next_offset is None or not data:
                break
            try:
                offset = int(next_offset)
            except (TypeError, ValueError):
                break
        return papers

    def get_references(self, paper_id: str, *, limit: int = 100) -> list[Paper]:
        source_id = strip_s2_prefix(paper_id)
        papers: list[Paper] = []
        offset = 0
        while len(papers) < limit:
            page_limit = min(100, limit - len(papers))
            payload = self._get(
                f"/paper/{quote(source_id, safe=':')}/references",
                params={"fields": REFERENCE_FIELDS, "limit": str(page_limit), "offset": str(offset)},
                cache_key=f"references-{source_id}-{offset}-{page_limit}",
            )
            data = payload.get("data", []) if isinstance(payload, dict) else []
            for item in data:
                if not isinstance(item, dict):
                    continue
                cited = item.get("citedPaper")
                if isinstance(cited, dict) and cited.get("title"):
                    raw = dict(cited)
                    raw["_reference_contexts"] = item.get("contexts", [])
                    raw["_reference_intents"] = item.get("intents", [])
                    raw["_is_influential_reference"] = item.get("isInfluential", False)
                    papers.append(Paper.from_semantic_scholar(raw, discovered_by=f"referenced_by:{paper_id}"))
                    if len(papers) >= limit:
                        break
            next_offset = payload.get("next") if isinstance(payload, dict) else None
            if next_offset is None or not data:
                break
            try:
                offset = int(next_offset)
            except (TypeError, ValueError):
                break
        return papers

    def _get(self, path: str, *, params: dict[str, str], cache_key: str) -> dict[str, object]:
        cache_path = self._cache_path(cache_key)
        if cache_path and cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))

        headers = {"User-Agent": "popipaper/0.2"}
        if self.settings.semantic_scholar_api_key:
            headers["x-api-key"] = self.settings.semantic_scholar_api_key

        url = f"{BASE_URL}/{path.lstrip('/')}"
        for attempt in range(3):
            response = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            if response.status_code == 429 and attempt < 2:
                time.sleep(_retry_after(response, attempt))
                continue
            if response.status_code >= 500 and attempt < 2:
                time.sleep(2.0 + attempt)
                continue
            if not response.ok:
                raise SemanticScholarError(f"Semantic Scholar HTTP {response.status_code}: {response.text[:500]}")
            payload = response.json()
            if cache_path:
                write_json(cache_path, payload)
            if self.request_delay > 0:
                time.sleep(self.request_delay)
            return payload
        raise SemanticScholarError(f"Semantic Scholar request failed after retries: {url}")

    def _cache_path(self, cache_key: str) -> Path | None:
        if not self.cache_dir:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return self.cache_dir / f"{stable_hash(cache_key, length=20)}.json"


def strip_s2_prefix(value: str) -> str:
    return value.removeprefix("s2:")


def _title_similarity(left: str, right: str) -> float:
    return SequenceMatcher(None, normalize_title(left), normalize_title(right)).ratio()


def _retry_after(response: requests.Response, attempt: int) -> float:
    retry_after = response.headers.get("retry-after")
    if retry_after:
        try:
            return min(60.0, max(1.0, float(retry_after)))
        except ValueError:
            pass
    return min(30.0, 3.0 * (attempt + 1))
