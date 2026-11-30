# Tablero de entrega y aceptación

Fecha de corte: 2026-11-27. La matriz inicial conserva la línea base previa al desarrollo; este tablero refleja las comprobaciones finales.

| Requisito | Responsable | Estado | Evidencia verificable | Bloqueo o pendiente |
| --- | --- | --- | --- | --- |
| RF01 Consulta, respuesta y error | Interfaz e integración | Cumple | `tests/test_app.py`; `docs/evidence/app_smoke.txt`. | Ninguno. |
| RF02 Comparación y ranking | Auditoría y motor cuantitativo | Cumple | `auditoria/referencia_brio.json`; `gemini_live.json`; paráfrasis Kie en `gemini_RF02_parafrasis.json`; Sur −30,27 % con T2 78/79. | Ninguno. |
| RF03 Calidad y cobertura | Auditoría y motor cuantitativo | Cumple | `auditoria/informe_auditoria.md`; pruebas de calidad; avisos de cobertura parcial. | Ninguno para el alcance acordado. |
| RF04 Evidencia documental integrada | RAG e integración LLM | Cumple | `gemini_RF04_integrado.json`, diez claims/citas y revisión manual en `docs/evidence/citation_semantic_review.md`. | No hay verificación automática de entailment; se conserva revisión manual. |
| RF05 Contraste de reporte con CSV | Motor e integración | Cumple | `gemini_RF05_contraste.json`; Centro −23 % del reporte frente a −9,03 % del CSV; revisión manual de tres claims. | Ninguno. |
| RF06 Límite de causalidad | RAG e integración LLM | Cumple | `gemini_RF06_causalidad.json`; seis claims y citas revisados; sin afirmar causalidad. | Ninguno. |
| RF07 Consulta nueva y seguimiento | Servicio conversacional | Cumple | `gemini_RF07_pregunta_nueva__RF07_seguimiento.json`; misma sesión, conserva Sur/Familiar y filtra Moderno. | Ninguno. |
| RF08 Fuera de alcance | Servicio e integración | Cumple | `gemini_RF08_fuera_alcance.json`; `out_of_scope`, motivo concreto y sin cálculo. | Ninguno. |
| RF09 Citas e insumos no confiables | Recuperación documental | Cumple con revisión manual | Pruebas de OC-EXT-06 y citas; revisión manual claim por claim de RF04/RF05/RF06. | El entailment no está automatizado. |
| RF10 Modelo real y fallos | Adaptadores Gemini/Kie.ai | Cumple | Tests de errores y selección; Kie.ai Gemini 3.8 con respuestas reales aceptadas; claves ausentes/malformadas no se imprimen. | Un error del proveedor directo no activa failover automático; Kie tiene costo por tokens. |

## Verificación y entrega

- Suite principal: **79 pruebas aprobadas**; evidencia en `docs/evidence/test_run.txt`.
- Instalación limpia Python 3.12.10: `pip check` limpio y **79 pruebas aprobadas**; evidencia en `docs/evidence/clean_install.txt`.
- Aplicación local: HTTP 200 en `/` y `/_stcore/health`; evidencia en `docs/evidence/app_smoke.txt`.
- Fuentes: seis copias originales coinciden por SHA-256 con el manifiesto.
- ZIP de entrega: `entrega_QualaChat_Brio_2026-11-27.zip`, 87 archivos; integridad aprobada y escaneo interno confirmó exclusión de `.env`, valores de claves, base local, entornos virtuales y cachés.
- `.env`, secretos, SQLite local, entornos virtuales y cachés deben quedar excluidos del ZIP.
- Reglas, advertencias, cobertura y acciones de limpieza se centralizaron en la barra izquierda, contraída por defecto; las 79 pruebas registradas corresponden a la versión anterior a este cambio visual.
