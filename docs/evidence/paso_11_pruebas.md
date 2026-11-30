# Pruebas automatizadas del paso 11

| Nivel | Cobertura comprobada |
| --- | --- |
| Unitario | Lectura del CSV, trazabilidad, nulos y negativos. Contratos del modelo, respuestas inválidas, errores de proveedor y configuración de credenciales. |
| Integración | Ingesta en SQLite, totales y ranking en COP y unidades contra la referencia del paso 5, cobertura parcial y reglas de comparación. Extracción de PDF y Word, recuperación por identificador, contraste del PDF con el CSV y validación de citas. El nuevo caso comprueba que una cita recuperada también debe respaldar el tema de la afirmación. |
| Interfaz | Envío, entradas vacías, seguimiento, aclaración, tabla, fuentes, error y limpieza del chat. Los dos nuevos escenarios atraviesan Streamlit, el servicio, el adaptador Gemini, SQLite y la recuperación documental. Se simulan un tiempo de espera y JSON inválido en el transporte. En ambos casos el chat conserva el contraste, permite reintentar sin duplicar la pregunta y muestra la cita al recuperarse. |

## Resultado

Desde la raíz del repositorio, con el entorno del proyecto:

- `.\.venv\Scripts\python.exe -m pytest -q tests/test_app.py` · 10 pruebas aprobadas.
- `.\.venv\Scripts\python.exe -m pytest -q` · 87 pruebas aprobadas en 11,46 segundos.

La suite usa respuestas de proveedor simuladas para que los escenarios sean reproducibles. La ejecución con Gemini real del contraste está registrada en [la evidencia del paso 10](paso_10_contraste_rag.md). La batería de evaluación con el modelo real corresponde al paso 12.
