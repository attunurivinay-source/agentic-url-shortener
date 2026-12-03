import asyncio

from orchestrator import stages


def _tasks(test_depends_on=None, document_depends_on=None):
    return [
        {"id": "req", "title": "Requirement", "stage": "requirement",
         "depends_on": [], "status": "done"},
        {"id": "design", "title": "Design", "stage": "design",
         "depends_on": ["req"], "status": "done"},
        {"id": "impl", "title": "Implement", "stage": "implement",
         "depends_on": ["design"], "status": "done"},
        {"id": "test", "title": "Test", "stage": "test",
         "depends_on": test_depends_on or ["impl"], "status": "pending"},
        {"id": "docs", "title": "Docs", "stage": "document",
         "depends_on": document_depends_on or ["impl"], "status": "pending"},
        {"id": "release", "title": "Release", "stage": "release",
         "depends_on": ["test", "docs"], "status": "pending"},
    ]


def test_independent_tasks_run_concurrently(monkeypatch):
    started = set()
    both_started = asyncio.Event()

    async def fake_test(state, ctx):
        started.add("test")
        if len(started) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=1)
        return {"test_passed": True, "audit": []}

    async def fake_document(state, ctx):
        started.add("document")
        if len(started) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=1)
        return {"artifacts": {"summary": "done"}, "audit": []}

    monkeypatch.setattr(stages, "test_stage", fake_test)
    monkeypatch.setattr(stages, "document_stage", fake_document)
    result = asyncio.run(stages.post_implementation_stage(
        {"tasks": _tasks()}, object()))

    assert started == {"test", "document"}
    assert result["test_passed"]
    assert result["artifacts"] == {"summary": "done"}


def test_task_dependency_orders_documentation_after_tests(monkeypatch):
    calls = []

    async def fake_test(state, ctx):
        calls.append("test")
        return {"test_passed": True, "audit": []}

    async def fake_document(state, ctx):
        calls.append("document")
        return {"artifacts": {}, "audit": []}

    monkeypatch.setattr(stages, "test_stage", fake_test)
    monkeypatch.setattr(stages, "document_stage", fake_document)
    asyncio.run(stages.post_implementation_stage(
        {"tasks": _tasks(document_depends_on=["impl", "test"])}, object()))

    assert calls == ["test", "document"]
