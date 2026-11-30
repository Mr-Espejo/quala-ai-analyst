# Diseño del chat de Quala

El analista consulta el desempeño de Brío y puede comprobar las cifras y los pasajes que respaldan cada respuesta desde la misma conversación.

| Momento | Qué ve el analista | Qué puede hacer |
| --- | --- | --- |
| Inicio | Alcance del chat, ejemplo de pregunta y ejemplo de seguimiento. El panel lateral muestra el estado de los insumos y del proveedor. | Escribir una pregunta o limpiar la conversación. |
| Carga | La pregunta aparece en el historial y un indicador informa que se están consultando las fuentes. | Esperar el resultado en la misma conversación. |
| Respuesta cuantitativa | Resumen, filtros efectivos, tabla T1 y T2, diferencia, variación, cobertura, fórmula y archivo de origen. El ranking ordena las variaciones comparables de menor a mayor. | Verificar valores y revisar las advertencias del grupo. |
| Respuesta documental o mixta | Hallazgos, hipótesis y límites identificados, con referencias a los pasajes. Una consulta de contraste también muestra las cifras del reporte frente al CSV. | Abrir los extractos y revisar el respaldo de la explicación. |
| Seguimiento | La pregunta se agrega al historial y los filtros efectivos aparecen junto al cálculo. | Cambiar una dimensión, por ejemplo «¿Y en el canal moderno?». |
| Aclaración | Una pregunta concreta indica qué falta para continuar. | Responder en el mismo campo. |
| Fuera del alcance | El chat indica qué información falta o qué análisis admite el paquete. | Reformular la pregunta. |
| Error o resultado parcial | Mensaje recuperable. Si el cálculo ya está disponible, permanece visible. | Reintentar la última pregunta con el contexto original o escribir otra. |

## Comprobación del flujo

El caso inicial es el ranking de Brío entre T1 y T2. La tabla debe situar a Sur primero y mostrar que hay 78 importes utilizables de 79 registros en T2. La comprobación continúa con un seguimiento por canal, una aclaración y un fallo recuperable. La prueba de reintento verifica que se conserva la pregunta y que el historial no duplica el mensaje.
