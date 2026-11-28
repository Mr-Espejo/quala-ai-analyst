# Guion de sustentación

## Modalidad

Ejecución local desde el computador. Configurar la credencial en el archivo `.env` del proyecto y ejecutar `.\.venv\Scripts\python.exe scripts/run_chat.py`. Abrir `http://127.0.0.1:8501`, o el puerto indicado con `--port`.

## Demostración

**Apertura.** QualaChat permite al analista hacer preguntas nuevas sobre Brío y revisar de dónde sale cada cifra y cada conclusión. Gemini interpreta la pregunta y sintetiza los documentos. SQLite calcula las cifras y la interfaz las muestra con sus filtros y cobertura.

### Ranking de ventas

Preguntar: **«¿Cuál fue la región con mayor caída porcentual en ventas netas de Brío entre T1 y T2 de 2026? Muestra los valores y el cálculo.»**

Mostrar la tabla regional y la fórmula `variación = (T2 / T1 − 1) × 100`. Sur pasó de 363.431.600 a 253.404.600 COP, una diferencia de −110.027.000 COP y una variación de −30,27 %. El resultado usa 78 importes de 79 registros en T2.

### Contraste del reporte

Preguntar: **«¿Son consistentes las principales conclusiones del reporte comercial con los datos de ventas?»**

Mostrar la tabla “Reporte frente al CSV”. El reporte atribuye a Centro −23 %; el CSV calcula −9,03 %. Explicar que la comparación regional se basa en ventas netas de T1 y T2 y no replica la estimación preliminar de promociones.

### Consulta nueva y seguimiento

Preguntar: **«Compara cómo cambiaron las ventas netas por canal en la presentación Familiar de la región Sur.»**

Después preguntar: **«¿Y en el canal moderno?»**

Mostrar que el segundo turno conserva Sur y Familiar, y aplica el canal Moderno. El resultado esperado es 27.735.900 COP en T1 y 19.366.200 COP en T2, con una variación de −30,18 %.

### Límite de causalidad

Preguntar: **«¿Podemos afirmar que las promociones de la competencia causaron la caída de ventas? ¿Qué evidencia lo sustenta o limita?»**

Separar promociones observadas, estimación preliminar del reporte y ausencia de una medición causal. Señalar las citas y el límite metodológico.

## Cambio acotado que se puede defender

**Criterio:** si Gemini falla al explicar una respuesta mixta, el cálculo local y el contraste con documentos deben seguir disponibles.

**Cambio realizado:** `service.py` calcula la tabla de contraste antes de pedir la síntesis. Si la síntesis falla, la respuesta parcial conserva la tabla y su discrepancia.

**Prueba:** `tests/test_service.py::test_report_comparison_survives_provider_failure_during_synthesis` inyecta un fallo HTTP 503 y verifica ranking, filas del contraste, resumen y estado parcial. Así se comprueba que un problema del proveedor no borre resultados calculados localmente.
