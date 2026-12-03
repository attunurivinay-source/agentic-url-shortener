import asyncio
import json
from pathlib import Path

from orchestrator.metrics import RunMetrics
from orchestrator.stages import RunContext, requirement_stage
from orchestrator.state import new_run_state


class StubLLM:
    available = True

    def __init__(self, response, last_error=None):
        self.response = response
        self.last_error = last_error

    def complete(self, prompt, system=None, max_tokens=2048):
        return self.response


def _plan():
    return {
        "normalized": "Add bounded link expiry and return 410 after expiration.",
        "ambiguities": [],
        "questions": [],
        "assumptions": [],
        "acceptance": ["Expired links return HTTP 410."],
        "tasks": [
            {"id": "req", "title": "Clarify expiry", "stage": "requirement", "depends_on": []},
            {"id": "design", "title": "Design expiry", "stage": "design", "depends_on": ["req"]},
            {"id": "impl", "title": "Implement expiry", "stage": "implement", "depends_on": ["design"]},
            {"id": "test", "title": "Test expiry", "stage": "test", "depends_on": ["impl"]},
            {"id": "docs", "title": "Document expiry", "stage": "document", "depends_on": ["impl"]},
            {"id": "release", "title": "Release review", "stage": "release", "depends_on": ["test", "docs"]},
        ],
    }


def _context(tmp_path, llm):
    return RunContext(
        llm=llm, mcp=None, metrics=RunMetrics(), repo_root=str(tmp_path),
        run_dir=tmp_path / "run", work_dir=tmp_path / "work", port=8084,
        scenario_def={"title": "Custom requirement"})


def _state(tmp_path):
    return new_run_state(
        scenario="custom", requirement_raw="Add bounded link expiry.",
        change_plan={"kind": "llm_patch"}, work_dir=str(tmp_path / "work"),
        repo_root=str(tmp_path), run_dir=str(tmp_path / "run"),
        auto_approve=False)


def test_custom_requirement_builds_validated_task_graph(tmp_path):
    response = "Plan follows:\n" + json.dumps(_plan())
    result = asyncio.run(requirement_stage(
        _state(tmp_path), _context(tmp_path, StubLLM(response))))

    assert result["normalized_requirement"].startswith("Add bounded")
    assert result["acceptance"] == ["Expired links return HTTP 410."]
    assert result["tasks"][0]["status"] == "done"
    assert result["tasks"][-1]["status"] == "pending"


def test_custom_requirement_rejects_invalid_graph_before_changes(tmp_path):
    plan = _plan()
    plan["tasks"][-1]["depends_on"] = ["impl"]
    result = asyncio.run(requirement_stage(
        _state(tmp_path), _context(tmp_path, StubLLM(json.dumps(plan)))))

    assert result["status"] == "FAILED"
    assert "release task release must depend" in result["error"]
    assert not (tmp_path / "work").exists()


def test_custom_requirement_without_provider_fails_closed(tmp_path):
    llm = StubLLM("")
    llm.available = False
    result = asyncio.run(requirement_stage(
        _state(tmp_path), _context(tmp_path, llm)))

    assert result["status"] == "FAILED"
    assert "need an LLM provider" in result["error"]


def test_custom_requirement_reports_provider_failure(tmp_path):
    llm = StubLLM(None, last_error="HTTP 400: model is unavailable")
    result = asyncio.run(requirement_stage(
        _state(tmp_path), _context(tmp_path, llm)))

    assert result["status"] == "FAILED"
    assert "HTTP 400: model is unavailable" in result["error"]
    assert result["audit"][0]["detail"] == "HTTP 400: model is unavailable"


def test_custom_requirement_rejects_malformed_acceptance_schema(tmp_path):
    plan = _plan()
    plan["acceptance"] = "Expired links return HTTP 410."
    result = asyncio.run(requirement_stage(
        _state(tmp_path), _context(tmp_path, StubLLM(json.dumps(plan)))))

    assert result["status"] == "FAILED"
    assert "acceptance must be an array" in result["error"]
