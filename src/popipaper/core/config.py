from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = PROJECT_ROOT / "workspaces"
PROMPT_ROOT = PROJECT_ROOT / "prompts"
LEGACY_PROJECT_ROOT = PROJECT_ROOT.parent / "search-papers"

_ENV_LOADED = False
_ENV_PATH: Path | None = None


@dataclass(frozen=True)
class EnvStatus:
    path: Path | None
    exists: bool


@dataclass(frozen=True)
class Settings:
    semantic_scholar_api_key: str | None
    openalex_api_key: str | None
    llm_api_key: str | None
    llm_base_url: str
    llm_model: str

    @classmethod
    def from_env(cls) -> "Settings":
        ensure_environment_loaded()
        return cls(
            semantic_scholar_api_key=os.getenv("POPIPAPER_S2_API_KEY"),
            openalex_api_key=os.getenv("POPIPAPER_OPENALEX_API_KEY") or os.getenv("OPENALEX_API_KEY"),
            llm_api_key=os.getenv("POPIPAPER_LLM_API_KEY") or os.getenv("OPENAI_API_KEY"),
            llm_base_url=os.getenv("POPIPAPER_LLM_BASE_URL", "https://api.deepseek.com/v1"),
            llm_model=os.getenv("POPIPAPER_LLM_MODEL", "deepseek-chat"),
        )


def load_environment(env_file: str | Path | None = None, *, override: bool = False) -> EnvStatus:
    global _ENV_LOADED, _ENV_PATH

    # `load_dotenv(..., override=False)` means real OS/process environment
    # variables always win over values from any .env file. The candidate list
    # below only decides which .env file is used for missing variables.
    if env_file:
        candidates = [Path(env_file)]
    else:
        explicit = os.getenv("POPIPAPER_ENV_FILE")
        candidates = []
        if explicit:
            candidates.append(Path(explicit))
        candidates.extend(
            [
                PROJECT_ROOT / ".env",
                LEGACY_PROJECT_ROOT / ".env",
            ]
        )

    selected = next((path for path in candidates if path.exists()), None)
    if selected:
        load_dotenv(selected, override=override)
    _ENV_LOADED = True
    _ENV_PATH = selected
    return EnvStatus(path=selected, exists=selected is not None)


def ensure_environment_loaded() -> None:
    if not _ENV_LOADED:
        load_environment()


def environment_status() -> EnvStatus:
    ensure_environment_loaded()
    return EnvStatus(path=_ENV_PATH, exists=_ENV_PATH is not None)


def mask_secret(secret: str | None) -> str:
    if not secret:
        return "(missing)"
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}...{secret[-4:]}"


def sanitize_name(value: str) -> str:
    cleaned = []
    for char in value.strip().lower():
        if char.isalnum():
            cleaned.append(char)
        elif char in {"-", "_", " ", "."}:
            cleaned.append("-")
    slug = "".join(cleaned)
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug.strip("-") or "workspace"
