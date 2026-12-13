# Provider usage and failover

The provider adapter records OpenAI-compatible usage fields when a provider returns them:

- Prompt tokens
- Completion tokens
- Total tokens (calculated from prompt + completion if the provider omits the total)
- Reasoning tokens, when supplied

Usage is attached to each model response and moderator summary event, stored with the transcript metadata and shown in the chat. The conversation header displays the combined reported total. Providers that omit usage data are shown without a token count; the UI does not invent estimates.

The adapter also records the actual served model and whether a configured fallback was used. A seat-local fallback is attempted only when `COUNCIL_ALLOW_MODEL_FALLBACKS=true` and the operator has explicitly configured fallback model IDs. Automatic provider-side fallback is disabled for OpenRouter requests.

Transport failures, timeouts, 404/410/429/5xx availability errors, malformed responses, empty choices and responses without visible text are treated as availability failures. Authentication and ordinary request errors are not silently rerouted. Rate-limit retries respect bounded `Retry-After` delays; long cooldowns do not trigger an early retry.

Provider API keys remain server-side. Routine CI uses mocked provider responses and does not send billable live completions.
