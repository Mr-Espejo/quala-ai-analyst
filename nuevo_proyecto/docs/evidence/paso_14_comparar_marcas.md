# Paso 14 — Comparar marcas

Fecha: 2026-11-28. Rama: `codex/comparar-marcas`.

## Cambio y piezas reutilizadas

Se agregó el selector Brío (predeterminado) / Comparar marcas, con historial y contexto aislados por modo. El chat sigue usando el agente Gemini, las herramientas de `tools/` y el mismo motor SQLite de solo lectura. El catálogo de marcas se deriva del CSV; el backend fija Brío en su modo y valida el alcance en modo multimarcas. Ambos modos conservan las mismas reglas de fechas, deduplicación, faltantes y movimientos negativos. El README documenta el flujo y el límite de cobertura de la investigación.

## Brío: línea base y comprobación en vivo

La referencia de línea base se conserva en [linea_base_comparar_marcas.md](linea_base_comparar_marcas.md): T1 **1.433.250.000 COP**, T2 **1.282.713.700 COP**, Sur **−30,27 %** con cobertura monetaria de T2 **78/79**, y Centro **−23 %** en el reporte frente a **−9,03 %** en el CSV.

Con Gemini real en el navegador, una consulta amplia que pidió ranking, cobertura y contraste documental produjo las tablas calculadas y las fuentes, pero Gemini agotó su límite de análisis antes de completar la explicación. El reintento de la misma pregunta volvió a quedar parcial. Las consultas más acotadas sí se completaron:

- Sur, venta neta: **COP 363.431.600 → 253.404.600**, diferencia **−COP 110.027.000**, variación **−30,27 %**, cobertura T2 **78/79**.
- Seguimiento en Sur por canal y unidades: Moderno **16.412 → 11.448** (−30,25 %); Tradicional **20.028 → 14.161** (−29,29 %). Una segunda agregación independiente del CSV produjo los mismos totales y coberturas: 39/39 y 39/39 para Moderno; 39/39 y 40/40 para Tradicional.
- En el resultado parcial amplio se observó el contraste de Centro con la fuente del reporte (`05_Reporte_Comercial.pdf`, página 1 / tabla regional) y la cifra CSV. La atribución del dato del reporte quedó visible aunque la síntesis generativa no terminó.

## Comparar marcas: recorrido real y referencia independiente

Gemini real respondió «¿Brío cayó más que Luma entre T1 y T2?» con ambas marcas y sus filtros:

- Brío: **COP 1.433.250.000 → 1.282.713.700**, **−10,50 %**; cobertura T2 **393/394**, parcial.
- Luma: **COP 1.413.926.400 → 1.500.572.500**, **+6,13 %**; cobertura T2 **403/403**. El movimiento negativo de Luma se conservó con su signo y apareció como advertencia.

El seguimiento «¿Y si lo medimos en unidades en el canal moderno?» mantuvo Brío y Luma, cambió a unidades y aplicó Canal Moderno:

- Brío: **63.736 → 56.901 unidades**, **−10,72 %**; cobertura completa.
- Luma: **68.705 → 72.977 unidades**, **+6,22 %**; cobertura completa.

Los resultados coinciden con las referencias independientes leídas y sumadas desde el CSV por `tests/test_multibrand_reference.py`; la misma prueba cubre fechas inválidas, copia exacta duplicada, faltantes y valores negativos. La interfaz mostró marcas, filtros, períodos, fórmula, cobertura, archivo fuente y SHA-256 **05a505ecdee72a7e7ad810f81a45d1438856d8c68224f6d8862edb533cf7719a**.

## Trabajo delegado y pruebas

- **Motor y datos:** el subagente revisó y limitó sus cambios al motor cuantitativo y la herramienta de ventas. Su verificación dirigida reportó **14 pruebas aprobadas**; incluyó catálogo validado, alcance Brío fijado, agrupación por marca, marca desconocida, cobertura parcial y signo negativo.
- **Chat e interfaz:** el subagente coordinó el contrato con el motor e implementó los modos y el contexto aislado en la sesión, el agente y la interfaz. Reportó **71 pruebas dirigidas aprobadas**, compilación y `git diff --check`; la UI conserva el alcance Brío y presenta filtros y fuentes.
- **Verificación:** el subagente añadió la referencia CSV independiente y las pruebas de integración / interfaz: **13 pruebas** en `test_multibrand_reference.py`, `test_multibrand_engine.py` y `test_multibrand_modes.py`. Incluyen el seguimiento COP→unidades, cambio de modo en ambos sentidos, intento de ampliar Brío y bloqueo de interpretar el reporte como evidencia de otra marca.
- **Integración final:** `.venv\Scripts\python.exe -m pytest -q`: **135 passed** (21,55 s). También se verificaron compilación de Python y `git diff --check`.

## Alcance y límites observados

Los datos cuantitativos permiten comparar las marcas del CSV. El estudio, las observaciones comerciales y el reporte cubren Brío; no prueban por qué cambió Luma u otra marca. El modo multimarcas señala esa falta de evidencia y pide investigación específica para atribuir causas. La consulta amplia de Brío agotó el límite del proveedor dos veces; el recorrido acotado de Brío y el recorrido completo multimarcas con seguimiento sí terminaron con Gemini real. No se publicó ni se hizo push; los ZIP de entrega no se modificaron.
