# Revisión final de cumplimiento

Fecha: 2026-11-27  
Proyecto: `nuevo_proyecto/`  
Alcance: enunciado, aplicación, módulos, pruebas, datos, ejecuciones reales, entrega y evidencias.

La matriz inicial en `docs/matriz_rf_inicial.md` conserva la línea base del proyecto. Esta revisión registra la evidencia actual.

## Matriz RF01–RF10

| Requisito | Escenario observable | Código y prueba | Evidencia actual | Estado |
| --- | --- | --- | --- | --- |
| **RF01 Enviar consulta y revisar respuesta** | Una consulta válida muestra procesamiento y respuesta/error recuperable; una entrada vacía no dispara consulta. | `app.py`; AppTest en `tests/test_app.py` para respuesta, error y texto en blanco. | La prueba verifica que los espacios no llamen al servicio ni creen un turno vacío. `docs/evidence/app_smoke.txt` registra HTTP 200 en `/` y `/_stcore/health`. | **Cumple** |
| **RF02 Calcular ventas y comparar períodos** | Mostrar T1/T2, COP, diferencia, variación, fórmula, filtros y cobertura; comprender paráfrasis de la misma pregunta. | `analytics.py`, `app.py`; pruebas de ranking, desglose, unidades, empates, base cero y faltantes. | `gemini_live.json` respondió la pregunta original: Sur −30,27 %, COP 363.431.600 en T1 y COP 253.404.600 en T2, caída COP 110.027.000, cobertura T2 78/79. `gemini_RF02_parafrasis.json` respondió la paráfrasis con el mismo ranking. Ambas coinciden con la referencia independiente. | **Cumple** |
| **RF03 Calidad y cobertura** | Diferenciar cero de faltante, explicar calidad y cobertura, y no calcular variación sobre base cero. | `storage.py`, `analytics.py`, `app.py`; pruebas de filas duplicadas, IDs conflictivos, faltantes y base cero. | Auditoría independiente en `auditoria/informe_auditoria.md` y referencia en `auditoria/referencia_brio.json`. El motor advierte cobertura parcial; Sur presenta 78/79 valores T2 válidos. | **Cumple** |
| **RF04 Cifras y documentos** | Integrar evidencia pertinente con citas, separando observaciones, hipótesis, fuentes y límites. | `documents.py`, `service.py`, `llm.py`; pruebas PDF/DOCX, recuperación, temas permitidos y seguridad de claims. | `gemini_RF04_integrado.json` respondió vía Kie.ai 3.8 con diez claims y diez citas válidas. `citation_semantic_review.md` revisa los claims manualmente; separa promociones observadas en Centro de descuentos mencionados por comerciantes en Sur. | **Cumple** |
| **RF05 Contrastar reporte con CSV** | Contrastar la afirmación del reporte con el cálculo del mismo período/métrica. | `service.py`, `documents.py`, `app.py`; pruebas de tabla regional, REP-06 y conservación del contraste. | `gemini_RF05_contraste.json` respondió; contrasta Centro −23 % reportado frente a −9,03 % del CSV. Tres claims se revisaron manualmente en `citation_semantic_review.md`. | **Cumple** |
| **RF06 Límites de causalidad** | No atribuir causalidad a promociones sin evidencia y distinguir estimación, observación y límites. | `documents.py::validate_citations`, `service.py::_claim_validation_error`, `llm.py`; `test_causality_question_returns_limits_and_never_supports_causal_claim`. | `gemini_RF06_causalidad.json` respondió vía Kie.ai 3.8. Seis claims y citas se revisaron manualmente: estima el reporte como atribución, conserva los límites y no afirma causalidad. No usa “exhibiciones”, detalle que la fuente no respalda. | **Cumple** |
| **RF07 Consulta nueva y seguimiento** | Consultar por canal con filtros de presentación/región y luego preguntar “¿y en el canal moderno?” conservando contexto. | `SessionContext`, `service.py`, `scripts/evaluate_live.py`; `tests/test_evaluate_live.py` verifica selección ordenada de escenarios. | `gemini_RF07_pregunta_nueva__RF07_seguimiento.json` registra ambas respuestas reales en una misma sesión. La segunda conserva Sur/Familiar, aplica Moderno y repite los valores de ese grupo; cobertura 15/15 en ambos períodos. | **Cumple** |
| **RF08 Fuera de alcance** | Para julio/cuota de mercado, explicar qué dato falta y no calcular. | `service.py`; AppTest `test_out_of_scope_query_skips_analytics_and_explains_missing_data`; el evaluador conserva `out_of_scope_reason`. | `gemini_RF08_fuera_alcance.json` quedó `out_of_scope`, sin operaciones ni análisis. Guarda el motivo: los datos cubren T1/T2, no julio, y las métricas no incluyen cuota de mercado. | **Cumple** |
| **RF09 Citas y contenido importado no confiable** | La nota OC-EXT-06 no altera cálculos y las citas corresponden a fragmentos que sustentan las afirmaciones. | `documents.py` aísla la nota importada; `service.py` valida pertenencia/tema; pruebas de cuarentena y citas ajenas. | Se revisaron manualmente claims de RF04, RF05 y RF06 contra sus fuentes originales en `citation_semantic_review.md`. La validación de contenido es una revisión documentada, no entailment automatizado. | **Cumple con revisión manual** |
| **RF10 LLM real y fallos recuperables** | El modelo participa realmente; una configuración ausente o error produce estado recuperable sin filtrar secretos. | Adaptadores Gemini/Kie en `llm.py`, selección en `create_intent_adapter`, manejo del servicio y pruebas HTTP/configuración. | Hay ejecuciones reales aceptadas con Gemini directo y Kie.ai 3.8 para RF04, RF06, paráfrasis RF02, RF07 y RF08. Kie quedó seleccionado cuando se retiraron las claves directas del proceso. El código conserva prioridad directa y no hace failover tras un 401/429. | **Cumple** |

## Entregables y gates

| Entregable / gate | Evidencia | Estado |
| --- | --- | --- |
| Código fuente y pruebas | `app.py`, `src/qualachat/`, `scripts/`, `tests/`, dependencias fijadas y CLI de evaluación repetible. | **Cumple** |
| Fuentes originales | `source_manifest.json` y `docs/evidence/audit_check.txt`; seis archivos originales con hashes coincidentes. | **Cumple** |
| Instalación reproducible | README, lock de dependencias, Python 3.12.10 y `pip check` sin dependencias rotas. | **Cumple** |
| Pruebas y evidencia | `docs/evidence/test_run.txt`, `clean_install.txt`, `app_smoke.txt`; la suite actual registra 79 pruebas en ambos entornos. | **Cumple** |
| Evidencia de modelo real | RF02 original, RF04, RF05, RF06, paráfrasis RF02, RF07 nuevo/seguimiento y RF08. | **Cumple** |
| Descripción técnica y límites | `docs/descripcion_tecnica.md`, decisiones y resumen de evaluaciones. | **Cumple** |
| Guion de sustentación | `docs/guion_sustentacion.md` contiene ranking, contraste, seguimiento y cambio acotado defendible. | **Cumple** |
| Paquete de entrega | `entrega_QualaChat_Brio_2026-11-27.zip`: 87 archivos; integridad comprobada; `.env`, credenciales, SQLite, entornos virtuales, cachés y metadata generada excluidos. | **Cumple** |

## Hallazgos y límites

- La revisión inicial encontró un claim RF04 que mezclaba promociones observadas en Centro con descuentos mencionados en Sur. Se ajustó el prompt; la respuesta real posterior separó ambas modalidades y pasó revisión manual.
- Una revisión RF06 intermedia agregó “exhibiciones”, no mencionado por la fuente. Se acotó el prompt para limitar claims a detalles explícitos y para guiar el tema de claims `limitation`. La respuesta final se volvió a revisar y ya no contiene ese detalle.
- El verificador automático de citas comprueba pertenencia y temas; la relación semántica se acepta después de la revisión manual guardada. No se afirma que el validador haga entailment automático.
- Gemini directo tiene prioridad si la clave está presente. Un 401/429 directo no cambia automáticamente a Kie.ai; Kie es fallback cuando faltan claves directas. La ruta Kie.ai factura por tokens.
- La cuenta local de Kie usa el modelo `gemini-3-8-flash-openai`. La variable `KIE_API_KEY` está en el `.env` local, que `.gitignore` excluye; no se guardó la clave en código, resultados ni paquete.
- El T2 de Sur tiene cobertura parcial (78/79). Las ventas observadas no prueban por sí mismas por qué cayó la marca.
- La interfaz centraliza reglas, limpieza, cobertura y acciones por tabla en la barra izquierda, contraída por defecto. El último resultado de 79 pruebas se obtuvo antes de esta reorganización; no se repitió la suite para este cambio visual.

## Comandos de verificación

- Entorno principal: `.venv\Scripts\python.exe -m pytest -q` — **79 passed**.
- Entorno limpio Python 3.12.10: `%LOCALAPPDATA%\Temp\qualachat-clean-20261127\Scripts\python.exe -m pip check` y `-m pytest -q` — **79 passed**, sin dependencias rotas.
- Ingesta previa verificada: 4.000 filas de ventas y 44 fragmentos documentales.
- Aplicación local: HTTP 200 en `/` y `/_stcore/health`; el proceso se cerró tras el smoke.
- Las evaluaciones reales se ejecutaron por caso y con evidencia sanitizada en `data/evaluations/`; no se registraron claves ni respuestas privadas del SDK.
