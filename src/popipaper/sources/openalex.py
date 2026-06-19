from __future__ import annotations

import json
from pathlib import Path

import requests

from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, stable_hash


OPENALEX_WORKS_URL = "https://api.openalex.org/works"


class OpenAlexClient:
    def __init__(self, *, cache_dir: str | Path | None = None, timeout: float = 30.0) -> None:
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout

    def search_title(self, title: str, *, limit: int = 5) -> list[Paper]:
        payload = self._get(
            params={"search": title, "per-page": str(limit)},
            cache_key=f"openalex-search-{title}-{limit}",
        )
        rows = payload.get("results", []) if isinstance(payload, dict) else []
        return [
            Paper.from_openalex(row, discovered_by="openalex_title_search")
            for row in rows
            if isinstance(row, dict) and (row.get("title") or row.get("display_name"))
        ]

    def _get(self, *, params: dict[str, str], cache_key: str) -> dict[str, object]:
        cache_path = self._cache_path(cache_key)
        if cache_path and cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))
        response = self.session.get(
            OPENALEX_WORKS_URL,
            params=params,
            headers={"User-Agent": "popipaper/0.2"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if cache_path:
            write_json(cache_path, payload)
        return payload

    def _cache_path(self, cache_key: str) -> Path | None:
        if not self.cache_dir:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return self.cache_dir / f"{stable_hash(cache_key, length=20)}.json"
