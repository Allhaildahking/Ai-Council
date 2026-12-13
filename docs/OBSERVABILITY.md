# Request observability

The API emits structured JSON request records to standard application logs.

Each record contains:

- A validated or server-generated request ID
- HTTP method and FastAPI route template
- Response status
- Application duration in milliseconds
- Exception class for unhandled failures (without exception message or request body)

The API also returns `X-Request-ID` and `Server-Timing` headers. The web origin exposes these headers to same-origin browser tooling and cross-origin clients allowed by CORS.

Request bodies, query strings, bearer tokens, API keys, client IP addresses and user IDs are deliberately excluded from logs. A caller-supplied request ID is accepted only when it is short ASCII alphanumeric text plus `.`, `_` or `-`; otherwise a random server ID is generated.

This provides correlation and latency visibility in Render logs without adding a paid monitoring dependency. External error tracking and alert routing remain future operational work.
