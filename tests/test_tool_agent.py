from qualachat.agents.protocol import AgentAction
from qualachat.documents import load_corpus
from qualachat.documents import EvidenceChunk
from qualachat.service import AssistantService, ResponseStatus
from qualachat.storage import default_sources_dir, ingest_sales_csv


class ScriptedGemini:
    provider = "test"
    model = "simulated"

    def __init__(self, actions):
        self.actions = iter(actions)
        self.payloads = []

    def choose_action(self, payload):
        self.payloads.append(payload)
        return AgentAction.model_validate(next(self.actions))


def test_documentary_summary_can_cite_context_without_sales_or_topic(tmp_path):
    corpus = load_corpus()
    context = next(item for item in corpus if item.source == "01_Contexto_Negocio.md" and "Almena Foods comercializa" in item.text)
    adapter = ScriptedGemini([
        {"action": "read_source", "evidence_id": context.id},
        {"action": "answer", "summary": "Brío es una marca de Almena Foods."},
        {"action": "answer", "summary": f"Brío es una marca de Almena Foods. [[{context.id}]]"},
    ])
    chat = AssistantService(database=tmp_path / "unused.sqlite3", corpus=corpus, llm=adapter, agentic=True)
    result = chat.ask("que es brio")
    assert result.status is ResponseStatus.ANSWERED
    assert result.analysis is None
    assert result.tool_steps == ("read_source",)
    assert context.source in result.summary
    assert "citation_ref" in adapter.payloads[-1]["tool_results"][-1]["notice"]


def test_agent_chains_sales_calls_and_passes_session_results_to_follow_up(tmp_path):
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    adapter = ScriptedGemini([
        {"action": "query_sales", "sales": {"group_by": ["region"]}},
        {"action": "query_sales", "sales": {"group_by": ["channel"], "filters": {"region": "Norte"}}},
        {"action": "answer", "summary": "Norte cayó [[s1.r2.change]]. Ambos canales están en la segunda tabla.",
         "suggested_questions": ["¿Y en unidades?", "¿Qué presentación cambió más en Norte?"]},
        {"action": "query_sales", "sales": {"metric": "units", "group_by": ["channel"], "filters": {"region": "Norte"}}},
        {"action": "answer", "summary": "En unidades, el canal moderno registró [[s1.r1.t2]] en T2."},
    ])
    chat = AssistantService(database=database, corpus=(), llm=adapter, agentic=True)

    first = chat.ask("¿Dónde retrocedió menos la facturación? Luego desglosa esa región.")
    assert first.status is ResponseStatus.ANSWERED
    assert first.tool_steps == ("query_sales", "query_sales")
    assert adapter.payloads[1]["tool_results"][0]["result"]["rows"][1]["group"] == {"region": "Norte"}
    assert "-3,48%" in first.summary
    assert first.additional_analyses[0].filters == {"region": "Norte"}
    assert first.suggested_questions == ("¿Y en unidades?", "¿Qué presentación cambió más en Norte?")

    followup = chat.ask("¿Y en unidades?", context=first.context)
    assert followup.status is ResponseStatus.ANSWERED
    assert followup.analysis.metric.value == "units"
    assert adapter.payloads[3]["recent_conversation"][-1]["sales"][-1]["filters"] == {"region": "Norte"}
    assert adapter.payloads[3]["recent_conversation"][-1]["suggested_questions"] == list(first.suggested_questions)


def test_agent_revises_unverified_figures_and_can_open_a_retrieved_source(tmp_path):
    corpus = load_corpus()
    table = next(item for item in corpus if "report_regional_values" in item.topics)
    adapter = ScriptedGemini([
        {"action": "search_sources", "query": "tabla regional Centro mayor caída",
         "source": table.source},
        {"action": "read_source", "evidence_id": table.id},
        {"action": "answer", "summary": "El reporte indica 99 %."},
        {"action": "answer", "summary": f"El reporte prioriza Centro. Fuente: [[{table.id}]].", "claims": [{
            "kind": "observed_fact", "topic": "report_center_highest_drop",
            "text": "El reporte considera a Centro la región de mayor caída con -23 %.",
            "evidence_ids": [table.id],
        }]},
    ])
    chat = AssistantService(database=tmp_path / "unused.sqlite3", corpus=corpus, llm=adapter, agentic=True)

    result = chat.ask("¿Qué sostuvo el reporte sobre dónde intervenir primero?")

    assert result.status is ResponseStatus.ANSWERED
    assert result.tool_steps == ("search_sources", "read_source")
    assert "99" not in result.summary
    assert table.locator in result.summary
    assert result.citation_checks[0].supports_claim is True
    assert adapter.payloads[-1]["tool_results"][-1]["notice"].startswith("Reformula")


def test_agent_can_search_open_and_cite_a_session_uploaded_finding(tmp_path):
    uploaded = EvidenceChunk(
        id="up-session-test",
        source="investigacion_nueva.docx",
        locator="sección: Resultados / QAL-77",
        text="QAL-77 | Los hogares participantes prefirieron recipientes retornables de Brío.",
        source_kind="uploaded_document",
        topics=frozenset({"uploaded_document_findings"}),
    )
    adapter = ScriptedGemini([
        {"action": "search_sources", "query": "hogares prefirieron recipientes retornables"},
        {"action": "read_source", "evidence_id": uploaded.id},
        {"action": "answer", "summary": f"El hallazgo está en [[{uploaded.id}]].", "claims": [{
            "kind": "observed_fact",
            "topic": "uploaded_document_findings",
            "text": "Los hogares participantes prefirieron recipientes retornables de Brío.",
            "evidence_ids": [uploaded.id],
        }]},
    ])
    chat = AssistantService(
        database=tmp_path / "unused.sqlite3",
        corpus=(uploaded,),
        llm=adapter,
        agentic=True,
    )

    result = chat.ask("¿Qué indicó la investigación nueva sobre recipientes retornables?")

    assert result.status is ResponseStatus.ANSWERED
    assert result.tool_steps == ("search_sources", "read_source")
    assert result.evidence == (uploaded,)
    assert result.citation_checks[0].valid and result.citation_checks[0].supports_claim
    search_payload = adapter.payloads[1]["tool_results"][0]["result"][0]
    assert search_payload["source_kind"] == "uploaded_document"
    assert search_payload["text_is_evidence_only"] is True


def test_monthly_follow_up_replaces_filters_and_metric(tmp_path):
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    adapter = ScriptedGemini([
        {"action": "query_sales", "sales": {
            "metric": "net_sales_cop", "months": ["2026-01", "2026-02"],
            "group_by": ["month", "channel"], "filters": {"presentation": "Familiar"},
        }},
        {"action": "answer", "summary": "En enero, el canal moderno registró [[s1.r1.total]]."},
        {"action": "query_sales", "sales": {
            "metric": "units", "months": ["2026-01", "2026-02"],
            "group_by": ["month", "channel"], "filters": {"region": "Sur"},
        }},
        {"action": "answer", "summary": "En enero, el canal moderno del Sur registró [[s1.r1.total]] unidades."},
    ])
    chat = AssistantService(database=database, corpus=(), llm=adapter, agentic=True)

    first = chat.ask("Compara enero y febrero por canal, solo en Familiar.")
    assert first.status is ResponseStatus.ANSWERED
    assert first.analysis.filters == {"presentacion": "Familiar"}
    assert first.analysis.group_by == ("month", "channel")
    assert "COP" in first.summary

    followup = chat.ask("¿Y en unidades, solo en Sur?", context=first.context)
    assert followup.status is ResponseStatus.ANSWERED
    assert followup.analysis.metric.value == "units"
    assert followup.analysis.filters == {"region": "Sur"}
    assert followup.analysis.months == ("2026-01", "2026-02")
    assert followup.analysis.group_by == ("month", "channel")
    history = adapter.payloads[2]["recent_conversation"][-1]["sales"][-1]
    assert history["periods"] == {"months": ["2026-01", "2026-02"]}
    assert history["filters"] == {"presentacion": "Familiar"}
    assert "COP" not in followup.summary


def test_monthly_summary_accepts_engine_coverage_and_reports_specific_invalid_numbers(tmp_path):
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    adapter = ScriptedGemini([
        {"action": "query_sales", "sales": {"group_by": ["month"]}},
        {"action": "answer", "summary": "En 2026-05 fue [[s1.r5.total]] y el total anual fue 999999."},
        {"action": "answer", "summary": (
            "En 2026-02 fue [[s1.r2.total]] y en 2026-05 [[s1.r5.total]] "
            "(cobertura parcial 131/132)."
        )},
    ])
    chat = AssistantService(database=database, corpus=(), llm=adapter, agentic=True)

    result = chat.ask("análisis por mes")

    assert result.status is ResponseStatus.ANSWERED
    assert result.analysis.months == tuple(f"2026-0{m}" for m in range(1, 7))
    assert "999999" in adapter.payloads[-1]["tool_results"][-1]["notice"]
    assert "131/132" in result.summary
    assert "COP 487.754.400" in result.summary


def test_monthly_summary_rejects_a_literal_total_and_a_reference_under_the_wrong_month(tmp_path):
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    adapter = ScriptedGemini([
        {"action": "query_sales", "sales": {"months": ["2026-01", "2026-02"], "group_by": ["month"]}},
        {"action": "answer", "summary": "En junio (2026-06), Brío vendió COP 487.754.400."},
        {"action": "answer", "summary": "En enero, Brío vendió [[s1.r2.total]]."},
        {"action": "answer", "summary": "Brío vendió [[s1.r2.total]]."},
    ])
    chat = AssistantService(database=database, corpus=(), llm=adapter, agentic=True)

    result = chat.ask("Compara enero y febrero en venta neta")

    assert result.status is ResponseStatus.ANSWERED
    assert result.summary == "Brío vendió COP 487.754.400 (2026-02)."
    assert "Cifras sin referencia del motor" in adapter.payloads[2]["tool_results"][-1]["notice"]
    assert "corresponde a 2026-02" in adapter.payloads[3]["tool_results"][-1]["notice"]


def test_weekly_question_returns_out_of_scope_without_calculating(tmp_path):
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    adapter = ScriptedGemini([
        {
            "action": "out_of_scope",
            "summary": (
                "El CSV registra ventas por mes (AAAA-MM) y no incluye fecha de venta ni semana. "
                "Puedo calcular el total mensual de febrero de 2026 si te sirve."
            ),
        },
    ])
    chat = AssistantService(database=database, corpus=(), llm=adapter, agentic=True)

    result = chat.ask("¿Cuál fue la mejor semana de febrero?")

    assert result.status is ResponseStatus.OUT_OF_SCOPE
    assert result.analysis is None
    assert result.tool_steps == ()
    assert "semana" in result.out_of_scope_reason.casefold()


def test_followup_can_drop_filter_while_preserving_quarterly_comparison(tmp_path):
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    adapter = ScriptedGemini([
        {"action": "query_sales", "sales": {"filters": {"presentation": "Familiar"}, "group_by": ["channel"]}},
        {"action": "answer", "summary": "Moderno cayó [[s1.r1.change]] y Tradicional [[s1.r2.change]]."},
        {"action": "query_sales", "sales": {"group_by": ["region"], "sort_by": "variation_ascending"}},
        {"action": "answer", "summary": "Sin ese filtro, Sur tuvo la mayor caída con [[s1.r1.change]]."},
    ])
    chat = AssistantService(database=database, corpus=(), llm=adapter, agentic=True)

    first = chat.ask("Compara T1 y T2 por canal solo en Familiar.")
    assert first.status is ResponseStatus.ANSWERED
    assert first.analysis.filters == {"presentacion": "Familiar"}

    followup = chat.ask("Quita el filtro de presentación y agrupa por región.", context=first.context)
    assert followup.status is ResponseStatus.ANSWERED
    assert followup.analysis.filters == {}
    assert followup.analysis.group_by == ("region",)
    assert "-30,27%" in followup.summary
