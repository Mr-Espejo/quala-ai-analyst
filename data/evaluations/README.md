# Evaluaciones en vivo

Ejecuta `python scripts/evaluate_live.py` desde la carpeta del proyecto. La aplicación carga `.env`; admite `GEMINI_API_KEY`, `GOOGLE_API_KEY` o `KIE_API_KEY`. Las claves directas tienen prioridad. Si ambas faltan, `create_intent_adapter()` usa Gemini 3.8 Flash mediante Kie.ai. El modo local de fallback está cubierto por `tests/test_llm.py`.

Para ejecutar casos concretos usa `--case ID`. Se puede repetir el argumento para conservar contexto dentro de la misma sesión, por ejemplo:

```powershell
python scripts/evaluate_live.py --case RF07_pregunta_nueva --case RF07_seguimiento
```

Las ejecuciones múltiples guardan un archivo cuyo nombre combina los IDs con `__`. Un ID repetido se rechaza. Cada caso permite un reintento breve ante `503/504`; una respuesta `401/403/429` detiene la batería. Kie.ai cobra por tokens, por lo que conviene ejecutar los casos necesarios y revisar el saldo antes de una batería completa.

Los registros guardan proveedor, modelo, preguntas, estado, motivo fuera de alcance, cálculos del motor, claims, citas y advertencias. No guardan claves ni diagnósticos privados del SDK. `.env` está excluido por `.gitignore` y del paquete de entrega.

## Evidencia de aceptación

- [Batería inicial](gemini_live.json) con ranking, evidencia integrada, contraste, causalidad, paráfrasis, pregunta nueva, seguimiento y fuera de alcance.
- [Caso de aclaración](gemini_RF07_aclaracion.json) que pide identificar los grupos de una consulta ambigua.
- [Reejecución documental](gemini_RF04_integrado__RF05_contraste__RF06_causalidad.json) tras ajustar la atribución de citas.
- [Revisión del paso 12](../../docs/evidence/paso_12_evaluacion_gemini.md) con los controles de cifras y la verificación del contenido citado.

La variable `KIE_API_KEY` está configurada localmente en `.env`. Las pruebas Kie se ejecutaron con las claves directas ausentes en el entorno del proceso para ejercitar el fallback; el `.env` no se incluyó en ninguna evidencia.
