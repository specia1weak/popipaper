from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

import requests

from popipaper.core.jsonio import write_json
from popipaper.core.models import Paper, ScreeningDecision, normalize_title
from popipaper.core.workspace import Workspace


ZOTERO_BASE_URL = "http://127.0.0.1:23119"
ZOTERO_API_VERSION = "3"
KNOWN_PDF_BY_TITLE = {
    normalize_title("CAN: Revisiting Feature Co-Action for Click-Through Rate Prediction"): "https://arxiv.org/pdf/2011.05625",
}


class ZoteroError(RuntimeError):
    pass


@dataclass(frozen=True)
class ZoteroStatus:
    connector_running: bool
    local_api_enabled: bool
    zotero_version: str | None
    connector_api_version: str | None
    total_items: int | None


class ZoteroLocalClient:
    def __init__(self, base_url: str = ZOTERO_BASE_URL, *, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.timeout = timeout

    def status(self) -> ZoteroStatus:
        connector_running = False
        local_api_enabled = False
        zotero_version = None
        connector_api_version = None
        total_items = None
        try:
            response = self.session.get(f"{self.base_url}/connector/ping", timeout=self.timeout)
            connector_running = response.ok
            zotero_version = response.headers.get("X-Zotero-Version")
            connector_api_version = response.headers.get("X-Zotero-Connector-API-Version")
        except requests.RequestException:
            pass
        if connector_running:
            try:
                response = self.session.get(
                    f"{self.base_url}/api/users/0/items",
                    params={"limit": "1", "format": "json"},
                    headers={"Zotero-API-Version": ZOTERO_API_VERSION},
                    timeout=self.timeout,
                )
                local_api_enabled = response.ok
                total_header = response.headers.get("Total-Results")
                total_items = int(total_header) if total_header and total_header.isdigit() else None
            except requests.RequestException:
                local_api_enabled = False
        return ZoteroStatus(
            connector_running=connector_running,
            local_api_enabled=local_api_enabled,
            zotero_version=zotero_version,
            connector_api_version=connector_api_version,
            total_items=total_items,
        )

    def find_exact_title(self, title: str) -> dict[str, Any] | None:
        response = self.session.get(
            f"{self.base_url}/api/users/0/items",
            params={
                "q": title,
                "qmode": "titleCreatorYear",
                "format": "json",
                "limit": "25",
                "sort": "dateAdded",
                "direction": "desc",
                "itemType": "-attachment",
            },
            headers={"Zotero-API-Version": ZOTERO_API_VERSION},
            timeout=self.timeout,
        )
        response.raise_for_status()
        target = normalize_title(title)
        for item in response.json():
            data = item.get("data", {})
            if data.get("itemType") == "attachment":
                continue
            if normalize_title(str(data.get("title") or "")) == target:
                return item
        return None

    def get_children(self, item_key: str) -> list[dict[str, Any]]:
        response = self.session.get(
            f"{self.base_url}/api/users/0/items/{item_key}/children",
            params={"format": "json"},
            headers={"Zotero-API-Version": ZOTERO_API_VERSION},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def get_item(self, item_key: str) -> dict[str, Any]:
        response = self.session.get(
            f"{self.base_url}/api/users/0/items/{item_key}",
            params={"format": "json"},
            headers={"Zotero-API-Version": ZOTERO_API_VERSION},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def get_pdf_children(self, item_key: str) -> list[dict[str, Any]]:
        return [
            child
            for child in self.get_children(item_key)
            if child.get("data", {}).get("itemType") == "attachment"
            and child.get("data", {}).get("contentType") == "application/pdf"
        ]

    def get_attachment_file_path(self, attachment_key: str) -> Path | None:
        item = self.get_item(attachment_key)
        enclosure = item.get("links", {}).get("enclosure", {})
        href = str(enclosure.get("href") or "")
        if href.startswith("file:///"):
            parsed = urlparse(href)
            path_value = unquote(parsed.path)
            if path_value.startswith("/") and len(path_value) > 3 and path_value[2] == ":":
                path_value = path_value[1:]
            return Path(path_value)

        filename = str(item.get("data", {}).get("filename") or "")
        if filename:
            candidate = Path.home() / "Zotero" / "storage" / attachment_key / filename
            if candidate.exists():
                return candidate
        return None

    def save_items(self, items: list[dict[str, Any]], *, uri: str = "") -> str:
        session_id = f"popipaper-{uuid.uuid4()}"
        payload = {
            "sessionID": session_id,
            "items": items,
            "uri": uri or (items[0].get("url") if items else ""),
        }
        response = self.session.post(
            f"{self.base_url}/connector/saveItems",
            headers={
                "Content-Type": "application/json",
                "Zotero-Connector-API-Version": ZOTERO_API_VERSION,
            },
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            timeout=60,
        )
        if response.status_code != 201:
            raise ZoteroError(f"Zotero saveItems failed: HTTP {response.status_code} {response.text}")
        return session_id

    def save_attachment_from_url(
        self,
        *,
        session_id: str,
        connector_item_id: str,
        pdf_url: str,
        title: str = "Full Text PDF",
        max_retries: int = 4,
    ) -> int:
        pdf_response = self._download_pdf(pdf_url, max_retries=max_retries)
        content = pdf_response.content
        if not content:
            raise ZoteroError(f"PDF download returned an empty body: {pdf_url}")
        metadata = {
            "sessionID": session_id,
            "parentItemID": connector_item_id,
            "title": title,
            "url": pdf_url,
        }
        response = self.session.post(
            f"{self.base_url}/connector/saveAttachment",
            params={"sessionID": session_id},
            headers={
                "Content-Type": pdf_response.headers.get("content-type", "application/pdf"),
                "Content-Length": str(len(content)),
                "X-Metadata": json.dumps(metadata, ensure_ascii=False),
                "Zotero-Connector-API-Version": ZOTERO_API_VERSION,
            },
            data=content,
            timeout=120,
        )
        if response.status_code not in (200, 201):
            raise ZoteroError(f"Zotero saveAttachment failed: HTTP {response.status_code} {response.text}")
        return len(content)

    def _download_pdf(self, pdf_url: str, *, max_retries: int) -> requests.Response:
        retry_statuses = {429, 500, 502, 503, 504}
        last_response: requests.Response | None = None
        for attempt in range(max_retries + 1):
            response = self.session.get(
                pdf_url,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=90,
                allow_redirects=True,
            )
            if response.status_code not in retry_statuses:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if "pdf" not in content_type and not response.content.startswith(b"%PDF"):
                    raise ZoteroError(f"URL did not return a PDF. content-type={content_type} url={pdf_url}")
                return response
            last_response = response
            if attempt < max_retries:
                time.sleep(min(60.0, 3.0 * (attempt + 1)))
        status_code = last_response.status_code if last_response is not None else "unknown"
        raise ZoteroError(f"PDF download failed after retries: HTTP {status_code} {pdf_url}")


def sync_workspace_to_zotero(
    workspace: Workspace,
    *,
    min_score: int = 3,
    limit: int | None = None,
    force: bool = False,
    attach_pdf: bool = True,
    reimport_missing_pdf: bool = False,
) -> dict[str, Any]:
    client = ZoteroLocalClient()
    status = client.status()
    decisions = workspace.load_screenings()
    papers = workspace.load_papers()
    selected: list[tuple[Paper, ScreeningDecision]] = []
    for paper_id, decision in decisions.items():
        paper = papers.get(paper_id)
        if paper and decision.score >= min_score:
            selected.append((paper, decision))
    selected = sorted(selected, key=lambda item: (-item[1].score, item[0].title))
    if limit:
        selected = selected[:limit]

    result: dict[str, Any] = {
        "status": asdict(status),
        "requested_count": len(selected),
        "attach_pdf": attach_pdf,
        "reimport_missing_pdf": reimport_missing_pdf,
        "imported": [],
        "imported_with_pdf": [],
        "reimported_with_pdf": [],
        "skipped_existing": [],
        "skipped_existing_with_pdf": [],
        "skipped_existing_without_pdf": [],
        "pdf_unavailable": [],
        "pdf_failed": [],
        "failed": [],
    }
    if not status.connector_running:
        result["sync_status"] = "unavailable"
        result["message"] = "Zotero connector is not reachable. Use RIS/BibTeX export instead."
        write_json(workspace.zotero_dir / "zotero_sync_results.json", result)
        return result
    if not status.local_api_enabled and not force:
        result["sync_status"] = "blocked"
        result["message"] = "Zotero Local API is not enabled; duplicate check cannot run. Re-run with force if duplicates are acceptable."
        write_json(workspace.zotero_dir / "zotero_sync_results.json", result)
        return result

    for paper, decision in selected:
        try:
            pdf_url = resolve_pdf_url(paper)
            existing = client.find_exact_title(paper.title)
            if existing and not force:
                item_key = str(existing.get("key") or "")
                pdf_children = client.get_pdf_children(item_key) if item_key else []
                existing_row = {
                    "paper_id": paper.paper_id,
                    "title": paper.title,
                    "item_key": item_key,
                    "pdf_child_count": len(pdf_children),
                    "pdf_url": pdf_url,
                }
                if pdf_children:
                    result["skipped_existing"].append(existing_row)
                    result["skipped_existing_with_pdf"].append(existing_row)
                    continue
                if attach_pdf and pdf_url and reimport_missing_pdf:
                    imported = _save_item_with_optional_pdf(
                        client,
                        workspace,
                        paper,
                        decision,
                        attach_pdf=True,
                        pdf_url=pdf_url,
                    )
                    result["reimported_with_pdf"].append({**existing_row, **imported})
                    time.sleep(0.5)
                    continue
                result["skipped_existing"].append(existing_row)
                result["skipped_existing_without_pdf"].append(existing_row)
                if attach_pdf and not pdf_url:
                    result["pdf_unavailable"].append({"paper_id": paper.paper_id, "title": paper.title})
                continue

            imported = _save_item_with_optional_pdf(
                client,
                workspace,
                paper,
                decision,
                attach_pdf=attach_pdf,
                pdf_url=pdf_url,
            )
            result["imported"].append({"paper_id": paper.paper_id, "title": paper.title, **imported})
            if imported.get("pdf_bytes"):
                result["imported_with_pdf"].append({"paper_id": paper.paper_id, "title": paper.title, **imported})
            elif attach_pdf and not pdf_url:
                result["pdf_unavailable"].append({"paper_id": paper.paper_id, "title": paper.title})
            time.sleep(0.5)
        except ZoteroError as exc:
            if "PDF" in str(exc) or "saveAttachment" in str(exc):
                result["pdf_failed"].append({"paper_id": paper.paper_id, "title": paper.title, "error": str(exc)})
            else:
                result["failed"].append({"paper_id": paper.paper_id, "title": paper.title, "error": str(exc)})
        except Exception as exc:
            result["failed"].append({"paper_id": paper.paper_id, "title": paper.title, "error": str(exc)})
    result["sync_status"] = "completed"
    write_json(workspace.zotero_dir / "zotero_sync_results.json", result)
    workspace.log(
        "Zotero sync attempted: "
        f"imported={len(result['imported'])}, imported_with_pdf={len(result['imported_with_pdf'])}, "
        f"reimported_with_pdf={len(result['reimported_with_pdf'])}, skipped={len(result['skipped_existing'])}, "
        f"pdf_failed={len(result['pdf_failed'])}, failed={len(result['failed'])}"
    )
    return result


def _save_item_with_optional_pdf(
    client: ZoteroLocalClient,
    workspace: Workspace,
    paper: Paper,
    decision: ScreeningDecision,
    *,
    attach_pdf: bool,
    pdf_url: str,
) -> dict[str, Any]:
    connector_item_id = f"item-{uuid.uuid4()}"
    item = build_zotero_item(workspace, paper, decision, connector_item_id=connector_item_id)
    session_id = client.save_items([item], uri=paper.url)
    result: dict[str, Any] = {
        "session_id": session_id,
        "connector_item_id": connector_item_id,
        "pdf_url": pdf_url,
        "pdf_bytes": 0,
    }
    if attach_pdf and pdf_url:
        result["pdf_bytes"] = client.save_attachment_from_url(
            session_id=session_id,
            connector_item_id=connector_item_id,
            pdf_url=pdf_url,
        )
    return result


def resolve_pdf_url(paper: Paper) -> str:
    if paper.pdf_url:
        return paper.pdf_url
    known_pdf = KNOWN_PDF_BY_TITLE.get(normalize_title(paper.title))
    if known_pdf:
        return known_pdf
    if paper.arxiv_id:
        return f"https://arxiv.org/pdf/{quote(paper.arxiv_id, safe='/')}"
    doi = paper.doi.lower().removeprefix("https://doi.org/")
    if doi.startswith("10.48550/arxiv."):
        return f"https://arxiv.org/pdf/{quote(doi.split('arxiv.', 1)[1], safe='/')}"
    return ""


def build_zotero_item(
    workspace: Workspace,
    paper: Paper,
    decision: ScreeningDecision,
    *,
    connector_item_id: str | None = None,
) -> dict[str, Any]:
    return {
        "id": connector_item_id or f"item-{uuid.uuid4()}",
        "itemType": "conferencePaper",
        "title": paper.title,
        "creators": [
            {
                "firstName": " ".join(author.split()[:-1]),
                "lastName": author.split()[-1] if author.split() else author,
                "creatorType": "author",
            }
            for author in paper.authors
        ],
        "date": paper.year,
        "proceedingsTitle": paper.venue,
        "url": paper.url,
        "DOI": paper.doi,
        "abstractNote": paper.abstract,
        "tags": [
            {"tag": f"popipaper:{workspace.name}", "type": 1},
            {"tag": f"popipaper-score:{decision.score}", "type": 1},
            {"tag": decision.category, "type": 1},
        ],
        "extra": "\n".join(
            part
            for part in [
                f"PopiPaper paper_id: {paper.paper_id}",
                f"Semantic Scholar ID: {paper.s2_id}",
                f"arXiv ID: {paper.arxiv_id}",
                f"Screening label: {decision.label}",
                f"Screening reason: {decision.reason}",
            ]
            if not part.endswith(": ")
        ),
    }
