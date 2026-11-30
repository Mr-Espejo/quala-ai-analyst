import json
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from qualachat.agents.protocol import AgentAction
from qualachat import llm, service
from qualachat.analytics import ALL_VALID_MONTHS, aggregate_sales, compare_periods, rank_regions
from qualachat.contracts import (
    ChatMode,
    EvidenceClaim,
    EvidenceClaimKind,
    EvidenceTopic,
    ExplanationDraft,
    SessionContext,
)
from qualachat.documents import EvidenceChunk
from qualachat.llm import GeminiIntentAdapter, LLMServiceError
from qualachat.service import AssistantResponse, AssistantService, ResponseStatus

PROJECT = Path(__file__).resolve().parents[1]


def _session_upload_docx() -> bytes:
    from docx import Document

    document = Document()
    document.add_heading("Hallazgo de demostración", level=1)
    document.add_heading("QAL-77 | Retorno de recipientes", level=2)
    document.add_paragraph("Los hogares prefirieron recipientes retornables para Brío.")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("status", "level", "message"),
    [
        (None, "success", "Proveedor disponible"),
        (401, "error", "Credencial rechazada"),
        (403, "error", "acceso denegado"),
        (429, "warning", "Límite de cuota"),
        (503, "warning", "Fallo temporal"),
        (504, "warning", "Fallo temporal"),
    ],
)
def test_provider_check_shows_safe_status_without_automatic_requests(monkeypatch, status, level, message):
    monkeypatch.setenv("KIE_API_KEY", "test-provider-key")
    calls = []

    def plan_intent(question):
        calls.append(question)
        if status is not None:
            raise LLMServiceError("private diagnostic", status_code=status)

    adapter = SimpleNamespace(provider="Gemini", model="test-model", plan_intent=plan_intent)
    monkeypatch.setattr(llm, "create_intent_adapter", lambda: adapter)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    assert not calls
    assert any("Conexión sin comprobar" in item.value for item in app.caption)

    next(button for button in app.button if button.label == "Comprobar proveedor").click().run()

    assert not app.exception
    assert len(calls) == 1
    assert any(message in item.value for item in getattr(app, level))
    assert all("private diagnostic" not in item.value for item in getattr(app, level))
    assert not app.session_state.qualachat_messages


def test_streamlit_app_renders_without_gemini_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)

    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()

    assert not app.exception
    assert any("QualaChat" in item.value for item in app.title)
    assert any("KIE_API_KEY" in item.value for item in app.info)
    assert any(item.value == "Fuentes y configuración" for item in app.sidebar.header)
    assert any(item.label == "Ver detalles del CSV" for item in app.sidebar.expander)
    assert any(len(item.value) == 64 for item in app.sidebar.code)
    assert app.sidebar.file_uploader[0].label == "Sube un PDF o DOCX"


def test_streamlit_upload_is_session_scoped_searchable_and_removable(monkeypatch):
    calls = []

    def fake_ask(self, question, *, context=None, on_progress=None):
        calls.append((question, tuple(self.corpus)))
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Respuesta de prueba.",
            context=SessionContext(last_question=question),
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("¿Qué hallazgo nuevo tiene el estudio?").run()
    assert not app.exception
    assert not any(item.source == "investigacion_sesion.docx" for item in calls[0][1])

    app.file_uploader[0].upload(
        "investigacion_sesion.docx",
        _session_upload_docx(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ).run()
    assert not app.exception
    assert app.session_state.qualachat_uploaded_document["bytes"]
    assert len(app.session_state.qualachat_uploaded_document["chunks"]) == 2
    assert any("Procesado · 2 fragmentos disponibles" in item.value for item in app.success)

    app.chat_input[0].set_value("¿Qué hallazgo aparece en el documento nuevo?").run()
    assert not app.exception
    uploaded_ids = {
        item.id for item in calls[1][1]
        if item.source == "investigacion_sesion.docx" and "QAL-77" in item.locator
    }
    assert len(uploaded_ids) == 1

    next(button for button in app.button if button.label == "Retirar documento").click().run()
    assert not app.exception
    assert "qualachat_uploaded_document" not in app.session_state
    assert not any("Procesado" in item.value for item in app.success)
    assert any("Respuesta de prueba" in item.value for item in app.markdown)

    app.chat_input[0].set_value("¿El documento sigue disponible?").run()
    assert not app.exception
    assert not any(item.source == "investigacion_sesion.docx" for item in calls[2][1])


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
    assert llm.create_intent_adapter().provider == "Gemini"
    assert calls == ["example-google-key"]

    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert any("Gemini configurado para esta sesión" in item.value for item in app.success)


def test_streamlit_chat_sends_question_and_renders_answer(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)
    calls = []

    def fake_ask(self, question, *, context=None, on_progress=None):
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


@pytest.mark.parametrize("question_index", range(3))
def test_streamlit_examples_submit_once_and_keep_mode_histories_separate(monkeypatch, question_index):
    calls = []

    def fake_ask(self, question, *, context=None, on_progress=None, mode=ChatMode.BRIO):
        calls.append((mode, question))
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Respuesta de ejemplo.",
            mode=mode,
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    brio_questions = [button for button in app.button if button.label.startswith("¿")]
    assert len(brio_questions) == 3
    question = brio_questions[question_index].label
    brio_questions[question_index].click().run()

    assert not app.exception
    assert calls == [(ChatMode.BRIO, question)]
    assert app.session_state.qualachat_messages[0]["content"] == question
    assert any(item.value == "Respuesta de ejemplo." for item in app.markdown)
    assert not any(button.label.startswith("¿") for button in app.button)

    app.radio(key="qualachat_mode_selector").set_value(ChatMode.COMPARE_BRANDS.value).run()
    compare_questions = [button for button in app.button if button.label.startswith("¿")]
    assert len(compare_questions) == 3
    compare_question = compare_questions[question_index].label
    compare_questions[question_index].click().run()

    assert not app.exception
    assert calls == [(ChatMode.BRIO, question), (ChatMode.COMPARE_BRANDS, compare_question)]
    assert app.session_state.qualachat_messages[0]["content"] == compare_question
    assert any(item.value == "Respuesta de ejemplo." for item in app.markdown)
    app.radio(key="qualachat_mode_selector").set_value(ChatMode.BRIO.value).run()
    assert app.session_state.qualachat_messages[0]["content"] == question
    assert len(calls) == 2


def test_streamlit_follow_up_button_sends_question_with_latest_answer_context(monkeypatch):
    first_question = "¿Qué región tuvo la mayor caída?"
    follow_up_question = "¿En qué canal se sintió más la caída de Sur?"
    previous_suggestion = "¿Se ve algo parecido en Norte?"
    new_suggestion = "¿La caída de Sur se concentra en alguna presentación?"
    calls = []

    def fake_ask(self, question, *, context=None, on_progress=None):
        calls.append((question, context.last_question))
        if question == first_question:
            analysis = rank_regions(self.database, filters={"brand": "Brío"})
            suggestions = (follow_up_question, "En que canal se sintio mas la caida de sur?", previous_suggestion)
        else:
            analysis = compare_periods(
                self.database, filters={"brand": "Brío", "region": "Sur"}, group_by=("channel",),
            )
            suggestions = (first_question, previous_suggestion, new_suggestion)
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Análisis de ventas de Brío.",
            analysis=analysis,
            context=SessionContext(last_question=question),
            suggested_questions=suggestions,
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value(first_question).run()

    assert [button.label for button in app.button if button.label.endswith("?")] == [
        follow_up_question, previous_suggestion,
    ]
    follow_up = next(button for button in app.button if button.label == follow_up_question)
    follow_up.click().run()

    assert not app.exception
    assert calls == [(first_question, None), (follow_up_question, first_question)]
    assert [item["role"] for item in app.session_state.qualachat_messages] == [
        "user", "assistant", "user", "assistant",
    ]
    assert [button.label for button in app.button if button.label.endswith("?")] == [new_suggestion]


def test_streamlit_chat_ignores_whitespace_only_prompt(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)
    calls = []

    def fake_ask(self, question, *, context=None, on_progress=None):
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

    def fake_ask(self, question, *, context=None, on_progress=None):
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

    def fake_ask(self, question, *, context=None, on_progress=None):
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


def test_streamlit_chat_shows_figures_coverage_and_citation_with_the_answer(monkeypatch):
    def fake_ask(self, question, *, context=None, on_progress=None):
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
            explanation=ExplanationDraft(claims=[EvidenceClaim(
                kind=EvidenceClaimKind.OBSERVED_FACT,
                topic=EvidenceTopic.REPORT_CENTER_HIGHEST_DROP,
                text="El reporte prioriza la región Centro como foco comercial.",
                evidence_ids=["REP-01"],
            )]),
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("¿Qué región tuvo la mayor caída?").run()

    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["Región"]) == ["Sur", "Centro", "Occidente", "Norte", "Oriente"]
    assert any(item.value == "Mayor caída · Sur" for item in app.subheader)
    assert any(item.value == "-30,27%" for item in app.metric)
    assert {"Ver cálculo", "Ver fuentes del ranking"} <= {item.label for item in app.expander}
    assert table.iloc[0]["Variación"] == "-30,27%"
    assert table.iloc[0]["Cobertura T2"] == "78/79 · parcial"
    assert any("Sur · cobertura T2 parcial: 78/79" in item.value for item in app.warning)
    assert any("Período" in item.value and "Métrica" in item.value for item in app.caption)
    assert any("Fórmula" in item.value and "02_Ventas_2026.csv" in item.value for item in app.caption)
    assert any("02_Ventas_2026.csv" in item.value for item in app.caption)
    assert any("REP-01" in item.value for item in app.caption)
    assert any("El reporte prioriza" in item.value for item in app.markdown)
    assert any("Diagnóstico preliminar" in item.value for item in app.text)
    assert any("Abrir extracto · 05_Reporte_Comercial.pdf" in item.label for item in app.expander)
    assert len(app.get("vega_lite_chart")) == 1
    assert any("Variación calculada por región" in item.value for item in app.subheader)


def test_streamlit_shows_progress_and_partial_analysis_before_final_answer(monkeypatch):
    progress_messages = []

    def fake_ask(self, question, *, context=None, on_progress=None):
        assert on_progress is not None
        partial = AssistantResponse(
            status=ResponseStatus.PARTIAL,
            question=question,
            summary="El cálculo local está listo; falta validar la evidencia.",
            analysis=rank_regions(self.database),
        )
        update = SimpleNamespace(
            stage="calculation",
            message="Cálculo disponible; revisando la evidencia recuperada.",
            partial_response=partial,
        )
        progress_messages.append(update.message)
        on_progress(update)
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Respuesta final validada.",
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Compara ventas regionales").run()

    assert not app.exception
    assert progress_messages == ["Cálculo disponible; revisando la evidencia recuperada."]
    assert any("Respuesta final validada" in item.value for item in app.markdown)
    assert app.session_state.qualachat_messages[-1]["response"].status is ResponseStatus.ANSWERED
    assert len(app.dataframe) == 1
    assert app.dataframe[0].value.iloc[0]["Región"] == "Sur"


@pytest.mark.parametrize("partial", [False, True])
def test_streamlit_follow_up_executes_the_filters_resolved_by_the_agent(monkeypatch, partial):
    class ScriptedAgent:
        provider = "test"
        model = "simulated"

        def __init__(self):
            self.payloads = []
            self.actions = iter([
                {
                    "action": "query_sales",
                    "sales": {
                        "group_by": ["channel"],
                        "filters": {"region": "Sur", "presentation": "Familiar"},
                    },
                },
                LLMServiceError("Tiempo de espera del proveedor.", status_code=504)
                if partial else {"action": "answer", "summary": "Ventas por canal para Sur y Familiar."},
                {
                    "action": "query_sales",
                    "sales": {"filters": {
                        "region": "Sur", "channel": "Moderno", "presentation": "Familiar",
                    }},
                },
                {
                    "action": "answer",
                    "summary": "El canal moderno varió [[s1.r1.change]].",
                },
                {
                    "action": "query_sales",
                    "sales": {"filters": {
                        "region": "Sur", "channel": "Moderno", "presentation": "Individual",
                    }},
                },
                {"action": "answer", "summary": "Individual varió [[s1.r1.change]]."},
                {
                    "action": "query_sales",
                    "sales": {
                        "filters": {"region": "Sur", "channel": "Moderno"},
                        "group_by": ["presentation"],
                    },
                },
                {"action": "answer", "summary": "Las presentaciones están en la tabla."},
            ])

        def choose_action(self, payload):
            self.payloads.append(payload)
            action = next(self.actions)
            if isinstance(action, LLMServiceError):
                raise action
            return AgentAction.model_validate(action)

    agent = ScriptedAgent()
    monkeypatch.setattr(service, "create_intent_adapter", lambda: agent)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Compara Familiar por canal en Sur").run()
    app.chat_input[0].set_value("¿Y en el canal moderno?").run()

    assert not app.exception
    messages = app.session_state.qualachat_messages
    assert len(messages) == 4
    assert messages[1]["response"].status is (
        ResponseStatus.PARTIAL if partial else ResponseStatus.ANSWERED
    )
    assert agent.payloads[2]["recent_conversation"][-1]["sales"][-1]["filters"] == {
        "region": "Sur", "presentacion": "Familiar",
    }
    response = messages[-1]["response"]
    assert response.analysis.filters == {
        "region": "Sur",
        "canal": "Moderno",
        "presentacion": "Familiar",
    }
    assert response.analysis.rows[0].variation_percent.quantize(Decimal("0.01")) == Decimal("-30.18")
    assert list(app.dataframe[-1].value["Variación"]) == ["-30,18%"]
    filter_captions = [item.value for item in app.caption if "Filtros aplicados" in item.value]
    filter_caption = filter_captions[-1]
    assert all(value in filter_caption for value in ("Sur", "Moderno", "Familiar"))

    app.chat_input[0].set_value("y en la sotras presentaciones").run()
    response = app.session_state.qualachat_messages[-1]["response"]
    assert response.status is ResponseStatus.ANSWERED
    assert response.analysis.filters == {
        "region": "Sur", "canal": "Moderno", "presentacion": "Individual",
    }
    assert response.additional_analyses == ()

    app.chat_input[0].set_value("¿Y todas juntas, desglosadas por presentación?").run()
    response = app.session_state.qualachat_messages[-1]["response"]
    assert response.status is ResponseStatus.ANSWERED
    assert response.analysis.filters == {"region": "Sur", "canal": "Moderno"}
    assert {row.groups["presentation"] for row in response.analysis.rows} == {"Familiar", "Individual"}


def test_streamlit_keeps_progress_sources_after_exception_and_retries_without_duplicate(monkeypatch):
    calls = []

    def fake_ask(self, question, *, context=None, on_progress=None):
        calls.append(question)
        if len(calls) <= 2:
            partial = AssistantResponse(
                status=ResponseStatus.PARTIAL,
                question=question,
                summary="El cálculo regional está disponible.",
                analysis=rank_regions(self.database),
                evidence=(
                    (EvidenceChunk(
                        id="REP-PARTIAL",
                        source="05_Reporte_Comercial.pdf",
                        locator="Página 1 · tabla regional",
                        text="Centro: −23 % según el reporte preliminar.",
                        source_kind="report",
                    ),)
                    if len(calls) == 1 else ()
                ),
            )
            on_progress(SimpleNamespace(
                message="El cálculo está listo; preparando la síntesis.",
                partial_response=partial,
            ))
            raise RuntimeError("private simulated synthesis failure")
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="La respuesta se recuperó al reintentar.",
            analysis=rank_regions(self.database),
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    question = "¿Qué región tuvo la mayor caída y qué indica el reporte?"
    app.chat_input[0].set_value(question).run()

    assert not app.exception
    response = app.session_state.qualachat_messages[-1]["response"]
    assert response.status is ResponseStatus.PARTIAL
    assert response.analysis is not None
    assert any(item.id == "REP-PARTIAL" for item in response.evidence)
    assert len(app.dataframe) == 1
    assert any("síntesis y validación" in item.value for item in app.warning)
    assert not any("private simulated" in item.value for item in [*app.error, *app.warning])

    next(button for button in app.button if button.label == "Reintentar última pregunta").click().run()

    assert not app.exception
    assert calls == [question, question]
    assert len(app.session_state.qualachat_messages) == 2
    assert app.session_state.qualachat_messages[0]["content"] == question
    retry_response = app.session_state.qualachat_messages[-1]["response"]
    assert retry_response.status is ResponseStatus.PARTIAL
    assert any(item.id == "REP-PARTIAL" for item in retry_response.evidence)
    assert len(app.dataframe) == 1

    next(button for button in app.button if button.label == "Reintentar última pregunta").click().run()

    assert not app.exception
    assert calls == [question, question, question]
    assert len(app.session_state.qualachat_messages) == 2
    assert app.session_state.qualachat_messages[-1]["response"].status is ResponseStatus.ANSWERED


def test_failed_retry_keeps_partial_tables_and_surfaces_provider_error(monkeypatch):
    calls = 0

    def fake_ask(self, question, *, context=None, on_progress=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            return AssistantResponse(
                status=ResponseStatus.PARTIAL,
                question=question,
                summary="Se conservan los cálculos oficiales.",
                analysis=rank_regions(self.database),
            )
        return AssistantResponse(
            status=ResponseStatus.ERROR,
            question=question,
            summary="No se pudo completar la consulta.",
            error_message="El proveedor respondió temporalmente (HTTP 504). Puedes reintentar.",
            provider_error_status=504,
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Contrasta el reporte con el CSV").run()
    assert not app.exception
    assert app.session_state.qualachat_messages[-1]["response"].status is ResponseStatus.PARTIAL

    next(button for button in app.button if button.label == "Reintentar última pregunta").click().run()

    assert not app.exception
    response = app.session_state.qualachat_messages[-1]["response"]
    assert response.status is ResponseStatus.PARTIAL
    assert response.analysis is not None
    assert response.provider_error_status == 504
    assert "HTTP 504" in response.error_message
    assert any("HTTP 504" in item.value for item in app.warning)
    assert any("Resultado parcial" in item.value for item in app.info)
    assert len(app.dataframe) >= 1


@pytest.mark.parametrize(
    ("mode", "group_by", "summary"),
    [
        (ChatMode.BRIO, ("channel",), "El canal moderno y el tradicional evolucionaron de forma distinta."),
        (ChatMode.COMPARE_BRANDS, ("brand",), "La brecha entre las marcas cambió en el segundo trimestre."),
    ],
)
def test_streamlit_charts_comparison_result_from_backend_rows(monkeypatch, mode, group_by, summary):
    def fake_ask(self, question, *, context=None, on_progress=None, mode=ChatMode.BRIO):
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary=summary,
            analysis=compare_periods(self.database, group_by=group_by),
            mode=mode,
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.radio(key="qualachat_mode_selector").set_value(mode.value).run()
    app.chat_input[0].set_value("Compara las ventas entre T1 y T2").run()

    assert not app.exception
    assert len(app.get("vega_lite_chart")) == 1
    assert any(item.value == "Hallazgo principal" for item in app.subheader)
    assert sum(item.value == summary for item in app.markdown) == 1
    assert any("T1 frente a T2" in item.value for item in app.subheader)
    assert any("Venta neta (COP)" in item.value for item in app.caption)
    assert {"Ver cálculo", "Ver fuentes de ventas"} <= {item.label for item in app.expander}
    suggestions = [button.label for button in app.button if button.label.startswith("¿")]
    dimension = "región" if mode is ChatMode.BRIO else "canal"
    assert f"¿Y si desglosamos este mismo resultado por {dimension}?" in suggestions
    assert ("¿Qué dice el reporte comercial de Brío sobre este resultado?" in suggestions) == (mode is ChatMode.BRIO)


def test_streamlit_charts_monthly_sales_result_from_backend_rows(monkeypatch):
    def fake_ask(self, question, *, context=None, on_progress=None):
        return AssistantResponse(
            status=ResponseStatus.ANSWERED,
            question=question,
            summary="Evolución mensual.",
            analysis=aggregate_sales(self.database, months=ALL_VALID_MONTHS, group_by=("month",)),
        )

    monkeypatch.setattr(AssistantService, "ask", fake_ask)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("Análisis por mes").run()

    assert not app.exception
    assert len(app.get("vega_lite_chart")) == 1
    assert any("Evolución mensual" in item.value for item in app.subheader)
    assert any("2026-01, 2026-02" in item.value for item in app.caption)


@pytest.mark.parametrize("fault", ["timeout", "invalid_json"])
def test_chat_keeps_report_comparison_and_recovers_document_citations(monkeypatch, fault):
    synthesis_calls = 0

    def generate_content(*, model, contents, config):
        nonlocal synthesis_calls
        payload = json.loads(contents)
        if not payload["tool_results"]:
            result = {"action": "compare_report"}
        else:
            synthesis_calls += 1
            if fault == "timeout" and synthesis_calls <= llm.MAX_PROVIDER_ATTEMPTS:
                raise TimeoutError("internal transport diagnostic")
            if fault == "invalid_json" and synthesis_calls <= 2:
                return SimpleNamespace(text="{", candidates=[])
            report_table, = payload["tool_results"][0]["result"]["sources"]
            result = {"action": "answer", "summary": "El reporte y el CSV difieren.", "claims": [{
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
    assert any(
        item.label == "Abrir extracto de la tabla regional del reporte"
        for item in app.expander
    )
    assert any("| Centro | -23 % |" in item.value for item in app.text)

    next(button for button in app.button if button.label == "Reintentar última pregunta").click().run()

    assert not app.exception
    messages = app.session_state.qualachat_messages
    response = messages[-1]["response"]
    assert len(messages) == 2
    assert response.status is ResponseStatus.ANSWERED
    assert response.tool_steps == ("compare_report",)
    assert synthesis_calls == (llm.MAX_PROVIDER_ATTEMPTS + 1 if fault == "timeout" else 3)
    assert response.citation_checks[0].valid and response.citation_checks[0].supports_claim
    assert any("Fuente de la columna Reporte" in item.value for item in app.caption)
    assert any("Cita verificada" in item.value for item in app.caption)

    next(button for button in app.button if button.label == "Limpiar conversación").click().run()
    assert not app.session_state.qualachat_messages
    assert app.session_state.qualachat_context == SessionContext()
