# Design

{
  "components": [
    "ClickEvent entity + ClickEventRepository",
    "ShortUrlService.analytics() + click recording in resolve()",
    "GET /api/analytics/{code}"
  ],
  "apis": [
    "GET /api/analytics/{code} -> totalClicks + recentClicks (top 10)"
  ],
  "data_model": [
    "click_events(short_url_id, clicked_at, user_agent, referrer)"
  ],
  "decisions": [
    "no IP addresses stored \u2014 privacy by design",
    "click count denormalized on ShortUrl for cheap reads; events are the source of truth",
    "analytics reads are eventually consistent with the redirect path"
  ],
  "risks": [
    "write amplification on hot links (mitigated: single-row counter + batched events in future)"
  ]
}
