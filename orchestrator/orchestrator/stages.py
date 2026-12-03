"""Stage implementations for the orchestration graph.

Each stage is an async LangGraph node. Stages receive the run state and a
RunContext (LLM client, MCP client, metrics, paths) and return state updates.
Every stage enforces its entry gate, does its work, then enforces its exit
gate — a stage that cannot pass its exit gate routes to re-planning instead
of silently continuing.

The agent operates the shortener ONLY through MCP tools (ctx.mcp). It never
calls the service's REST API directly and never touches the database.
"""

import asyncio
import io
import json
import os
import subprocess
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from langgraph.types import interrupt

from . import guardrails
from .llm import LLMClient
from .mcp_client import ShortenerMCP
from .metrics import RunMetrics
from .scenarios import SCENARIOS
from .state import (RunState, audit_event, decision,
                    stage_depends_on, validate_lifecycle_graph)
from .workspace_transaction import create_snapshot, restore_snapshot

VAGUE_WORDS = ("better", "improve", "faster", "nice", "good", "optimise",
               "optimize", "enhance", "improvement", "stuff", "things")


@dataclass
class RunContext:
    llm: LLMClient
    mcp: ShortenerMCP
    metrics: RunMetrics
    repo_root: str
    run_dir: Path
    work_dir: Path
    port: int
    service_proc: object = None
    scenario_def: dict = field(default_factory=dict)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _mark_tasks_done(state: RunState, stage_name: str) -> list:
    tasks = [dict(t) for t in state.get("tasks", [])]
    done = {task["id"] for task in tasks if task.get("status") == "done"}
    for task in validate_lifecycle_graph(tasks):
        if (task.get("stage") == stage_name
                and all(dependency in done for dependency in task.get("depends_on", []))):
            task["status"] = "done"
            done.add(task["id"])
    return tasks


def _detect_ambiguities(requirement: str) -> list[str]:
    found = []
    lowered = requirement.lower()
    for word in VAGUE_WORDS:
        if word in lowered:
            found.append(f"vague term {word!r} — no measurable acceptance criterion")
    if len(requirement.split()) < 6:
        found.append("requirement is very short — scope and acceptance criteria missing")
    if "?" in requirement:
        found.append("requirement is phrased as a question, not a specification")
    return found


def _parse_json_object(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("planner response did not contain a JSON object")
    parsed = json.loads(text[start:end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("planner response must be a JSON object")
    return parsed


def _patch_files(patch_path: Path) -> list[str]:
    files = []
    for line in patch_path.read_text().splitlines():
        if line.startswith("+++ b/"):
            files.append(line[len("+++ b/"):].strip())
    return files


async def _mcp_call(ctx: RunContext, state: RunState, tool: str,
                    arguments: dict | None = None) -> dict:
    ok, reason = guardrails.check_tool_budget(ctx.metrics.tool_calls)
    if not ok:
        raise RuntimeError(reason)
    ctx.metrics.tool_calls += 1
    result = await ctx.mcp.call(tool, arguments or {})
    if not result.get("ok", False):
        ctx.metrics.tool_failures += 1
    return result


# --------------------------------------------------------------------------
# Requirement stage
# --------------------------------------------------------------------------

async def requirement_stage(state: RunState, ctx: RunContext) -> dict:
    ctx.metrics.stage_start("requirement")
    print("[stage] requirement: analyzing request (LLM calls may take up to 120s)", flush=True)
    scenario = ctx.scenario_def or SCENARIOS.get(state["scenario"], {})
    raw = state["requirement_raw"]
    ambiguities = _detect_ambiguities(raw)
    questions = list(scenario.get("clarifying_questions", []))
    assumptions = list(scenario.get("assumptions", []))
    normalized = scenario.get("normalized_requirement", raw)
    acceptance = list(scenario.get("acceptance", []))

    if state["scenario"] == "custom":
        if not ctx.llm.available:
            ctx.metrics.stage_end("requirement", False)
            return {"status": "FAILED",
                    "error": "custom requirements need an LLM provider; no files were changed",
                    "audit": [audit_event("requirement", "custom-plan-unavailable",
                                          "no LLM provider configured; safe stop") ]}
        prompt = (
            "Analyze the user's software requirement. Return one JSON object with "
            "normalized (string), ambiguities (array of strings), questions "
            "(array of strings), assumptions (array of strings), acceptance "
            "(array of measurable strings), and tasks (array of objects with id, "
            "title, stage, depends_on). Allowed stages: requirement, design, "
            "implement, test, document, release. Make a dependency graph with "
            "at least one task for every stage and no shell commands.\n\n"
            f"Requirement:\n{raw}"
        )
        text = ctx.llm.complete(prompt, system="You are a cautious software delivery planner.",
                                max_tokens=5000)
        if not text:
            detail = getattr(ctx.llm, "last_error", None) or "provider returned no response"
            ctx.metrics.stage_end("requirement", False)
            return {"status": "FAILED",
                    "error": f"custom requirement planning failed: {detail}",
                    "audit": [audit_event("requirement", "custom-plan-provider-failed",
                                          detail)]}
        try:
            parsed = _parse_json_object(text)
            normalized = parsed.get("normalized")
            if not isinstance(normalized, str) or not normalized.strip():
                raise ValueError("normalized requirement must be a non-empty string")
            for key in ("ambiguities", "questions", "assumptions", "acceptance"):
                values = parsed.get(key)
                if not isinstance(values, list) or any(
                        not isinstance(item, str) or not item.strip()
                        for item in values):
                    raise ValueError(f"{key} must be an array of non-empty strings")
            raw_tasks = parsed.get("tasks")
            if not isinstance(raw_tasks, list):
                raise ValueError("tasks must be an array")
            ambiguities = list(parsed["ambiguities"])
            questions = list(parsed["questions"])
            assumptions = list(parsed["assumptions"])
            acceptance = list(parsed["acceptance"])
            tasks = [dict(task, status="pending") for task in raw_tasks]
            order = validate_lifecycle_graph(tasks)
            required_stages = {"requirement", "design", "implement", "test",
                               "document", "release"}
            if not required_stages.issubset({task["stage"] for task in tasks}):
                raise ValueError("task graph must include every lifecycle stage")
        except (ValueError, KeyError, TypeError) as exc:
            ctx.metrics.stage_end("requirement", False)
            return {"status": "FAILED", "error": f"invalid custom plan: {exc}",
                    "audit": [audit_event("requirement", "custom-plan-invalid", str(exc))]}
    else:
        tasks = [dict(t) for t in scenario["tasks"]]
        try:
            order = [t["id"] for t in validate_lifecycle_graph(tasks)]
        except ValueError as exc:
            return {"status": "FAILED", "error": str(exc),
                    "audit": [audit_event("requirement", "task-graph-invalid", str(exc))]}

    if state["scenario"] != "custom" and ctx.llm.available:
        prompt = (
            "Analyse this software requirement and return JSON with keys "
            "ambiguities (list of strings), questions (list of strings), "
            "normalized (a clear one-paragraph engineering problem statement):\n\n"
            f"{raw}"
        )
        text = ctx.llm.complete(prompt, system="You are a senior engineer clarifying requirements.")
        if text:
            try:
                parsed = json.loads(text[text.index("{"):text.rindex("}") + 1])
                ambiguities = list(parsed.get("ambiguities", ambiguities))
                questions = list(parsed.get("questions", questions))
                normalized = parsed.get("normalized", normalized)
            except (ValueError, json.JSONDecodeError):
                pass  # fall back to the deterministic analysis above

    audit = [
        audit_event("requirement", "started", f"raw: {raw!r}"),
        audit_event("requirement", "ambiguities", f"{len(ambiguities)} found"),
        audit_event("requirement", "normalized", normalized),
        audit_event("requirement", "task-graph", f"order: {order}"),
        audit_event("requirement", "exit-gate-passed", "normalized requirement + task graph ready"),
    ]
    ctx.metrics.stage_end("requirement", True)
    return {
        "current_stage": "requirement",
        "normalized_requirement": normalized,
        "acceptance": acceptance,
        "ambiguities": ambiguities,
        "questions": questions,
        "assumptions": assumptions,
        "tasks": _mark_tasks_done({**state, "tasks": tasks}, "requirement"),
        "decisions": [decision("agent", "normalized requirement",
                               "ambiguities recorded; assumptions explicit where unanswered")],
        "audit": audit,
    }


# --------------------------------------------------------------------------
# Design stage
# --------------------------------------------------------------------------

_DESIGN_TEMPLATES = {
    "greenfield": {
        "components": ["ShortUrlController (REST)", "ShortUrlService (domain logic)",
                       "CodeGenerator (Base62, SecureRandom)",
                       "ShortUrlRepository + ClickEventRepository (JPA/H2)",
                       "GlobalExceptionHandler (404/409/410/400 mapping)"],
        "apis": ["POST /api/shorten", "GET /{code} -> 302", "GET /api/urls", "GET /api/health"],
        "data_model": ["short_urls(code unique, original_url, created_at, expires_at, click_count)",
                       "click_events(short_url_id, clicked_at, user_agent, referrer)"],
        "decisions": ["H2 file-backed for a zero-ops prototype; JPA keeps the swap to Postgres trivial",
                      "SecureRandom Base62 codes — unpredictable, collision-checked",
                      "SSRF guard: reject localhost/private targets server-side and agent-side"],
        "risks": ["code collisions at scale (mitigated: retry + lengthen)",
                  "open redirect abuse (mitigated: http(s) + public-host validation)"],
    },
    "brownfield": {
        "components": ["ShortUrl.expiresAt (nullable = never expires)",
                       "ShortUrlService.resolveExpiry + isExpired check in resolve()",
                       "CreateShortUrlRequest.ttlDays (1-365)"],
        "apis": ["POST /api/shorten (ttlDays optional)", "GET /{code} -> 302, 410 when expired"],
        "data_model": ["short_urls.expires_at (nullable)"],
        "decisions": ["expiry is opt-in per link; no global default (backwards compatible)",
                      "expired links return 410 Gone, not 404 — the link existed",
                      "no background sweeper in the prototype; expiry is checked on read"],
        "risks": ["clients caching 302s past expiry (mitigated: no-cache headers on redirect)"],
    },
    "ambiguous": {
        "components": ["ClickEvent entity + ClickEventRepository",
                       "ShortUrlService.analytics() + click recording in resolve()",
                       "GET /api/analytics/{code}"],
        "apis": ["GET /api/analytics/{code} -> totalClicks + recentClicks (top 10)"],
        "data_model": ["click_events(short_url_id, clicked_at, user_agent, referrer)"],
        "decisions": ["no IP addresses stored — privacy by design",
                      "click count denormalized on ShortUrl for cheap reads; events are the source of truth",
                      "analytics reads are eventually consistent with the redirect path"],
        "risks": ["write amplification on hot links (mitigated: single-row counter + batched events in future)"],
    },
}


async def design_stage(state: RunState, ctx: RunContext) -> dict:
    ctx.metrics.stage_start("design")
    print("[stage] design: preparing design and implementation proposal", flush=True)
    template = _DESIGN_TEMPLATES.get(state["scenario"], {
        "components": [], "apis": [], "data_model": [],
        "decisions": [], "risks": [],
    })
    design = {key: list(value) for key, value in template.items()}

    if ctx.llm.available:
        prompt = ("Given this normalized requirement, review and extend the design "
                  "as JSON with keys components, apis, data_model, decisions, risks:\n\n"
                  f"{state['normalized_requirement']}\n\nCurrent design:\n"
                  f"{json.dumps(design, indent=2)}")
        text = ctx.llm.complete(prompt, system="You are a staff engineer reviewing a design.")
        if text:
            try:
                parsed = json.loads(text[text.index("{"):text.rindex("}") + 1])
                for key in design:
                    if parsed.get(key):
                        design[key] = list(parsed[key])
            except (ValueError, json.JSONDecodeError):
                pass

    secrets = scan_text = guardrails.scan_for_secrets(json.dumps(design))
    if secrets:
        ctx.metrics.stage_end("design", False)
        return {"status": "FAILED", "error": f"design contains secret-like content: {secrets}",
                "audit": [audit_event("design", "guardrail-failed", str(secrets))]}
    _ = scan_text

    proposal_fields = {}
    if state["change_plan"]["kind"] in ("patch", "llm_patch"):
        if ctx.llm.available:
            print("[stage] design: requesting code diff from LLM (timeout up to 120s)",
                  flush=True)
        generated = (_llm_patch(ctx, {**state, "design": design})
                     if ctx.llm.available else None)
        if state["scenario"] == "custom" and not generated:
            ctx.metrics.stage_end("design", False)
            return {"status": "FAILED",
                    "error": "LLM did not produce a valid implementation diff; no files were changed",
                    "audit": [audit_event("design", "implementation-proposal-invalid",
                                          "no applicable proposal") ]}
        if generated is None:
            patch_path = Path(state["repo_root"]) / state["change_plan"]["patch"]
            generated = patch_path.read_text(errors="replace")
        valid, problems = guardrails.validate_patch_text(
            generated, allowed_roots=("shortener/",))
        if not valid:
            ctx.metrics.stage_end("design", False)
            return {"status": "FAILED", "error": "; ".join(problems),
                    "audit": [audit_event("design", "implementation-proposal-rejected",
                                          "; ".join(problems))]}
        proposal_path = ctx.run_dir / "proposal.patch"
        proposal_path.write_text(generated)
        if not _check_apply(ctx.work_dir, proposal_path):
            ctx.metrics.stage_end("design", False)
            return {"status": "FAILED",
                    "error": "generated diff does not apply cleanly to the selected work directory",
                    "audit": [audit_event("design", "implementation-proposal-rejected",
                                          "git apply --check failed") ]}
        task_lines = "\n".join(
            f"- {task['title']} ({task['stage']})" for task in state.get("tasks", []))
        proposal_fields = {
            "proposed_patch": generated,
            "proposal_summary": (
                f"Requirement: {state['normalized_requirement']}\n"
                f"Acceptance:\n" + "\n".join(
                    f"- {item}" for item in state.get("acceptance", [])) + "\n"
                f"Tasks:\n{task_lines}\n"
                f"Changed paths: {', '.join(path for path in _patch_files(proposal_path))}"),
        }

    audit = [
        audit_event("design", "started", f"{len(design['components'])} components"),
        audit_event("design", "exit-gate-passed", "design reviewed; no secrets; decisions recorded"),
    ]
    ctx.metrics.stage_end("design", True)
    return {
        "current_stage": "design",
        "design": design,
        **proposal_fields,
        "tasks": _mark_tasks_done(state, "design"),
        "decisions": [decision("agent", "design approved for implementation",
                               f"{len(design['decisions'])} design decisions recorded")],
        "audit": audit,
    }


# --------------------------------------------------------------------------
# Approval gate (human-in-the-loop)
# --------------------------------------------------------------------------

def make_approval_node(ctx: RunContext, action: str, summary: str):
    """A node that asks a human to approve a high-impact action. In demo /
    auto-approve mode the approval is recorded as an auto-approval instead
    of interrupting; in interactive mode LangGraph's interrupt() pauses the
    run until the human resumes it."""

    async def node(state: RunState) -> dict:
        ctx.metrics.approvals += 1
        gate_summary = state.get("proposal_summary") or summary
        proposal = state.get("proposed_patch", "") if action == "apply-change-plan" else ""
        if state.get("auto_approve"):
            return {
                "approved": True,
                "approvals": [{
                    "action": action, "by": "auto-approve (demo mode)",
                    "summary": gate_summary, "ts": time.time(),
                }],
                "audit": [audit_event("approval", f"auto-approved: {action}",
                                      "demo mode — recorded, not silent")],
            }
        approved = interrupt({"action": action, "summary": gate_summary,
                      "diff": proposal})
        if approved:
            return {
                "approved": True,
                "approvals": [{"action": action, "by": "human", "summary": gate_summary,
                               "ts": time.time()}],
                "audit": [audit_event("approval", f"approved: {action}", "human approval")],
            }
        return {
            "approved": False,
            "status": "SAFE_STOPPED",
            "audit": [audit_event("approval", f"declined: {action}",
                                  "human declined — safe stop")],
        }

    return node


# --------------------------------------------------------------------------
# Implement stage
# --------------------------------------------------------------------------

async def implement_stage(state: RunState, ctx: RunContext) -> dict:
    ctx.metrics.stage_start("implement")
    print("[stage] implement: validating and applying approved change", flush=True)
    plan = state["change_plan"]
    work_dir = Path(state["work_dir"])
    kind = plan["kind"]
    if kind == "llm_patch":
        ok, problems = bool(state.get("proposed_patch")), []
        if not ok:
            problems = ["approved implementation proposal is missing"]
    else:
        ok, problems = guardrails.check_change_plan(plan, state["repo_root"])
    if not ok:
        ctx.metrics.stage_end("implement", False)
        return {"status": "FAILED", "error": "; ".join(problems),
                "audit": [audit_event("implement", "guardrail-failed", "; ".join(problems))]}

    audit = [audit_event("implement", "started", f"change plan kind={kind}")]
    snapshot: dict = {}
    changed: list[str] = []
    backup_dir = Path(state["run_dir"]) / ".rollback-snapshot"

    try:
        if kind in ("patch", "llm_patch"):
            stored_patch = (Path(state["repo_root"]) / plan["patch"]
                            if kind == "patch" else None)
            # LLM mode: let the model generate the patch first; the stored
            # patch is the fallback when no key is configured or generation
            # fails. The snapshot is taken BEFORE any apply, from the union
            # of files either patch could touch, so rollback always restores
            # exactly what was changed (git apply itself is atomic).
            candidate_patch = None
            if state.get("proposed_patch"):
                candidate_patch = Path(state["run_dir"]) / "proposal.patch"
                candidate_patch.write_text(state["proposed_patch"])
            elif ctx.llm.available:
                generated = _llm_patch(ctx, state)
                if generated:
                    candidate_patch = Path(state["run_dir"]) / "generated.patch"
                    candidate_patch.write_text(generated)
            candidates = []
            if candidate_patch is not None:
                candidates.append((candidate_patch, "LLM-generated patch"))
            if stored_patch is not None:
                candidates.append((stored_patch, "stored patch"))
            effective_patch = None
            applied_from = ""
            for patch_path, source in candidates:
                valid, patch_problems = guardrails.validate_patch_text(
                    patch_path.read_text(errors="replace"),
                    allowed_roots=("shortener/",))
                if not valid or not _check_apply(work_dir, patch_path):
                    audit.append(audit_event(
                        "implement", "patch-rejected",
                        "; ".join(patch_problems) if not valid
                        else f"{source} does not apply cleanly"))
                    if kind == "llm_patch":
                        break
                    continue
                if not snapshot:
                    manifest = create_snapshot(work_dir, backup_dir)
                    snapshot = {"backup_dir": str(backup_dir), "manifest": manifest}
                if _try_apply(work_dir, patch_path):
                    effective_patch = patch_path
                    applied_from = source
                    break
                restore_snapshot(backup_dir, work_dir, snapshot["manifest"])
            if effective_patch is None:
                raise RuntimeError("no approved patch could be applied")
            changed = _patch_files(effective_patch)
            audit.append(audit_event("implement", "patch-applied",
                                     f"{applied_from}: {len(changed)} files"))
        elif kind == "materialize":
            manifest = create_snapshot(work_dir, backup_dir)
            snapshot = {"backup_dir": str(backup_dir), "manifest": manifest}
            source_ref = plan["source_ref"]
            result = subprocess.run(
                ["git", "-C", state["repo_root"], "archive", source_ref, "shortener"],
                capture_output=True, timeout=60)
            if result.returncode != 0:
                raise RuntimeError(f"git archive {source_ref} failed: "
                                   f"{result.stderr.decode(errors='replace')[:500]}")
            with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
                archive.extractall(path=work_dir)
            changed = ["shortener/ (materialized from reference implementation)"]
            audit.append(audit_event("implement", "materialized",
                                     f"reference implementation from {source_ref}"))
    except Exception as exc:
        ctx.metrics.record_failure()
        ctx.metrics.stage_end("implement", False)
        return {"status": "FAILED", "error": f"implement failed: {exc}",
                "snapshot": snapshot,
                "audit": audit + [audit_event("implement", "failed", str(exc))]}

    ctx.metrics.stage_end("implement", True)
    return {
        "current_stage": "implement",
        "snapshot": snapshot,
        "changed_files": changed,
        "proposed_patch": (effective_patch.read_text(errors="replace")
                   if kind in ("patch", "llm_patch") else ""),
        "tasks": _mark_tasks_done(state, "implement"),
        "decisions": [decision("agent", "change applied",
                               f"{kind} plan applied; {len(changed)} files changed")],
        "audit": audit + [audit_event("implement", "exit-gate-passed",
                                      "change applied; files snapshotted for rollback")],
    }


def _try_apply(work_dir: Path, patch_path: Path) -> bool:
    # The work dir lives INSIDE the repo, and that breaks plain
    # `git apply`: git resolves the patch paths against the enclosing
    # repo, whose tracked shortener/ already contains the change, so it
    # silently SKIPS every hunk as "already applied" (exit 0, work-dir
    # files untouched). The ceiling makes git treat the work dir as
    # outside any repository, so the patch applies to the work-dir
    # files themselves. (Verified: without the ceiling, `git apply`
    # exits 0 and changes nothing; with it, the patch applies.)
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = str(work_dir.parent)
    proc = subprocess.run(["git", "apply", str(patch_path)],
                          cwd=str(work_dir), capture_output=True, timeout=60,
                          env=env)
    return proc.returncode == 0


def _check_apply(work_dir: Path, patch_path: Path) -> bool:
    root = work_dir.resolve()
    for line in patch_path.read_text(errors="replace").splitlines():
        if not line.startswith("+++ b/"):
            continue
        target = (root / line[len("+++ b/"):].strip()).resolve()
        if not target.is_relative_to(root):
            return False
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = str(work_dir.parent)
    proc = subprocess.run(["git", "apply", "--check", str(patch_path)],
                          cwd=str(work_dir), capture_output=True, timeout=60,
                          env=env)
    return proc.returncode == 0


def _llm_patch(ctx: RunContext, state: RunState) -> str | None:
    """Ask the LLM to produce the unified diff for this scenario's change.
    Returns the patch text, or None when generation is unavailable/invalid."""
    prompt = (
        "You are implementing a change to this Java Spring Boot URL shortener. "
        "Produce ONLY a unified git diff. Every destination path must be under "
        "shortener/. Do not include shell commands, explanations, or markdown fences.\n\n"
        f"Requirement: {state['normalized_requirement']}\n\n"
        f"Design: {json.dumps(state.get('design', {}), indent=2)}"
    )
    text = ctx.llm.complete(prompt,
                            system="You output only unified diffs.")
    if not text:
        return None
    text = text.strip()
    if "diff --git" not in text:
        return None
    if guardrails.scan_for_secrets(text):
        return None
    return text


def _llm_replan_patch(ctx: RunContext, state: RunState) -> str | None:
    prompt = (
        "Revise the implementation after the previous attempt failed validation. "
        "Return ONLY a unified git diff with every destination under shortener/. "
        "Do not repeat the previous diff unchanged. Do not output shell commands, "
        "explanations, or markdown fences.\n\n"
        f"Requirement: {state['normalized_requirement']}\n\n"
        f"Failure evidence: {state.get('error', 'validation failed')}\n\n"
        f"Design: {json.dumps(state.get('design', {}), indent=2)}\n\n"
        f"Previous diff:\n{state.get('proposed_patch', '')}"
    )
    text = ctx.llm.complete(prompt, system="You revise code changes using test evidence.",
                            max_tokens=6000)
    if not text:
        return None
    text = text.strip()
    if "diff --git" not in text or guardrails.scan_for_secrets(text):
        return None
    return text


# --------------------------------------------------------------------------
# Service lifecycle (build + run the shortener in the work dir)
# --------------------------------------------------------------------------

async def ensure_service(ctx: RunContext) -> tuple[bool, str]:
    """Build the shortener jar and start it on ctx.port. Returns (ok, detail).
    Idempotent: if the service already answers health checks, it is reused."""
    try:
        # trust_env=False: localhost health checks must never be routed
        # through the sandbox egress proxy (its no_proxy list can make
        # httpx raise InvalidURL for plain localhost URLs, and InvalidURL
        # is not a RequestError, so it would escape this handler).
        async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
            resp = await client.get(f"http://localhost:{ctx.port}/api/health")
            if resp.status_code == 200:
                return True, "service already running"
    except Exception:
        pass

    shortener_dir = ctx.work_dir / "shortener"
    build = subprocess.run(["mvn", "-q", "package", "-DskipTests"],
                           cwd=str(shortener_dir), capture_output=True,
                           text=True, timeout=600)
    if build.returncode != 0:
        return False, "mvn package failed:\n" + (build.stdout + build.stderr)[-2000:]

    jar = shortener_dir / "target" / "url-shortener-0.1.0.jar"
    if not jar.exists():
        return False, f"expected jar not found: {jar}"
    log = open(ctx.run_dir / "service.log", "ab")
    ctx.service_proc = subprocess.Popen(
        ["java", "-jar", str(jar), f"--server.port={ctx.port}"],
        cwd=str(shortener_dir), stdout=log, stderr=subprocess.STDOUT)
    deadline = time.time() + 90
    while time.time() < deadline:
        try:
            # trust_env=False: see the first health check above.
            async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
                resp = await client.get(f"http://localhost:{ctx.port}/api/health")
                if resp.status_code == 200:
                    return True, "service started"
        except Exception:
            pass
        await asyncio.sleep(1)
    return False, "service did not become healthy within 90s"


def stop_service(ctx: RunContext) -> None:
    if ctx.service_proc is not None:
        ctx.service_proc.terminate()
        try:
            ctx.service_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            ctx.service_proc.kill()
        ctx.service_proc = None


# --------------------------------------------------------------------------
# Test stage — parallel verification: test suite AND live smoke checks
# --------------------------------------------------------------------------

async def _smoke_sequence(ctx: RunContext, state: RunState, attempt: int = 1) -> dict:
    """Live end-to-end check through MCP tools only: create -> resolve ->
    analytics. Returns {"ok": bool, "detail": str}.

    The custom alias is unique per run + replan cycle + attempt: the run id
    carries a random suffix (its last 8 chars), the replan count
    distinguishes cycles that reuse the live service and its data, and the
    attempt distinguishes retries within one verification. Without this,
    a retry would collide on a fixed alias and fail with 409.
    """
    scenario = state["scenario"]
    alias = (f"demo-{scenario}-{str(state.get('run_id', 'x'))[-8:]}-"
             f"{state.get('replans', 0)}-{attempt}")
    created = await _mcp_call(ctx, state, "create_short_url",
                              {"original_url": "https://example.com/schwab-demo",
                               "custom_alias": alias})
    if not created.get("ok"):
        return {"ok": False, "detail": f"create_short_url failed: {created}"}
    code = created["code"]
    resolved = await _mcp_call(ctx, state, "resolve_url", {"code": code})
    if not resolved.get("ok") or resolved.get("original_url") != "https://example.com/schwab-demo":
        return {"ok": False, "detail": f"resolve_url failed: {resolved}"}
    if scenario == "ambiguous":
        # exercise the redirect path so a click is recorded, then check analytics
        # (trust_env=False: localhost must never go through the sandbox proxy)
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=False,
                                         trust_env=False) as client:
                await client.get(f"http://localhost:{ctx.port}/{code}")
        except Exception as exc:
            return {"ok": False, "detail": f"redirect GET failed: {exc}"}
        analytics = await _mcp_call(ctx, state, "get_analytics", {"code": code})
        if not analytics.get("ok") or analytics.get("totalClicks", 0) < 1:
            return {"ok": False, "detail": f"get_analytics failed: {analytics}"}
    return {"ok": True, "detail": f"smoke OK (code={code})"}


async def test_stage(state: RunState, ctx: RunContext) -> dict:
    ctx.metrics.stage_start("test")
    print("[stage] test: starting Maven tests and live MCP checks", flush=True)
    audit = [audit_event("test", "started", "parallel: mvn test + live smoke via MCP")]
    ok, detail = await ensure_service(ctx)
    if not ok:
        ctx.metrics.record_failure()
        return {"test_passed": False, "status": "FAILED",
                "error": f"service failed to start: {detail}",
                "audit": audit + [audit_event("test", "service-start-failed", detail)]}

    passed = False
    last_detail = ""
    # Bounded retries: up to 3 attempts of the whole verification.
    for attempt in range(1, 4):
        ctx.metrics.retries += (1 if attempt > 1 else 0)
        try:
            # return_exceptions: one side failing must not clobber the
            # other's result (previously an exception here replaced both
            # results with bare {"ok": False} and hid the real cause).
            suite_result, smoke_result = await asyncio.gather(
                _mcp_call(ctx, state, "run_tests", {}),
                _smoke_sequence(ctx, state, attempt),
                return_exceptions=True,
            )
            if isinstance(suite_result, BaseException):
                suite_result = {"ok": False, "error": str(suite_result)}
            if isinstance(smoke_result, BaseException):
                smoke_result = {"ok": False, "detail": str(smoke_result)}
        except Exception as exc:
            suite_result, smoke_result = ({"ok": False, "error": str(exc)},
                                          {"ok": False, "detail": str(exc)})
        suite_ok = bool(suite_result.get("ok"))
        smoke_ok = bool(smoke_result.get("ok"))
        suite_error = suite_result.get("error")
        last_detail = (f"attempt {attempt}: mvn test ok={suite_ok}, "
                       f"smoke ok={smoke_ok} ({smoke_result.get('detail', '')})")
        if suite_error:
            last_detail += f" (mvn error: {suite_error[:300]})"
        print(f"[stage] test: {last_detail}", flush=True)
        audit.append(audit_event("test", f"attempt-{attempt}", last_detail))
        if suite_ok and smoke_ok:
            passed = True
            break
        await asyncio.sleep(2 * attempt)  # bounded backoff

    if passed:
        if state.get("replans", 0):
            ctx.metrics.record_recovery()
        ctx.metrics.stage_end("test", True)
        ctx.metrics.record_recovery()
        return {
            "current_stage": "test",
            "test_passed": True,
            "tasks": _mark_tasks_done(state, "test"),
            "audit": audit + [audit_event("test", "exit-gate-passed",
                                          "suite green + live smoke OK")],
        }
    ctx.metrics.record_failure()
    return {
        "current_stage": "test",
        "test_passed": False,
        "error": f"verification failed after 3 attempts: {last_detail}",
        "audit": audit + [audit_event("test", "failed", last_detail)],
    }


# --------------------------------------------------------------------------
# Document stage
# --------------------------------------------------------------------------

async def document_stage(state: RunState, ctx: RunContext) -> dict:
    ctx.metrics.stage_start("document")
    print("[stage] document: writing run reports", flush=True)
    run_dir = Path(state["run_dir"])
    design = state.get("design", {})
    scenario = ctx.scenario_def or SCENARIOS.get(state["scenario"], {})
    summary = (
        f"# Engineering Summary — {scenario.get('title', state['scenario'])}\n\n"
        f"Run: `{state['run_id']}`\n\n"
        f"## Requirement (normalized)\n\n{state['normalized_requirement']}\n\n"
        f"## Ambiguities & assumptions\n\n"
        + "".join(f"- {a}\n" for a in state.get("ambiguities", []))
        + "".join(f"- Assumed: {a}\n" for a in state.get("assumptions", []))
        + "\n## Design\n\n"
        + "".join(f"- {c}\n" for c in design.get("components", []))
        + "\n## Decisions\n\n"
        + "".join(f"- {d}\n" for d in design.get("decisions", []))
        + "\n## Risks & trade-offs\n\n"
        + "".join(f"- {r}\n" for r in design.get("risks", []))
        + "\n## Changed files\n\n"
        + "".join(f"- {f}\n" for f in state.get("changed_files", []))
        + "\n## Validation\n\n"
        + "".join(f"- {a}\n" for a in state.get("acceptance", []))
        + "\n## Limitations\n\n"
        + "- Prototype scope: single-instance H2 store, no auth, no rate limiting.\n"
        + "- Without an LLM API key the agent runs deterministic change plans; "
          "with a key it generates the change live (see ARCHITECTURE.md).\n"
    )
    (run_dir / "SUMMARY.md").write_text(summary, encoding="utf-8")
    (run_dir / "DESIGN.md").write_text(
        "# Design\n\n" + json.dumps(design, indent=2) + "\n",
        encoding="utf-8")
    ctx.metrics.stage_end("document", True)
    return {
        "current_stage": "document",
        "artifacts": {**state.get("artifacts", {}),
                      "SUMMARY.md": str(run_dir / "SUMMARY.md"),
                      "DESIGN.md": str(run_dir / "DESIGN.md")},
        "tasks": _mark_tasks_done(state, "document"),
        "audit": [audit_event("document", "written", "SUMMARY.md + DESIGN.md")],
    }


async def post_implementation_stage(state: RunState, ctx: RunContext) -> dict:
    """Run validation and documentation according to their DAG dependency."""
    tasks = state.get("tasks", [])
    test_after_docs = stage_depends_on(tasks, "test", "document")
    docs_after_test = stage_depends_on(tasks, "document", "test")
    if docs_after_test:
        test_result = await test_stage(state, ctx)
        if not test_result.get("test_passed"):
            return test_result
        results = [test_result, await document_stage(
            {**state, **test_result}, ctx)]
    elif test_after_docs:
        docs_result = await document_stage(state, ctx)
        results = [docs_result, await test_stage({**state, **docs_result}, ctx)]
    else:
        results = list(await asyncio.gather(
            test_stage(state, ctx), document_stage(state, ctx)))

    combined = {}
    merged_tasks = {task["id"]: dict(task) for task in tasks}
    for result in results:
        for task in result.get("tasks", []):
            if task.get("status") == "done":
                merged_tasks[task["id"]] = dict(task)
        for key, value in result.items():
            if key == "tasks":
                continue
            if key == "audit":
                combined.setdefault(key, []).extend(value)
            elif key == "artifacts":
                combined[key] = {**combined.get(key, {}), **value}
            else:
                combined[key] = value
    combined["tasks"] = list(merged_tasks.values())
    combined["current_stage"] = "post-implementation"
    return combined


# --------------------------------------------------------------------------
# Release stage + replan + safe stop
# --------------------------------------------------------------------------

async def release_stage(state: RunState, ctx: RunContext) -> dict:
    ctx.metrics.stage_start("release")
    checks = {
        "tests passed": bool(state.get("test_passed")),
        "design documented": bool(state.get("artifacts", {}).get("SUMMARY.md")),
        "approvals recorded": len(state.get("approvals", [])) >= 1,
        "no unresolved ambiguities": (
            not state.get("ambiguities") or bool(state.get("assumptions"))),
    }
    failed = [k for k, v in checks.items() if not v]
    if failed:
        ctx.metrics.stage_end("release", False)
        return {"status": "SAFE_STOPPED",
                "error": f"release checklist failed: {failed}",
                "audit": [audit_event("release", "checklist-failed", str(failed))]}
    ctx.metrics.stage_end("release", True)
    return {
        "current_stage": "release",
        "status": "COMPLETED",
        "tasks": _mark_tasks_done(state, "release"),
        "audit": [audit_event("release", "completed",
                              f"checklist green: {checks}")],
    }


async def replan_stage(state: RunState, ctx: RunContext) -> dict:
    """Rollback + re-plan. If the replan budget is exhausted, safe-stop."""
    print("[stage] replan: restoring workspace and evaluating recovery", flush=True)
    snapshot = state.get("snapshot", {})
    if not snapshot:
        return {"status": "SAFE_STOPPED",
                "error": "implementation failed before any workspace change; safe stop",
                "audit": [audit_event("replan", "no-rollback-needed",
                                      state.get("error") or "no transaction snapshot") ]}
    try:
        restore_snapshot(Path(snapshot["backup_dir"]), Path(state["work_dir"]),
                         snapshot["manifest"])
    except Exception as exc:
        return {"status": "SAFE_STOPPED",
                "error": f"rollback could not be verified: {exc}",
                "audit": [audit_event("replan", "rollback-failed", str(exc))]}
    ctx.metrics.rollbacks += 1

    if state.get("replans", 0) >= state.get("max_replans", 2):
        return {"status": "SAFE_STOPPED",
                "error": "replan budget exhausted (2) — safe stop",
                "audit": [audit_event("replan", "budget-exhausted",
                                      "2 replans used; stopping safely")]}
    if not ctx.llm.available:
        return {"status": "SAFE_STOPPED",
                "error": "validation failed and no LLM is available to produce a revised plan",
                "audit": [audit_event("replan", "no-revised-plan-provider",
                                      "workspace restored; stopped without repeating the same plan")]}
    revised_patch = _llm_replan_patch(ctx, state)
    if not revised_patch or revised_patch == state.get("proposed_patch"):
        return {"status": "SAFE_STOPPED",
                "error": "LLM did not produce a distinct revised patch; workspace restored",
                "audit": [audit_event("replan", "revised-plan-rejected",
                                      "empty or unchanged proposal")]}
    valid, problems = guardrails.validate_patch_text(
        revised_patch, allowed_roots=("shortener/",))
    if not valid:
        return {"status": "SAFE_STOPPED", "error": "; ".join(problems),
                "audit": [audit_event("replan", "revised-plan-rejected",
                                      "; ".join(problems))]}
    revised_path = Path(state["run_dir"]) / f"replan-{state['replans'] + 1}.patch"
    revised_path.write_text(revised_patch)
    if not _check_apply(Path(state["work_dir"]), revised_path):
        return {"status": "SAFE_STOPPED",
                "error": "revised patch does not apply to the restored workspace",
                "audit": [audit_event("replan", "revised-plan-rejected",
                                      "git apply --check failed") ]}

    ctx.metrics.replans += 1
    new_tasks = [dict(t) for t in state.get("tasks", [])]
    remediation_id = f"remediation-{state['replans'] + 1}"
    design_ids = [task["id"] for task in new_tasks if task["stage"] == "design"]
    new_tasks.append({"id": remediation_id,
                      "title": "Revise implementation using validation evidence",
                      "stage": "implement", "depends_on": design_ids,
                      "status": "pending"})
    for task in new_tasks:
        if task["stage"] in ("test", "document"):
            task["status"] = "pending"
            task["depends_on"] = list(dict.fromkeys(
                [*task.get("depends_on", []), remediation_id]))
    try:
        validate_lifecycle_graph(new_tasks)
    except ValueError as exc:
        return {"status": "SAFE_STOPPED",
                "error": f"revised task graph rejected: {exc}",
                "audit": [audit_event("replan", "revised-graph-rejected", str(exc))]}
    paths = _patch_files(revised_path)
    return {
        "replans": state.get("replans", 0) + 1,
        "status": "RUNNING",  # reset: the failed status must not loop the retry back here
        "error": None,
        "test_passed": False,
        "tasks": new_tasks,
        "proposed_patch": revised_patch,
        "proposal_summary": (
            f"Revised after validation failure: {state.get('error', '')}\n"
            f"Changed paths: {', '.join(paths)}\n"
            "Review the revised diff before retrying."),
        "decisions": [decision("agent", "re-plan after failure",
                               "rolled back to snapshot; retrying implement once")],
        "audit": [audit_event("replan", "rollback-and-replan",
                              f"rollback #{ctx.metrics.rollbacks}; replan "
                              f"#{ctx.metrics.replans}")],
    }


async def safe_stop_node(state: RunState, ctx: RunContext) -> dict:
    return {"status": "SAFE_STOPPED",
            "audit": [audit_event("safe-stop", "stopped",
                                  state.get("error") or "stopped by approval gate")]}
