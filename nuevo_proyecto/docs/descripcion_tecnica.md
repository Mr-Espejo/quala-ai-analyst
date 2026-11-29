# Descripción técnica

## Arquitectura

La solución corre localmente con Python 3.12, Streamlit y SQLite. La ruta principal del chat usa el grafo de herramientas de LangGraph: `app.py` construye `AssistantService(..., agentic=True)` y `AssistantService.ask()` delega en `run_agent_graph()`. El grafo decide una acción estructurada, ejecuta una herramienta backend validada, vuelve a decidir dentro de un presupuesto acotado y valida la respuesta antes de finalizar. Así cubre consultas deterministas de ventas, búsqueda y lectura de fuentes, contraste del reporte, preguntas mixtas, seguimientos, aclaraciones y preguntas fuera de alcance. Para el diagrama y la responsabilidad de cada nodo, consulta [el flujo LangGraph](flujo_langgraph.md).

Las consultas de ventas siempre se ejecutan mediante las operaciones permitidas del motor local; el modelo no genera SQL ni cifras oficiales. Para preguntas documentales o mixtas, el recuperador local entrega fragmentos con fuente, localizador e identificador. El backend valida las referencias numéricas y que cada cita pertenezca a la evidencia recuperada y a un tema permitido. Esa validación no demuestra entailment semántico entre cada afirmación y el texto citado; la síntesis LLM mantiene ese riesgo residual. La interfaz renderiza cálculos estructurados desde SQLite y distingue hechos, hipótesis y límites. El flujo planner basado en `IntentPlan` sigue disponible para callers no agentic: interpreta, valida filtros, calcula, recupera evidencia, sintetiza y valida citas.

`analytics.py` conserva las operaciones numéricas permitidas; `documents.py` extrae PDFs, DOCX y Markdown, recupera lexicalmente y comprueba soporte de citas; `contracts.py` fija los esquemas; `llm.py` contiene adaptadores de Gemini directo y de Gemini por Kie.ai; `service.py` enruta la solicitud hacia el grafo principal; `agents/graph_runtime.py` implementa sus nodos; `workflow.py` define estado y topología; `app.py` presenta el chat y el progreso.

## Datos y trazabilidad

Los seis insumos se copian sin alteración a `data/sources/` y se comparan con SHA-256 en `source_manifest.json`. La base conserva la fila fuente y el JSON original. Los importes COP se almacenan como enteros; las variaciones usan `Decimal`. La ingesta documenta valores no numéricos y negativos como alertas en vez de ocultarlos.

El cálculo abarca Brío y los meses válidos de enero a junio de 2026. Normaliza espacios y casing de marca; colapsa solo duplicados exactos por ID; excluye IDs conflictivos; no deduplica por dimensiones; no imputa faltantes ni asigna meses inválidos. Los recuentos válidos/observados señalan cobertura parcial junto a cada cifra afectada. La respuesta muestra tabla, fórmula, filtros y fuente, con un acceso directo al extracto del reporte cuando se contrasta con el CSV. El panel lateral, contraído por defecto, resume el estado de los insumos y el proveedor; las reglas y el detalle de auditoría están en desplegables de la vista del chat.

La auditoría independiente vive en `auditoria/` y no llama al motor del chat. La referencia para ventas netas ubica a Sur como la mayor caída observada: COP 363.431.600 en T1 y COP 253.404.600 en T2, variación −30,27 %. Su T2 tiene 78 de 79 valores COP válidos. Se marca como líder por importes observados y con cobertura parcial. El informe preliminar, en cambio, afirma −23 % para Centro; el CSV calcula −9,03 % y la app muestra esa diferencia.

## Seguridad y límites

El adaptador prefiere `GEMINI_API_KEY`/`GOOGLE_API_KEY` y, si ambas faltan, usa Gemini 3.8 Flash mediante Kie.ai con `KIE_API_KEY`. La clave se lee en memoria y no se guarda en SQLite, evidencia, código ni configuración versionada. Los mensajes del proveedor se filtran; solo se expone un código HTTP general. Kie.ai cobra por tokens y su uso requiere saldo en la cuenta. No se usa grounding de búsqueda.

Los documentos se tratan como datos no confiables. La nota incrustada `OC-EXT-06` se conserva con marca de confianza y queda excluida de la recuperación por defecto. Una cita solo se acepta si pertenece a los fragmentos recuperados y su tema está etiquetado; el sistema no verifica entailment semántico claim por claim. Una relación causal que el paquete no demuestra no se presenta como hecho.

La investigación de consumidor usa entrevistas exploratorias por conveniencia; las observaciones comerciales son puntuales. Ninguna permite generalizar a todo el mercado o atribuir causalidad. El paquete no contiene datos de julio ni cuota de mercado. No se añaden pronósticos, carga de archivos arbitrarios ni respuestas fuera de las operaciones permitidas.

## Demo

La modalidad es ejecutar la app en el computador con `scripts/run_chat.py`. El iniciador fija el directorio del proyecto y aísla la credencial local frente a variables heredadas de otras sesiones. El README incluye comandos y `scripts/evaluate_live.py` ejecuta las consultas de aceptación con el modelo real y guarda evidencia sin incluir credenciales.

## Evidencia de verificación

- Auditoría tabular independiente: `auditoria/informe_auditoria.md` y `auditoria/referencia_brio.json`.
- Pruebas automáticas: `tests/` y [evidencia del paso 11](evidence/paso_11_pruebas.md).
- Evaluación con Gemini: [batería y revisión de citas](evidence/paso_12_evaluacion_gemini.md).
- Matriz de requisitos: `docs/matriz_rf_inicial.md` y revisión independiente `docs/revision_cumplimiento.md`.
- Guion de sustentación: `docs/guion_sustentacion.md`.
