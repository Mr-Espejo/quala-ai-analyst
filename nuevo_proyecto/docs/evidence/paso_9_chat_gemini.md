# Verificación del chat con Gemini

Se envió la pregunta del ranking de Brío desde `st.chat_input` mediante Streamlit AppTest con el adaptador real. Gemini vía Kie.ai, modelo `gemini-3-8-flash-openai`, devolvió un plan cuantitativo con las operaciones `compare_periods` y `rank_regions`, la métrica `net_sales_cop`, la agrupación regional y el filtro Brío.

El backend respondió con estado `answered`. La tabla de Streamlit mostró Sur, Centro, Occidente, Norte y Oriente, en ese orden. Para Sur coincidieron con el paso 5 los 363.431.600 COP de T1, 253.404.600 COP de T2, la diferencia de −110.027.000 COP y la variación de −30,27 %. También se comprobaron en la interfaz la fuente CSV y la advertencia de cobertura parcial de 78 sobre 79.

El primer intento recibió HTTP 401 con la credencial heredada del entorno. La ejecución exitosa aisló esa variable del proceso de prueba y usó la configuración local del proyecto.
