from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import requests

from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, stable_paper_id


ARXIV_API = "https://export.arxiv.org/api/query"


class ArxivClient:
    def __init__(self, *, cache_dir: str | Path | None = None, timeout: float = 30.0) -> None:
        self.session = requests.Session()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.timeout = timeout

    def get_by_id(self, arxiv_id: str) -> Paper | None:
        normalized = arxiv_id.strip().removeprefix("arxiv:").removesuffix(".pdf")
        cache_path = self.cache_dir / f"arxiv-{normalized.replace('/', '-')}.json" if self.cache_dir else None
        if cache_path and cache_path.exists():
            import json

            data = json.loads(cache_path.read_text(encoding="utf-8"))
            return Paper.from_dict(data)
        response = self.session.get(
            ARXIV_API,
            params={"id_list": normalized},
            headers={"User-Agent": "popipaper/0.2"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        root = ET.fromstring(response.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entry = root.find("atom:entry", ns)
        if entry is None:
            return None
        paper = _entry_to_paper(entry, normalized)
        if cache_path:
            write_json(cache_path, paper)
        return paper


def _entry_to_paper(entry: ET.Element, arxiv_id: str) -> Paper:
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    title = " ".join((entry.findtext("atom:title", default="", namespaces=ns) or "").split())
    abstract = " ".join((entry.findtext("atom:summary", default="", namespaces=ns) or "").split())
    published = entry.findtext("atom:published", default="", namespaces=ns) or ""
    authors = [
        " ".join((author.findtext("atom:name", default="", namespaces=ns) or "").split())
        for author in entry.findall("atom:author", ns)
    ]
    pdf_url = ""
    for link in entry.findall("atom:link", ns):
        if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
            pdf_url = link.attrib.get("href", "")
            break
    return Paper(
        paper_id=stable_paper_id(arxiv_id=arxiv_id, title=title),
        title=title,
        authors=[author for author in authors if author],
        year=published[:4],
        venue="arXiv",
        abstract=abstract,
        url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=pdf_url or f"https://arxiv.org/pdf/{arxiv_id}",
        arxiv_id=arxiv_id,
        source="arxiv",
        discovered_by="arxiv_id",
        raw={},
    )
