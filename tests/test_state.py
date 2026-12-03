import pytest

from orchestrator.state import (ready_tasks, stage_depends_on, topological_order,
                                validate_lifecycle_graph, validate_task_graph)
from orchestrator.scenarios import SCENARIOS


def _tasks():
    return [
        {"id": "a", "depends_on": [], "status": "pending"},
        {"id": "b", "depends_on": ["a"], "status": "pending"},
        {"id": "c", "depends_on": ["a"], "status": "pending"},
        {"id": "d", "depends_on": ["b", "c"], "status": "pending"},
    ]


def test_topological_order_respects_dependencies():
    order = [t["id"] for t in topological_order(_tasks())]
    assert order.index("a") < order.index("b") < order.index("d")
    assert order.index("a") < order.index("c") < order.index("d")


def test_topological_order_rejects_cycles():
    tasks = [{"id": "a", "depends_on": ["b"]}, {"id": "b", "depends_on": ["a"]}]
    with pytest.raises(ValueError, match="cycle"):
        topological_order(tasks)


def test_topological_order_rejects_unknown_dependency():
    with pytest.raises(ValueError, match="unknown task"):
        topological_order([{"id": "a", "depends_on": ["nope"]}])


def test_ready_tasks_is_the_parallel_frontier():
    tasks = _tasks()
    assert [t["id"] for t in ready_tasks(tasks)] == ["a"]
    tasks[0]["status"] = "done"
    assert [t["id"] for t in ready_tasks(tasks)] == ["b", "c"]
    tasks[1]["status"] = "done"
    assert [t["id"] for t in ready_tasks(tasks)] == ["c"]


def test_validate_task_graph_checks_schema_and_returns_dependency_order():
    tasks = [
        {"id": "build", "title": "Build", "stage": "implement",
         "depends_on": ["design"]},
        {"id": "design", "title": "Design", "stage": "design",
         "depends_on": []},
    ]
    assert [task["id"] for task in validate_task_graph(tasks)] == [
        "design", "build"]


def test_validate_task_graph_rejects_bad_stage_and_duplicate_ids():
    with pytest.raises(ValueError, match="unsupported stage"):
        validate_task_graph([
            {"id": "a", "title": "A", "stage": "shell", "depends_on": []}])
    task = {"id": "a", "title": "A", "stage": "design", "depends_on": []}
    with pytest.raises(ValueError, match="duplicate task id"):
        validate_task_graph([task, dict(task)])


def test_lifecycle_graph_allows_parallel_test_and_document_branches():
    tasks = [
        {"id": "req", "title": "Requirement", "stage": "requirement", "depends_on": []},
        {"id": "design", "title": "Design", "stage": "design", "depends_on": ["req"]},
        {"id": "impl", "title": "Implement", "stage": "implement", "depends_on": ["design"]},
        {"id": "test", "title": "Test", "stage": "test", "depends_on": ["impl"]},
        {"id": "docs", "title": "Docs", "stage": "document", "depends_on": ["impl"]},
        {"id": "release", "title": "Release", "stage": "release",
         "depends_on": ["test", "docs"]},
    ]
    validate_lifecycle_graph(tasks)
    assert not stage_depends_on(tasks, "test", "document")
    assert not stage_depends_on(tasks, "document", "test")


def test_lifecycle_graph_rejects_missing_gate_dependency():
    tasks = [
        {"id": stage, "title": stage, "stage": stage, "depends_on": []}
        for stage in ("requirement", "design", "implement", "test", "document", "release")
    ]
    with pytest.raises(ValueError, match="design task design must depend"):
        validate_lifecycle_graph(tasks)


def test_builtin_scenario_graphs_pass_lifecycle_validation():
    for scenario in SCENARIOS.values():
        validate_lifecycle_graph(scenario["tasks"])
