# Ensayo del agente de herramientas

Se probó el chat de Streamlit en Chrome con Gemini real vía Kie.ai. El desplegable de herramientas permitió verificar las consultas ejecutadas.

| Caso | Resultado observado |
| --- | --- |
| Región que retrocedió menos y desglose posterior | Gemini ejecutó una consulta regional y luego otra por canal para Norte. Norte tuvo una variación de −3,48 %. |
| Seguimiento con cambio a unidades | Conservó Norte y la agrupación por canal. Moderno pasó de 12.141 a 11.718 unidades y Tradicional de 14.743 a 14.238. |
| Contraste con cita del pasaje | Mostró el PDF y el CSV lado a lado. El reporte prioriza a Centro con −23 %, mientras el CSV calcula −9,03 % para Centro y ubica a Sur primero con −30,27 %. El pasaje está en la página 1 del reporte. |

Se verificaron los totales por canal con una suma independiente del CSV. El primer ensayo documental quedó parcial al encontrar cifras y localizadores literales en la respuesta. Se ajustó la validación y se repitió el contraste. El resultado final incluyó la cita verificada y la tabla. Las pruebas automatizadas cubren también fallos del proveedor, referencias inventadas y recuperación del contexto.

## Verificación interactiva adicional · 28 de noviembre de 2026

La sesión se ejecutó desde el campo de chat de Streamlit con Gemini vía Kie.ai (`gemini-3-8-flash-openai`). La secuencia visible en «Herramientas consultadas» y en `data/runtime/chat_events.jsonl` fue:

| Pregunta | Secuencia | Resultado comprobado |
| --- | --- | --- |
| Menor caída regional y posterior desglose por canal | `query_sales` → `query_sales` | Norte fue la menor caída entre regiones negativas: −3,48 %. El segundo resultado filtró Norte y agrupó por canal: Moderno COP 124.819.200 → COP 120.485.700; Tradicional COP 147.416.800 → COP 142.287.700. |
| Seguimiento «¿Y en unidades?» | `query_sales` → `query_sales` | El agente cambió a unidades y conservó el análisis regional junto con el filtro Norte/agrupación por canal. Para Norte: Moderno 12.141 → 11.718; Tradicional 14.743 → 14.238. |
| Región priorizada por el reporte, sin cifras | `search_sources` → `read_source` | El chat atribuyó a Centro la prioridad, mostró `05_Reporte_Comercial.pdf`, página 1, `REP-01`, y confirmó «Cita verificada contra los fragmentos recuperados». Evidencia `ev-e6d0063f0388`. |
| Contraste que pide cifra, fuente y reporte | `search_sources` → `read_source` → `compare_report` | La tabla y la referencia al PDF se conservaron en respuesta parcial. La síntesis numérica no superó la validación de referencias en esa pasada. La interfaz mantuvo el botón de reintento. |

Las sumas independientes desde `02_Ventas_2026.csv`, deduplicando IDs idénticos y excluyendo meses fuera de T1/T2, coincidieron con las tablas y las series de los gráficos. Entre otros valores: Norte COP 272.236.000 → COP 262.773.400 (−3,48 %); Sur COP 363.431.600 → COP 253.404.600 (−30,27 %, cobertura T2 78/79); Centro COP 314.314.900 → COP 285.924.400 (−9,03 %). Para unidades por canal en Norte coincidieron 12.141/11.718 y 14.743/14.238.

Kie.ai devolvió HTTP 504 en consultas largas. El adaptador registró y limitó cada reintento a un intento adicional; en una reejecución el segundo intento también falló. La pregunta documental breve posterior sí terminó con cita validada. El registro persistente contiene estados, tiempos, proveedor/modelo, acciones y referencias de evidencia, sin preguntas, respuestas, extractos ni credenciales. La política conserva el cálculo ante fallos de síntesis y deja el reintento disponible.
