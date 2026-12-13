import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
import re
from typing import Any

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(75.0, connect=10.0)
MAX_RETRY_AFTER_SECONDS = 30.0


class ProviderUnavailableError(RuntimeError):
    """A provider responded, but did not produce a usable completion."""


def _nonnegative_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if parsed >= 0 else None


def _normalize_usage(value: Any) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    prompt = _nonnegative_int(value.get("prompt_tokens"))
    completion = _nonnegative_int(value.get("completion_tokens"))
    total = _nonnegative_int(value.get("total_tokens"))
    details = value.get("completion_tokens_details")
    reasoning = _nonnegative_int(details.get("reasoning_tokens")) if isinstance(details, dict) else None
    normalized: dict[str, int] = {}
    if prompt is not None:
        normalized["prompt_tokens"] = prompt
    if completion is not None:
        normalized["completion_tokens"] = completion
    if total is not None:
        normalized["total_tokens"] = total
    elif prompt is not None or completion is not None:
        normalized["total_tokens"] = (prompt or 0) + (completion or 0)
    if reasoning is not None:
        normalized["reasoning_tokens"] = reasoning
    return normalized or None


def _retry_delay(response: httpx.Response, attempt: int) -> float | None:
    """Return a bounded delay for retryable responses, or None when retrying is futile."""
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                delay = float(retry_after)
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    delay = (retry_at - datetime.now(timezone.utc)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    delay = 2.0 * (2 ** attempt)
            if delay < 0:
                delay = 0.0
            # Don't retry before a provider's longer cooldown has elapsed.
            if delay > MAX_RETRY_AFTER_SECONDS:
                return None
            return delay
        return min(2.0 * (2 ** attempt), 8.0)
    if response.status_code >= 500:
        return min(1.25 * (2 ** attempt), 5.0)
    return None


def configured_providers() -> list[dict[str, Any]]:
    raw = os.getenv("COUNCIL_PROVIDERS", "[]")
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError:
        return []
    ready = []
    try:
        configured_fallbacks = json.loads(os.getenv("COUNCIL_FALLBACKS", "{}"))
    except json.JSONDecodeError:
        configured_fallbacks = {}
    if not isinstance(configured_fallbacks, dict):
        configured_fallbacks = {}
    # A fallback may have different pricing or quota terms. Keep automatic
    # model switching disabled unless an operator explicitly opts in.
    allow_model_fallbacks = os.getenv("COUNCIL_ALLOW_MODEL_FALLBACKS", "false").strip().lower() == "true"
    if not isinstance(entries, list):
        return ready
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            continue
        key = os.getenv(str(item.get("api_key_env", "")), "")
        base_url = str(item.get("base_url", "")).strip()
        # Expand only explicit ${NAME} placeholders from the API environment.
        # Skip the provider if any required account setting is missing.
        placeholders = re.findall(r"\$\{([A-Z][A-Z0-9_]*)\}", base_url)
        if any(not os.getenv(name) for name in placeholders):
            continue
        base_url = re.sub(
            r"\$\{([A-Z][A-Z0-9_]*)\}",
            lambda match: os.getenv(match.group(1), ""),
            base_url,
        ).rstrip("/")
        model = str(item.get("model", "")).strip()
        name = str(item.get("name", item.get("id", f"Model {index + 1}")))
        if key and base_url and model:
            ready.append({
                "id": str(item.get("id", f"model-{index + 1}")),
                "name": name,
                "base_url": base_url,
                "api_key": key,
                "model": model,
                "fallback_models": [
                    value.strip() for value in (
                        item.get("fallback_models", configured_fallbacks.get(str(item.get("id", f"model-{index + 1}")), []))
                    )
                    if isinstance(value, str) and value.strip() and value.strip() != model
                ] if allow_model_fallbacks and isinstance(item.get("fallback_models", configured_fallbacks.get(str(item.get("id", f"model-{index + 1}")), [])), list) else [],
            })
    return ready


def _visible_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                value = item.get("text")
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
        return "\n".join(parts).strip()
    return ""


async def complete(provider: dict[str, Any], messages: list[dict[str, str]], max_tokens: int) -> str:
    """Complete a council turn, trying seat-local fallback models only on availability failures."""
    original_model = str(provider.get("model", "")).strip()
    provider["usage"] = None
    # Once a seat succeeds on a fallback, pin that exact route for subsequent
    # rounds in this run. Do not retry the known-bad primary on every turn.
    pinned_model = str(provider.get("served_model", "")).strip()
    models = [pinned_model or original_model]
    models.extend(
        model for model in provider.get("fallback_models", [])
        if isinstance(model, str) and model.strip() and model.strip() not in models
    )
    if not models[0]:
        raise RuntimeError("Provider has no configured model")

    last_error: Exception | None = None
    for model_index, model in enumerate(models):
        url = f"{provider['base_url']}/chat/completions"
        is_openrouter = "openrouter.ai" in provider["base_url"]
        request_tokens = max_tokens
        if model == "recursive/flint-v1.1:free":
            request_tokens = max(max_tokens, 6000)

        headers = {
            "Authorization": f"Bearer {provider['api_key']}",
            "Content-Type": "application/json",
        }
        if is_openrouter:
            headers["HTTP-Referer"] = "https://ai-council-web-a46k.onrender.com"
            headers["X-Title"] = "AI Council"

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": request_tokens,
            "temperature": 0.5,
        }
        if is_openrouter:
            payload["provider"] = {"allow_fallbacks": False}
        if model in ("meta/muse-ember-1.1:free", "openrouter/free"):
            payload["reasoning"] = {"effort": "minimal", "exclude": True}
        elif model == "openai/gpt-oss-20b" and not is_openrouter:
            payload["reasoning_effort"] = "low"
            payload["include_reasoning"] = False

        async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT) as client:
            async def send(request_payload: dict[str, Any]) -> httpx.Response:
                response = None
                for attempt in range(3):
                    try:
                        response = await client.post(url, headers=headers, json=request_payload)
                    except (httpx.TimeoutException, httpx.TransportError):
                        if attempt < 2:
                            await asyncio.sleep(min(1.25 * (2 ** attempt), 5.0))
                            continue
                        raise
                    if response.status_code == 429 or response.status_code >= 500:
                        delay = _retry_delay(response, attempt)
                        if delay is not None and attempt < 2:
                            await asyncio.sleep(delay)
                            continue
                    break
                if response is None:
                    raise RuntimeError("Provider returned no HTTP response")
                if response.is_error:
                    if response.status_code == 429:
                        try:
                            error_payload = response.json()
                            error_body = error_payload.get("error") if isinstance(error_payload, dict) else {}
                        except (ValueError, TypeError):
                            error_body = {}
                        if not isinstance(error_body, dict):
                            error_body = {}
                        metadata = error_body.get("metadata") or {}
                        if not isinstance(metadata, dict):
                            metadata = {}
                        remaining = response.headers.get("X-RateLimit-Remaining")
                        reset = response.headers.get("X-RateLimit-Reset")
                        provider_code = metadata.get("provider_code")
                        if remaining == "0":
                            detail = (
                                "OpenRouter request quota is exhausted"
                                if is_openrouter else "Provider request quota is exhausted"
                            )
                            if reset:
                                detail += f" (reset timestamp: {reset})"
                        else:
                            detail = "Provider rate-limited or temporarily out of capacity"
                            if provider_code:
                                detail += f" ({provider_code})"
                            retry_after = response.headers.get("Retry-After")
                            if retry_after:
                                detail += f"; retry after {retry_after}"
                        raise RuntimeError(f"Provider HTTP 429; {detail}")
                    raise RuntimeError(f"Provider HTTP {response.status_code}; provider unavailable")
                return response

            last_error = None
            try:
                response = await send(payload)
                data = response.json()
                if not isinstance(data, dict):
                    raise ProviderUnavailableError("Provider returned malformed completion data")
                choices = data.get("choices") or []
                if not choices:
                    raise ProviderUnavailableError("Provider returned no completion choices")
                choice = choices[0]
                message = choice.get("message") or {}
                content = _visible_text(message.get("content"))

                if not content and choice.get("finish_reason") == "length":
                    retry_payload = dict(payload)
                    retry_payload["max_tokens"] = min(max(request_tokens * 3, 1200), 2400)
                    response = await send(retry_payload)
                    data = response.json()
                    if not isinstance(data, dict):
                        raise ProviderUnavailableError("Provider returned malformed completion data")
                    choices = data.get("choices") or []
                    choice = choices[0] if choices else {}
                    message = choice.get("message") or {}
                    content = _visible_text(message.get("content"))

                if not content:
                    finish_reason = choice.get("finish_reason", "unknown")
                    message_fields = ",".join(sorted(message.keys())) or "none"
                    usage = data.get("usage") or {}
                    completion_tokens = usage.get("completion_tokens", "unknown")
                    reasoning_tokens = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", "unknown")
                    raise ProviderUnavailableError(
                        "Provider returned no user-visible text "
                        f"(finish_reason={finish_reason}, message_fields={message_fields}, "
                        f"completion_tokens={completion_tokens}, reasoning_tokens={reasoning_tokens})"
                    )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                retryable = True
            except ProviderUnavailableError as exc:
                last_error = exc
                retryable = True
            except (ValueError, TypeError, AttributeError) as exc:
                last_error = ProviderUnavailableError("Provider returned malformed completion data")
                retryable = True
            except Exception as exc:
                last_error = exc
                status_match = re.search(r"Provider HTTP (\d{3})", str(exc))
                status = int(status_match.group(1)) if status_match else None
                retryable = status in (404, 410, 429) or (status is not None and status >= 500)

            if last_error is not None:
                if retryable and model_index < len(models) - 1:
                    continue
                raise last_error

        provider["served_model"] = model
        provider["used_fallback"] = model != original_model
        provider["usage"] = _normalize_usage(data.get("usage"))
        return content

    raise last_error or RuntimeError("All configured provider models failed")
