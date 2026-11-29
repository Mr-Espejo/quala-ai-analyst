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
    ChatMode,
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
    mode: NotRequired[ChatMode]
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
    agent_route: NotRequired[Literal[
        "query_sales",
        "search_sources",
        "read_source",
        "compare_report",
        "answer",
        "clarify",
        "out_of_scope",
        "finalize",
        "error",
        "retry",
    ]]
    agent_action: NotRequired[Any]
    agent_observations: NotRequired[list[dict[str, Any]]]
    agent_results: NotRequired[dict[str, Any]]
    agent_evidence: NotRequired[dict[str, Any]]
    agent_references: NotRequired[dict[str, str]]
    agent_tool_steps: NotRequired[list[str]]
    agent_error: NotRequired[str | None]
    agent_error_kind: NotRequired[str | None]
    agent_provider_error_status: NotRequired[int | None]
    agent_retry_count: NotRequired[int]
    agent_decision_count: NotRequired[int]
    agent_tool_call_count: NotRequired[int]
    agent_previous_calls: NotRequired[list[str]]
    agent_repaired_output: NotRequired[bool]
    agent_numeric_references: NotRequired[dict[str, str]]
    agent_report: NotRequired[tuple[Any, ...]]
    agent_displayed_results: NotRequired[list[str] | None]
    agent_status: NotRequired[str]
    agent_summary: NotRequired[str]
    agent_claims: NotRequired[Any]
    agent_citation_checks: NotRequired[tuple[CitationValidation, ...]]
    agent_provider: NotRequired[str | None]
    agent_model: NotRequired[str | None]
    agent_mode_context: NotRequired[dict[str, Any]]
    agent_response: NotRequired[Any]
    agent_earlier: NotRequired[list[dict[str, Any]]]
    agent_source_catalog: NotRequired[list[str]]


WorkflowNode = Callable[[WorkflowState], Mapping[str, object]]


def build_assistant_graph(
    nodes: Mapping[str, WorkflowNode],
    agentic_nodes: Mapping[str, WorkflowNode] | None = None,
):
    """Compile the assistant's explicit, branch-aware workflow.

    Expected node keys are ``interpret``, ``validate``, ``calculate``,
    ``retrieve``, ``synthesize``, ``validate_citations``, ``handle_error``, and
    ``finalize``. Node code is kept in ``AssistantService`` to reuse its trusted
    operations and validators.
    """

    graph = StateGraph(WorkflowState)

    if agentic_nodes is not None:
        required_agentic_nodes = (
            "agent_decide",
            "agent_execute_tool",
            "agent_validate_answer",
            "agent_handle_error",
            "agent_finalize",
        )
        missing = [name for name in required_agentic_nodes if name not in agentic_nodes]
        if missing:
            raise ValueError(
                "Faltan nodos agentic requeridos: " + ", ".join(missing)
            )

        for name in required_agentic_nodes:
            graph.add_node(name, agentic_nodes[name])

        graph.add_edge(START, "agent_decide")
        graph.add_conditional_edges(
            "agent_decide",
            _route_after_agent_decision,
            {
                "query_sales": "agent_execute_tool",
                "search_sources": "agent_execute_tool",
                "read_source": "agent_execute_tool",
                "compare_report": "agent_execute_tool",
                "answer": "agent_validate_answer",
                "finalize": "agent_finalize",
                "error": "agent_handle_error",
                "retry": "agent_decide",
            },
        )
        for stage in ("agent_execute_tool", "agent_validate_answer"):
            graph.add_conditional_edges(
                stage,
                _route_after_agent_stage,
                {
                    "retry": "agent_decide",
                    "error": "agent_handle_error",
                    "finalize": "agent_finalize",
                },
            )
        graph.add_edge("agent_handle_error", "agent_finalize")
        graph.add_edge("agent_finalize", END)
        return graph.compile()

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


def _route_after_agent_decision(state: WorkflowState) -> str:
    """Route a validated agent action to a tool, answer check, or terminal path."""

    route = state.get("agent_route")
    if route in {"query_sales", "search_sources", "read_source", "compare_report"}:
        return route
    if route == "answer":
        return "answer"
    if route in {"clarify", "out_of_scope", "finalize"}:
        return "finalize"
    if route == "retry":
        return "retry"
    return "error"


def _route_after_agent_stage(state: WorkflowState) -> str:
    """After a tool or answer check, retry only through the decision node."""

    route = state.get("agent_route")
    if route == "retry":
        return "retry"
    if route == "error":
        return "error"
    return "finalize"
