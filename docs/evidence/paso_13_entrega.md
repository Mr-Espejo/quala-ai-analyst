# Instalación limpia y ensayo de sustentación

Se extrajo el ZIP en una carpeta temporal y se creó un entorno nuevo con Python 3.12.10. Se instalaron las versiones del lock y el paquete local con los comandos del README.

| Control | Resultado |
| --- | --- |
| Dependencias | `pip check` sin incompatibilidades. |
| Ingesta | Se generó una base SQLite nueva con 4.000 filas fuente y 44 fragmentos documentales. |
| Arranque | El servidor local de Streamlit respondió HTTP 200 en su punto de verificación de salud. |
| Suite | 87 pruebas aprobadas. Python emitió advertencias de deprecación desde `importlib.metadata` durante las pruebas de interfaz. |
| Integridad | Los seis insumos del ZIP coinciden con los archivos originales mediante SHA-256. El ZIP excluye credenciales, entorno virtual, cachés y la base generada. |

## Ensayo con Gemini real

Se ejecutaron las preguntas desde el campo de chat de Streamlit mediante AppTest en la copia extraída. El proveedor fue Gemini vía Kie.ai con `gemini-3-8-flash-openai`. La configuración se inyectó únicamente en el proceso de ensayo.

- **Ranking.** Sur lideró por importes observados con −30,27 %. La diferencia fue de −110.027.000 COP y la cobertura de T2 fue 78/79.
- **Contraste.** Se renderizaron cinco filas del reporte frente al CSV. Centro pasó de −23 % en el reporte a −9,03 % en el CSV, que ubica primero a Sur. Las citas pasaron el control de pertenencia y tema.
- **Pregunta nueva y seguimiento.** El desglose de Familiar en Sur devolvió ambos canales. «¿Y en el canal moderno?» conservó Sur y Familiar y mostró 27.735.900 COP en T1, 19.366.200 COP en T2 y −30,18 %.

La modalidad de sustentación es ejecución local. La opción de Gemini directo está documentada. El ensayo real de esta entrega se realizó con la configuración de Kie.ai disponible.
