"""MCP server for the URL shortener service.

Exposes the Spring Boot shortener's operations as MCP tools so that the
agentic orchestration layer can operate the service *only* through this
protocol — never by calling the REST API directly and never by touching the
database. Transport is stdio (the orchestrator spawns this process).

Tools:
  create_short_url  — POST /api/shorten
  resolve_url       — GET /{code} (follows the redirect, does not count as a click
                      unless record_click=true; default follows without recording)
  get_analytics     — GET /api/analytics/{code}
  health_check      — GET /api/health
  run_tests         — runs `mvn -q test` in the shortener module (bounded, local only)

Configuration (env):
  SHORTENER_BASE_URL  default http://localhost:8080
  SHORTENER_DIR       default <repo>/shortener (resolved relative to this file)
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
from fastmcp import FastMCP

BASE_URL = os.environ.get("SHORTENER_BASE_URL", "http://localhost:8080").rstrip("/")
SHORTENER_DIR = Path(os.environ.get(
    "SHORTENER_DIR", Path(__file__).resolve().parent.parent / "shortener"))

mcp = FastMCP("url-shortener")


def _client() -> httpx.Client:
    # trust_env=False: the server only ever talks to localhost, and the
    # sandbox proxy env (notably a no_proxy list with bracketed IPv6
    # entries) makes httpx raise InvalidURL for plain localhost URLs.
    return httpx.Client(base_url=BASE_URL, timeout=30.0, follow_redirects=False,
                        trust_env=False)


@mcp.tool
def create_short_url(original_url: str, custom_alias: str | None = None,
                     ttl_days: int | None = None) -> str:
    """Create a short link for a URL. Optionally request a custom alias
    (3-32 chars, letters/digits/'-'/'_') and/or a lifetime in days (1-365)."""
    payload = {"originalUrl": original_url}
    if custom_alias:
        payload["customAlias"] = custom_alias
    if ttl_days is not None:
        payload["ttlDays"] = ttl_days
    with _client() as client:
        resp = client.post("/api/shorten", json=payload)
    if resp.status_code >= 400:
        return json.dumps({"ok": False, "status": resp.status_code, "error": resp.text})
    return json.dumps({"ok": True, **resp.json()})


@mcp.tool
def resolve_url(code: str) -> str:
    """Resolve a short code to its original URL (HTTP 302 Location).
    Does not record a click — use the service's redirect path for that."""
    with _client() as client:
        resp = client.get(f"/{code}")
    if resp.status_code == 302:
        return json.dumps({"ok": True, "code": code,
                           "original_url": resp.headers.get("Location")})
    return json.dumps({"ok": False, "status": resp.status_code, "error": resp.text})


@mcp.tool
def get_analytics(code: str) -> str:
    """Return click analytics for a short code: total clicks, recent clicks,
    creation and expiry timestamps."""
    with _client() as client:
        resp = client.get(f"/api/analytics/{code}")
    if resp.status_code >= 400:
        return json.dumps({"ok": False, "status": resp.status_code, "error": resp.text})
    return json.dumps({"ok": True, **resp.json()})


@mcp.tool
def health_check() -> str:
    """Liveness probe for the shortener service."""
    try:
        with _client() as client:
            resp = client.get("/api/health")
        return json.dumps({"ok": resp.status_code == 200, "status": resp.status_code,
                           "body": resp.text})
    except httpx.RequestError as exc:
        return json.dumps({"ok": False, "error": f"service unreachable: {exc}"})


def _maven_test_invocation(maven_executable: str,
                           windows: bool | None = None) -> tuple[object, bool]:
    """Return a subprocess command and shell flag for the platform."""
    if windows is None:
        windows = os.name == "nt"
    if windows and maven_executable.lower().endswith((".cmd", ".bat")):
        return f'"{maven_executable}" -q test', True
    return [maven_executable, "-q", "test"], False


@mcp.tool
def run_tests() -> str:
    """Run the shortener's unit + integration test suite (`mvn -q test`).
    Bounded to 300s. Returns pass/fail plus the tail of the output."""
    maven_executable = shutil.which("mvn")
    if not maven_executable:
        return json.dumps({
            "ok": False,
            "error": "mvn not found on PATH; set MAVEN_HOME and add its bin directory",
        })
    command, use_shell = _maven_test_invocation(maven_executable)
    try:
        proc = subprocess.run(
            command,
            cwd=str(SHORTENER_DIR),
            capture_output=True, text=True, timeout=300,
            shell=use_shell,
        )
    except FileNotFoundError as exc:
        return json.dumps({"ok": False, "error": f"could not launch Maven: {exc}"})
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": "mvn test timed out after 300s"})
    tail = (proc.stdout + proc.stderr)[-3000:]
    return json.dumps({"ok": proc.returncode == 0,
                       "returncode": proc.returncode, "output_tail": tail})


if __name__ == "__main__":
    mcp.run()
