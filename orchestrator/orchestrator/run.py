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
                       run_dir: Path) -> dict:
    scenario = SCENARIOS[scenario_name]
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
                if auto_approve:
                    answer = True
                else:
                    answer = input("Approve? [y/N] ").strip().lower() == "y"
                result = await graph.ainvoke(Command(resume=answer), config)

    final = dict(result)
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
    parser.add_argument("--scenario", required=True,
                        choices=list(SCENARIOS),
                        help="scenario to run")
    parser.add_argument("--work-dir", required=True,
                        help="scratch work dir (repo copy at the scenario base state)")
    parser.add_argument("--port", type=int, default=None,
                        help="port for the shortener service (default: per-scenario)")
    parser.add_argument("--auto-approve", action="store_true",
                        help="auto-approve human gates (demo mode; recorded in audit)")
    parser.add_argument("--run-dir", default=None,
                        help="where to write run artifacts (default: runs/<scenario>-<ts>)")
    parser.add_argument("--repo-root", default=None,
                        help="repo root (default: inferred from this file)")
    args = parser.parse_args()

    repo_root = Path(args.repo_root) if args.repo_root else \
        Path(__file__).resolve().parent.parent.parent
    port = args.port or SCENARIOS[args.scenario]["port"]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.run_dir) if args.run_dir else \
        repo_root / "runs" / f"{args.scenario}-{stamp}"
    result = asyncio.run(run_scenario(
        args.scenario, Path(args.work_dir), port, args.auto_approve,
        repo_root, run_dir))
    print(f"[run] artifacts: {result['run_dir']}")
    sys.exit(0 if result["state"].get("status") == "COMPLETED" else 1)


if __name__ == "__main__":
    main()
