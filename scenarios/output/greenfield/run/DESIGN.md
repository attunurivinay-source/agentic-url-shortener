# Design

{
  "components": [
    "ShortUrlController (REST)",
    "ShortUrlService (domain logic)",
    "CodeGenerator (Base62, SecureRandom)",
    "ShortUrlRepository + ClickEventRepository (JPA/H2)",
    "GlobalExceptionHandler (404/409/410/400 mapping)"
  ],
  "apis": [
    "POST /api/shorten",
    "GET /{code} -> 302",
    "GET /api/urls",
    "GET /api/health"
  ],
  "data_model": [
    "short_urls(code unique, original_url, created_at, expires_at, click_count)",
    "click_events(short_url_id, clicked_at, user_agent, referrer)"
  ],
  "decisions": [
    "H2 file-backed for a zero-ops prototype; JPA keeps the swap to Postgres trivial",
    "SecureRandom Base62 codes \u2014 unpredictable, collision-checked",
    "SSRF guard: reject localhost/private targets server-side and agent-side"
  ],
  "risks": [
    "code collisions at scale (mitigated: retry + lengthen)",
    "open redirect abuse (mitigated: http(s) + public-host validation)"
  ]
}
