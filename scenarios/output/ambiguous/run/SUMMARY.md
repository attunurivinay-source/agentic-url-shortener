# Engineering Summary — Ambiguous — 'make links better'

Run: `ambiguous-eb6e2c4a`

## Requirement (normalized)

Add click analytics to the URL shortener: every redirect records a click event (timestamp, user agent, referrer — no IP address) and GET /api/analytics/{code} returns total clicks plus the 10 most recent clicks.

## Ambiguities & assumptions

- vague term 'better' — no measurable acceptance criterion
- requirement is very short — scope and acceptance criteria missing
- Assumed: Assumed 'better' means observable: owners want click analytics (counts + recent clicks).
- Assumed: Assumed per-click detail (timestamp, user agent, referrer) is acceptable; no IP addresses are stored.
- Assumed: Assumed no change to redirect latency budget; analytics recording must not slow redirects.

## Design

- ClickEvent entity + ClickEventRepository
- ShortUrlService.analytics() + click recording in resolve()
- GET /api/analytics/{code}

## Decisions

- no IP addresses stored — privacy by design
- click count denormalized on ShortUrl for cheap reads; events are the source of truth
- analytics reads are eventually consistent with the redirect path

## Risks & trade-offs

- write amplification on hot links (mitigated: single-row counter + batched events in future)

## Changed files

- shortener/src/main/java/com/schwab/shortener/model/ClickEvent.java
- shortener/src/main/java/com/schwab/shortener/repository/ClickEventRepository.java
- shortener/src/main/java/com/schwab/shortener/service/ShortUrlService.java
- shortener/src/main/java/com/schwab/shortener/web/ShortUrlController.java
- shortener/src/main/java/com/schwab/shortener/web/dto/AnalyticsResponse.java
- shortener/src/main/java/com/schwab/shortener/web/dto/ClickDto.java
- shortener/src/test/java/com/schwab/shortener/service/ShortUrlServiceTest.java
- shortener/src/test/java/com/schwab/shortener/web/ShortUrlControllerTest.java

## Validation

- Redirecting a link increments its click count
- GET /api/analytics/{code} returns totalClicks and recentClicks
- No IP addresses are stored in click events
- mvn test passes (unit + integration)

## Limitations

- Prototype scope: single-instance H2 store, no auth, no rate limiting.
- Without an LLM API key the agent runs deterministic change plans; with a key it generates the change live (see ARCHITECTURE.md).
