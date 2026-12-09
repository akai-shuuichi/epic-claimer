"""Route hcaptcha-challenger's google-genai calls to a keyless OpenAI-compatible vision model.

Replaces ``google.genai.Client`` with a shim that translates ``files.upload`` and
``models.generate_content`` into Chat Completions requests (default: Kilo AI free pool).
Works for hcaptcha-challenger versions that call genai directly (0.18.x) and via the
provider layer (0.19+).
"""

import asyncio
import base64
import enum
import json
import mimetypes
import os
import re
import uuid
from pathlib import Path
from types import SimpleNamespace

import httpx
from loguru import logger
from pydantic import BaseModel

BASE_URL = os.environ.get("CAPTCHA_LLM_BASE_URL", "https://ai-gateway.kilo.ai/api/v1").rstrip("/")
MODEL = os.environ.get("CAPTCHA_LLM_MODEL") or "nvidia/nemotron-3.5-super-vl:free"
API_KEY = os.environ.get("CAPTCHA_LLM_API_KEY", "")

_uploads: dict[str, Path] = {}


def _extract_json(text: str) -> dict:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text[text.find("{") : text.rfind("}") + 1]
    return json.loads(candidate)


def _image_part(uri: str, mime: str | None) -> dict:
    path = _uploads.get(uri) or Path(uri.removeprefix("file://"))
    mime = mime or mimetypes.guess_type(path.name)[0] or "image/png"
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def _to_messages(contents, config) -> list[dict]:
    if not isinstance(contents, (list, tuple)):
        contents = [contents]
    content: list[dict] = []
    for item in contents:
        parts = getattr(item, "parts", None)
        if parts is None:
            parts = [item]
        for part in parts:
            if isinstance(part, str):
                content.append({"type": "text", "text": part})
            elif getattr(part, "text", None):
                content.append({"type": "text", "text": part.text})
            elif getattr(part, "file_data", None):
                content.append(_image_part(part.file_data.file_uri, part.file_data.mime_type))
            elif getattr(part, "inline_data", None):
                data = base64.b64encode(part.inline_data.data).decode()
                content.append(
                    {"type": "image_url", "image_url": {"url": f"data:{part.inline_data.mime_type};base64,{data}"}}
                )
    messages = []
    system = getattr(config, "system_instruction", None) if config else None
    if system:
        messages.append({"role": "system", "content": str(system)})
    messages.append({"role": "user", "content": content})
    return messages


class _Response:
    def __init__(self, raw: dict, schema):
        self._raw = raw
        self.text = (raw["choices"][0]["message"].get("content") or "").strip()
        self.parsed = None
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            self.parsed = schema(**_extract_json(self.text))
            payload = self.parsed.model_dump()
            for path in payload.get("paths", []) or []:
                start = path.get("start_point") or path.get("from_point") or path.get("from")
                end = path.get("end_point") or path.get("to_point") or path.get("to")
                if isinstance(start, dict) and isinstance(end, dict):
                    if start.get("x") == end.get("x") and start.get("y") == end.get("y"):
                        raise ValueError("Drag answer has the same start and end point")
            self.text = self.parsed.model_dump_json()
        elif isinstance(schema, type) and issubclass(schema, enum.Enum):
            values = [str(m.value) for m in schema]
            answer = self.text.strip().strip("`\"' .")
            match = next((v for v in values if v == answer), None)
            match = match or next((v for v in sorted(values, key=len, reverse=True) if v in self.text), None)
            if match is None:
                raise ValueError(f"Model answer {self.text!r} is not one of {values}")
            self.text = match
            self.parsed = schema(match)

    def model_dump(self, **_):
        return self._raw


class _AsyncFiles:
    async def upload(self, *, file, **_):
        path = Path(file)
        uri = f"local://{uuid.uuid4().hex}/{path.name}"
        _uploads[uri] = path
        return SimpleNamespace(uri=uri, mime_type=mimetypes.guess_type(path.name)[0] or "image/png", name=uri)


class _AsyncModels:
    async def generate_content(self, *, model=None, contents=None, config=None, **_):
        messages = _to_messages(contents, config)
        schema = getattr(config, "response_schema", None) if config else None
        body: dict = {"model": MODEL, "messages": messages, "temperature": 0}
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            }
        elif isinstance(schema, type) and issubclass(schema, enum.Enum):
            options = ", ".join(str(m.value) for m in schema)
            messages[-1]["content"].append(
                {"type": "text", "text": f"Answer with exactly one of: {options}. Output only that value."}
            )
        headers = {"http-referer": "https://kilo.ai/", "x-title": "weekly-freebie"}
        if API_KEY:
            headers["authorization"] = f"Bearer {API_KEY}"

        last_error: Exception | None = None
        async with httpx.AsyncClient(timeout=180) as client:
            for attempt in range(1, 4):
                try:
                    resp = await client.post(f"{BASE_URL}/chat/completions", json=body, headers=headers)
                    resp.raise_for_status()
                    result = _Response(resp.json(), schema)
                    logger.debug(f"Captcha LLM answer: {result.text}")
                    return result
                except Exception as e:
                    last_error = e
                    logger.warning(f"Captcha LLM request failed ({attempt}/3): {e}")
                    await asyncio.sleep(3)
        raise ValueError(f"Captcha LLM failed after 3 attempts: {last_error}")


class _SyncWrapper:
    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        fn = getattr(self._inner, name)
        return lambda *a, **k: asyncio.run(fn(*a, **k))


class FreeModelClient:
    def __init__(self, *_, **__):
        self.aio = SimpleNamespace(files=_AsyncFiles(), models=_AsyncModels())
        self.files = _SyncWrapper(self.aio.files)
        self.models = _SyncWrapper(self.aio.models)


def install() -> None:
    from google import genai

    genai.Client = FreeModelClient
    logger.info(f"hCaptcha solver: {MODEL} via {BASE_URL}")
