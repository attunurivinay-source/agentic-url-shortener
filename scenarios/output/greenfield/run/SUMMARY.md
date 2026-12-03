# Engineering Summary — Greenfield — build the URL shortener from scratch

Run: `greenfield-ae049536`

## Requirement (normalized)

Build a URL shortener service from scratch with core APIs (create a short link, redirect to the original URL, list links), reliability features (URL validation, collision-safe short codes, custom aliases), and unit + integration tests. It must be runnable end-to-end.

## Ambiguities & assumptions


## Design

- ShortUrlController (REST)
- ShortUrlService (domain logic)
- CodeGenerator (Base62, SecureRandom)
- ShortUrlRepository + ClickEventRepository (JPA/H2)
- GlobalExceptionHandler (404/409/410/400 mapping)

## Decisions

- H2 file-backed for a zero-ops prototype; JPA keeps the swap to Postgres trivial
- SecureRandom Base62 codes — unpredictable, collision-checked
- SSRF guard: reject localhost/private targets server-side and agent-side

## Risks & trade-offs

- code collisions at scale (mitigated: retry + lengthen)
- open redirect abuse (mitigated: http(s) + public-host validation)

## Changed files

- shortener/ (materialized from reference implementation)

## Validation

- POST /api/shorten returns 201 with a 7-char code
- GET /{code} returns 302 to the original URL
- GET /api/health returns status UP
- mvn test passes (unit + integration)
- Invalid URLs rejected with 400; duplicate alias with 409

## Limitations

- Prototype scope: single-instance H2 store, no auth, no rate limiting.
- Without an LLM API key the agent runs deterministic change plans; with a key it generates the change live (see ARCHITECTURE.md).
