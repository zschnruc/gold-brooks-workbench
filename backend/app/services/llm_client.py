from __future__ import annotations

import json
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from ..config import Settings


class LLMNotConfiguredError(RuntimeError):
    pass


class LLMError(RuntimeError):
    def __init__(self, message: str, code: str = "LLM_ERROR"):
        super().__init__(message)
        self.message = message
        self.code = code


class LLMReview(BaseModel):
    decision: str = Field(pattern=r"^(accept|reject)$")
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=1, max_length=600)
    invalidation: str = Field(min_length=1, max_length=300)
    risk_flags: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("decision", mode="before")
    @classmethod
    def _lower_decision(cls, v: Any) -> Any:
        return str(v).strip().lower() if v is not None else v

    @field_validator("confidence", mode="before")
    @classmethod
    def _clamp_confidence(cls, v: Any) -> Any:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return v
        return max(0.0, min(1.0, f))


def _extract_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    raise LLMError("大模型输出不是合法 JSON 对象", "LLM_INVALID_JSON")


def _endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return base + "/chat/completions"
    return base + "/v1/chat/completions"


def call_llm_json(system_prompt: str, user_prompt: str, settings: Settings) -> tuple[dict[str, Any], str]:
    if not settings.llm_configured:
        raise LLMNotConfiguredError("未配置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")
    url = _endpoint(settings.llm_base_url)
    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": settings.llm_temperature,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    last_error = ""
    for attempt in range(2):
        try:
            with httpx.Client(timeout=settings.llm_timeout, headers=headers) as client:
                resp = client.post(url, json=payload)
            if resp.status_code >= 400:
                body = resp.text[:300].replace("\n", " ")
                last_error = f"HTTP {resp.status_code}: {body}"
                if resp.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                    time.sleep(1.2)
                    continue
                raise LLMError(f"大模型接口返回错误：{last_error}", "LLM_HTTP_ERROR")
            body = resp.json()
            choices = body.get("choices") or []
            if not choices:
                raise LLMError("大模型响应缺少 choices", "LLM_EMPTY_RESPONSE")
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, list):
                content = "".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
            if not content or not str(content).strip():
                raise LLMError("大模型响应内容为空", "LLM_EMPTY_RESPONSE")
            obj = _extract_json(str(content))
            model = str(body.get("model") or settings.llm_model)
            return obj, model
        except LLMNotConfiguredError:
            raise
        except LLMError as exc:
            last_error = exc.message
            if attempt == 0 and exc.code in {"LLM_INVALID_JSON", "LLM_EMPTY_RESPONSE"}:
                time.sleep(0.5)
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            if attempt == 0:
                time.sleep(0.8)
                continue
    raise LLMError(f"大模型调用失败：{last_error}", "LLM_REQUEST_FAILED")


def validate_llm_review(obj: dict[str, Any]) -> LLMReview:
    try:
        review = LLMReview.model_validate(obj)
    except ValidationError as exc:
        raise LLMError(f"大模型输出字段校验失败：{str(exc)[:240]}", "LLM_SCHEMA_ERROR") from exc
    review.rationale = review.rationale.strip()[:300]
    review.invalidation = review.invalidation.strip()[:160]
    review.risk_flags = [str(x).strip()[:80] for x in review.risk_flags if str(x).strip()][:3]
    return review
