"""Agentic SDLC orchestration layer (LangGraph).

Coordinates the full lifecycle — Requirement → Design → Implement → Test →
Document → Release — over an explicit dependency graph with entry/exit gates,
human approval checkpoints, bounded retries / rollback / safe-stop, policy
guardrails, and audit-grade observability. The agent operates the URL
shortener service ONLY through the MCP tools exposed by mcp-server.
"""
