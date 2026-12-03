import pytest
import asyncio
from types import SimpleNamespace

from orchestrator.metrics import RunMetrics
from orchestrator import stages
from orchestrator.stages import replan_stage
from orchestrator.workspace_transaction import create_snapshot, restore_snapshot


def test_workspace_snapshot_restores_and_verifies_tree(tmp_path):
    work = tmp_path / "work"
    backup = tmp_path / "backups" / "before"
    (work / "src").mkdir(parents=True)
    (work / "src" / "Main.java").write_bytes(b"original\x00bytes")
    manifest = create_snapshot(work, backup)

    (work / "src" / "Main.java").write_text("modified")
    (work / "new.txt").write_text("new")
    restore_snapshot(backup, work, manifest)

    assert (work / "src" / "Main.java").read_bytes() == b"original\x00bytes"
    assert not (work / "new.txt").exists()


def test_workspace_restore_fails_when_snapshot_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="snapshot is missing"):
        restore_snapshot(tmp_path / "missing", tmp_path / "work", {})


def test_replan_restores_workspace_and_validates_revised_plan(tmp_path, monkeypatch):
    work = tmp_path / "work"
    backup = tmp_path / "backup"
    work.mkdir()
    (work / "source.txt").write_text("before")
    manifest = create_snapshot(work, backup)
    (work / "source.txt").write_text("failed change")
    revised_patch = (
        "diff --git a/shortener/src/A.java b/shortener/src/A.java\n"
        "+++ b/shortener/src/A.java\n")
    monkeypatch.setattr(stages, "_llm_replan_patch", lambda _ctx, _state: revised_patch)
    monkeypatch.setattr(stages, "_check_apply", lambda _work, _patch: True)
    context = SimpleNamespace(metrics=RunMetrics(), llm=SimpleNamespace(available=True))
    tasks = [
        {"id": "req", "title": "Requirement", "stage": "requirement", "depends_on": [], "status": "done"},
        {"id": "design", "title": "Design", "stage": "design", "depends_on": ["req"], "status": "done"},
        {"id": "impl", "title": "Implement", "stage": "implement", "depends_on": ["design"], "status": "done"},
        {"id": "test", "title": "Test", "stage": "test", "depends_on": ["impl"], "status": "pending"},
        {"id": "docs", "title": "Docs", "stage": "document", "depends_on": ["impl"], "status": "done"},
        {"id": "release", "title": "Release", "stage": "release", "depends_on": ["test", "docs"], "status": "pending"},
    ]
    state = {
        "snapshot": {"backup_dir": str(backup), "manifest": manifest},
        "work_dir": str(work), "replans": 0, "max_replans": 2,
        "tasks": tasks, "run_id": "test-run", "error": "test failed",
        "run_dir": str(tmp_path), "proposed_patch": "previous patch",
    }

    result = asyncio.run(replan_stage(state, context))

    assert result["replans"] == 1
    assert result["status"] == "RUNNING"
    assert result["proposed_patch"] == revised_patch
    assert (work / "source.txt").read_text() == "before"
    assert context.metrics.rollbacks == 1
    assert next(task for task in result["tasks"] if task["id"] == "docs")["status"] == "pending"


def test_replan_budget_exhaustion_still_restores_workspace(tmp_path):
    work = tmp_path / "work"
    backup = tmp_path / "backup"
    work.mkdir()
    (work / "source.txt").write_text("before")
    manifest = create_snapshot(work, backup)
    (work / "source.txt").write_text("failed change")
    state = {
        "snapshot": {"backup_dir": str(backup), "manifest": manifest},
        "work_dir": str(work), "replans": 2, "max_replans": 2,
    }

    result = asyncio.run(replan_stage(state, SimpleNamespace(metrics=RunMetrics())))

    assert result["status"] == "SAFE_STOPPED"
    assert (work / "source.txt").read_text() == "before"
