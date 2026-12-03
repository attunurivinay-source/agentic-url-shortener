"""Run state for the orchestration graph.

State is plain JSON-able data (LangGraph checkpoints it). Lists that grow
across stages use the ``add`` reducer so parallel updates append safely.
The MCP client, LLM client and metrics collector live in the run *context*,
not in state — they are not checkpointable.
"""

import operator
import time
import uuid
from typing import Annotated, Any, TypedDict


class RunState(TypedDict, total=False):
    run_id: str
    scenario: str
    requirement_raw: str
    normalized_requirement: str
    acceptance: list
    proposed_patch: str
    proposal_summary: str
    ambiguities: Annotated[list, operator.add]
    questions: Annotated[list, operator.add]
    assumptions: Annotated[list, operator.add]
    # Task dependency graph: {id, title, stage, depends_on, status}
    tasks: list
    design: dict
    decisions: Annotated[list, operator.add]
    audit: Annotated[list, operator.add]
    approvals: Annotated[list, operator.add]
    artifacts: dict
    mcp_calls: Annotated[list, operator.add]
    status: str  # RUNNING | COMPLETED | SAFE_STOPPED | FAILED
    current_stage: str
    approved: bool
    test_passed: bool
    retries: int
    replans: int
    max_replans: int
    error: str | None
    auto_approve: bool
    work_dir: str
    repo_root: str
    run_dir: str
    change_plan: dict
    snapshot: dict  # path -> original file content (for rollback)
    changed_files: list
    failure_time: float | None
    recovery_time: float | None


def new_run_state(scenario: str, requirement_raw: str, change_plan: dict,
                  work_dir: str, repo_root: str, run_dir: str,
                  auto_approve: bool) -> RunState:
    return RunState(
        run_id=f"{scenario}-{uuid.uuid4().hex[:8]}",
        scenario=scenario,
        requirement_raw=requirement_raw,
        normalized_requirement="",
        acceptance=[],
        proposed_patch="",
        proposal_summary="",
        ambiguities=[],
        questions=[],
        assumptions=[],
        tasks=[],
        design={},
        decisions=[],
        audit=[],
        approvals=[],
        artifacts={},
        mcp_calls=[],
        status="RUNNING",
        current_stage="requirement",
        approved=False,
        test_passed=False,
        retries=0,
        replans=0,
        max_replans=2,
        error=None,
        auto_approve=auto_approve,
        work_dir=work_dir,
        repo_root=repo_root,
        run_dir=run_dir,
        change_plan=change_plan,
        snapshot={},
        changed_files=[],
        failure_time=None,
        recovery_time=None,
    )


def audit_event(stage: str, event: str, detail: str = "") -> dict:
    """One audit-grade trace event. Every stage transition, gate decision,
    tool call, retry and approval appends one of these."""
    return {"ts": time.time(), "stage": stage, "event": event, "detail": detail}


def decision(who: str, what: str, rationale: str) -> dict:
    """One entry in the decision lineage — who/what decided, and why."""
    return {"ts": time.time(), "who": who, "what": what, "rationale": rationale}


def topological_order(tasks: list) -> list:
    """Order tasks so dependencies come first. Raises on cycles — a cycle
    in the task graph is a planning defect, not something to run."""
    by_id = {t["id"]: t for t in tasks}
    if len(by_id) != len(tasks):
        raise ValueError("duplicate task id")
    visited, order, stack = set(), [], set()

    def visit(task_id: str) -> None:
        if task_id in stack:
            raise ValueError(f"cycle in task graph at {task_id}")
        if task_id in visited:
            return
        stack.add(task_id)
        for dep in by_id[task_id].get("depends_on", []):
            if dep not in by_id:
                raise ValueError(f"task {task_id} depends on unknown task {dep}")
            visit(dep)
        stack.discard(task_id)
        visited.add(task_id)
        order.append(by_id[task_id])

    for task in tasks:
        visit(task["id"])
    return order


def validate_task_graph(tasks: list) -> list:
    """Validate the task schema and return its dependency-respecting order."""
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("task graph must contain at least one task")
    allowed_stages = {"requirement", "design", "implement", "test",
                      "document", "release"}
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError("each task must be an object")
        if not isinstance(task.get("id"), str) or not task["id"].strip():
            raise ValueError("each task needs a non-empty id")
        if not isinstance(task.get("title"), str) or not task["title"].strip():
            raise ValueError(f"task {task['id']} needs a title")
        if task.get("stage") not in allowed_stages:
            raise ValueError(f"task {task['id']} has an unsupported stage")
        dependencies = task.get("depends_on", [])
        if not isinstance(dependencies, list) or any(
                not isinstance(dependency, str) for dependency in dependencies):
            raise ValueError(f"task {task['id']} dependencies must be a list of ids")
    return topological_order(tasks)


def stage_depends_on(tasks: list, target_stage: str,
                     source_stage: str) -> bool:
    """Whether any task in target_stage has a transitive dependency on source_stage."""
    by_id = {task["id"]: task for task in tasks}

    def ancestors(task_id: str, seen: set[str]) -> set[str]:
        result = set()
        for dependency in by_id[task_id].get("depends_on", []):
            if dependency in seen:
                continue
            seen.add(dependency)
            result.add(dependency)
            result.update(ancestors(dependency, seen))
        return result

    for task in tasks:
        if task["stage"] == target_stage:
            if any(by_id[item]["stage"] == source_stage
                   for item in ancestors(task["id"], set())):
                return True
    return False


def validate_lifecycle_graph(tasks: list) -> list:
    """Require lifecycle gates while allowing independent test/doc branches."""
    ordered = validate_task_graph(tasks)
    required_edges = (("design", "requirement"),
                      ("implement", "design"),
                      ("test", "implement"),
                      ("document", "implement"),
                      ("release", "test"),
                      ("release", "document"))
    stages = {task["stage"] for task in tasks}
    for target, source in required_edges:
        if target not in stages or source not in stages:
            raise ValueError(f"task graph is missing required stage: {target} or {source}")
        by_id = {task["id"]: task for task in tasks}

        def ancestors(task_id: str, seen: set[str]) -> set[str]:
            result = set()
            for dependency in by_id[task_id].get("depends_on", []):
                if dependency in seen:
                    continue
                seen.add(dependency)
                result.add(dependency)
                result.update(ancestors(dependency, seen))
            return result

        for task in tasks:
            if task["stage"] != target:
                continue
            if not any(by_id[item]["stage"] == source
                       for item in ancestors(task["id"], set())):
                raise ValueError(
                    f"{target} task {task['id']} must depend on {source} tasks")
    if (stage_depends_on(tasks, "test", "document")
            and stage_depends_on(tasks, "document", "test")):
        raise ValueError("test and document dependencies contain a cycle")
    return ordered


def ready_tasks(tasks: list) -> list:
    """Tasks whose dependencies are all done — the parallel frontier."""
    done = {t["id"] for t in tasks if t.get("status") == "done"}
    return [t for t in tasks
            if t.get("status") in (None, "pending")
            and all(d in done for d in t.get("depends_on", []))]
