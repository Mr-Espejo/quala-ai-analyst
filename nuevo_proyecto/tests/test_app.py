import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from qualachat import service
from qualachat.analytics import rank_regions
from qualachat.contracts import SessionContext
from qualachat.documents import EvidenceChunk
from qualachat.llm import GeminiIntentAdapter
from qualachat.service import AssistantResponse, AssistantService, ResponseStatus

PROJECT = Path(__file__).resolve().parents[1]


def test_streamlit_app_renders_without_gemini_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)

    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()

    assert not app.exception
    assert any("QualaChat" in item.value for item in app.title)
    assert any("KIE_API_KEY" in item.value for item in app.info)


def test_streamlit_sidebar_reports_kie_when_direct_key_is_blank(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("KIE_API_KEY", "test-only-placeholder")

    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()

    assert not app.exception
    assert any("Kie.ai" in item.value for item in app.success)


def test_streamlit_and_adapter_prefer_google_alias_over_kie_when_primary_is_blank(monkeypatch):
    from qualachat import llm

    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    monkeypatch.setenv("GOOGLE_API_KEY", " example-google-key ")
    monkeypatch.setenv("KIE_API_KEY", "example-kie-key")
    calls = []

    def fake_client(**kwargs):
        calls.append(kwargs["api_key"])
        return object()

    monkeypatch.setattr(llm.genai, "Client", fake_client)
    assert type(llm.create_intent_adapter()) is llm.GeminiIntentAdapter
    assert calls == ["example-google-key"]

    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert any("Gemini configurado para esta sesión" in item.value for item in app.success)


def test_streamlit_chat_sends_question_and_renders_answer(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)
    calls = []

    def fake_ask(self, question, *, context=None):
        calls.append(question)
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Respuesta simulada desde el motor determinista.",
            context=SessionContext(last_question=question),
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Compara ventas de prueba").run()

    assert not app.exception
    assert calls == ["Compara ventas de prueba"]
    assert any("Respuesta simulada" in item.value for item in app.markdown)


def test_streamlit_chat_ignores_whitespace_only_prompt(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)
    calls = []

    def fake_ask(self, question, *, context=None):
        calls.append(question)
        raise AssertionError("A whitespace-only prompt must not be sent")

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("   ").run()

    assert not app.exception
    assert not calls
    assert not any(message.get("role") == "user" for message in app.session_state.qualachat_messages)


def test_streamlit_chat_surfaces_recoverable_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)

    def fake_ask(self, question, *, context=None):
        return AssistantResponse(
            status=ResponseStatus.ERROR,
            question=question,
            summary="No se pudo interpretar la consulta.",
            error_message="El servicio está temporalmente no disponible (HTTP 503).",
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Pregunta con proveedor caído").run()

    assert not app.exception
    assert any("HTTP 503" in item.value for item in app.error)


def test_retry_preserves_question_and_follow_up_context(monkeypatch):
    calls = []

    def fake_ask(self, question, *, context=None):
        calls.append((question, context.last_question))
        if len(calls) == 2:
            raise RuntimeError("internal failure")
        if len(calls) == 3:
            return AssistantResponse(
                status=ResponseStatus.CLARIFICATION,
                question=question,
                summary="Falta un filtro.",
                clarification_question="¿Qué presentación quieres comparar?",
            )
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Comparación disponible.",
            context=SessionContext(last_question=question),
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Compara Sur").run()
    app.chat_input[0].set_value("¿Y en el moderno?").run()
    assert any("Puedes volver a intentarlo" in item.value for item in app.error)

    next(button for button in app.button if button.label == "Reintentar última pregunta").click().run()

    assert not app.exception
    assert calls == [
        ("Compara Sur", None),
        ("¿Y en el moderno?", "Compara Sur"),
        ("¿Y en el moderno?", "Compara Sur"),
    ]
    assert len(app.session_state.qualachat_messages) == 4
    assert any("¿Qué presentación quieres comparar?" in item.value for item in app.info)
    assert not any(button.label == "Reintentar última pregunta" for button in app.button)


def test_streamlit_chat_shows_ranked_figures_coverage_and_source_extract(monkeypatch):
    def fake_ask(self, question, *, context=None):
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Comparación regional.",
            analysis=rank_regions(self.database),
            evidence=(
                EvidenceChunk(
                    id="REP-01",
                    source="05_Reporte_Comercial.pdf",
                    locator="Página 1",
                    text="Diagnóstico preliminar del desempeño regional.",
                    source_kind="report",
                ),
            ),
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("¿Qué región tuvo la mayor caída?").run()

    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["Región"]) == ["Sur", "Centro", "Occidente", "Norte", "Oriente"]
    assert table.iloc[0]["Cobertura T2"] == "78/79"
    assert any("T2 es parcial" in item.value for item in app.warning)
    assert any("02_Ventas_2026.csv" in item.value for item in app.caption)
    assert any("REP-01" in item.value for item in app.caption)
    assert any("Diagnóstico preliminar" in item.value for item in app.text)


@pytest.mark.parametrize("fault", ["timeout", "invalid_json"])
def test_chat_keeps_report_comparison_and_recovers_document_citations(monkeypatch, fault):
    synthesis_calls = 0

    def generate_content(*, model, contents, config):
        nonlocal synthesis_calls
        payload = json.loads(contents)
        if "retrieved_evidence" not in payload:
            result = {
                "classification": "mixed",
                "operations": ["compare_report", "rank_regions"],
                "metric": "net_sales_cop",
                "group_by": ["region"],
                "include_document_evidence": True,
            }
        else:
            synthesis_calls += 1
            if synthesis_calls == 1:
                if fault == "timeout":
                    raise TimeoutError("internal transport diagnostic")
                return SimpleNamespace(text="{", candidates=[])
            report_table = next(
                item for item in payload["retrieved_evidence"]
                if "tabla regional" in item["locator"]
            )
            result = {"claims": [{
                "kind": "observed_fact",
                "topic": "report_center_highest_drop",
                "text": "El reporte considera a Centro la región de mayor caída.",
                "evidence_ids": [report_table["id"]],
            }]}
        return SimpleNamespace(text=json.dumps(result), candidates=[])

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    monkeypatch.setattr(service, "create_intent_adapter", lambda: GeminiIntentAdapter(client=client))
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Contrasta el reporte con el CSV de Brío").run()

    assert not app.exception
    messages = app.session_state.qualachat_messages
    assert messages[-1]["response"].status is ResponseStatus.PARTIAL
    assert any("Resultado parcial" in item.value for item in app.info)
    assert all("internal transport diagnostic" not in item.value for item in app.warning)
    center = app.dataframe[1].value.set_index("Región").loc["Centro"]
    assert (center["Reporte"], center["CSV"]) == ("-23,00%", "-9,03%")

    next(button for button in app.button if button.label == "Reintentar última pregunta").click().run()

    assert not app.exception
    messages = app.session_state.qualachat_messages
    response = messages[-1]["response"]
    assert len(messages) == 2
    assert response.status is ResponseStatus.ANSWERED
    assert synthesis_calls == 2
    assert response.citation_checks[0].valid and response.citation_checks[0].supports_claim
    assert any("Fuente de la columna Reporte" in item.value for item in app.caption)
    assert any("Cita verificada" in item.value for item in app.caption)

    next(button for button in app.button if button.label == "Limpiar conversación").click().run()
    assert not app.session_state.qualachat_messages
    assert app.session_state.qualachat_context == SessionContext()
