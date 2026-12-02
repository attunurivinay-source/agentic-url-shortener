"""Scenario definitions — the three demos the assignment requires.

Each scenario carries: the raw requirement, the task dependency graph
(with sequential AND parallel branches), the change plan the Implement
stage executes, the acceptance criteria the Test stage enforces, and — for
the ambiguous scenario — the clarifying questions and recorded assumptions.

Change-plan kinds:
  * ``materialize`` — copy the reference implementation into the work dir
    (greenfield). In LLM mode the agent generates the code instead; without
    an LLM key the reference implementation is the deterministic change
    plan (stated plainly in ARCHITECTURE.md — a documented limitation).
  * ``patch`` — apply a stored unified diff with ``git apply`` (brownfield,
    ambiguous). In LLM mode the agent generates the patch from the design
    and the stored patch is the fallback.
"""

SCENARIOS = {
    "greenfield": {
        "title": "Greenfield — build the URL shortener from scratch",
        "port": 8081,
        "base_ref": "base-greenfield",
        "verify_ref": "greenfield-output",
        "requirement": (
            "Build a URL shortener service from scratch with core APIs "
            "(create a short link, redirect to the original URL, list links), "
            "reliability features (URL validation, collision-safe short codes, "
            "custom aliases), and unit + integration tests. It must be runnable "
            "end-to-end."
        ),
        "tasks": [
            {"id": "req-analysis", "title": "Analyse requirement, list ambiguities",
             "stage": "requirement", "depends_on": [], "status": "pending"},
            {"id": "design-api", "title": "Design API + data model + decisions",
             "stage": "design", "depends_on": ["req-analysis"], "status": "pending"},
            {"id": "implement-service", "title": "Implement Spring Boot service",
             "stage": "implement", "depends_on": ["design-api"], "status": "pending"},
            {"id": "implement-tests", "title": "Implement unit + integration tests",
             "stage": "implement", "depends_on": ["implement-service"], "status": "pending"},
            {"id": "verify-build", "title": "Build + test suite green (parallel: unit + live smoke)",
             "stage": "test", "depends_on": ["implement-tests"], "status": "pending"},
            {"id": "write-docs", "title": "Setup instructions + architecture notes",
             "stage": "document", "depends_on": ["implement-service"], "status": "pending"},
            {"id": "release-check", "title": "Release-readiness checklist",
             "stage": "release", "depends_on": ["verify-build", "write-docs"], "status": "pending"},
        ],
        "change_plan": {"kind": "materialize", "source_ref": "greenfield-output"},
        "acceptance": [
            "POST /api/shorten returns 201 with a 7-char code",
            "GET /{code} returns 302 to the original URL",
            "GET /api/health returns status UP",
            "mvn test passes (unit + integration)",
            "Invalid URLs rejected with 400; duplicate alias with 409",
        ],
    },
    "brownfield": {
        "title": "Brownfield — add 30-day link expiry",
        "port": 8082,
        "base_ref": "base-brownfield",
        "verify_ref": "brownfield-output",
        "requirement": (
            "Add link expiry to the existing URL shortener: links created with "
            "a lifetime in days stop redirecting after it passes (HTTP 410 Gone) "
            "and the expiry is visible in responses. Default: links never expire."
        ),
        "tasks": [
            {"id": "impact-analysis", "title": "Identify impacted modules/APIs/data flows",
             "stage": "requirement", "depends_on": [], "status": "pending"},
            {"id": "design-expiry", "title": "Design expiry semantics (410, ttlDays, defaults)",
             "stage": "design", "depends_on": ["impact-analysis"], "status": "pending"},
            {"id": "implement-expiry", "title": "Apply expiry change to service + API + tests",
             "stage": "implement", "depends_on": ["design-expiry"], "status": "pending"},
            {"id": "verify-expiry", "title": "Tests green + live 410 check via MCP tools",
             "stage": "test", "depends_on": ["implement-expiry"], "status": "pending"},
            {"id": "write-docs", "title": "Document expiry behaviour + trade-offs",
             "stage": "document", "depends_on": ["implement-expiry"], "status": "pending"},
            {"id": "release-check", "title": "Release-readiness checklist",
             "stage": "release", "depends_on": ["verify-expiry", "write-docs"], "status": "pending"},
        ],
        "change_plan": {"kind": "patch",
                        "patch": "scenarios/fixtures/brownfield-expiry.patch"},
        "acceptance": [
            "POST /api/shorten accepts ttlDays and returns expiresAt",
            "GET /{code} on an expired link returns 410 Gone",
            "Links without ttlDays never expire",
            "mvn test passes (unit + integration)",
        ],
    },
    "ambiguous": {
        "title": "Ambiguous — 'make links better'",
        "port": 8083,
        "base_ref": "base-ambiguous",
        "verify_ref": "final",
        "requirement": "Make links better.",
        "tasks": [
            {"id": "clarify", "title": "Ask clarifying questions, record assumptions",
             "stage": "requirement", "depends_on": [], "status": "pending"},
            {"id": "normalize", "title": "Normalize into an engineering problem",
             "stage": "requirement", "depends_on": ["clarify"], "status": "pending"},
            {"id": "design-analytics", "title": "Design click analytics (events, counts, API)",
             "stage": "design", "depends_on": ["normalize"], "status": "pending"},
            {"id": "implement-analytics", "title": "Apply analytics change to service + API + tests",
             "stage": "implement", "depends_on": ["design-analytics"], "status": "pending"},
            {"id": "verify-analytics", "title": "Tests green + live analytics check via MCP tools",
             "stage": "test", "depends_on": ["implement-analytics"], "status": "pending"},
            {"id": "write-docs", "title": "Document analytics behaviour + assumptions",
             "stage": "document", "depends_on": ["implement-analytics"], "status": "pending"},
            {"id": "release-check", "title": "Release-readiness checklist",
             "stage": "release", "depends_on": ["verify-analytics", "write-docs"], "status": "pending"},
        ],
        "change_plan": {"kind": "patch",
                        "patch": "scenarios/fixtures/ambiguous-analytics.patch"},
        "clarifying_questions": [
            "Better in what sense — more features, faster redirects, or more insight into usage?",
            "Should link owners see how often a link is clicked?",
            "Is per-click detail (time, user agent, referrer) acceptable to store?",
        ],
        # Assumptions recorded when the requester does not answer (demo mode).
        "assumptions": [
            "Assumed 'better' means observable: owners want click analytics (counts + recent clicks).",
            "Assumed per-click detail (timestamp, user agent, referrer) is acceptable; no IP addresses are stored.",
            "Assumed no change to redirect latency budget; analytics recording must not slow redirects.",
        ],
        "normalized_requirement": (
            "Add click analytics to the URL shortener: every redirect records a "
            "click event (timestamp, user agent, referrer — no IP address) and "
            "GET /api/analytics/{code} returns total clicks plus the 10 most "
            "recent clicks."
        ),
        "acceptance": [
            "Redirecting a link increments its click count",
            "GET /api/analytics/{code} returns totalClicks and recentClicks",
            "No IP addresses are stored in click events",
            "mvn test passes (unit + integration)",
        ],
    },
}
