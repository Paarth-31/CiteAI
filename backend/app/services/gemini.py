"""Server-side Gemini configuration, fallback, and usage reporting."""
from dataclasses import dataclass
import os
import time
from typing import Any

PRIMARY_MODEL = "gemini-3.8-flash"
FALLBACK_MODEL = "gemini-3.5-flash-lite"
_TRANSIENT_STATUS = {429, 500, 502, 503, 504}
_TRANSIENT_ERRORS = {"ConnectError", "ConnectTimeout", "ReadTimeout", "TimeoutException"}


@dataclass(frozen=True)
class Generation:
    text: str
    model: str
    input_tokens: int | None
    output_tokens: int | None


def configured_models() -> list[str]:
    primary = os.getenv("GEMINI_MODEL", "").strip() or PRIMARY_MODEL
    fallback = os.getenv("GEMINI_FALLBACK_MODEL", FALLBACK_MODEL).strip()
    return list(dict.fromkeys([primary] + ([fallback] if fallback else [])))


def _config(model: str, json_response: bool, schema: dict | None) -> dict:
    config: dict[str, Any] = {"max_output_tokens": 4096}
    if model.startswith("gemini-2.5-"):
        config.update(temperature=0.1, thinking_config={"thinking_budget": 0})
    elif model.startswith(("gemini-3", "gemini-4")):
        config["thinking_config"] = {"thinking_level": "LOW"}
    if json_response or schema:
        config["response_mime_type"] = "application/json"
    if schema:
        config["response_json_schema"] = schema
    return config


def generate(contents, *, json_response: bool = False, schema: dict | None = None,
             model_override: str | None = None) -> Generation:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Gemini is not configured on this server.")
    from google import genai

    client = genai.Client(api_key=key, http_options={"timeout": 30000})
    models = [model_override] if model_override else configured_models()
    last_error: Exception | None = None
    try:
        for index, model in enumerate(models):
            attempts = 2 if index == 0 else 1
            config = _config(model, json_response, schema)
            for attempt in range(attempts):
                try:
                    response = client.models.generate_content(model=model, contents=contents, config=config)
                    if _truncated(response):
                        response = client.models.generate_content(
                            model=model, contents=contents, config={**config, "max_output_tokens": 8192},
                        )
                    if _truncated(response):
                        raise RuntimeError("Gemini exceeded the response budget. Try a narrower question.")
                    if not response.text or not response.text.strip():
                        raise RuntimeError("Gemini returned no text.")
                    usage = getattr(response, "usage_metadata", None)
                    visible_tokens = getattr(usage, "candidates_token_count", None)
                    thought_tokens = getattr(usage, "thoughts_token_count", None)
                    return Generation(
                        response.text.strip(), getattr(response, "model_version", None) or model,
                        getattr(usage, "prompt_token_count", None),
                        (visible_tokens or 0) + (thought_tokens or 0) if usage else None,
                    )
                except Exception as exc:
                    code = getattr(exc, "code", None)
                    transient = code in _TRANSIENT_STATUS or type(exc).__name__ in _TRANSIENT_ERRORS
                    if not transient and code != 404:
                        raise
                    last_error = exc
                    if code == 404 or code == 429:
                        break
                    if attempt < attempts - 1:
                        time.sleep(1)
        if last_error:
            raise last_error
        raise RuntimeError("Gemini did not return a response.")
    finally:
        client.close()


def _truncated(response) -> bool:
    return bool(response.candidates and str(response.candidates[0].finish_reason).endswith("MAX_TOKENS"))
