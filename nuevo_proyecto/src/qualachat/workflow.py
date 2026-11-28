"""Explicit LangGraph orchestration for the Brío assistant.

The graph coordinates typed stages; it does not give the language model tools,
SQL access, or an execution environment. Stage handlers are supplied by
``AssistantService`` so deterministic analytics and evidence retrieval remain
owned by the existing backend.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from qualachat.analytics import ComparisonResult, RankingResult
from qualachat.contracts import (
    Dimension,
    ExplanationDraft,
    IntentPlan,
    Metric,
    QueryOperation,
    SessionContext,
)
from qualachat.documents import CitationValidation, EvidenceChunk


WorkflowRoute = Literal[
    "continue",
    "partial",
    "clarification",
    "out_of_scope",
    "error",
    "synthesize",
    "finalize",
]


class WorkflowState(TypedDict):
    """Typed per-request state shared by graph nodes."""

    question: str
    context: SessionContext | None
    plan: NotRequired[IntentPlan | None]
    filters: NotRequired[dict[str, str]]
    metric: NotRequired[Metric]
    group_by: NotRequired[tuple[Dimension, ...]]
    operations: NotRequired[frozenset[QueryOperation]]
    needs_documents: NotRequired[bool]
    analysis: NotRequired[ComparisonResult | RankingResult | None]
    evidence: NotRequired[list[EvidenceChunk]]
    report_comparison: NotRequired[tuple[Any, ...]]
    explanation: NotRequired[ExplanationDraft | None]
    citation_checks: NotRequired[tuple[CitationValidation, ...]]
    warnings: NotRequired[list[str]]
    status: NotRequired[str]
    route: NotRequired[WorkflowRoute]
    summary: NotRequired[str]
    clarification_question: NotRequired[str | None]
    out_of_scope_reason: NotRequired[str | None]
    error_message: NotRequired[str | None]
    provider_error_status: NotRequired[int | None]
    error_kind: NotRequired[str | None]
    provider: NotRequired[str | None]
    model: NotRequired[str | None]
    next_context: NotRequired[SessionContext | None]
    completed_at_utc: NotRequired[str]
    response: NotRequired[Any]


WorkflowNode = Callable[[WorkflowState], Mapping[str, object]]


def build_assistant_graph(nodes: Mapping[str, WorkflowNode]):
    """Compile the assistant's explicit, branch-aware workflow.

    Expected node keys are ``interpret``, ``validate``, ``calculate``,
    ``retrieve``, ``synthesize``, ``validate_citations``, ``handle_error``, and
    ``finalize``. Node code is kept in ``AssistantService`` to reuse its trusted
    operations and validators.
    """

    graph = StateGraph(WorkflowState)
    graph.add_node("interpret", nodes["interpret"])
    graph.add_node("validate", nodes["validate"])
    graph.add_node("calculate", nodes["calculate"])
    graph.add_node("retrieve", nodes["retrieve"])
    graph.add_node("synthesize", nodes["synthesize"])
    graph.add_node("validate_citations", nodes["validate_citations"])
    graph.add_node("handle_error", nodes["handle_error"])
    graph.add_node("finalize", nodes["finalize"])

    graph.add_edge(START, "interpret")
    graph.add_conditional_edges(
        "interpret",
        _route_after_interpretation,
        {
            "continue": "validate",
            "clarification": "finalize",
            "out_of_scope": "finalize",
            "partial": "handle_error",
            "error": "handle_error",
        },
    )
    graph.add_conditional_edges(
        "validate",
        _route_after_validation,
        {
            "continue": "calculate",
            "clarification": "finalize",
            "partial": "handle_error",
            "error": "handle_error",
        },
    )
    graph.add_edge("calculate", "retrieve")
    graph.add_conditional_edges(
        "retrieve",
        _route_after_retrieval,
        {
            "synthesize": "synthesize",
            "finalize": "finalize",
            "partial": "handle_error",
            "error": "handle_error",
        },
    )
    graph.add_edge("synthesize", "validate_citations")
    graph.add_conditional_edges(
        "validate_citations",
        _route_after_synthesis,
        {"finalize": "finalize", "partial": "handle_error", "error": "handle_error"},
    )
    graph.add_edge("handle_error", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


def _route_after_interpretation(state: WorkflowState) -> WorkflowRoute:
    route = state.get("route")
    if route in {"clarification", "out_of_scope", "partial", "error"}:
        return route
    return "continue"


def _route_after_validation(state: WorkflowState) -> WorkflowRoute:
    route = state.get("route")
    if route in {"clarification", "partial", "error"}:
        return route
    return "continue"


def _route_after_retrieval(state: WorkflowState) -> WorkflowRoute:
    route = state.get("route")
    if route in {"partial", "error"}:
        return route
    if state.get("evidence"):
        return "synthesize"
    return "finalize"


def _route_after_synthesis(state: WorkflowState) -> WorkflowRoute:
    route = state.get("route")
    return route if route in {"partial", "error"} else "finalize"
