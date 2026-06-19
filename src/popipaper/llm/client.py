from __future__ import annotations

import json
import time
from typing import Any

from openai import OpenAI

from popipaper.core.config import Settings


class LLMClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings.from_env()
        if not self.settings.llm_api_key:
            raise ValueError("Missing LLM API key.")
        self.client = OpenAI(api_key=self.settings.llm_api_key, base_url=self.settings.llm_base_url)

    def chat_json(self, *, system_prompt: str, user_prompt: str, max_retries: int = 3) -> dict[str, Any]:
        for attempt in range(max_retries + 1):
            try:
                response = self.client.chat.completions.create(
                    model=self.settings.llm_model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.0,
                )
                return json.loads(response.choices[0].message.content or "{}")
            except Exception:
                if attempt >= max_retries:
                    raise
                time.sleep(min(20.0, 1.5 * (2**attempt)))
        return {}
