from __future__ import annotations

from dataclasses import replace
import hashlib

import streamlit as st

from qualachat.analytics import brand_catalog
from qualachat.bootstrap import ensure_ready
from qualachat.contracts import ChatMode, SessionContext
from qualachat.documents import extract_uploaded_document
from qualachat.llm import check_provider_connection, configured_provider
from qualachat.service import AssistantResponse, AssistantService, ResponseStatus
from qualachat.ui import follow_up_questions, render_quality_panel, render_response


CHAT_AVATARS = {"user": ":material/person:", "assistant": ":material/analytics:"}


st.set_page_config(
    page_title="QualaChat",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    [data-testid="stAppDeployButton"],
    [data-testid="stDeployButton"],
    .stAppDeployButton {
        display: none !important;
    }
    [data-testid="stChatMessage"] {
        background: transparent;
        align-items: flex-start;
        padding: 0;
    }
    [data-testid="stChatMessageContent"] {
        min-width: 0;
        padding: 0.75rem 1rem;
        overflow-wrap: anywhere;
    }
    [data-testid="stChatMessage"]:has(> [aria-label="Chat message from user"]) {
        flex-direction: row-reverse;
    }
    [data-testid="stChatMessageContent"][aria-label="Chat message from user"] {
        flex: 0 1 auto;
        width: fit-content;
        max-width: min(42rem, 78%);
        background: rgba(8, 125, 114, 0.13);
        border: 1px solid rgba(8, 125, 114, 0.24);
        border-radius: 1.125rem 0.375rem 1.125rem 1.125rem;
    }
    [data-testid="stChatMessageContent"][aria-label="Chat message from assistant"] {
        background: rgba(115, 130, 137, 0.055);
        border: 1px solid rgba(115, 130, 137, 0.24);
        border-left: 2px solid #087D72;
        border-radius: 0.375rem 1.125rem 1.125rem 1.125rem;
    }
    [data-testid="stChatMessage"] > [data-testid="stChatMessageAvatarCustom"] {
        background-color: rgba(8, 125, 114, 0.12);
        border-radius: 50%;
    }
    @media (max-width: 600px) {
        [data-testid="stChatMessageContent"] {
            padding: 0.625rem 0.75rem;
        }
        [data-testid="stChatMessageContent"][aria-label="Chat message from user"] {
            max-width: 86%;
        }
    }
    [data-testid="stStatusWidgetRunningIcon"],
    .st-key-qualachat_pending [data-testid="stChatMessageAvatarCustom"] {
        display: grid;
        place-items: center;
    }
    [data-testid="stStatusWidgetRunningIcon"] > *,
    .st-key-qualachat_pending [data-testid="stChatMessageAvatarCustom"] > * {
        display: none;
    }
    [data-testid="stStatusWidgetRunningIcon"]::after,
    .st-key-qualachat_pending [data-testid="stChatMessageAvatarCustom"]::after {
        content: "";
        box-sizing: border-box;
        width: 1.125rem;
        height: 1.125rem;
        border: 2px solid rgba(8, 125, 114, 0.28);
        border-top-color: #087D72;
        border-radius: 50%;
        animation: qualachat-spin 0.8s linear infinite;
    }
    @keyframes qualachat-spin {
        to { transform: rotate(360deg); }
    }
    @media (prefers-reduced-motion: reduce) {
        [data-testid="stStatusWidgetRunningIcon"]::after,
        .st-key-qualachat_pending [data-testid="stChatMessageAvatarCustom"]::after {
            animation: none;
        }
    }
    :is(.st-key-qualachat_examples, .st-key-qualachat_followups) [data-testid="stBaseButton-secondary"] {
        min-height: 4.25rem;
        text-align: left;
        justify-content: flex-start;
    }
    :is(.st-key-qualachat_examples, .st-key-qualachat_followups) [data-testid="stBaseButton-secondary"]:is(:hover, :focus-visible) {
        border-color: #087D72;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource(show_spinner="Preparando ventas y documentos…")
def _load_resources():
    return ensure_ready()


def _remove_uploaded_document() -> None:
    version = st.session_state.get("qualachat_upload_widget_version", 0)
    st.session_state.pop("qualachat_uploaded_document", None)
    st.session_state.pop(f"qualachat_document_upload_{version}", None)
    st.session_state["qualachat_upload_widget_version"] = version + 1


def _merge_partial_retry(previous: AssistantResponse, current: AssistantResponse) -> AssistantResponse:
    evidence_by_id = {item.id: item for item in previous.evidence}
    evidence_by_id.update({item.id: item for item in current.evidence})
    return replace(
        previous,
        status=ResponseStatus.PARTIAL,
        summary=current.summary or previous.summary,
        analysis=current.analysis or previous.analysis,
        additional_analyses=current.additional_analyses or previous.additional_analyses,
        report_comparison=current.report_comparison or previous.report_comparison,
        evidence=tuple(evidence_by_id.values()),
        explanation=current.explanation or previous.explanation,
        citation_checks=current.citation_checks or previous.citation_checks,
        tool_steps=tuple(dict.fromkeys((*previous.tool_steps, *current.tool_steps))),
        warnings=tuple(dict.fromkeys((*previous.warnings, *current.warnings))),
        error_message=current.error_message or previous.error_message,
        provider_error_status=current.provider_error_status or previous.provider_error_status,
        context=current.context or previous.context,
        provider=current.provider or previous.provider,
        model=current.model or previous.model,
        execution_id=current.execution_id or previous.execution_id,
        duration_ms=current.duration_ms or previous.duration_ms,
        completed_at_utc=current.completed_at_utc or previous.completed_at_utc,
        mode=current.mode,
    )


st.session_state.setdefault("qualachat_upload_widget_version", 0)

MODE_LABELS = {
    ChatMode.BRIO.value: "Brío",
    ChatMode.COMPARE_BRANDS.value: "Multimarca",
}
EXAMPLE_QUESTIONS = {
    ChatMode.BRIO: (
        "¿Dónde cayó más Brío entre T1 y T2?",
        "¿Qué cambió por canal para Brío entre T1 y T2?",
        "¿Coinciden el reporte y las ventas de Brío por región?",
    ),
    ChatMode.COMPARE_BRANDS: (
        "¿Brío cayó más que Luma entre T1 y T2?",
        "¿Cómo variaron las ventas de Brío y Luma en el canal moderno entre T1 y T2?",
        "¿Cómo cambiaron las unidades vendidas de Brío y Luma entre T1 y T2?",
    ),
}

with st.container(border=True):
    heading, selector = st.columns([2, 1], vertical_alignment="center")
    with heading:
        st.title("QualaChat")
        st.caption("Análisis comercial · T1 → T2 2026")
    with selector:
        mode = ChatMode(st.radio(
            "Modo de análisis",
            options=tuple(MODE_LABELS),
            format_func=MODE_LABELS.__getitem__,
            horizontal=True,
            key="qualachat_mode_selector",
        ))

if "qualachat_messages_by_mode" not in st.session_state:
    st.session_state.qualachat_messages_by_mode = {
        ChatMode.BRIO.value: st.session_state.get("qualachat_messages", []),
        ChatMode.COMPARE_BRANDS.value: [],
    }
messages_by_mode = st.session_state.qualachat_messages_by_mode
messages_by_mode.setdefault(ChatMode.BRIO.value, [])
messages_by_mode.setdefault(ChatMode.COMPARE_BRANDS.value, [])

if "qualachat_contexts_by_mode" not in st.session_state:
    legacy_context = st.session_state.get("qualachat_context", SessionContext())
    st.session_state.qualachat_contexts_by_mode = {
        ChatMode.BRIO.value: legacy_context,
        ChatMode.COMPARE_BRANDS.value: SessionContext(mode=ChatMode.COMPARE_BRANDS),
    }
contexts_by_mode = st.session_state.qualachat_contexts_by_mode
for chat_mode in ChatMode:
    contexts_by_mode.setdefault(chat_mode.value, SessionContext(mode=chat_mode))

if "qualachat_retries_by_mode" not in st.session_state:
    legacy_retry = st.session_state.get("qualachat_retry")
    st.session_state.qualachat_retries_by_mode = (
        {ChatMode.BRIO.value: legacy_retry} if legacy_retry is not None else {}
    )
retries_by_mode = st.session_state.qualachat_retries_by_mode
messages = messages_by_mode[mode.value]
context = contexts_by_mode[mode.value]
# Keep the original keys as aliases for existing Streamlit sessions and callers.
st.session_state.qualachat_messages = messages
st.session_state.qualachat_context = context
st.session_state.qualachat_retry = retries_by_mode.get(mode.value)


with st.sidebar:
    st.header("Fuentes y configuración")
    with st.container(border=True):
        st.subheader("Datos de ventas")
        try:
            resources = _load_resources()
            row_count = f"{resources.ingest.row_count:,}".replace(",", ".")
            st.caption(f"{row_count} filas en el archivo de ventas")
            if mode is ChatMode.COMPARE_BRANDS:
                st.caption("Marcas disponibles · " + ", ".join(brand_catalog(resources.database)))
            with st.expander("Ver detalles del CSV"):
                st.caption("Archivo · `02_Ventas_2026.csv`")
                st.caption("Huella SHA-256 para verificar el archivo.")
                st.code(resources.ingest.source_sha256, language=None, wrap_lines=True)
        except Exception:
            st.error("No pudimos cargar los datos de ventas. Revisa los archivos en data/sources y vuelve a cargar la app.")
            st.stop()

    with st.container(border=True):
        st.subheader("Añadir un documento")
        st.caption("El chat podrá consultar el documento durante esta sesión.")
        upload_key = f"qualachat_document_upload_{st.session_state.qualachat_upload_widget_version}"
        uploaded_file = st.file_uploader(
            "Sube un PDF o DOCX",
            type=["pdf", "docx"],
            accept_multiple_files=False,
            key=upload_key,
            help="Tamaño máximo: 20 MB.",
        )
        if uploaded_file is not None:
            uploaded_bytes = uploaded_file.getvalue()
            upload_digest = hashlib.sha256(uploaded_bytes).hexdigest()
            current_document = st.session_state.get("qualachat_uploaded_document")
            if current_document is None or current_document.get("sha256") != upload_digest:
                try:
                    chunks = tuple(extract_uploaded_document(uploaded_file.name, uploaded_bytes))
                    st.session_state.qualachat_uploaded_document = {
                        "name": uploaded_file.name,
                        "sha256": upload_digest,
                        "bytes": uploaded_bytes,
                        "chunks": chunks,
                        "error": None,
                    }
                except ValueError as exc:
                    st.session_state.qualachat_uploaded_document = {
                        "name": uploaded_file.name,
                        "sha256": upload_digest,
                        "chunks": (),
                        "error": str(exc),
                    }
        current_document = st.session_state.get("qualachat_uploaded_document")
        if current_document:
            if current_document.get("error"):
                st.error(f"No pudimos leer {current_document['name']}. {current_document['error']}")
            else:
                st.success(f"Procesado · {len(current_document['chunks'])} fragmentos disponibles")
                st.caption(current_document["name"])
            st.button(
                "Retirar documento",
                key="qualachat_remove_uploaded_document",
                on_click=_remove_uploaded_document,
                use_container_width=True,
            )

    with st.container(border=True):
        st.subheader("Conexión del asistente")
        provider = configured_provider()
        if provider == "Gemini":
            st.success("Gemini configurado para esta sesión")
        elif provider == "Kie.ai":
            st.success("Gemini configurado mediante Kie.ai")
        else:
            st.info("Falta conectar el asistente. Agrega una clave en el archivo .env: GEMINI_API_KEY, GOOGLE_API_KEY o KIE_API_KEY.")
        if provider:
            if st.button("Comprobar proveedor", width="stretch"):
                with st.spinner("Enviando una consulta de prueba…"):
                    st.session_state.qualachat_provider_check = check_provider_connection()
            result = st.session_state.get("qualachat_provider_check")
            if result is None:
                st.caption("Conexión sin comprobar. El botón envía una consulta de prueba.")
            else:
                level, message = result
                getattr(st, level)(message)

    st.divider()
    if st.button("Limpiar conversación", width="stretch", help=f"Borra el historial de {MODE_LABELS[mode.value]}."):
        messages_by_mode[mode.value] = []
        contexts_by_mode[mode.value] = SessionContext(mode=mode)
        retries_by_mode.pop(mode.value, None)
        st.session_state.qualachat_messages = messages_by_mode[mode.value]
        st.session_state.qualachat_context = contexts_by_mode[mode.value]
        st.session_state.pop("qualachat_retry", None)
        st.rerun()

example_prompt = None
if not messages:
    with st.container(key="qualachat_examples"):
        if mode is ChatMode.BRIO:
            st.subheader("Desempeño de Brío")
            st.caption("Consulta ventas por región o canal y contrasta los resultados con el reporte comercial.")
        else:
            st.subheader("Comparación de marcas")
            st.caption("Compara las marcas del CSV por venta neta en COP o por unidades vendidas.")
        for column, question in zip(st.columns(3), EXAMPLE_QUESTIONS[mode], strict=True):
            if column.button(question, width="stretch"):
                example_prompt = question

for index, message in enumerate(messages):
    with st.chat_message(message["role"], avatar=CHAT_AVATARS[message["role"]]):
        if message["role"] == "user":
            st.markdown(message["content"])
        else:
            response = message["response"]
            render_response(response)
            if index == len(messages) - 1:
                previous_questions = []
                for previous in messages[:-1]:
                    if previous["role"] == "user":
                        previous_questions.append(previous["content"])
                    else:
                        previous_questions.extend(previous["response"].suggested_questions or ())
                suggestions = follow_up_questions(response, previous_questions)
                if suggestions:
                    with st.container(key="qualachat_followups"):
                        st.caption("Preguntas de seguimiento")
                        for column, question in zip(st.columns(len(suggestions)), suggestions, strict=True):
                            if column.button(
                                question, key=f"followup_{mode.value}_{index}_{question}", width="stretch",
                            ):
                                example_prompt = question

render_quality_panel()

retry = retries_by_mode.get(mode.value)
retry_requested = retry is not None and bool(messages) and st.button("Reintentar última pregunta")
prompt_label = (
    "Pregunta sobre ventas y evidencia de Brío…"
    if mode is ChatMode.BRIO else "Pregunta sobre las marcas del CSV…"
)
typed_prompt = st.chat_input(prompt_label)
prompt = (example_prompt or typed_prompt or "").strip()
if prompt:
    messages.append({"role": "user", "content": prompt})
    retry = (prompt, context)
    retries_by_mode[mode.value] = retry
    st.session_state.qualachat_retry = retry
    with st.chat_message("user", avatar=CHAT_AVATARS["user"]):
        st.markdown(prompt)

if prompt or retry_requested:
    question, original_context = retry
    progress_state = {"partial_response": None}
    pending = st.container(key="qualachat_pending")
    with pending.chat_message("assistant", avatar=":material/progress_activity:"):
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
                if (
                    partial_response.analysis is not None
                    or partial_response.additional_analyses
                    or partial_response.report_comparison
                    or partial_response.evidence
                    or partial_response.explanation
                ):
                    progress_state["partial_response"] = partial_response
                with partial_slot.container():
                    render_response(partial_response)

        try:
            active_document = st.session_state.get("qualachat_uploaded_document")
            session_corpus = (
                *resources.corpus,
                *(active_document.get("chunks", ()) if active_document else ()),
            )
            service = AssistantService(database=resources.database, corpus=session_corpus, agentic=True)
            progress_slot.caption("Preparando respuesta…")
            ask_options = {"context": original_context, "on_progress": show_progress}
            if mode is not ChatMode.BRIO:
                ask_options["mode"] = mode
            response = service.ask(question, **ask_options)
        except Exception:
            progress_partial_response = progress_state["partial_response"]
            if progress_partial_response is not None:
                response = replace(
                    progress_partial_response,
                    status=ResponseStatus.PARTIAL,
                    summary=(
                        progress_partial_response.summary
                        or "El cálculo está listo; la síntesis documental quedó pendiente."
                    ),
                    error_message=(
                        "No se completó la síntesis y validación de la evidencia. "
                        "Puedes reintentar esta pregunta sin duplicarla en el historial."
                    ),
                    context=progress_partial_response.context or original_context,
                    mode=mode,
                )
            else:
                response = AssistantResponse(
                    status=ResponseStatus.ERROR,
                    question=question,
                    summary="No se pudo procesar la pregunta. Puedes volver a intentarlo.",
                    mode=mode,
                )
        progress_partial_response = progress_state["partial_response"]
        if progress_partial_response is not None and response.status is ResponseStatus.ERROR:
            response = replace(
                progress_partial_response,
                status=ResponseStatus.PARTIAL,
                error_message=(
                    response.error_message
                    or "No se completó la síntesis y validación de la evidencia. "
                    "Puedes reintentar esta pregunta sin duplicarla en el historial."
                ),
                provider_error_status=response.provider_error_status,
                context=progress_partial_response.context or original_context,
                mode=mode,
            )
        elif progress_partial_response is not None and response.status in {
            ResponseStatus.ANSWERED,
            ResponseStatus.PARTIAL,
        }:
            evidence_by_id = {item.id: item for item in progress_partial_response.evidence}
            evidence_by_id.update({item.id: item for item in response.evidence})
            response = replace(
                response,
                analysis=response.analysis or progress_partial_response.analysis,
                additional_analyses=(
                    response.additional_analyses or progress_partial_response.additional_analyses
                ),
                report_comparison=(
                    response.report_comparison or progress_partial_response.report_comparison
                ),
                evidence=tuple(evidence_by_id.values()),
                tool_steps=tuple(dict.fromkeys((
                    *progress_partial_response.tool_steps,
                    *response.tool_steps,
                ))),
                warnings=tuple(dict.fromkeys((
                    *progress_partial_response.warnings,
                    *response.warnings,
                ))),
                execution_id=response.execution_id or progress_partial_response.execution_id,
                provider=response.provider or progress_partial_response.provider,
                model=response.model or progress_partial_response.model,
            )
        progress_slot.empty()
        partial_slot.empty()
        if response.context is not None and response.context.mode is mode:
            contexts_by_mode[mode.value] = response.context
            st.session_state.qualachat_context = response.context
        if retry_requested and not prompt:
            previous = messages[-1]["response"]
            if (
                previous.status is ResponseStatus.PARTIAL
                and response.status in {ResponseStatus.ERROR, ResponseStatus.PARTIAL}
            ):
                response = _merge_partial_retry(previous, response)
            messages[-1]["response"] = response
        else:
            messages.append({"role": "assistant", "response": response})
        if response.status in (ResponseStatus.ERROR, ResponseStatus.PARTIAL):
            retries_by_mode[mode.value] = retry
            st.session_state.qualachat_retry = retry
        else:
            retries_by_mode.pop(mode.value, None)
            st.session_state.pop("qualachat_retry", None)
        st.session_state.qualachat_messages = messages
    st.rerun()
