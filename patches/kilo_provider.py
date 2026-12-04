"""Keyless OpenAI-compatible vision provider for hcaptcha-challenger (Kilo free pool)."""

import base64
import json
import mimetypes
import os
import re
from pathlib import Path
from typing import List, Type, TypeVar

import httpx
from loguru import logger
from pydantic import BaseModel

ResponseT = TypeVar("ResponseT", bound=BaseModel)

BASE_URL = os.environ.get("CAPTCHA_LLM_BASE_URL", "https://ai-gateway.kilo.ai/api/v1").rstrip("/")
MODEL = os.environ.get("CAPTCHA_LLM_MODEL") or "nvidia/nemotron-3.5-super-vl:free"
API_KEY = os.environ.get("CAPTCHA_LLM_API_KEY", "")


def _data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _extract_json(text: str) -> dict:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text[text.find("{") : text.rfind("}") + 1]
    return json.loads(candidate)


class KiloProvider:
    def __init__(self, *_, **__):
        self._response: dict | None = None

    async def generate_with_images(
        self,
        *,
        images: List[Path],
        response_schema: Type[ResponseT],
        user_prompt: str | None = None,
        description: str | None = None,
        **kwargs,
    ) -> ResponseT:
        content = [
            {"type": "image_url", "image_url": {"url": _data_url(Path(p))}}
            for p in images
            if p and Path(p).exists()
        ]
        if user_prompt:
            content.append({"type": "text", "text": user_prompt})
        schema = response_schema.model_json_schema()
        messages = []
        if description:
            messages.append({"role": "system", "content": description})
        messages.append({"role": "user", "content": content})
        body = {
            "model": MODEL,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": response_schema.__name__, "schema": schema},
            },
        }
        headers = {"http-referer": "https://kilo.ai/", "x-title": "epic-claimer"}
        if API_KEY:
            headers["authorization"] = f"Bearer {API_KEY}"

        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=180) as client:
            for attempt in range(1, 4):
                try:
                    resp = await client.post(f"{BASE_URL}/chat/completions", json=body, headers=headers)
                    resp.raise_for_status()
                    self._response = resp.json()
                    text = self._response["choices"][0]["message"]["content"] or ""
                    return response_schema(**_extract_json(text))
                except Exception as e:
                    last_error = e
                    logger.warning(f"Captcha LLM request failed ({attempt}/3): {e}")
        raise ValueError(f"Captcha LLM failed after 3 attempts: {last_error}")

    def cache_response(self, path: Path) -> None:
        if not self._response:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self._response, indent=2, ensure_ascii=False), encoding="utf-8")


def install() -> None:
    from hcaptcha_challenger.tools.internal.base import Reasoner

    Reasoner._create_default_provider = lambda self: KiloProvider()
    logger.info(f"hCaptcha solver: {MODEL} via {BASE_URL}")
