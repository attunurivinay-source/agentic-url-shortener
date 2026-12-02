import time

from orchestrator.metrics import RunMetrics


def test_success_rate_and_latency():
    m = RunMetrics()
    m.stage_start("requirement")
    m.stage_end("requirement", True)
    m.stage_start("design")
    m.stage_end("design", False)
    out = m.finish()
    assert out["stages_attempted"] == 2
    assert out["stages_passed"] == 1
    assert out["success_rate"] == 0.5
    assert out["end_to_end_latency_seconds"] >= 0


def test_mttr_only_when_failure_and_recovery():
    m = RunMetrics()
    assert m.mttr_seconds is None
    m.record_failure()
    time.sleep(0.05)
    m.record_recovery()
    assert m.mttr_seconds is not None and m.mttr_seconds >= 0.05
    assert m.finish()["mttr_seconds"] == m.mttr_seconds
