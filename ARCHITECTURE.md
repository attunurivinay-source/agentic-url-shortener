# Architecture overview

## 1. What the system is

Two products in one repo, matching the assignment's two asks:

1. **URL shortener service** — the product the agent builds. A Spring Boot
   service that creates short links, redirects them, and reports analytics.
2. **Agentic SDLC orchestration layer** — the system that builds the
   product. A LangGraph state machine that takes a requirement and runs the
   full lifecycle (understand → design → implement → test → document →
   release), with a human approving the high-impact steps.

The shortener is the vehicle; the orchestration is the graded piece.

## 2. Components

```
                    ┌──────────────────────────────────────┐
  Human (Vinay) ───▶│ approval checkpoints · final quality  │  (dashed: approve/reject)
                    └──────────────┬───────────────────────┘
                                   │ interrupt()
                    ┌──────────────▼───────────────────────┐
                    │ Agentic Orchestration — LangGraph     │
                    │  Requirement → Design → Implement     │
                    │  → Test → Document → Release          │
                    │  shared state: context · decisions ·  │
                    │  audit trail · metrics                │
                    │  gates · retries · rollback · re-plan │
                    └──────────────┬───────────────────────┘
                                   │ MCP (stdio)
                    ┌──────────────▼───────────────────────┐
                    │ MCP Server (FastMCP) — tools:         │
                    │  create_short_url · resolve_url ·     │
                    │  get_analytics · health_check ·       │
                    │  run_tests                            │
                    └──────────────┬───────────────────────┘
                                   │ REST
                    ┌──────────────▼───────────────────────┐
                    │ URL Shortener — Spring Boot 3.2 /     │
                    │ Java 17 · JPA/H2 · REST API           │
                    │  POST /api/shorten · GET /{code}      │
                    │  GET /api/analytics/{code}            │
                    └──────────────────────────────────────┘
```

### Shortener service (`shortener/`)

- **Controller** — thin HTTP layer: `POST /api/shorten`, `GET /{code}`
  (302, 404 unknown, 410 expired), `GET /api/analytics/{code}`,
  `GET /api/urls`, `GET /api/health`.
- **Service** — domain logic: URL validation (http(s), public host only —
  SSRF guard), custom-alias rules (3–32 chars, unique → 409),
  collision-safe code generation (`SecureRandom` Base62, 7 chars, retry then
  lengthen), expiry (`ttlDays` 1–365 → `expiresAt`; read-time check),
  click recording.
- **Persistence** — JPA/H2 file-backed (`./data/shortener`). Two tables:
  `short_urls` (code unique, original_url, created_at, expires_at,
  click_count) and `click_events` (per-click timestamp, user agent,
  referrer — **no IP addresses**, privacy by design).

### MCP layer (`mcp-server/server.py`)

FastMCP stdio server. One tool per service operation; the orchestrator is
forbidden (by design and by code review) from calling the REST API or the
database directly. `run_tests` shells out to `mvn -q test` — acceptable in
a prototype, flagged as a limitation.

### Orchestration layer (`orchestrator/`)

- **`state.py`** — `RunState`: requirement, normalized requirement,
  ambiguities/questions/assumptions, task dependency graph, design,
  decision lineage, audit trail, approvals, metrics, and rollback snapshot.
  Task plans are schema-checked, cycle-checked, and must preserve lifecycle
  gates. The validated DAG determines whether test and documentation stages
  can run independently.
- **`graph.py`** — the LangGraph wiring (see §3).
- **`stages.py`** — stage handlers enforce entry and exit gates. After
  implementation, test and documentation branches run concurrently when
  independent in the DAG, otherwise in dependency order; release waits for
  both. Maven tests and MCP smoke checks also run concurrently.
- **`llm.py`** — pluggable LLM (Anthropic → OpenAI → Hugging Face →
  deterministic fallback). Keys only from the environment; a failed call
  falls back instead of failing the run. The Hugging Face provider uses
  the router's OpenAI-compatible endpoint
  (`https://router.huggingface.co/v1/chat/completions`, default model
  `Qwen/Qwen2.5-Coder-32B-Instruct`, overridable with `HF_MODEL`).
- **`guardrails.py`** — URL policy (mirrors the service SSRF guard),
  secret scanning of generated content, diff destination validation against
  allowed roots (including traversal checks), and tool-call budget (50/run).
- **`workspace_transaction.py`** — full workspace snapshots with SHA-256
  manifests; restored bytes are verified before a retry can proceed.
- **`metrics.py`** — success rate, per-stage durations, tool calls,
  retries, rollbacks, replans, MTTR, end-to-end latency.
- **`mcp_client.py`** — official `mcp` SDK stdio client.

## 3. Orchestration model

### Stages and gates

| Stage | Entry gate | Exit gate |
|---|---|---|
| Requirement | raw requirement present | normalized requirement + acyclic task graph |
| Design | normalized requirement | design reviewed, no secrets, decisions recorded |
| Implement | **human approval** + change-plan guardrails pass | change applied; snapshot taken for rollback |
| Test | service builds | `mvn test` green **and** live smoke green |
| Document | implementation complete | SUMMARY.md + DESIGN.md written |
| Release | **human approval** | checklist green (tests, docs, approvals, ambiguities resolved or assumed) |

### Non-linear execution

- **Parallel paths**: Maven tests and the live smoke sequence run
  concurrently. After implementation, tests and docs run concurrently when
  the task DAG has no dependency between them; otherwise the declared order
  is honored. Release synchronizes on both outputs.
- **Re-planning**: a failed validation restores and verifies the full
  workspace. With an LLM configured, failure evidence is used to request a
  distinct revised diff and remediation task. The new diff must pass path
  and apply checks and receive fresh human approval. Invalid, unchanged, or
  unavailable revisions safe-stop; replans are bounded.
- **Human-in-the-loop**: LangGraph `interrupt()` pauses the run before
  code is written and before release. In demo mode (`--auto-approve`) the
  approval is recorded as an auto-approval, never silently skipped.

### Observability

Every stage transition, gate decision, retry, rollback and approval appends
an audit event (`audit.jsonl`). MCP tool calls are counted in
`metrics.json`. Per-run metrics
carries success rate, retry/rollback frequency, MTTR and latency.

## 4. Control flow (scenario runs)

For user-supplied requests, `orchestrator.run --requirement "..."` asks the
configured LLM for a normalized requirement, ambiguity/assumption list,
acceptance criteria, lifecycle task DAG, design, and proposed diff. The DAG
must pass schema, cycle, and lifecycle-gate validation. The diff is previewed
at the approval gate and restricted to `shortener/`. Custom mode stops before
changing files when no LLM provider is configured; built-in scenarios retain
deterministic plans.

```
requirement → design → [approve] → implement → [test || docs] → [approve] → release
                                      │                 │
                                      └── fail → rollback → replan → [approve]
                                                invalid / exhausted → safe-stop
```

## 5. Key decisions

1. **Spring Boot for the service, Python/LangGraph for the agent.**
   The service is the Java the role needs; the agent is the Python GenAI
   stack (LangGraph/MCP) Vinay uses at Centene. Polyglot, with MCP as the
   contract between them.
2. **MCP as the only agent→service interface.** It forces a clean,
   discoverable tool boundary and is the honest "agentic" integration
   point — the agent cannot reach around the API.
3. **Deterministic fallback when no LLM key is set.** Built-in scenarios use
  stored change plans; the fallback is logged and documented rather than
  hidden. Custom requirements require a provider. Generated diffs are
  previewed and checked before application; revised diffs require renewed
  human approval.
4. **Git history as the scenario record.** One commit per scenario output
   (`greenfield` → `brownfield` → `final`); scenario base states are tags.
   The runner verifies the agent's end state byte-for-byte against the
   expected commit.
5. **H2 file DB, no auth, no rate limiting.** Deliberate prototype scope;
   the seams (JPA, validation, guardrails) are where production hardening
   would attach.

## 6. Risks, trade-offs, limitations

- **Single-instance H2**: no horizontal scaling; swap to Postgres via the
  JPA dialect (documented, not implemented).
- **No authentication/authorization**: anyone with the URL can create
  links; an API key + per-owner scoping is the next step.
- **Expiry checked on read**: expired rows are never swept; a background
  job would be needed at scale.
- **Open-redirect surface**: mitigated by http(s) + public-host validation
  on both the agent and the service; a production allowlist would be
  stricter.
- **MCP `run_tests` shells to Maven**: fine locally, not a deployment
  pattern.
- **Deterministic fallback is not "the agent writing code"**: without an
  LLM key the Implement stage applies a stored change plan. The
  orchestration (gates, retries, rollback, audit, metrics) is fully live
  either way — but the code-generation claim depends on a key.
- **Acceptance criteria are reviewable, not arbitrary executable tests**:
  custom criteria are written to the run summary, while automated validation
  remains Maven tests plus MCP smoke checks. Model-supplied commands are not
  executed.
- **Acceptance criteria are reviewable, not arbitrary executable tests**:
  custom criteria are written to the run summary, while automated validation
  remains Maven tests plus MCP smoke checks. Model-supplied commands are not
  executed.
- **Hugging Face provider caveats (honest)**: the free tier is rate
  limited and serverless Inference Providers can cold-start (first call
  may take tens of seconds or time out — the run then falls back to the
  stored plan, it never fails). Some models are gated or Pro-only; the
  default `Qwen/Qwen2.5-Coder-32B-Instruct` is open and a good fit for
  this demo (strong code generation), but its output is not Claude/GPT-4
  class — the Implement stage validates whatever it returns and retries
  within budget, falling back on failure.
- **Click-count consistency**: the denormalized counter and the event log
  are updated in one transaction; under concurrent load the counter is the
  read-optimized copy and events are the source of truth.

## 7. Testing approach

- **Java**: JUnit 5 + MockMvc. Service tests (creation, alias conflicts,
  validation, SSRF rejection, expiry 410, uniqueness over 200 creates);
  controller tests (201/302/400/404/409/410, analytics, list). Run with
  `mvn test`.
- **Python**: pytest — task-graph ordering/cycles, guardrails, metrics
  (incl. MTTR), LLM fallback, MCP protocol (real stdio server, service
  down → graceful failure). Run with `.venv/bin/python -m pytest tests/ -q`.
- **Scenario verification**: each scenario run diffs the work dir against
  the expected end-state commit — a byte-level check, not a self-graded
  one.
