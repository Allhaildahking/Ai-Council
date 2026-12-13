# Durable Council conversation history

The workspace now mirrors completed Council conversations to Neon through the authenticated Next.js session proxy.

- The browser obtains a short-lived JWT from the current Neon Auth session.
- The same-origin sessions route forwards the JWT and server-side gateway key to FastAPI.
- FastAPI applies user authentication and per-user rate limits.
- Neon RLS enforces row ownership; the browser never supplies a trusted owner ID.
- Session updates use optimistic concurrency through the stored `version`.
- A stale update returns HTTP 409 instead of silently overwriting another device's changes.
- Transcript events preserve message type, model name, model ID, round, fallback details, errors and web sources in JSONB metadata.
- Local sessions from older builds remain available on the original device; opening one and completing a turn imports it as a new cloud session.
- Local storage is retained as a device cache. Clearing that cache does not delete cloud sessions; individual cloud sessions are deleted through the owner-scoped API.

Transcript limits remain 100 events and 256 KB per session. The account export endpoint includes full transcripts, with a 5,000-row per-table safety cap.
