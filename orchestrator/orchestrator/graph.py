"""LangGraph wiring for the SDLC orchestration.

Control flow (non-linear, stateful — not a simple linear chain):

    requirement -> design -> [approval] -> implement -> test
       ^                         |            |   |
       |                         |            |   +-- pass --> document -> [approval] -> release -> END
       |                         |            +-- fail -> replan --+--> implement (bounded)
       |                         +-- declined -> safe-stop -> END  +-- budget out -> safe-stop

Re-planning is a first-class path: a failed test rolls the change back to
its snapshot, adds a remediation task, and retries implementation — at most
``max_replans`` times — before a safe stop.
"""

from functools import partial

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from . import stages
from .state import RunState


def build_graph(ctx: stages.RunContext):
    graph = StateGraph(RunState)

    graph.add_node("requirement",
                   partial(stages.requirement_stage, ctx=ctx))
    graph.add_node("design",
                   partial(stages.design_stage, ctx=ctx))
    graph.add_node("approve_implement",
                   stages.make_approval_node(
                       ctx, "apply-change-plan",
                       "Apply the change plan to the work dir (writes code)"))
    graph.add_node("implement",
                   partial(stages.implement_stage, ctx=ctx))
    graph.add_node("post_implementation",
                   partial(stages.post_implementation_stage, ctx=ctx))
    graph.add_node("replan",
                   partial(stages.replan_stage, ctx=ctx))
    graph.add_node("approve_release",
                   stages.make_approval_node(
                       ctx, "mark-release-ready",
                       "Mark the run release-ready (final human approval)"))
    graph.add_node("release",
                   partial(stages.release_stage, ctx=ctx))
    graph.add_node("safe_stop",
                   partial(stages.safe_stop_node, ctx=ctx))

    graph.set_entry_point("requirement")
    graph.add_conditional_edges(
        "requirement",
        lambda s: "safe_stop" if s.get("status") == "FAILED" else "design",
        {"design": "design", "safe_stop": "safe_stop"})
    graph.add_conditional_edges(
        "design",
        lambda s: "safe_stop" if s.get("status") == "FAILED" else "approve_implement",
        {"approve_implement": "approve_implement", "safe_stop": "safe_stop"})
    graph.add_conditional_edges(
        "approve_implement",
        lambda s: "implement" if s.get("approved") else "safe_stop",
        {"implement": "implement", "safe_stop": "safe_stop"})
    graph.add_conditional_edges(
        "implement",
        lambda s: "post_implementation" if s.get("status") != "FAILED" else "replan",
        {"post_implementation": "post_implementation", "replan": "replan"})
    graph.add_conditional_edges(
        "post_implementation",
        lambda s: "approve_release" if s.get("test_passed") else "replan",
        {"approve_release": "approve_release", "replan": "replan"})
    graph.add_conditional_edges(
        "replan",
        lambda s: "safe_stop" if s.get("status") == "SAFE_STOPPED" else "approve_implement",
        {"approve_implement": "approve_implement", "safe_stop": "safe_stop"})
    graph.add_conditional_edges(
        "approve_release",
        lambda s: "release" if s.get("approved") else "safe_stop",
        {"release": "release", "safe_stop": "safe_stop"})
    graph.add_edge("release", END)
    graph.add_edge("safe_stop", END)

    return graph.compile(checkpointer=MemorySaver())
