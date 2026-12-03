import asyncio
import io
import tarfile
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

from orchestrator.metrics import RunMetrics
from orchestrator.scenarios import SCENARIOS
from orchestrator.stages import RunContext, implement_stage
from orchestrator.state import new_run_state


class NoLLM:
    available = False


def test_materialize_implementation_completes_without_patch_variable(tmp_path, monkeypatch):
    archive_buffer = io.BytesIO()
    with tarfile.open(fileobj=archive_buffer, mode="w") as archive:
        content = b"<project/>"
        info = tarfile.TarInfo("shortener/pom.xml")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
    archive_bytes = archive_buffer.getvalue()

    def fake_run(command, **kwargs):
        return CompletedProcess(command, 0, stdout=archive_bytes, stderr=b"")

    monkeypatch.setattr("orchestrator.stages.subprocess.run", fake_run)
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    state = new_run_state(
        scenario="greenfield", requirement_raw=SCENARIOS["greenfield"]["requirement"],
        change_plan={"kind": "materialize", "source_ref": "greenfield-output"},
        work_dir=str(work_dir), repo_root=str(tmp_path), run_dir=str(run_dir),
        auto_approve=True)
    state["tasks"] = SCENARIOS["greenfield"]["tasks"]
    context = RunContext(
        llm=NoLLM(), mcp=None, metrics=RunMetrics(), repo_root=str(tmp_path),
        run_dir=run_dir, work_dir=work_dir, port=8081,
        scenario_def=SCENARIOS["greenfield"])

    result = asyncio.run(implement_stage(state, context))

    assert result["current_stage"] == "implement"
    assert result["proposed_patch"] == ""
    assert (work_dir / "shortener" / "pom.xml").read_bytes() == b"<project/>"
