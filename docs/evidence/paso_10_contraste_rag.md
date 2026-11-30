# Contraste del reporte comercial con Gemini

Se envió desde el campo de Streamlit, mediante AppTest, la pregunta «¿Son consistentes las principales conclusiones del reporte comercial con los datos de ventas de Brío entre T1 y T2 de 2026? Contrasta el ranking regional y cita las fuentes». Gemini vía Kie.ai, modelo `gemini-3-8-flash-openai`, clasificó la consulta como mixta. El chat devolvió el estado `answered` y dos tablas, con el cálculo regional y el contraste.

| Región | Reporte | CSV |
| --- | ---: | ---: |
| Centro | −23 % | −9,03 % |
| Sur | −7 % | −30,27 % |
| Norte | −4 % | −3,48 % |
| Oriente | +4 % | +4,65 % |
| Occidente | −6 % | −5,27 % |

El PDF ubica a Centro como prioridad. El CSV ubica a Sur como la mayor caída observada. Se verificaron los cinco pares de valores y que el chat mostrara la fuente de cada columna. Las cinco filas de contraste conservan el identificador de la tabla regional `ev-50d423e549c4`, localizada en la página 1 del PDF.

Las cuatro afirmaciones de Gemini pasaron el control de pertenencia y respaldo temático. También se comparó su contenido con los extractos citados y con el PDF. La prioridad de Centro está en la tabla y en REP-01. Las descripciones de las demás regiones están en esa tabla. El carácter preliminar y la conciliación pendiente están en la página 2, en el bloque recuperado a partir de REP-06. La falta de diseño experimental y series promocionales está en REP-02. La estimación sobre promociones quedó atribuida al reporte como hipótesis pendiente de verificación.

La primera ejecución detectó una etiqueta interna de recuperación que el contrato de Gemini rechazaba. Se corrigió la transformación de metadatos y se verificó con una prueba de regresión. Un intento posterior recibió HTTP 504 y el reintento completó el flujo. La suite automatizada terminó con 84 pruebas aprobadas.
