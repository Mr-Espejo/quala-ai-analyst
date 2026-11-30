from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from qualachat.agents.protocol import AgentAction
from qualachat.contracts import ChatMode, Dimension, Metric, QueryFilters, SessionContext
from qualachat.service import AssistantResponse, AssistantService, ResponseStatus
from qualachat.storage import default_sources_dir, ingest_sales_csv
from test_multibrand_reference import T1_MONTHS, T2_MONTHS, _aggregate, _deduplicate_source_rows


PROJECT = Path(__file__).resolve().parents[1]
SOURCE_CSV = default_sources_dir() / "02_Ventas_2026.csv"


class ScriptedGemini:
    provider = "test"
    model = "simulated"

    def __init__(self, actions):
        self.actions = iter(actions)
        self.payloads = []

    def choose_action(self, payload):
        self.payloads.append(payload)
        return AgentAction.model_validate(next(self.actions))


@pytest.fixture
def sales_database(tmp_path: Path) -> Path:
    database = tmp_path / "multi_brand_modes.sqlite3"
    ingest_sales_csv(SOURCE_CSV, database)
    return database


def _query_action(*, metric: str, brands: list[str], channel: str | None = None) -> dict:
    filters = {"channel": channel} if channel else {}
    return {
        "action": "query_sales",
        "sales": {
            "metric": metric,
            "filters": filters,
            "brands": brands,
            "group_by": [Dimension.BRAND.value],
        },
    }


def _rows_by_brand(result):
    return {row.groups["brand"]: row for row in result.rows}


def test_multibrand_followup_preserves_brands_and_matches_independent_csv(sales_database: Path) -> None:
    independent_rows, _, _ = _deduplicate_source_rows()
    adapter = ScriptedGemini([
        _query_action(metric=Metric.NET_SALES_COP.value, brands=["Brio", "Luma"]),
        {"action": "answer", "summary": (
            "Brío T1 [[s1.r1.t1]], T2 [[s1.r1.t2]]; "
            "Luma T1 [[s1.r2.t1]], T2 [[s1.r2.t2]]."
        )},
        _query_action(metric=Metric.UNITS.value, brands=["Brio", "Luma"], channel="Moderno"),
        {"action": "answer", "summary": (
            "En el canal moderno, Brío T1 [[s1.r1.t1]], T2 [[s1.r1.t2]]; "
            "Luma T1 [[s1.r2.t1]], T2 [[s1.r2.t2]]."
        )},
    ])
    service = AssistantService(database=sales_database, corpus=(), llm=adapter, agentic=True)

    first = service.ask(
        "¿Brío cayó más que Luma entre T1 y T2?",
        mode=ChatMode.COMPARE_BRANDS,
    )
    assert first.status is ResponseStatus.ANSWERED
    assert first.mode is ChatMode.COMPARE_BRANDS
    assert first.context is not None and first.context.mode is ChatMode.COMPARE_BRANDS
    cop_rows = _rows_by_brand(first.analysis)
    for brand in ("Brio", "Luma"):
        assert cop_rows[brand].t1.total == _aggregate(
            independent_rows, brand=brand, metric="venta_neta_cop", months=T1_MONTHS
        )[0]
        assert cop_rows[brand].t2.total == _aggregate(
            independent_rows, brand=brand, metric="venta_neta_cop", months=T2_MONTHS
        )[0]

    followup = service.ask(
        "¿Y si lo medimos en unidades en el canal moderno?",
        context=first.context,
        mode=ChatMode.COMPARE_BRANDS,
    )
    assert followup.status is ResponseStatus.ANSWERED
    assert followup.analysis.metric is Metric.UNITS
    assert followup.analysis.filters["canal"] == "Moderno"
    unit_rows = _rows_by_brand(followup.analysis)
    for brand in ("Brio", "Luma"):
        for period, months in (("T1", T1_MONTHS), ("T2", T2_MONTHS)):
            period_value = unit_rows[brand].t1 if period == "T1" else unit_rows[brand].t2
            expected = _aggregate(
                independent_rows,
                brand=brand,
                metric="unidades",
                months=months,
                channel="Moderno",
            )
            assert (period_value.total, period_value.valid_rows, period_value.observed_rows) == expected

    followup_payload = adapter.payloads[2]
    assert followup_payload["mode_context"]["mode"] == ChatMode.COMPARE_BRANDS.value
    previous_turn = followup_payload["recent_conversation"][-1]
    previous_sales = previous_turn["sales"][-1]
    assert previous_turn["question"] == "¿Brío cayó más que Luma entre T1 y T2?"
    assert previous_sales["metric"] == Metric.NET_SALES_COP.value
    assert {row["group"]["brand"] for row in previous_sales["rows"]} == {"Brio", "Luma"}
    assert previous_sales["filters"]["marca"] == "Brio, Luma"


def test_context_from_the_other_mode_is_discarded_in_both_directions(sales_database: Path) -> None:
    brio_context = SessionContext(
        mode=ChatMode.BRIO,
        last_question="Contexto exclusivo de Brío",
        recent_analysis=[{"question": "Contexto exclusivo de Brío", "sales": [{"brand": "Brio"}]}],
    )
    multi_adapter = ScriptedGemini([{"action": "out_of_scope", "summary": "No hay datos para esa consulta."}])
    service = AssistantService(database=sales_database, corpus=(), llm=multi_adapter, agentic=True)

    multi_response = service.ask(
        "¿Cuál es la cuota de mercado?",
        context=brio_context,
        mode=ChatMode.COMPARE_BRANDS,
    )
    assert multi_response.status is ResponseStatus.OUT_OF_SCOPE
    assert multi_response.mode is ChatMode.COMPARE_BRANDS
    assert multi_adapter.payloads[0]["recent_conversation"] == []
    assert multi_adapter.payloads[0]["previous_question"] is None

    multi_context = SessionContext(
        mode=ChatMode.COMPARE_BRANDS,
        last_question="Contexto de Brío y Luma",
        recent_analysis=[{"question": "Contexto de Brío y Luma", "sales": [{"brand": "Luma"}]}],
    )
    brio_adapter = ScriptedGemini([{"action": "out_of_scope", "summary": "No hay datos para esa consulta."}])
    service.llm = brio_adapter
    brio_response = service.ask(
        "¿Cuál es la cuota de mercado?",
        context=multi_context,
        mode=ChatMode.BRIO,
    )
    assert brio_response.status is ResponseStatus.OUT_OF_SCOPE
    assert brio_response.mode is ChatMode.BRIO
    assert brio_adapter.payloads[0]["recent_conversation"] == []
    assert brio_adapter.payloads[0]["previous_question"] is None
    assert brio_adapter.payloads[0]["mode_context"]["brand_scope"] == "brio"


def test_malicious_luma_selection_cannot_expand_brio_mode(sales_database: Path) -> None:
    adapter = ScriptedGemini([
        {
            "action": "query_sales",
            "sales": {
                "filters": {"brand": "Luma"},
                "brands": ["Luma"],
                "group_by": [Dimension.BRAND.value],
            },
        },
        {"action": "answer", "summary": "Brío T1 [[s1.r1.t1]], T2 [[s1.r1.t2]]."},
    ])
    service = AssistantService(database=sales_database, corpus=(), llm=adapter, agentic=True)

    response = service.ask("Compara Luma contra Brío", mode=ChatMode.BRIO)

    assert response.status is ResponseStatus.ANSWERED
    assert response.mode is ChatMode.BRIO
    assert response.analysis is not None
    assert [row.groups["brand"] for row in response.analysis.rows] == ["Brio"]
    assert response.analysis.rows[0].t1.total == 1_433_250_000
    assert response.analysis.rows[0].t2.total == 1_282_713_700
    tool_result = adapter.payloads[1]["tool_results"][0]["result"]
    assert {row["group"]["brand"] for row in tool_result["rows"]} == {"Brio"}


def test_compare_report_in_multibrand_mode_returns_clear_scope_notice(sales_database: Path) -> None:
    adapter = ScriptedGemini([
        {"action": "compare_report"},
        {"action": "out_of_scope", "summary": "El reporte solo cubre el caso Brío; no explica Luma."},
    ])
    service = AssistantService(database=sales_database, corpus=(), llm=adapter, agentic=True)

    response = service.ask("Compara el reporte con Luma", mode=ChatMode.COMPARE_BRANDS)

    assert response.status is ResponseStatus.OUT_OF_SCOPE
    assert response.out_of_scope_reason == "El reporte solo cubre el caso Brío; no explica Luma."
    assert response.report_comparison == ()
    assert "compare_report" not in response.tool_steps
    blocked_notice = adapter.payloads[1]["tool_results"][-1]["notice"]
    assert "cubren Brío" in blocked_notice
    assert "otra marca" in blocked_notice


def test_app_keeps_brio_and_multibrand_histories_separate(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)
    calls = []

    def fake_ask(self, question, *, context=None, mode=ChatMode.BRIO, on_progress=None):
        calls.append((question, context, mode))
        next_context = SessionContext(
            mode=mode,
            last_question=question,
            recent_analysis=[{"question": question, "sales": []}],
        )
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary=f"Respuesta en {mode.value}.",
            context=next_context,
            mode=mode,
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert app.radio[0].value == ChatMode.BRIO.value
    assert app.session_state.qualachat_context.mode is ChatMode.BRIO

    app.chat_input[0].set_value("Pregunta de Brío").run()
    assert not app.exception
    assert calls[-1][0] == "Pregunta de Brío"
    assert calls[-1][2] is ChatMode.BRIO
    brio_history = app.session_state.qualachat_messages_by_mode[ChatMode.BRIO.value]
    assert len(brio_history) == 2

    app.radio[0].set_value(ChatMode.COMPARE_BRANDS.value).run()
    assert not app.exception
    assert app.session_state.qualachat_messages == []
    assert app.session_state.qualachat_context.mode is ChatMode.COMPARE_BRANDS
    assert app.session_state.qualachat_context.last_question is None

    app.chat_input[0].set_value("Pregunta multimarca").run()
    assert not app.exception
    assert calls[-1][0] == "Pregunta multimarca"
    assert calls[-1][1].mode is ChatMode.COMPARE_BRANDS
    assert calls[-1][1].last_question is None
    assert calls[-1][2] is ChatMode.COMPARE_BRANDS
    assert len(app.session_state.qualachat_messages_by_mode[ChatMode.COMPARE_BRANDS.value]) == 2

    app.radio[0].set_value(ChatMode.BRIO.value).run()
    assert not app.exception
    assert app.session_state.qualachat_context.mode is ChatMode.BRIO
    assert app.session_state.qualachat_context.last_question == "Pregunta de Brío"
    visible_messages = app.session_state.qualachat_messages
    assert len(visible_messages) == 2
    assert visible_messages[0]["content"] == "Pregunta de Brío"
    assert "multimarca" not in str(visible_messages).casefold()
