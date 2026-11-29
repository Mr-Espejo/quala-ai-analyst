from pathlib import Path

from streamlit.testing.v1 import AppTest

from qualachat.agents.protocol import AgentAction
from qualachat.contracts import ChatMode
from qualachat.documents import load_corpus
from qualachat.service import AssistantService, ResponseStatus
from qualachat.storage import default_sources_dir, ingest_sales_csv
from qualachat import service as service_module


PROJECT = Path(__file__).resolve().parents[1]


class ScriptedAgent:
    provider = "test"
    model = "graph-test"

    def __init__(self, actions):
        self.actions = iter(actions)

    def choose_action(self, payload):
        return AgentAction.model_validate(next(self.actions))


def test_agent_can_ground_a_catalog_answer_in_the_active_mode(tmp_path: Path):
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)

    class CatalogAgent:
        def choose_action(self, payload):
            reference = payload["mode_context"]["brand_catalog_ref"]
            return AgentAction(action="answer", summary=f"El modo activo incluye {reference}.")

    service = AssistantService(database=database, corpus=(), llm=CatalogAgent(), agentic=True)

    for mode, expected in (
        (ChatMode.BRIO, "Brío"),
        (ChatMode.COMPARE_BRANDS, "Brio, Luma, Nativa, Rizo, Senda"),
    ):
        response = service.ask("que marcas existen", mode=mode)

        assert response.status is ResponseStatus.ANSWERED
        assert response.summary == f"El modo activo incluye {expected}."
        assert response.tool_steps == ()


def test_agentic_service_routes_tool_cycle_through_langgraph(monkeypatch, tmp_path: Path):
    import qualachat.agents.graph_runtime as graph_runtime

    corpus = load_corpus()
    source = next(
        item for item in corpus
        if item.source == "01_Contexto_Negocio.md" and "Almena Foods comercializa" in item.text
    )
    adapter = ScriptedAgent([
        {"action": "read_source", "evidence_id": source.id},
        {"action": "answer", "summary": f"Brío es una marca de Almena Foods. [[{source.id}]]"},
    ])
    builds = []
    original_builder = graph_runtime.build_assistant_graph

    def tracked_builder(nodes, agentic_nodes=None):
        builds.append(agentic_nodes)
        return original_builder(nodes, agentic_nodes=agentic_nodes)

    monkeypatch.setattr(graph_runtime, "build_assistant_graph", tracked_builder)
    service = AssistantService(
        database=tmp_path / "unused.sqlite3",
        corpus=corpus,
        llm=adapter,
        agentic=True,
    )

    response = service.ask("¿Qué empresa comercializa Brío?")

    assert response.status is ResponseStatus.ANSWERED
    assert response.tool_steps == ("read_source",)
    assert source.locator in response.summary
    assert len(builds) == 1
    assert set(builds[0]) == {
        "agent_decide",
        "agent_execute_tool",
        "agent_validate_answer",
        "agent_handle_error",
        "agent_finalize",
    }


def test_streamlit_request_uses_agentic_langgraph_path(monkeypatch):
    import qualachat.agents.graph_runtime as graph_runtime

    corpus = load_corpus()
    source = next(
        item for item in corpus
        if item.source == "01_Contexto_Negocio.md" and "Almena Foods comercializa" in item.text
    )
    adapter = ScriptedAgent([
        {"action": "read_source", "evidence_id": source.id},
        {"action": "answer", "summary": f"Brío es una marca de Almena Foods. [[{source.id}]]"},
    ])
    builds = []
    original_builder = graph_runtime.build_assistant_graph

    def tracked_builder(nodes, agentic_nodes=None):
        builds.append(agentic_nodes)
        return original_builder(nodes, agentic_nodes=agentic_nodes)

    monkeypatch.setattr(graph_runtime, "build_assistant_graph", tracked_builder)
    monkeypatch.setattr(service_module, "create_intent_adapter", lambda: adapter)

    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=30).run()
    app.chat_input[0].set_value("¿Qué empresa comercializa Brío?").run()

    assert not app.exception
    assert any("Brío es una marca de Almena Foods." in item.value for item in app.markdown)
    assert len(builds) == 1
    assert set(builds[0]) == {
        "agent_decide",
        "agent_execute_tool",
        "agent_validate_answer",
        "agent_handle_error",
        "agent_finalize",
    }
