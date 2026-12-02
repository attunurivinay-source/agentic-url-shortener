# Engineering Summary — Brownfield — add 30-day link expiry

Run: `brownfield-404edf92`

## Requirement (normalized)

Add link expiry to the existing URL shortener: links created with a lifetime in days stop redirecting after it passes (HTTP 410 Gone) and the expiry is visible in responses. Default: links never expire.

## Ambiguities & assumptions


## Design

- ShortUrl.expiresAt (nullable = never expires)
- ShortUrlService.resolveExpiry + isExpired check in resolve()
- CreateShortUrlRequest.ttlDays (1-365)

## Decisions

- expiry is opt-in per link; no global default (backwards compatible)
- expired links return 410 Gone, not 404 — the link existed
- no background sweeper in the prototype; expiry is checked on read

## Risks & trade-offs

- clients caching 302s past expiry (mitigated: no-cache headers on redirect)

## Changed files

- shortener/src/main/java/com/schwab/shortener/model/ShortUrl.java
- shortener/src/main/java/com/schwab/shortener/service/ShortUrlService.java
- shortener/src/main/java/com/schwab/shortener/web/GlobalExceptionHandler.java
- shortener/src/main/java/com/schwab/shortener/web/ShortUrlController.java
- shortener/src/main/java/com/schwab/shortener/web/dto/CreateShortUrlRequest.java
- shortener/src/main/java/com/schwab/shortener/web/dto/ShortUrlResponse.java
- shortener/src/test/java/com/schwab/shortener/service/ShortUrlServiceTest.java
- shortener/src/test/java/com/schwab/shortener/web/ShortUrlControllerTest.java

## Validation

- POST /api/shorten accepts ttlDays and returns expiresAt
- GET /{code} on an expired link returns 410 Gone
- Links without ttlDays never expire
- mvn test passes (unit + integration)

## Limitations

- Prototype scope: single-instance H2 store, no auth, no rate limiting.
- Without an LLM API key the agent runs deterministic change plans; with a key it generates the change live (see ARCHITECTURE.md).
