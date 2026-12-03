import asyncio
from pathlib import Path

from orchestrator.metrics import RunMetrics
from orchestrator.scenarios import SCENARIOS
from orchestrator.stages import RunContext, document_stage


def test_document_stage_writes_unicode_requirement_as_utf8(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    scenario = SCENARIOS["greenfield"]
    state = {
        "scenario": "greenfield",
        "run_id": "test-run",
        "normalized_requirement": "Requirement flow: design → implementation → release",
        "ambiguities": [],
        "assumptions": [],
        "design": {"components": [], "decisions": [], "risks": []},
        "changed_files": [],
        "acceptance": [],
        "artifacts": {},
        "tasks": [dict(task) for task in scenario["tasks"]],
        "run_dir": str(run_dir),
    }
    context = RunContext(
        llm=None, mcp=None, metrics=RunMetrics(), repo_root=str(tmp_path),
        run_dir=run_dir, work_dir=tmp_path / "work", port=8081,
        scenario_def=scenario)

    result = asyncio.run(document_stage(state, context))

    summary = (run_dir / "SUMMARY.md").read_bytes().decode("utf-8")
    assert "design → implementation → release" in summary
    assert Path(result["artifacts"]["DESIGN.md"]).read_bytes().decode("utf-8")
