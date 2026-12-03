# Agentic Software Engineering System — URL Shortener

Take-home assignment (Charles Schwab, via Randstad Digital / RITS): build a
working URL shortener prototype **plus** an agentic SDLC orchestration layer
that builds it — requirement → design → implementation → testing →
documentation → release readiness — with human approval checkpoints,
bounded retries / rollback / safe-stop, policy guardrails, and audit-grade
observability.

## What is in this repo

| Piece | Where | What it is |
|---|---|---|
| URL shortener service | `shortener/` | Spring Boot 3.2 / Java 17, H2 file DB. `POST /api/shorten`, `GET /{code}` → 302, `GET /api/analytics/{code}`, `GET /api/urls`, `GET /api/health`. Custom aliases, 30-day (configurable) expiry, click analytics, SSRF guard. |
| MCP layer | `mcp-server/` | Python FastMCP (stdio) server exposing the service as tools: `create_short_url`, `resolve_url`, `get_analytics`, `health_check`, `run_tests`. The agent calls the service **only** through these tools. |
| Agent orchestration | `orchestrator/` | Python + LangGraph state machine: Requirement → Design → Implement → Test → Document → Release, over an explicit task dependency graph with entry/exit gates, parallel verification, human-in-the-loop approvals, re-planning with rollback, and metrics (success rate, retries, rollbacks, MTTR, latency). |
| Scenarios | `scenarios/` | Three runnable demos (greenfield, brownfield, ambiguous) with stored change plans and verification against the expected end state. |
| Architecture | `ARCHITECTURE.md` | Components, orchestration model, control flow, key decisions. |

## Quick start

Prerequisites: Java 17+, Maven 3.9+, Python 3.11+.

```bash
# 1. Python environment (PowerShell)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r orchestrator/requirements.txt `
  -r mcp-server/requirements.txt pytest httpx

# POSIX shells: use .venv/bin/python instead of .\.venv\Scripts\python.exe

# 2. Shortener service (terminal 1)
cd shortener && mvn spring-boot:run
#    -> http://localhost:8080/api/health  {"status":"UP"}

# 3. Tests
cd shortener && mvn test            # Java unit + integration tests

# PowerShell, from the repository root
.\.venv\Scripts\python.exe -m pytest tests/ -q

# POSIX shells, from the repository root
.venv/bin/python -m pytest tests/ -q
```

## Run the three scenarios end-to-end

Each scenario runs the full agent lifecycle in a scratch directory and
verifies the result against the expected end state:

```bash
# PowerShell
.\.venv\Scripts\python.exe scenarios/run_scenario.py greenfield
.\.venv\Scripts\python.exe scenarios/run_scenario.py brownfield
.\.venv\Scripts\python.exe scenarios/run_scenario.py ambiguous

# POSIX shells: replace the executable with .venv/bin/python
```

Artifacts land in `scenarios/output/<name>/run/` (`SUMMARY.md`, `DESIGN.md`,
`metrics.json`, `audit.jsonl`, `service.log`). The verified outputs from
the Dec 2 runs are checked in under `scenarios/output/`, so the results
are reviewable without re-running. Add `--interactive` for real
human approval gates instead of auto-approve; add `--keep` to keep the
scratch work dir.

## Run the orchestrator directly

```bash
.venv/bin/python -m orchestrator.run --scenario brownfield \
    --work-dir /tmp/scratch-brownfield --port 8082 --auto-approve
```

For a custom URL-shortener requirement, configure one LLM provider and run
from the repository root. PowerShell example:

```powershell
$env:OPENAI_API_KEY = "your-key"
$env:PYTHONPATH = "orchestrator"
.\.venv\Scripts\python.exe -m orchestrator.run `
  --requirement "Add a configurable maximum link lifetime and test expired redirects" `
  --interactive
```

Custom mode copies `shortener/` into `scenarios/output/custom/work/` when
that work directory does not already contain a shortener. It asks the model
for a requirement breakdown, dependency graph, acceptance criteria, design,
and unified diff. Review the printed diff and approve it before application.
Only changes under `shortener/` are accepted; the diff must pass
`git apply --check`, and a full workspace snapshot is retained until
validation completes. A failed validation restores and verifies that
snapshot. The built-in three scenarios still run without an LLM; arbitrary
custom requirements do not have a deterministic fallback.

## LLM (optional, recommended)

Without an API key the built-in scenarios run **deterministic change plans**
(stored patches / reference implementation). Custom requirements require a
configured provider. With a key, scenario implementation can ask the model
to generate a change; custom mode generates and previews its diff before
human approval. Provider priority: Anthropic → OpenAI →
Hugging Face → deterministic fallback.

```bash
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY=...
# optional: export LLM_MODEL=claude-sonnet-4-20250514
```

**Hugging Face (free option):** create a free account and a read token at
https://huggingface.co/settings/tokens, then:

```bash
export HF_API_KEY=...          # or HUGGING_FACE_HUB_TOKEN=...
# optional: export HF_MODEL=Qwen/Qwen2.5-Coder-32B-Instruct  (the default)
```

Honest caveats: the free tier is rate limited, serverless models can
cold-start (a slow first call falls back to the stored plan, the run never
fails), and some models are gated or Pro-only. The default
`Qwen/Qwen2.5-Coder-32B-Instruct` is open, good at code generation, and a
solid fit for this demo — just not Claude/GPT-4 class, so generated
changes are validated and retried like any other provider's.

Keys come only from the environment. Nothing in this repo contains, or
ever writes, a credential.

## API reference

| Method | Path | Notes |
|---|---|---|
| POST | `/api/shorten` | Body: `{"originalUrl", "customAlias"? (3–32 chars), "ttlDays"? (1–365)}` → 201 with `code`, `shortUrl`, `expiresAt` |
| GET | `/{code}` | 302 to the original URL; 404 unknown; 410 expired |
| GET | `/api/analytics/{code}` | `totalClicks`, `recentClicks` (top 10), `expiresAt` |
| GET | `/api/urls` | List all links |
| GET | `/api/health` | `{"status":"UP"}` |

## Repo history

The git history tells the story in three commits: `greenfield` (v1 service),
`brownfield` (+ 30-day expiry), `final` (+ click analytics). Tags
`base-greenfield`, `base-brownfield`, `base-ambiguous` mark each scenario's
starting state; the scenario runner verifies against the matching output tag.

Remote: https://github.com/attunurivinay-source/agentic-url-shortener (public).

## Limitations (honest)

- Prototype scope: single-instance H2 store, no auth, no rate limiting, no
  background expiry sweeper (expiry is checked on read).
- Without an LLM key the agent applies deterministic change plans; the
  orchestration (gates, retries, rollback, audit, metrics) is fully live
  either way.
- The MCP `run_tests` tool shells out to `mvn test` locally — fine for a
  prototype, not a production pattern.

## Build note (this VM)

The sandbox egress proxy resolves to IPv6 first, and Java's IPv6 path to it
resets connections. `shortener/.mvn/maven.config` forces IPv4
(`-Djava.net.preferIPv4Stack=true`) so `mvn test` works here; the flag is
harmless on a normal network. If Maven cannot reach Central, check that
`~/.m2/settings.xml` carries the egress proxy (host `hatch-egress-proxy`,
port `3128`).

## Toolchain on this VM (sandbox note)

The sandbox wipes `/opt` and apt-installed packages on restart, so the
Java toolchain lives in the persistent workspace instead:

- `~/workspace/tools/jdk-17/` — Temurin OpenJDK 17 (tarball)
- `~/workspace/tools/apache-maven-3.9.9/` — Maven 3.9.9 (tarball)

`scenarios/run_scenario.py` prepends both to `PATH` automatically when they
exist. If you set the toolchain up fresh, also copy the egress-proxy
`~/.m2/settings.xml` into place (host `hatch-egress-proxy`, port `3128`) —
Maven on this VM needs it to reach Central.
