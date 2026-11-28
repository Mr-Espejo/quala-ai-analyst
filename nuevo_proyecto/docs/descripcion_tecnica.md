# Descripción técnica

## Arquitectura

La solución corre localmente con Python 3.12, Streamlit y SQLite. El flujo de una pregunta es:

1. Gemini devuelve un `IntentPlan` estructurado: clase de consulta, operación, métrica, agrupación y filtros propuestos.
2. Pydantic y el backend validan el esquema y restringen filtros y dimensiones a los valores conocidos del caso.
3. El motor SQL aplica las reglas de calidad y calcula subtotales, diferencias, variaciones, cobertura y advertencias. Gemini no genera cifras oficiales.
4. Para preguntas documentales o mixtas, el recuperador local selecciona fragmentos con fuente, localizador e identificador. Gemini recibe solo esos fragmentos y, cuando aplica, contexto numérico de solo lectura.
5. El backend valida que cada cita pertenezca a los fragmentos recuperados y que su tema esté permitido. Esa validación no demuestra entailment semántico entre cada afirmación y el texto citado; la síntesis LLM mantiene ese riesgo residual. La interfaz renderiza el cálculo estructurado desde SQLite y distingue hechos, hipótesis y límites.

`analytics.py` conserva las operaciones numéricas permitidas; `documents.py` extrae PDFs, DOCX y Markdown, recupera lexicalmente y comprueba soporte de citas; `contracts.py` fija los esquemas; `llm.py` contiene adaptadores de Gemini directo y de Gemini por Kie.ai; `service.py` coordina el plan, el cálculo, la recuperación y la respuesta; `app.py` presenta el chat.

## Datos y trazabilidad

Los seis insumos se copian sin alteración a `data/sources/` y se comparan con SHA-256 en `source_manifest.json`. La base conserva la fila fuente y el JSON original. Los importes COP se almacenan como enteros; las variaciones usan `Decimal`. La ingesta documenta valores no numéricos y negativos como alertas en vez de ocultarlos.

El cálculo abarca Brío y los meses válidos de enero a junio de 2026. Normaliza espacios y casing de marca; colapsa solo duplicados exactos por ID; excluye IDs conflictivos; no deduplica por dimensiones; no imputa faltantes ni asigna meses inválidos. Los recuentos válidos/observados señalan cobertura parcial. La tabla de cada respuesta muestra los valores; la barra lateral izquierda, contraída por defecto, centraliza las reglas, la cobertura y las acciones de limpieza por tabla.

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
