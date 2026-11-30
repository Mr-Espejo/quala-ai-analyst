# Evaluación de aceptación con Gemini

Se ejecutaron ocho casos de la batería y un caso adicional de aclaración desde el servicio que usa el chat. El proveedor fue Gemini vía Kie.ai, modelo `gemini-3-8-flash-openai`. Se volvieron a ejecutar las tres consultas documentales tras ajustar las instrucciones de síntesis.

| Caso | Control y resultado |
| --- | --- |
| Ranking y paráfrasis | Coincidieron los cinco pares de importes, el orden, los porcentajes y la cobertura de Sur con el paso 5. Sur quedó primero con −30,27 % y 78 de 79 importes utilizables. |
| Hallazgos integrados | Se revisaron los pasajes de precio, disponibilidad y formatos del estudio y las notas de visitas. El límite de inventarios quedó atribuido a INV-02 y el límite de cuantificación en visitas a OC-SUR-01. |
| Contraste | Coincidieron los cinco valores del reporte con la tabla del PDF y las variaciones con el CSV. Centro figura con −23 % en el reporte y −9,03 % en el CSV, que sitúa a Sur primero. |
| Causalidad | REP-02 respalda que la estimación es preliminar y carece de diseño experimental y series consolidadas de precios. INV-LIM-02 respalda que no hubo mediciones controladas ni verificación causal. Las promociones observadas quedaron como observaciones. |
| Consulta nueva y seguimiento | Se recalcularon los grupos directamente desde el CSV. El seguimiento conservó Sur y Familiar, seleccionó Moderno y devolvió 27.735.900 COP en T1, 19.366.200 COP en T2 y −30,18 %. |
| Alcance y aclaración | La cuota de julio devolvió fuera de alcance y explicó los datos faltantes. La pregunta «¿Cuál de las dos tuvo la mayor caída?» pidió identificar los grupos y no ejecutó cálculos. |

En la primera ejecución, un límite de la investigación de consumidores y otro de las visitas quedaron unidos en una afirmación con atribución ambigua. Se ajustó la síntesis para mantener separados los hallazgos y límites de cada fuente y exigir un límite explícito ante preguntas de causalidad. En la repetición se verificaron las 22 afirmaciones de los tres casos documentales contra los pasajes citados. Todos los identificadores pertenecían a la recuperación de su caso y superaron el control temático. La revisión de contenido se hizo por separado porque el control temático por sí solo no comprueba el significado de toda la frase.

La primera consulta de causalidad recibió HTTP 504 y fue respondida tras el reintento del evaluador. Después de los cambios, la suite automatizada obtuvo 87 pruebas aprobadas.

- [Batería inicial](../../data/evaluations/gemini_live.json)
- [Caso de aclaración](../../data/evaluations/gemini_RF07_aclaracion.json)
- [Reejecución documental](../../data/evaluations/gemini_RF04_integrado__RF05_contraste__RF06_causalidad.json)
