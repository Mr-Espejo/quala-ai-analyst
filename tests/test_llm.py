from __future__ import annotations

import json
import io
import logging
from types import SimpleNamespace
import urllib.error

import pytest
from google.genai import types

from qualachat.contracts import (
    Dimension,
    EvidenceClaimKind,
    ExplanationDraft,
    EvidenceTopic,
    IntentPlan,
    Metric,
    QueryClassification,
    QueryFilters,
    QueryOperation,
    SessionContext,
)
from qualachat.llm import (
    DEFAULT_KIE_MODEL,
    DEFAULT_MODEL,
    ErrorKind,
    GeminiIntentAdapter,
    KieGeminiIntentAdapter,
    LLMConfigurationError,
    LLMServiceError,
    ResilientIntentAdapter,
)
from qualachat import llm
from qualachat.observability import log_execution_trace, log_provider_attempt, log_stage_trace


def _plan_json(**overrides: object) -> str:
    plan: dict[str, object] = {
        "classification": "quantitative",
        "operations": ["rank_regions"],
        "metric": "net_sales_cop",
        "group_by": ["region"],
        "filters": {},
        "include_document_evidence": False,
        "follow_up_reference": False,
    }
    plan.update(overrides)
    return json.dumps(plan)


def _synthesis_json(claims: list[dict[str, object]]) -> str:
    return json.dumps({"claims": claims}, ensure_ascii=False)


class FakeModels:
    def __init__(
        self,
        text: str | None = None,
        error: Exception | None = None,
        error_sequence: list[Exception | None] | None = None,
        finish_reason: str | None = None,
    ) -> None:
        self.text = text
        self.error = error
        self.error_sequence = list(error_sequence or [])
        self.finish_reason = finish_reason
        self.kwargs: dict[str, object] | None = None
        self.calls = 0

    def generate_content(self, **kwargs: object) -> SimpleNamespace:
        self.calls += 1
        self.kwargs = kwargs
        if self.error_sequence:
            error = self.error_sequence.pop(0)
            if error is not None:
                raise error
        elif self.error is not None:
            raise self.error
        candidates = [SimpleNamespace(finish_reason=self.finish_reason)] if self.finish_reason else []
        return SimpleNamespace(text=self.text, candidates=candidates)


class FakeClient:
    def __init__(self, models: FakeModels) -> None:
        self.models = models


def test_structured_plan_uses_json_schema_and_passes_follow_up_context() -> None:
    fake_models = FakeModels(
        _plan_json(
            filters={"channel": "Moderno"},
            follow_up_reference=True,
        )
    )
    adapter = GeminiIntentAdapter(
        client=FakeClient(fake_models),
        model="test-model",
    )
    context = SessionContext(
        last_question="Compara venta del formato Familiar en Sur por canal.",
        last_filters=QueryFilters(region="Sur", presentation="Familiar"),
        last_operation=QueryOperation.BREAKDOWN,
        last_metric=Metric.NET_SALES_COP,
        last_group_by=[Dimension.CHANNEL],
    )

    plan = adapter.plan_intent("¿Y en el moderno?", context=context, is_follow_up=True)

    assert plan.filters.channel == "Moderno"
    # The adapter passes prior state through; it leaves filter merging to backend.
    assert plan.filters.region is None
    assert plan.filters.presentation is None
    assert plan.follow_up_reference is True
    assert plan.classification is QueryClassification.QUANTITATIVE
    assert fake_models.kwargs is not None
    assert fake_models.kwargs["model"] == "test-model"
    config = fake_models.kwargs["config"]
    assert isinstance(config, types.GenerateContentConfig)
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == IntentPlan.model_json_schema()
    payload = json.loads(str(fake_models.kwargs["contents"]))
    assert payload["is_follow_up_signal"] is True
    assert payload["session_context"]["last_filters"]["region"] == "Sur"
    assert payload["session_context"]["last_group_by"] == ["channel"]
    assert "calcules" in config.system_instruction


def test_defaults_to_provisional_model_and_uses_environment_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert GeminiIntentAdapter(client=FakeClient(FakeModels())).model == DEFAULT_MODEL

    monkeypatch.setenv("GEMINI_MODEL", "custom-model")
    assert GeminiIntentAdapter(client=FakeClient(FakeModels())).model == "custom-model"


def test_analytics_plan_defaults_to_net_sales_when_metric_is_omitted() -> None:
    plan = IntentPlan.model_validate(
        {"classification": "quantitative", "operations": ["rank_regions"]}
    )

    assert plan.metric is Metric.NET_SALES_COP


def test_missing_api_key_fails_clearly_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)

    with pytest.raises(LLMConfigurationError, match="Configure GEMINI_API_KEY o GOOGLE_API_KEY"):
        GeminiIntentAdapter()


def test_adapter_factory_prefers_direct_gemini_then_uses_kie(monkeypatch: pytest.MonkeyPatch) -> None:
    direct = object()
    kie = object()
    monkeypatch.setattr(llm, "GeminiIntentAdapter", lambda: direct)
    monkeypatch.setattr(llm, "KieGeminiIntentAdapter", lambda: kie)
    monkeypatch.setenv("GEMINI_API_KEY", "direct-placeholder")
    monkeypatch.setenv("KIE_API_KEY", "kie-placeholder")
    adapter = llm.create_intent_adapter()
    assert isinstance(adapter, ResilientIntentAdapter)
    assert adapter._primary is direct

    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert llm.create_intent_adapter() is kie


def test_kie_adapter_uses_documented_chat_endpoint_and_embeds_schema_in_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {"choices": [{"message": {"content": _plan_json()}, "finish_reason": "stop"}]}
            ).encode()

    def fake_urlopen(request, *, timeout: int) -> FakeResponse:
        captured["url"] = request.full_url
        captured["authorization"] = request.get_header("Authorization")
        captured["body"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    adapter = KieGeminiIntentAdapter(api_key="local-test-key", timeout_seconds=8)

    plan = adapter.plan_intent("¿Qué región cayó más?")

    assert plan.operations == [QueryOperation.RANK_REGIONS]
    assert adapter.provider == "Gemini vía Kie.ai"
    assert adapter.model == DEFAULT_KIE_MODEL
    assert captured["url"] == llm.KIE_API_URL
    assert captured["authorization"] == "Bearer local-test-key"
    assert captured["timeout"] == 8
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["stream"] is False
    assert "response_format" not in body
    messages = body["messages"]
    system_content = messages[0]["content"]
    user_content = messages[1]["content"]
    assert system_content[0]["type"] == "text"
    assert "JSON válido que cumpla este esquema" in system_content[0]["text"]
    assert '"classification"' in system_content[0]["text"]
    assert user_content[0]["type"] == "text"
    assert user_content[0]["text"]


def test_kie_http_200_rate_limit_error_is_normalized_without_message_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"code":429,"msg":"private provider detail"}'

    monkeypatch.setattr(llm.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    adapter = KieGeminiIntentAdapter(api_key="local-test-key")

    with pytest.raises(LLMServiceError, match="HTTP 429") as exc_info:
        adapter.plan_intent("Consulta de prueba")

    assert exc_info.value.status_code == 429
    assert "private provider detail" not in str(exc_info.value)


def test_kie_http_401_error_is_normalized_without_response_body_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_urlopen(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.HTTPError(
            llm.KIE_API_URL,
            401,
            "unauthorized",
            hdrs=None,
            fp=io.BytesIO(b"private authentication detail"),
        )

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    adapter = KieGeminiIntentAdapter(api_key="local-test-key")

    with pytest.raises(LLMServiceError, match="HTTP 401") as exc_info:
        adapter.plan_intent("Consulta de prueba")

    assert exc_info.value.status_code == 401
    assert "private authentication detail" not in str(exc_info.value)


def test_invalid_kie_model_is_reported_as_configuration_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("KIE_API_KEY", "kie-placeholder")
    monkeypatch.setenv("KIE_GEMINI_MODEL", "../unexpected-path")

    with pytest.raises(LLMConfigurationError, match="identificador de modelo"):
        llm.create_intent_adapter()


def test_sdk_client_uses_bounded_timeout_without_making_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, int] = {}

    def fake_client_factory(*, api_key: str, http_options: types.HttpOptions) -> FakeClient:
        # Keep the fake key out of captured state and test output.
        assert api_key
        captured["timeout"] = http_options.timeout or 0
        return FakeClient(FakeModels())

    monkeypatch.setenv("GEMINI_API_KEY", "test-only-placeholder")
    monkeypatch.setattr(llm.genai, "Client", fake_client_factory)

    GeminiIntentAdapter(timeout_seconds=7)

    assert captured["timeout"] == 7000


@pytest.mark.parametrize("timeout_seconds", [0, 61])
def test_timeout_must_stay_within_configured_bounds(timeout_seconds: int) -> None:
    with pytest.raises(ValueError, match="timeout_seconds"):
        GeminiIntentAdapter(client=FakeClient(FakeModels()), timeout_seconds=timeout_seconds)


def test_empty_question_is_rejected_before_provider_call() -> None:
    fake_models = FakeModels(_plan_json())
    adapter = GeminiIntentAdapter(client=FakeClient(fake_models))

    with pytest.raises(ValueError, match="no puede estar vacía"):
        adapter.plan_intent("   ")

    assert fake_models.kwargs is None


def test_provider_failure_is_recoverable_and_does_not_expose_provider_message() -> None:
    fake_models = FakeModels(error=RuntimeError("sensitive provider diagnostic"))
    adapter = GeminiIntentAdapter(client=FakeClient(fake_models))

    with pytest.raises(LLMServiceError, match="Puedes reintentar") as exc_info:
        adapter.plan_intent("¿Qué región cayó más?")

    assert "sensitive provider diagnostic" not in str(exc_info.value)


def test_max_token_finish_reason_is_reported_as_truncated_output() -> None:
    adapter = GeminiIntentAdapter(
        client=FakeClient(FakeModels(text='{"partial":', finish_reason="MAX_TOKENS"))
    )

    with pytest.raises(LLMServiceError, match="límite de salida") as exc_info:
        adapter.plan_intent("¿Qué región cayó más?")

    assert "partial" not in str(exc_info.value)


def test_temporary_503_is_explained_without_provider_diagnostics() -> None:
    class Overloaded(Exception):
        code = 503

    fake_models = FakeModels(error=Overloaded("sensitive provider diagnostic"))
    adapter = GeminiIntentAdapter(client=FakeClient(fake_models))

    with pytest.raises(LLMServiceError, match="HTTP 503") as exc_info:
        adapter.plan_intent("¿Qué región cayó más?")

    assert exc_info.value.status_code == 503
    assert "sensitive provider diagnostic" not in str(exc_info.value)


def test_transient_provider_failures_are_retried_once_with_safe_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Overloaded(Exception):
        code = 503

    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    models = FakeModels(error_sequence=[Overloaded("private detail"), Overloaded("private detail")])
    adapter = GeminiIntentAdapter(client=FakeClient(models))

    with pytest.raises(LLMServiceError) as exc_info:
        adapter.plan_intent("¿Qué región cayó más?")

    assert models.calls == 2
    assert exc_info.value.error_kind is ErrorKind.TRANSIENT
    assert exc_info.value.attempts == 2
    assert exc_info.value.provider == "Gemini"
    assert "private detail" not in str(exc_info.value)


def test_transient_provider_failure_can_succeed_on_bounded_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Overloaded(Exception):
        code = 503

    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    models = FakeModels(
        _plan_json(),
        error_sequence=[Overloaded("private detail"), None],
    )
    adapter = GeminiIntentAdapter(client=FakeClient(models))

    result = adapter.plan_intent("¿Qué región cayó más?")

    assert result.operations == [QueryOperation.RANK_REGIONS]
    assert models.calls == 2


def test_credentials_are_classified_clearly_without_retry_or_fallback() -> None:
    class Unauthorized(Exception):
        code = 401

    models = FakeModels(error=Unauthorized("private auth detail"))
    fallback_calls = 0

    def forbidden_fallback() -> object:
        nonlocal fallback_calls
        fallback_calls += 1
        raise AssertionError("credential failures must not trigger fallback")

    adapter = ResilientIntentAdapter(
        GeminiIntentAdapter(client=FakeClient(models)),
        fallback_factory=forbidden_fallback,  # type: ignore[arg-type]
    )

    with pytest.raises(LLMServiceError, match="credencial.*rechazada") as exc_info:
        adapter.plan_intent("¿Qué región cayó más?")

    assert models.calls == 1
    assert fallback_calls == 0
    assert exc_info.value.error_kind is ErrorKind.AUTHENTICATION
    assert exc_info.value.status_code == 401
    assert exc_info.value.attempts == 1
    assert "private auth detail" not in str(exc_info.value)


def test_factory_uses_alternate_provider_only_after_transient_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Overloaded(Exception):
        code = 503

    class AlternateAdapter:
        provider = "Kie.ai"
        model = "gemini-3-8-flash-openai"

        def plan_intent(self, question, *, context=None, is_follow_up=False):
            del question, context, is_follow_up
            return IntentPlan.model_validate_json(_plan_json())

        def synthesize_evidence(self, question, evidence, *, computed_context=None):
            del question, evidence, computed_context
            raise AssertionError("unused in this test")

    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    primary_models = FakeModels(error_sequence=[Overloaded("private"), Overloaded("private")])
    primary = GeminiIntentAdapter(client=FakeClient(primary_models))
    alternate = AlternateAdapter()
    monkeypatch.setattr(llm, "GeminiIntentAdapter", lambda: primary)
    monkeypatch.setattr(llm, "KieGeminiIntentAdapter", lambda: alternate)
    monkeypatch.setenv("GEMINI_API_KEY", "direct-placeholder")
    monkeypatch.setenv("KIE_API_KEY", "kie-placeholder")

    adapter = llm.create_intent_adapter()

    assert isinstance(adapter, ResilientIntentAdapter)
    assert adapter.provider == "Gemini"
    plan = adapter.plan_intent("¿Qué región cayó más?")
    assert plan.operations == [QueryOperation.RANK_REGIONS]
    assert primary_models.calls == 2
    assert adapter.provider == "Kie.ai"
    assert adapter.model == "gemini-3-8-flash-openai"


def test_exhausted_fallback_error_reports_final_provider_and_total_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Overloaded(Exception):
        code = 503

    class AlternateAdapter:
        provider = "Kie.ai"
        model = "gemini-3-8-flash-openai"

        def plan_intent(self, question, *, context=None, is_follow_up=False):
            del question, context, is_follow_up
            raise LLMServiceError(
                "El servicio respondió temporalmente (HTTP 503).",
                status_code=503,
                error_kind=ErrorKind.TRANSIENT,
                attempts=2,
                provider=self.provider,
            )

    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    primary_models = FakeModels(error_sequence=[Overloaded("private"), Overloaded("private")])
    primary = GeminiIntentAdapter(client=FakeClient(primary_models))
    adapter = ResilientIntentAdapter(primary, fallback_factory=AlternateAdapter)  # type: ignore[arg-type]

    with pytest.raises(LLMServiceError) as exc_info:
        adapter.plan_intent("¿Qué región cayó más?")

    assert exc_info.value.provider == "Kie.ai"
    assert exc_info.value.error_kind is ErrorKind.TRANSIENT
    assert exc_info.value.status_code == 503
    assert exc_info.value.attempts == 4
    assert adapter.provider == "Kie.ai"


def test_invalid_model_output_is_not_retried_or_fallback_eligible() -> None:
    fallback_calls = 0

    def forbidden_fallback() -> object:
        nonlocal fallback_calls
        fallback_calls += 1
        raise AssertionError("invalid model output must not trigger fallback")

    adapter = ResilientIntentAdapter(
        GeminiIntentAdapter(client=FakeClient(FakeModels(text="not-json"))),
        fallback_factory=forbidden_fallback,  # type: ignore[arg-type]
    )

    with pytest.raises(LLMServiceError) as exc_info:
        adapter.plan_intent("Consulta de prueba")

    assert exc_info.value.error_kind is ErrorKind.INVALID_OUTPUT
    assert exc_info.value.attempts == 1
    assert fallback_calls == 0


def test_execution_trace_logs_only_allowlisted_metadata(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, tmp_path,
) -> None:
    caplog.set_level(logging.INFO, logger="qualachat.execution")
    trace_path = tmp_path / "chat_events.jsonl"
    monkeypatch.setenv("QUALACHAT_TRACE_PATH", str(trace_path))

    log_execution_trace(
        execution_id="trace-123456",
        provider="Gemini",
        model="test-secret-api_key-value",
        duration_ms=12.9,
        result="partial",
        error_kind="transient",
        error_status=503,
        operation=(QueryOperation.RANK_REGIONS,),
        evidence_refs=["ev-0123456789ab", "private evidence text"],
    )

    assert len(caplog.records) == 1
    record = caplog.records[0].execution_trace
    assert record == {
        "event": "execution_trace",
        "recorded_at_utc": record["recorded_at_utc"],
        "execution_id": "trace-123456",
        "provider": "Gemini",
        "model": "unknown",
        "duration_ms": 12,
        "result": "partial",
        "error_kind": "transient",
        "error_status": 503,
        "operation": "rank_regions",
        "evidence_refs": ["ev-0123456789ab"],
    }
    assert "api_key" not in caplog.text
    assert "private evidence text" not in caplog.text
    saved = json.loads(trace_path.read_text(encoding="utf-8"))
    assert saved == record


def test_persistent_stage_and_retry_events_exclude_sensitive_content(
    monkeypatch: pytest.MonkeyPatch, tmp_path,
) -> None:
    trace_path = tmp_path / "private" / "chat_events.jsonl"
    monkeypatch.setenv("QUALACHAT_TRACE_PATH", str(trace_path))
    log_provider_attempt(
        execution_id="trace-123456", provider="Kie.ai", model="gemini-3-8-flash-openai",
        method="choose_action", duration_ms=12.8, status="retried",
        error_kind="transient", error_status=503,
    )
    log_stage_trace(
        execution_id="trace-123456", stage="tool_call", status="failed", duration_ms=7,
        provider="Kie.ai", model="gemini-3-8-flash-openai", action="read_source",
        error_kind="unknown",
    )

    lines = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    assert [line["event"] for line in lines] == ["provider_attempt", "stage_trace"]
    assert lines[0]["status"] == "retried"
    assert lines[0]["error_status"] == 503
    assert lines[1]["action"] == "read_source"
    serialized = trace_path.read_text(encoding="utf-8")
    assert "question text" not in serialized
    assert "answer text" not in serialized
    assert "document extract" not in serialized
    assert "api_key" not in serialized


@pytest.mark.parametrize(
    "text",
    [None, "", "not-json", _plan_json(answer="La región fue Sur"), _plan_json(operations=[])],
)
def test_empty_malformed_or_non_plan_response_is_recoverable(text: str | None) -> None:
    adapter = GeminiIntentAdapter(client=FakeClient(FakeModels(text=text)))

    with pytest.raises(LLMServiceError, match="intención"):
        adapter.plan_intent("Consulta de prueba")


def test_ambiguous_plan_requires_clarification_and_no_operation() -> None:
    plan = IntentPlan.model_validate(
        {
            "classification": "ambiguous",
            "operations": [],
            "filters": {},
            "clarification_question": "¿Qué período quieres comparar?",
        }
    )

    assert plan.classification is QueryClassification.AMBIGUOUS
    assert plan.clarification_question == "¿Qué período quieres comparar?"

    with pytest.raises(ValueError, match="pregunta de aclaración"):
        IntentPlan.model_validate({"classification": "ambiguous", "operations": []})


def test_out_of_scope_plan_requires_reason_and_no_operation() -> None:
    plan = IntentPlan.model_validate(
        {
            "classification": "out_of_scope",
            "operations": [],
            "filters": {},
            "out_of_scope_reason": "No hay datos de julio ni cuota de mercado.",
        }
    )
    assert plan.classification is QueryClassification.OUT_OF_SCOPE

    with pytest.raises(ValueError, match="motivo"):
        IntentPlan.model_validate({"classification": "out_of_scope", "operations": []})


def test_documentary_and_mixed_classifications_have_compatible_operations() -> None:
    documentary = IntentPlan.model_validate(
        {
            "classification": "documentary",
            "operations": ["search_documents"],
            "filters": {},
            "include_document_evidence": True,
            "document_query": "Menciones de promociones y límites de causalidad",
        }
    )
    mixed = IntentPlan.model_validate(
        {
            "classification": "mixed",
            "operations": ["compare_periods", "search_documents"],
            "metric": "net_sales_cop",
            "filters": {"region": "Sur"},
            "include_document_evidence": True,
            "document_query": "Hallazgos de precio y disponibilidad en Sur",
        }
    )

    assert documentary.classification is QueryClassification.DOCUMENTARY
    assert mixed.classification is QueryClassification.MIXED
    assert "answer" not in IntentPlan.model_fields


def test_synthesis_passes_only_retrieved_fragments_and_calculation_context() -> None:
    fake_models = FakeModels(
        _synthesis_json(
            [
                {
                    "kind": "hypothesis",
                    "topic": "availability_observations",
                    "text": "La disponibilidad podría contribuir al deterioro observado.",
                    # Membership is verified by the backend, not by this adapter.
                    "evidence_ids": ["ev-not-checked-here"],
                }
            ]
        )
    )
    adapter = GeminiIntentAdapter(client=FakeClient(fake_models))
    retrieved = [
        {
            "id": "ev-availability-01",
            "source": "04_Observaciones_Canales.docx",
            "locator": "OC-SUR-01",
            "text": "La visita registró faltantes puntuales de Brío en Sur.",
            "score": 10.0,
            "topics": ["availability_observations"],
        }
    ]
    calculation = {
        "official_result": {
            "region": "Sur",
            "t1": 100000,
            "t2": 80000,
            "variation_percent": -20.0,
        }
    }

    synthesis = adapter.synthesize_evidence(
        "¿Qué podría explicar la caída?", retrieved, computed_context=calculation
    )

    assert isinstance(synthesis, ExplanationDraft)
    assert synthesis.claims[0].kind is EvidenceClaimKind.HYPOTHESIS
    assert synthesis.claims[0].topic is EvidenceTopic.AVAILABILITY_OBSERVATIONS
    assert synthesis.claims[0].evidence_ids == ["ev-not-checked-here"]
    assert fake_models.kwargs is not None
    config = fake_models.kwargs["config"]
    assert isinstance(config, types.GenerateContentConfig)
    assert config.response_json_schema == ExplanationDraft.model_json_schema()
    assert "cifras" in config.system_instruction
    assert "No combines modalidades distintas" in config.system_instruction
    assert "no agregues objetos, acciones ni modalidades plausibles" in config.system_instruction
    assert "Para claims de tipo limitation usa únicamente" in config.system_instruction
    assert "comerciantes mencionaron" in config.system_instruction

    payload = json.loads(str(fake_models.kwargs["contents"]))
    assert payload["calculation_context"] == calculation
    assert payload["retrieved_evidence"] == [
        {
            "id": "ev-availability-01",
            "locator": "04_Observaciones_Canales.docx — OC-SUR-01",
            "text": "La visita registró faltantes puntuales de Brío en Sur.",
            "topics": ["availability_observations"],
        }
    ]
    assert "score" not in str(payload)
    assert "Cada fragmento incluye sus temas permitidos" in config.system_instruction


def test_synthesis_accepts_each_claim_kind_with_whitelisted_topics() -> None:
    fake_models = FakeModels(
        _synthesis_json(
            [
                {
                    "kind": "observed_fact",
                    "topic": "promotion_observations",
                    "text": "El reporte describe promociones de competidores.",
                    "evidence_ids": ["ev-promotions"],
                },
                {
                    "kind": "hypothesis",
                    "topic": "consumer_price_indications",
                    "text": "La sensibilidad al precio podría relacionarse con cambios de compra.",
                    "evidence_ids": ["ev-price"],
                },
                {
                    "kind": "limitation",
                    "topic": "methodology_limits",
                    "text": "La evidencia disponible no demuestra causalidad.",
                    "evidence_ids": ["ev-limit"],
                },
            ]
        )
    )
    adapter = GeminiIntentAdapter(client=FakeClient(fake_models))

    result = adapter.synthesize_evidence(
        "¿Qué sabemos y qué no?",
        [
            {"id": "ev-promotions", "locator": "reporte / REP-02", "text": "Promociones observadas."},
            {"id": "ev-price", "locator": "investigación / INV-01", "text": "Percepciones de precio."},
            {"id": "ev-limit", "locator": "investigación / INV-LIM-02", "text": "Sin diseño causal."},
        ],
    )

    assert [claim.kind for claim in result.claims] == [
        EvidenceClaimKind.OBSERVED_FACT,
        EvidenceClaimKind.HYPOTHESIS,
        EvidenceClaimKind.LIMITATION,
    ]
    assert all(claim.topic in EvidenceTopic for claim in result.claims)


@pytest.mark.parametrize(
    "claim",
    [
        {
            "kind": "fact",
            "topic": "availability_observations",
            "text": "Hay faltantes.",
            "evidence_ids": ["ev-1"],
        },
        {
            "kind": "observed_fact",
            "topic": "unknown_topic",
            "text": "Hay faltantes.",
            "evidence_ids": ["ev-1"],
        },
        {
            "kind": "observed_fact",
            "topic": "availability_observations",
            "text": "La caída fue de 20 por ciento.",
            "evidence_ids": ["ev-1"],
        },
        {
            "kind": "observed_fact",
            "topic": "availability_observations",
            "text": "Hay faltantes.",
            "evidence_ids": [],
        },
    ],
)
def test_synthesis_rejects_invalid_type_topic_numeric_or_uncited_claims(
    claim: dict[str, object],
) -> None:
    adapter = GeminiIntentAdapter(
        client=FakeClient(FakeModels(_synthesis_json([claim])))
    )

    with pytest.raises(LLMServiceError, match="síntesis de evidencia inválida"):
        adapter.synthesize_evidence(
            "¿Qué indica la evidencia?",
            [{"id": "ev-1", "locator": "doc / sección", "text": "Evidencia disponible."}],
        )


def test_invalid_model_output_reports_only_safe_validation_type() -> None:
    raw_claim = {
        "kind": "observed_fact",
        "topic": "availability_observations",
        "text": "El informe dice 20.",
        "evidence_ids": ["ev-1"],
    }
    adapter = GeminiIntentAdapter(client=FakeClient(FakeModels(_synthesis_json([raw_claim]))))

    with pytest.raises(LLMServiceError, match="value_error") as exc_info:
        adapter.synthesize_evidence(
            "¿Qué indica la evidencia?",
            [{"id": "ev-1", "locator": "doc / sección", "text": "Evidencia disponible."}],
        )

    assert "El informe dice 20" not in str(exc_info.value)


def test_synthesis_provider_failure_is_recoverable_and_hides_diagnostics() -> None:
    adapter = GeminiIntentAdapter(
        client=FakeClient(FakeModels(error=RuntimeError("sensitive synthesis diagnostic")))
    )

    with pytest.raises(LLMServiceError, match="síntesis de evidencia") as exc_info:
        adapter.synthesize_evidence(
            "¿Qué indica la evidencia?",
            [{"id": "ev-1", "locator": "doc / sección", "text": "Evidencia disponible."}],
        )

    assert "sensitive synthesis diagnostic" not in str(exc_info.value)


def test_report_table_can_enter_synthesis_with_retrieval_only_metadata() -> None:
    fragment = GeminiIntentAdapter._coerce_evidence_fragment(
        {
            "id": "ev-report",
            "locator": "página 1 / tabla regional",
            "text": "| Centro | -23 % |",
            "topics": {"report_regional_values", "report_center_highest_drop"},
        }
    )

    assert fragment.id == "ev-report"
    assert fragment.topics == [EvidenceTopic.REPORT_CENTER_HIGHEST_DROP]


def test_synthesis_requires_a_bounded_nonempty_set_of_retrieved_fragments() -> None:
    fake_models = FakeModels(_synthesis_json([]))
    adapter = GeminiIntentAdapter(client=FakeClient(fake_models))

    with pytest.raises(ValueError, match="al menos un fragmento"):
        adapter.synthesize_evidence("pregunta", [])
    with pytest.raises(ValueError, match="como máximo"):
        adapter.synthesize_evidence(
            "pregunta",
            [
                {"id": f"ev-{index}", "locator": "doc / página", "text": "Evidencia."}
                for index in range(13)
            ],
        )
    assert fake_models.kwargs is None

