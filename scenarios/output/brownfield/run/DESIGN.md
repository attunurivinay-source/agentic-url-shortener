# Design

{
  "components": [
    "ShortUrl.expiresAt (nullable = never expires)",
    "ShortUrlService.resolveExpiry + isExpired check in resolve()",
    "CreateShortUrlRequest.ttlDays (1-365)"
  ],
  "apis": [
    "POST /api/shorten (ttlDays optional)",
    "GET /{code} -> 302, 410 when expired"
  ],
  "data_model": [
    "short_urls.expires_at (nullable)"
  ],
  "decisions": [
    "expiry is opt-in per link; no global default (backwards compatible)",
    "expired links return 410 Gone, not 404 \u2014 the link existed",
    "no background sweeper in the prototype; expiry is checked on read"
  ],
  "risks": [
    "clients caching 302s past expiry (mitigated: no-cache headers on redirect)"
  ]
}
