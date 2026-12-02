"""Observability metrics for one orchestration run.

Tracked per the assignment: success rate, retry/rollback frequency, MTTR
(mean time to recovery after a failure), and end-to-end latency — plus
per-stage durations, tool-call counts and approval counts. Written to
``metrics.json`` in the run directory by the CLI.
"""

import time


class RunMetrics:
    def __init__(self) -> None:
        self.started_at = time.time()
        self.ended_at: float | None = None
        self.stage_durations: dict[str, float] = {}
        self._stage_started: dict[str, float] = {}
        self.tool_calls = 0
        self.tool_failures = 0
        self.retries = 0
        self.rollbacks = 0
        self.replans = 0
        self.approvals = 0
        self.stages_attempted = 0
        self.stages_passed = 0
        self.failure_time: float | None = None
        self.recovery_time: float | None = None

    def stage_start(self, name: str) -> None:
        self._stage_started[name] = time.time()
        self.stages_attempted += 1

    def stage_end(self, name: str, passed: bool) -> None:
        started = self._stage_started.pop(name, self.started_at)
        self.stage_durations[name] = round(time.time() - started, 3)
        if passed:
            self.stages_passed += 1

    def record_failure(self) -> None:
        if self.failure_time is None:
            self.failure_time = time.time()

    def record_recovery(self) -> None:
        if self.failure_time is not None and self.recovery_time is None:
            self.recovery_time = time.time()

    @property
    def mttr_seconds(self) -> float | None:
        if self.failure_time is not None and self.recovery_time is not None:
            return round(self.recovery_time - self.failure_time, 3)
        return None

    def finish(self) -> dict:
        self.ended_at = time.time()
        total = round(self.ended_at - self.started_at, 3)
        return {
            "end_to_end_latency_seconds": total,
            "success_rate": round(
                self.stages_passed / max(self.stages_attempted, 1), 3),
            "stages_attempted": self.stages_attempted,
            "stages_passed": self.stages_passed,
            "stage_durations_seconds": self.stage_durations,
            "tool_calls": self.tool_calls,
            "tool_failures": self.tool_failures,
            "retries": self.retries,
            "rollbacks": self.rollbacks,
            "replans": self.replans,
            "approvals": self.approvals,
            "mttr_seconds": self.mttr_seconds,
        }
