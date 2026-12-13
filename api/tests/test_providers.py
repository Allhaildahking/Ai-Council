import asyncio

import httpx

from app import providers
from app.providers import _retry_delay, _visible_text


def test_visible_text_accepts_plain_string():
    assert _visible_text("  Council answer  ") == "Council answer"


def test_visible_text_accepts_openai_text_blocks():
    assert _visible_text([
        {"type": "text", "text": "First paragraph"},
        {"type": "text", "text": "Second paragraph"},
    ]) == "First paragraph\nSecond paragraph"


def test_visible_text_ignores_non_text_blocks():
    assert _visible_text([
        {"type": "image_url", "image_url": {"url": "https://example.com/image.png"}},
        {"type": "text", "text": "Visible answer"},
    ]) == "Visible answer"


def test_visible_text_handles_empty_content():
    assert _visible_text(None) == ""


def test_rate_limit_retry_respects_retry_after_header():
    response = httpx.Response(429, headers={"Retry-After": "4"})
    assert _retry_delay(response, 0) == 4.0


def test_rate_limit_retry_does_not_retry_before_long_cooldown():
    response = httpx.Response(429, headers={"Retry-After": "45"})
    assert _retry_delay(response, 0) is None


def test_rate_limit_retry_uses_bounded_backoff_without_header():
    response = httpx.Response(429)
    assert _retry_delay(response, 0) == 2.0
    assert _retry_delay(response, 1) == 4.0


def test_server_error_retry_uses_short_backoff():
    response = httpx.Response(503)
    assert _retry_delay(response, 0) == 1.25
    assert _retry_delay(response, 1) == 2.5


def test_non_retryable_response_returns_no_delay():
    response = httpx.Response(400)
    assert _retry_delay(response, 0) is None


def test_complete_retries_only_the_rate_limited_provider(monkeypatch):
    replies = [
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(200, json={
            "choices": [{"message": {"content": "Recovered answer."}, "finish_reason": "stop"}]
        }),
    ]
    calls = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            calls.append(url)
            return replies.pop(0)

    async def no_wait(_delay):
        return None

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    monkeypatch.setattr(providers.asyncio, "sleep", no_wait)

    result = asyncio.run(providers.complete(
        {
            "id": "limited",
            "name": "Limited provider",
            "base_url": "https://provider.example/v1",
            "api_key": "test-key",
            "model": "test-model",
        },
        [{"role": "user", "content": "Test"}],
        420,
    ))

    assert result == "Recovered answer."
    assert len(calls) == 2

def test_complete_retries_transient_transport_failure(monkeypatch):
    attempts = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            attempts.append(json["model"])
            if len(attempts) == 1:
                raise httpx.ConnectError("temporary network failure")
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Recovered after network retry."}, "finish_reason": "stop"}]
            })

    async def no_wait(_delay):
        return None

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    monkeypatch.setattr(providers.asyncio, "sleep", no_wait)
    result = asyncio.run(providers.complete(
        {"id":"seat-a","name":"Seat A","base_url":"https://provider.example/v1","api_key":"test-key","model":"primary"},
        [{"role":"user","content":"Test"}],
        300,
    ))

    assert result == "Recovered after network retry."
    assert attempts == ["primary", "primary"]


def test_complete_records_token_usage_and_served_model(monkeypatch):
    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Tracked answer."}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 60,
                    "total_tokens": 180,
                    "completion_tokens_details": {"reasoning_tokens": 12},
                },
            })

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    provider = {
        "id": "seat-a", "name": "Seat A", "base_url": "https://provider.example/v1",
        "api_key": "test-key", "model": "primary",
    }
    result = asyncio.run(providers.complete(provider, [{"role": "user", "content": "Test"}], 420))

    assert result == "Tracked answer."
    assert provider["served_model"] == "primary"
    assert provider["used_fallback"] is False
    assert provider["usage"] == {
        "prompt_tokens": 120,
        "completion_tokens": 60,
        "total_tokens": 180,
        "reasoning_tokens": 12,
    }


def test_complete_falls_back_when_provider_returns_no_choices(monkeypatch):
    requested_models = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            requested_models.append(json["model"])
            if json["model"] == "primary":
                return httpx.Response(200, json={"choices": []})
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Fallback after empty response."}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
            })

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    provider = {
        "id": "seat-a", "name": "Seat A", "base_url": "https://provider.example/v1",
        "api_key": "test-key", "model": "primary", "fallback_models": ["backup"],
    }
    result = asyncio.run(providers.complete(provider, [{"role": "user", "content": "Test"}], 420))

    assert result == "Fallback after empty response."
    assert requested_models == ["primary", "backup"]
    assert provider["served_model"] == "backup"
    assert provider["used_fallback"] is True
    assert provider["usage"]["total_tokens"] == 30


def test_provider_base_url_expands_environment_placeholders(monkeypatch):
    monkeypatch.setenv("COUNCIL_PROVIDERS", '[{"id":"cloudflare","name":"Llama via Cloudflare","base_url":"https://api.cloudflare.com/client/v4/accounts/${CLOUDFLARE_ACCOUNT_ID}/ai/v1","api_key_env":"CLOUDFLARE_API_TOKEN","model":"@cf/meta/llama-3.1-8b-instruct"}]')
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account-123")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")

    configured = providers.configured_providers()

    assert len(configured) == 1
    assert configured[0]["base_url"] == "https://api.cloudflare.com/client/v4/accounts/account-123/ai/v1"


def test_provider_with_missing_base_url_placeholder_is_skipped(monkeypatch):
    monkeypatch.delenv("MISSING_ACCOUNT_ID", raising=False)
    monkeypatch.setenv("COUNCIL_PROVIDERS", '[{"id":"cloudflare","base_url":"https://example.com/${MISSING_ACCOUNT_ID}/v1","api_key_env":"TEST_KEY","model":"test"}]')
    monkeypatch.setenv("TEST_KEY", "test-token")

    assert providers.configured_providers() == []




def test_gpt_oss_uses_low_reasoning_effort_and_hides_reasoning(monkeypatch):
    captured = {}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            captured.update(json)
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "A visible answer."}, "finish_reason": "stop"}]
            })

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    result = asyncio.run(providers.complete(
        {
            "id": "gpt",
            "name": "GPT OSS 20B",
            "base_url": "https://api.groq.com/openai/v1",
            "api_key": "test-key",
            "model": "openai/gpt-oss-20b",
        },
        [{"role": "user", "content": "Test"}],
        420,
    ))

    assert result == "A visible answer."
    assert captured["reasoning_effort"] == "low"
    assert captured["include_reasoning"] is False


def test_reasoning_only_length_response_retries_with_larger_budget(monkeypatch):
    payloads = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            payloads.append(dict(json))
            if len(payloads) == 1:
                return httpx.Response(200, json={
                    "choices": [{
                        "message": {"content": "", "reasoning": "internal"},
                        "finish_reason": "length",
                    }],
                    "usage": {
                        "completion_tokens": 420,
                        "completion_tokens_details": {"reasoning_tokens": 420},
                    },
                })
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Recovered visible answer."}, "finish_reason": "stop"}]
            })

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    result = asyncio.run(providers.complete(
        {
            "id": "router",
            "name": "OpenRouter Free Router",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "test-key",
            "model": "openrouter/free",
        },
        [{"role": "user", "content": "Test"}],
        420,
    ))

    assert result == "Recovered visible answer."
    assert len(payloads) == 2
    assert payloads[0]["max_tokens"] == 420
    assert payloads[1]["max_tokens"] == 1260



def test_openrouter_free_router_caps_reasoning_and_disables_provider_fallbacks(monkeypatch):
    captured = {}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            captured.update(json)
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Visible answer."}, "finish_reason": "stop"}]
            })

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    result = asyncio.run(providers.complete(
        {
            "id": "router",
            "name": "OpenRouter Free Router",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key": "test-key",
            "model": "openrouter/free",
        },
        [{"role": "user", "content": "Test"}],
        420,
    ))

    assert result == "Visible answer."
    assert captured["reasoning"] == {"effort": "minimal", "exclude": True}
    assert captured["provider"] == {"allow_fallbacks": False}


def test_configured_provider_keeps_its_seat_local_fallbacks(monkeypatch):
    monkeypatch.setenv(
        "COUNCIL_PROVIDERS",
        '[{"id":"seat-a","name":"Seat A","base_url":"https://provider.example/v1",'
        '"api_key_env":"TEST_KEY","model":"primary","fallback_models":["backup-a","backup-b"]}]',
    )
    monkeypatch.setenv("TEST_KEY", "test-token")
    monkeypatch.setenv("COUNCIL_ALLOW_MODEL_FALLBACKS", "true")
    configured = providers.configured_providers()
    assert configured[0]["fallback_models"] == ["backup-a", "backup-b"]


def test_complete_uses_fallback_after_model_unavailable(monkeypatch):
    requests = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            requests.append(json["model"])
            if json["model"] == "primary":
                return httpx.Response(410, json={"error": "model retired"})
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Backup answer."}, "finish_reason": "stop"}]
            })

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    provider = {
        "id": "seat-a", "name": "Seat A", "base_url": "https://provider.example/v1",
        "api_key": "test-token", "model": "primary", "fallback_models": ["backup"],
    }
    result = asyncio.run(providers.complete(provider, [{"role": "user", "content": "Test"}], 420))
    assert result == "Backup answer."
    assert requests == ["primary", "backup"]
    assert provider["served_model"] == "backup"
    assert provider["used_fallback"] is True


def test_complete_does_not_fallback_on_authentication_error(monkeypatch):
    requests = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            requests.append(json["model"])
            return httpx.Response(401, json={"error": "unauthorized"})

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    provider = {
        "id": "seat-a", "name": "Seat A", "base_url": "https://provider.example/v1",
        "api_key": "bad-token", "model": "primary", "fallback_models": ["backup"],
    }
    try:
        asyncio.run(providers.complete(provider, [{"role": "user", "content": "Test"}], 420))
        assert False, "Expected authentication failure"
    except RuntimeError as exc:
        assert "401" in str(exc)
    assert requests == ["primary"]


def test_configured_fallbacks_can_be_supplied_by_seat_id(monkeypatch):
    monkeypatch.setenv(
        "COUNCIL_PROVIDERS",
        '[{"id":"gemini-seat","name":"Gemini","base_url":"https://provider.example/v1",'
        '"api_key_env":"TEST_KEY","model":"primary"}]',
    )
    monkeypatch.setenv("COUNCIL_FALLBACKS", '{"gemini-seat":["backup-model"]}')
    monkeypatch.setenv("COUNCIL_ALLOW_MODEL_FALLBACKS", "true")
    monkeypatch.setenv("TEST_KEY", "test-token")
    configured = providers.configured_providers()
    assert configured[0]["fallback_models"] == ["backup-model"]


def test_complete_pins_successful_fallback_on_follow_up_request(monkeypatch):
    requests = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            requests.append(json["model"])
            if json["model"] == "primary":
                return httpx.Response(404, json={"error": "model unavailable"})
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Pinned answer."}, "finish_reason": "stop"}]
            })

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    provider = {
        "id": "gemini-seat", "name": "Gemini", "base_url": "https://provider.example/v1",
        "api_key": "test-token", "model": "primary", "fallback_models": ["backup"],
    }
    first = asyncio.run(providers.complete(provider, [{"role": "user", "content": "Hi"}], 600))
    assert first == "Pinned answer."
    assert provider["served_model"] == "backup"

    requests.clear()
    second = asyncio.run(providers.complete(provider, [{"role": "user", "content": "Who is better at coding?"}], 600))
    assert second == "Pinned answer."
    assert requests == ["backup"]
    assert provider["used_fallback"] is True


def test_configured_provider_preserves_explicit_gemma_model_identity(monkeypatch):
    monkeypatch.setenv(
        "COUNCIL_PROVIDERS",
        '[{"id":"gemma-seat","name":"Gemma 4 via OpenRouter","base_url":"https://openrouter.ai/api/v1",'
        '"api_key_env":"TEST_KEY","model":"google/gemma-3-27b-it:free"}]',
    )
    monkeypatch.setenv("TEST_KEY", "test-token")
    configured = providers.configured_providers()
    assert configured[0]["name"] == "Gemma 4 via OpenRouter"
    assert configured[0]["model"] == "google/gemma-3-27b-it:free"


def test_non_openrouter_quota_error_is_not_mislabeled(monkeypatch):
    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, headers, json):
            return httpx.Response(
                429,
                headers={"X-RateLimit-Remaining": "0"},
                json={"error": "quota exhausted"},
            )

    async def no_sleep(_):
        return None

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda timeout: FakeClient())
    monkeypatch.setattr(providers.asyncio, "sleep", no_sleep)
    provider = {
        "id": "seat-a",
        "name": "Seat A",
        "base_url": "https://provider.example/v1",
        "api_key": "test-token",
        "model": "primary",
    }
    try:
        asyncio.run(providers.complete(provider, [{"role": "user", "content": "Test"}], 300))
        assert False, "Expected quota failure"
    except RuntimeError as exc:
        assert "Provider request quota is exhausted" in str(exc)
        assert "OpenRouter" not in str(exc)


def test_configured_model_fallbacks_are_disabled_by_default(monkeypatch):
    monkeypatch.delenv("COUNCIL_ALLOW_MODEL_FALLBACKS", raising=False)
    monkeypatch.setenv(
        "COUNCIL_PROVIDERS",
        '[{"id":"seat-a","name":"Seat A","base_url":"https://provider.example/v1",'
        '"api_key_env":"TEST_KEY","model":"primary","fallback_models":["possibly-paid-backup"]}]',
    )
    monkeypatch.setenv("COUNCIL_FALLBACKS", '{"seat-a":["another-backup"]}')
    monkeypatch.setenv("TEST_KEY", "test-token")

    configured = providers.configured_providers()

    assert configured[0]["fallback_models"] == []
