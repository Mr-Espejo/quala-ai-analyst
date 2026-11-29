# Línea base antes de Comparar marcas

Fecha: 2026-11-28. Rama de trabajo: `codex/comparar-marcas`.

## Estado previo

El árbol ya contenía cambios locales del usuario en README, interfaz, sesión de documentos, contratos, adaptadores y pruebas. Se conservan; no se modificó el CSV original ni los ZIP de entrega.

## Pruebas

- `..\.venv\Scripts\python.exe -m pytest -q`: **121 passed**.
- Regresión dirigida: `test_agent_chains_sales_calls_and_passes_session_results_to_follow_up`, `tests/test_brio_reference.py` y `tests/test_analytics.py`: **14 passed**.
- La ejecución inicial con Python 3.14 del sistema no tenía pytest; se usó el entorno local del proyecto.

## Referencia Brío

Reproducida de forma independiente por `auditoria/auditar_ventas.py` y documentada en `docs/calidad_datos_y_referencia.md` y `auditoria/referencia_brio.json`.

- T1: **1.433.250.000 COP**; T2: **1.282.713.700 COP**.
- Ranking: Sur, **−30,27 %**; cobertura monetaria T2 **78/79**.
- Contraste Centro: reporte **−23 %**; CSV **−9,03 %**.
- La suite dirigida confirmó el flujo simulado de pregunta nueva y seguimiento con herramientas antes del cambio.

Calidad auditada: meses válidos enero–junio de 2026, una copia de IDs exactamente duplicados, cuarentena de IDs conflictivos, sin deduplicación por dimensiones, faltantes sin imputar y valores negativos conservados con advertencia.
