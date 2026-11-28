# Ensayo del agente de herramientas

Se probó el chat de Streamlit en Chrome con Gemini real vía Kie.ai. El desplegable de herramientas permitió verificar las consultas ejecutadas.

| Caso | Resultado observado |
| --- | --- |
| Región que retrocedió menos y desglose posterior | Gemini ejecutó una consulta regional y luego otra por canal para Norte. Norte tuvo una variación de −3,48 %. |
| Seguimiento con cambio a unidades | Conservó Norte y la agrupación por canal. Moderno pasó de 12.141 a 11.718 unidades y Tradicional de 14.743 a 14.238. |
| Contraste con cita del pasaje | Mostró el PDF y el CSV lado a lado. El reporte prioriza a Centro con −23 %, mientras el CSV calcula −9,03 % para Centro y ubica a Sur primero con −30,27 %. El pasaje está en la página 1 del reporte. |

Se verificaron los totales por canal con una suma independiente del CSV. El primer ensayo documental quedó parcial al encontrar cifras y localizadores literales en la respuesta. Se ajustó la validación y se repitió el contraste. El resultado final incluyó la cita verificada y la tabla. Las pruebas automatizadas cubren también fallos del proveedor, referencias inventadas y recuperación del contexto.
