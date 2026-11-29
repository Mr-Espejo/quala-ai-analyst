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
        {"action": "answer", "summary": "Norte cayó [[s1.r2.change]]. Ambos canales están en la segunda tabla."},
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

    followup = chat.ask("¿Y en unidades?", context=first.context)
    assert followup.status is ResponseStatus.ANSWERED
    assert followup.analysis.metric.value == "units"
    assert adapter.payloads[3]["recent_conversation"][-1]["sales"][-1]["filters"] == {"region": "Norte"}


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
