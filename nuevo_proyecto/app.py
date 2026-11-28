from __future__ import annotations

from dataclasses import replace

import streamlit as st

from qualachat.bootstrap import ensure_ready
from qualachat.contracts import SessionContext
from qualachat.llm import check_provider_connection, configured_provider
from qualachat.service import AssistantResponse, AssistantService, ResponseStatus
from qualachat.ui import render_quality_panel, render_response


st.set_page_config(
    page_title="QualaChat · Brío",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)


@st.cache_resource(show_spinner="Preparando ventas y documentos…")
def _load_resources():
    return ensure_ready()


with st.sidebar:
    st.header("Paquete cargado")
    try:
        resources = _load_resources()
        st.success(f"Ventas listas · {resources.ingest.row_count:,} filas fuente".replace(",", "."))
        st.caption(f"Documentos indexados: {len(resources.corpus)} fragmentos")
        st.caption(f"CSV SHA-256: `{resources.ingest.source_sha256}`")
    except Exception:
        st.error("No se pudo preparar el paquete local. Revisa data/sources y ejecuta scripts/ingest.py.")
        st.stop()

    st.divider()
    provider = configured_provider()
    if provider == "Gemini":
        st.success("Gemini configurado para esta sesión")
    elif provider == "Kie.ai":
        st.success("Gemini configurado mediante Kie.ai")
    else:
        st.info("Configura GEMINI_API_KEY/GOOGLE_API_KEY o KIE_API_KEY para habilitar el chat.")
    if provider:
        if st.button("Comprobar proveedor", width="stretch"):
            with st.spinner("Enviando una consulta de prueba…"):
                st.session_state.qualachat_provider_check = check_provider_connection()
        result = st.session_state.get("qualachat_provider_check")
        if result is None:
            st.caption("Conexión sin comprobar. La comprobación usa una solicitud del modelo.")
        else:
            level, message = result
            getattr(st, level)(message)
    if st.button("Limpiar conversación", use_container_width=True):
        st.session_state.pop("qualachat_messages", None)
        st.session_state.pop("qualachat_retry", None)
        st.session_state["qualachat_context"] = SessionContext()
        st.rerun()

if "qualachat_messages" not in st.session_state:
    st.session_state.qualachat_messages = []
if "qualachat_context" not in st.session_state:
    st.session_state.qualachat_context = SessionContext()

with st.sidebar:
    st.divider()
    conversation_responses = [
        message["response"]
        for message in st.session_state.qualachat_messages
        if message.get("role") == "assistant" and "response" in message
    ]
    render_quality_panel(conversation_responses)

st.title("QualaChat · Brío")
st.caption("Consulta el desempeño de ventas y contrasta los resultados con la evidencia del paquete.")

if not st.session_state.qualachat_messages:
    with st.chat_message("assistant"):
        st.markdown("Puedo comparar **T1 (enero–marzo)** con **T2 (abril–junio)**, desglosar por canal o presentación y revisar qué respaldan los documentos.")
        st.caption("Prueba: «¿Cuál región tuvo la mayor caída y qué dice el reporte?»")
        st.caption("Después puedes continuar con «¿Y en el canal moderno?»")

for message in st.session_state.qualachat_messages:
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.markdown(message["content"])
        else:
            render_response(message["response"])

retry = st.session_state.get("qualachat_retry")
retry_requested = retry is not None and st.button("Reintentar última pregunta")
prompt = (st.chat_input("Pregunta sobre las ventas de Brío…") or "").strip()
if prompt:
    st.session_state.qualachat_messages.append({"role": "user", "content": prompt})
    retry = (prompt, st.session_state.qualachat_context)
    with st.chat_message("user"):
        st.markdown(prompt)

if prompt or retry_requested:
    question, original_context = retry
    with st.chat_message("assistant"):
        progress_slot = st.empty()
        partial_slot = st.empty()

        def show_progress(update) -> None:
            # ProgressUpdate.message is a user-safe summary. Internal node
            # names, tool calls, and tool arguments are never rendered here.
            message = getattr(update, "message", "")
            if message:
                progress_slot.info(message)
            partial_response = getattr(update, "partial_response", None)
            if partial_response is not None:
                with partial_slot.container():
                    render_response(partial_response)

        try:
            service = AssistantService(database=resources.database, corpus=resources.corpus, agentic=True)
            progress_slot.caption("Preparando respuesta…")
            response = service.ask(
                question,
                context=original_context,
                on_progress=show_progress,
            )
        except Exception:
            response = AssistantResponse(
                status=ResponseStatus.ERROR,
                question=question,
                summary="No se pudo procesar la pregunta. Puedes volver a intentarlo.",
            )
        progress_slot.empty()
        partial_slot.empty()
        if response.context is not None:
            st.session_state.qualachat_context = response.context
        if retry_requested and not prompt:
            previous = st.session_state.qualachat_messages[-1]["response"]
            if previous.status is ResponseStatus.PARTIAL and response.status is ResponseStatus.ERROR:
                # A failed retry must leave the earlier deterministic tables visible,
                # while surfacing the latest safe provider error beside them.
                response = replace(
                    previous,
                    error_message=response.error_message or previous.error_message,
                    provider_error_status=response.provider_error_status,
                    execution_id=response.execution_id or previous.execution_id,
                    provider=response.provider or previous.provider,
                    model=response.model or previous.model,
                    duration_ms=response.duration_ms,
                    completed_at_utc=response.completed_at_utc or previous.completed_at_utc,
                )
            st.session_state.qualachat_messages[-1]["response"] = response
        else:
            st.session_state.qualachat_messages.append({"role": "assistant", "response": response})
        if response.status in (ResponseStatus.ERROR, ResponseStatus.PARTIAL):
            st.session_state.qualachat_retry = retry
        else:
            st.session_state.pop("qualachat_retry", None)
    st.rerun()
