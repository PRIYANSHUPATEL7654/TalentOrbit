"""
Shared, resilient Gemini access for every TalentOrbit AI feature.

- One place for timeouts, retries, exponential backoff and rate-limit handling.
- Structured output is always validated against a Pydantic schema before it is
  returned; an invalid response is treated as a (retryable) failure.
- Callers receive either a validated object or a GeminiUnavailableError. They
  never receive partially valid data.
"""

from __future__ import annotations

import logging
import random
import time
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.config import settings


logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)

# HTTP status codes that indicate a temporary condition worth retrying.
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}

# Indirection so tests can disable real waiting.
_sleep = time.sleep


class GeminiUnavailableError(RuntimeError):
    """Raised when Gemini could not produce a valid response after retries."""


class GeminiConfigurationError(GeminiUnavailableError):
    """Raised when Gemini is not configured; retrying cannot help."""


def _status_code(exc: Exception) -> int | None:
    for attribute in ("code", "status_code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def is_retryable(exc: Exception) -> bool:
    """Decide whether a failed Gemini call should be attempted again."""

    if isinstance(exc, GeminiConfigurationError):
        return False

    code = _status_code(exc)
    if code is not None:
        return code in RETRYABLE_STATUS_CODES

    # Malformed/invalid structured output, timeouts and connection problems
    # are usually transient for a generative model.
    return True


def _backoff_seconds(attempt: int, exc: Exception) -> float:
    base = max(0.0, settings.gemini_retry_base_seconds)
    delay = base * (2 ** (attempt - 1))
    if _status_code(exc) == 429:
        # Rate limited: wait noticeably longer before the next attempt.
        delay *= 2
    return min(delay, 60.0) + random.uniform(0, base / 2 if base else 0)


def _call_model(
    model: str,
    prompt: str,
    schema: type[SchemaT],
    temperature: float,
    operation: str,
) -> tuple[SchemaT | None, Exception | None]:
    """Try one model with retries. Returns (result, None) or (None, last_error)."""

    attempts = max(1, settings.gemini_max_attempts)
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            client = genai.Client(
                api_key=settings.gemini_api_key,
                http_options=types.HttpOptions(
                    timeout=int(settings.gemini_timeout_seconds * 1000)
                ),
            )

            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=schema,
                    temperature=temperature,
                ),
            )

            parsed = getattr(response, "parsed", None)

            if isinstance(parsed, schema):
                return parsed, None

            if parsed is not None and isinstance(parsed, dict):
                return schema.model_validate(parsed), None

            text = getattr(response, "text", None)
            if not text:
                raise ValueError("Gemini returned an empty response.")

            return schema.model_validate_json(text), None

        except (ValidationError, ValueError) as exc:
            last_error = exc
            logger.warning(
                "%s: invalid Gemini output from %s on attempt %s/%s",
                operation,
                model,
                attempt,
                attempts,
            )
        except Exception as exc:  # noqa: BLE001 - classified below
            last_error = exc
            logger.warning(
                "%s: %s call failed on attempt %s/%s (%s)",
                operation,
                model,
                attempt,
                attempts,
                type(exc).__name__,
            )
            if not is_retryable(exc):
                break

        if attempt < attempts:
            _sleep(_backoff_seconds(attempt, last_error))

    return None, last_error


def _is_capacity_error(exc: Exception | None) -> bool:
    """Overload, rate limit or timeout: another model may still answer."""
    if exc is None or isinstance(exc, (ValidationError, ValueError)):
        return False
    code = _status_code(exc)
    return code is None or code in RETRYABLE_STATUS_CODES


def generate_structured(
    prompt: str,
    schema: type[SchemaT],
    *,
    temperature: float = 0.1,
    operation: str = "gemini_request",
) -> SchemaT:
    """
    Call Gemini and return a schema-validated object, retrying safely.

    If the configured model stays overloaded or times out after all retries
    and GEMINI_FALLBACK_MODEL is set, the same request is tried once more on
    the fallback model (same provider). Invalid output never triggers fallback.
    """

    if not settings.gemini_api_key:
        raise GeminiConfigurationError("Gemini API key is not configured.")

    models = [settings.gemini_model]
    fallback = (settings.gemini_fallback_model or "").strip()
    if fallback and fallback != settings.gemini_model:
        models.append(fallback)

    last_error: Exception | None = None
    for index, model in enumerate(models):
        if index > 0:
            if not _is_capacity_error(last_error):
                break
            logger.warning("%s: falling back to %s", operation, model)
        result, last_error = _call_model(model, prompt, schema, temperature, operation)
        if result is not None:
            return result

    logger.error("%s: Gemini unavailable (%s)", operation, ", ".join(models))
    raise GeminiUnavailableError(
        f"{operation} failed after {max(1, settings.gemini_max_attempts)} attempt(s)."
    ) from last_error


def isolate_untrusted_text(text: str, tag: str) -> str:
    """
    Wrap untrusted document text so it cannot close its own delimiter.

    Candidate documents may contain instructions aimed at the model; the prompt
    always treats the delimited block as data, and this prevents the document
    from breaking out of that block.
    """

    cleaned = (text or "").replace("\x00", "")
    cleaned = cleaned.replace(f"</{tag}>", f"</ {tag}>").replace(
        f"<{tag}>", f"< {tag}>"
    )
    return f"<{tag}>\n{cleaned}\n</{tag}>"
