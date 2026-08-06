# Frontend technical notes

Implementation decisions specific to this frontend that don't belong in the
root README (user-facing) or `docs/DECISIONS.md` (project-wide, git-ignored).
This file is referenced from code comments in `lib/api/client.ts`,
`features/auth/api.ts`, and `features/chat/stream.ts` - keep it in sync with
those call sites if the behavior they describe changes.

## Auth & token storage

Access and refresh tokens are both kept in memory/`localStorage`
(`features/auth/store.ts`), not in cookies:

- The API is called with an `Authorization: Bearer <token>` header
  everywhere (`lib/api/client.ts`), never cookies - this is what lets the
  backend run with `allow_origins=["*"]` (see `docs/DECISIONS.md`): a
  wildcard CORS origin combined with `allow_credentials=True` is rejected by
  browsers per the CORS spec, and cookie-based auth would require
  `allow_credentials=True`. Bearer-header auth avoids that constraint
  entirely, at the cost of the app having to manage token storage itself.
- The access token lives only in the Zustand store (`useAuthStore`), not
  storage - it's short-lived (`JWT_ACCESS_TOKEN_EXPIRE_MINUTES`, 30 min by
  default) and re-derived from the refresh token via `restoreSession()` on
  every fresh page load anyway.
- The refresh token is the one persisted, in `localStorage`
  (`REFRESH_TOKEN_KEY` in `features/auth/store.ts`), so a session survives a
  browser restart. **This is a deliberate, accepted tradeoff, not an
  oversight:** `localStorage` is readable by any JavaScript running on the
  page, so a successful XSS attack against this app can exfiltrate the
  refresh token and use it to mint new sessions. The alternative -
  an `httpOnly` cookie, unreadable by JavaScript - closes that specific hole
  but reopens the CORS problem above (would need `allow_credentials=True`
  plus a real origin allowlist, undoing the wildcard-CORS decision) and
  breaks the SSE chat stream, which sends the token in a header via
  `fetch`-based SSE specifically because native `EventSource` can't set
  custom headers at all (see "Streaming chat" below) - a cookie would need
  `EventSource` (or an equivalent credentialed-fetch rework) to be picked up
  automatically instead.
- What actually mitigates the exposure instead, as of the refresh-token
  rotation/revocation work (`docs/DECISIONS.md`): refresh tokens are
  single-use (`POST /auth/refresh` revokes the presented token and issues a
  new one - a stolen token that gets used by its thief invalidates the
  legitimate user's copy on their next refresh, which is detectable and at
  minimum limits the stolen token's usable lifetime), revocable
  (`POST /auth/logout`, called from `logout()` in `features/auth/api.ts`),
  and all of a user's refresh tokens are revoked on password change
  (`POST /auth/change-password`). None of this prevents theft via XSS in the
  first place - only a real XSS-prevention posture (strict CSP, output
  encoding, dependency hygiene) does that - but it bounds how long a stolen
  token stays useful.
- If XSS risk in this app's dependency surface grows enough to justify it,
  revisit the `httpOnly` cookie migration - it's a real option, just not
  taken now given the CORS/SSE cost above relative to the mitigations
  already in place.

## Streaming chat

Chat responses are streamed via `@microsoft/fetch-event-source`
(`features/chat/stream.ts`), not the browser's native `EventSource`.
`EventSource` can't send an `Authorization` header - it only supports
same-origin cookies for auth - and per "Auth & token storage" above, this
app doesn't use cookies for auth. `fetch-event-source` gives fetch's full
request-configuration API (headers, `AbortSignal`) while still parsing the
`text/event-stream` wire format.

The wire format itself (event names, `[DONE]` terminator, citations payload
shape) is documented in the root README's "Chat / RAG" section, not
duplicated here - that's the contract every consumer (this frontend, curl,
a future non-browser client) needs, and it's backend-owned.

`streamMessage()` can't go through the `openapi-fetch` client's 401-refresh
middleware (`lib/api/client.ts`) since it bypasses that client entirely - a
stream opened with an already-expired access token (e.g. a chat tab left
open past the token's TTL) is refreshed and retried once, inline in
`stream.ts`, instead of just failing. See `docs/DECISIONS.md` for why this
duplicate-but-necessary refresh path was added.
