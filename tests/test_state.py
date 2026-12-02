import pytest

from orchestrator.state import ready_tasks, topological_order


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
