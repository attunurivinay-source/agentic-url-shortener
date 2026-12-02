# MCP server — URL shortener tools

FastMCP (stdio) server that wraps the Spring Boot shortener's REST API and
exposes it as MCP tools. The orchestrator spawns this process and calls the
service **only** through these tools.

## Run standalone (smoke test)

```bash
# from the repo root, with the shortener running on http://localhost:8080
.venv/bin/python mcp-server/server.py   # stdio transport; speak MCP over stdin/stdout
```

## Tools

| Tool | Maps to |
|---|---|
| `create_short_url` | `POST /api/shorten` |
| `resolve_url` | `GET /{code}` (302 Location) |
| `get_analytics` | `GET /api/analytics/{code}` |
| `health_check` | `GET /api/health` |
| `run_tests` | `mvn -q test` in `shortener/` (300s bound) |

## Env

- `SHORTENER_BASE_URL` (default `http://localhost:8080`)
- `SHORTENER_DIR` (default `<repo>/shortener`)
