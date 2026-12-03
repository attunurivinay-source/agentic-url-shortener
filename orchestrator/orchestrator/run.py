"""CLI entry point for the orchestrator.

Usage (from the repo root):

    .venv/bin/python -m orchestrator.run --scenario greenfield \
        --work-dir /tmp/scratch-greenfield --port 8081 --auto-approve

    .venv/bin/python -m orchestrator.run --scenario brownfield \
        --work-dir /tmp/scratch-brownfield --port 8082   # interactive approvals

The run directory (runs/<scenario>-<timestamp>/) receives SUMMARY.md,
DESIGN.md, metrics.json, audit.jsonl and service.log. The service is
stopped when the run ends.
"""

import argparse
import asyncio
import json
import shutil
import sys
import time
from pathlib import Path

from langgraph.types import Command

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from orchestrator import stages  # noqa: E402
from orchestrator.graph import build_graph  # noqa: E402
from orchestrator.llm import LLMClient  # noqa: E402
from orchestrator.mcp_client import ShortenerMCP  # noqa: E402
from orchestrator.metrics import RunMetrics  # noqa: E402
from orchestrator.scenarios import SCENARIOS  # noqa: E402
from orchestrator.state import new_run_state  # noqa: E402


async def run_scenario(scenario_name: str, work_dir: Path, port: int,
                       auto_approve: bool, repo_root: Path,
                       run_dir: Path,
                       scenario_definition: dict | None = None) -> dict:
    scenario = scenario_definition or SCENARIOS[scenario_name]
    run_dir.mkdir(parents=True, exist_ok=True)
    metrics = RunMetrics()
    llm = LLMClient()
    print(f"[run] scenario={scenario_name} llm={'on (' + llm.provider + ')' if llm.available else 'off — deterministic fallback'}")

    mcp = ShortenerMCP(
        ShortenerMCP.default_server_path(str(repo_root)),
        shortener_base_url=f"http://localhost:{port}",
        shortener_dir=str(work_dir / "shortener"))
    ctx = stages.RunContext(
        llm=llm, mcp=mcp, metrics=metrics, repo_root=str(repo_root),
        run_dir=run_dir, work_dir=work_dir, port=port,
        scenario_def=scenario)

    state = new_run_state(
        scenario=scenario_name,
        requirement_raw=scenario["requirement"],
        change_plan=scenario["change_plan"],
        work_dir=str(work_dir), repo_root=str(repo_root),
        run_dir=str(run_dir), auto_approve=auto_approve)
    graph = build_graph(ctx)
    config = {"configurable": {"thread_id": state["run_id"]}}

    async with mcp:
        tools = await mcp.list_tools()
        print(f"[run] MCP tools available: {tools}")
        result = await graph.ainvoke(state, config)
        # Human-in-the-loop: resume from interrupts until the run ends.
        while "__interrupt__" in result:
            interrupts = result["__interrupt__"]
            for item in interrupts:
                payload = item.value or {}
                print(f"\n[approval needed] {payload.get('action')}: "
                      f"{payload.get('summary', '')}")
                if payload.get("diff"):
                    print("\nProposed diff:\n" + payload["diff"])
                if auto_approve:
                    answer = True
                else:
                    answer = input("Approve? [y/N] ").strip().lower() == "y"
                result = await graph.ainvoke(Command(resume=answer), config)

    final = dict(result)
    if final.get("error"):
        print(f"[run] error={final['error']}")
    if final.get("status") == "COMPLETED":
        shutil.rmtree(run_dir / ".rollback-snapshot", ignore_errors=True)
    metrics_data = metrics.finish()
    (run_dir / "metrics.json").write_text(json.dumps(metrics_data, indent=2))
    audit = final.get("audit", [])
    (run_dir / "audit.jsonl").write_text(
        "".join(json.dumps(event) + "\n" for event in audit))
    stages.stop_service(ctx)
    print(f"[run] status={final.get('status')} "
          f"latency={metrics_data['end_to_end_latency_seconds']}s "
          f"success_rate={metrics_data['success_rate']} "
          f"retries={metrics_data['retries']} rollbacks={metrics_data['rollbacks']}")
    return {"state": final, "metrics": metrics_data, "run_dir": str(run_dir)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Agentic SDLC orchestrator")
    request_group = parser.add_mutually_exclusive_group(required=True)
    request_group.add_argument("--scenario", choices=list(SCENARIOS),
                               help="run one of the built-in scenarios")
    request_group.add_argument("--requirement",
                               help="custom URL-shortener requirement (requires an LLM provider)")
    parser.add_argument("--work-dir", default=None,
                        help="scratch work dir (default: scenarios/output/custom/work for custom requests)")
    parser.add_argument("--port", type=int, default=None,
                        help="port for the shortener service (default: per-scenario)")
    approval_group = parser.add_mutually_exclusive_group()
    approval_group.add_argument("--interactive", action="store_true",
                                help="pause for human approval (default)")
    approval_group.add_argument("--auto-approve", action="store_true",
                                help="auto-approve human gates (demo mode; recorded in audit)")
    parser.add_argument("--run-dir", default=None,
                        help="where to write run artifacts (default: runs/<scenario>-<ts>)")
    parser.add_argument("--repo-root", default=None,
                        help="repo root (default: inferred from this file)")
    args = parser.parse_args()

    repo_root = (Path(args.repo_root) if args.repo_root else
                 Path(__file__).resolve().parent.parent.parent).resolve()
    custom = args.requirement is not None
    scenario_name = "custom" if custom else args.scenario
    scenario = ({
        "title": "Custom requirement",
        "port": 8084,
        "requirement": args.requirement,
        "change_plan": {"kind": "llm_patch"},
        "acceptance": [],
    } if custom else SCENARIOS[scenario_name])
    if custom and not args.requirement.strip():
        parser.error("--requirement must not be empty")
    if custom and not LLMClient().available:
        parser.error("--requirement needs ANTHROPIC_API_KEY, OPENAI_API_KEY, or HF_API_KEY")
    work_dir = Path(args.work_dir) if args.work_dir else (
        repo_root / "scenarios" / "output" / "custom" / "work"
        if custom else None)
    if work_dir is None:
        parser.error("--work-dir is required when using --scenario")
    work_dir = work_dir.resolve()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = (Path(args.run_dir).resolve() if args.run_dir else
               repo_root / "runs" / f"{scenario_name}-{stamp}")
    if custom:
        source = repo_root / "shortener"
        if not source.is_dir():
            parser.error(f"source shortener directory not found: {source}")
        if (work_dir == source or work_dir.is_relative_to(source)
                or source.is_relative_to(work_dir)):
            parser.error("custom work directory must not overlap the source shortener")
        target_dir = (work_dir / "shortener").resolve()
        if (target_dir == source or target_dir.is_relative_to(source)
                or source.is_relative_to(target_dir)):
            parser.error("custom target directory must be isolated from the source shortener")
        if (run_dir == work_dir or run_dir.is_relative_to(work_dir)
                or work_dir.is_relative_to(run_dir)):
            parser.error("run directory and work directory must be separate")
        if (run_dir == source or run_dir.is_relative_to(source)
                or source.is_relative_to(run_dir)):
            parser.error("run directory must not overlap the source shortener")
        if not (work_dir / "shortener").exists():
            work_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, work_dir / "shortener",
                            ignore=shutil.ignore_patterns("target", "data"))
    port = args.port or scenario["port"]
    result = asyncio.run(run_scenario(
        scenario_name, work_dir, port, args.auto_approve,
        repo_root, run_dir, scenario))
    print(f"[run] artifacts: {result['run_dir']}")
    sys.exit(0 if result["state"].get("status") == "COMPLETED" else 1)


if __name__ == "__main__":
    main()
