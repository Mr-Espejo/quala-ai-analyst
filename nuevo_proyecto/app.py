from __future__ import annotations

import streamlit as st

from qualachat.bootstrap import ensure_ready
from qualachat.contracts import SessionContext
from qualachat.llm import configured_provider
from qualachat.service import (
    AssistantResponse,
    AssistantService,
    ResponseStatus,
)


from qualachat.ui import render_response


st.set_page_config(page_title="QualaChat · Brío", page_icon="📊", layout="wide")


@st.cache_resource(show_spinner="Preparando ventas y documentos…")
def _load_resources():
    return ensure_ready()


st.title("QualaChat · Brío")
st.caption("Consulta el desempeño de ventas y contrasta los resultados con la evidencia del paquete.")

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
    if st.button("Limpiar conversación", use_container_width=True):
        st.session_state.pop("qualachat_messages", None)
        st.session_state.pop("qualachat_retry", None)
        st.session_state["qualachat_context"] = SessionContext()
        st.rerun()

if "qualachat_messages" not in st.session_state:
    st.session_state.qualachat_messages = []
if "qualachat_context" not in st.session_state:
    st.session_state.qualachat_context = SessionContext()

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
        try:
            service = AssistantService(database=resources.database, corpus=resources.corpus)
            with st.spinner("Interpretando la pregunta y consultando las fuentes…", show_time=True):
                response = service.ask(question, context=original_context)
        except Exception:
            response = AssistantResponse(
                status=ResponseStatus.ERROR,
                question=question,
                summary="No se pudo procesar la pregunta. Puedes volver a intentarlo.",
            )
        if response.context is not None:
            st.session_state.qualachat_context = response.context
        if retry_requested and not prompt:
            previous = st.session_state.qualachat_messages[-1]["response"]
            if previous.status is not ResponseStatus.PARTIAL or response.status is not ResponseStatus.ERROR:
                st.session_state.qualachat_messages[-1]["response"] = response
        else:
            st.session_state.qualachat_messages.append({"role": "assistant", "response": response})
        if response.status in (ResponseStatus.ERROR, ResponseStatus.PARTIAL):
            st.session_state.qualachat_retry = retry
        else:
            st.session_state.pop("qualachat_retry", None)
    st.rerun()
