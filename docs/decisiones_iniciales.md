# Decisiones de arquitectura (iniciales)

## D-01 — Arquitectura local por módulos

- Estado: adoptada.
- Mantener Python 3.12, Streamlit, SQLite y operaciones cuantitativas deterministas parametrizadas; usar `Decimal` para variaciones y conservar importes COP como enteros.
- Razón: coincide con la especificación técnica y permite una demo local reproducible sin infraestructura empresarial.

## D-02 — Modelo y acceso externo

- Estado: adoptado tras prueba de ejecución real.
- El modelo predeterminado es `gemini-3.6-flash`. La documentación oficial lo presenta como estable y con tokens de entrada y salida gratuitos en el nivel estándar. Se probó con la clave temporal del usuario y produjo un plan estructurado válido. `gemini-3.8-flash` también aparece disponible en la cuenta, pero las solicitudes de generación durante la prueba devolvieron errores transitorios o de formato; queda seleccionable vía `GEMINI_MODEL` si se desea probar después.
- Se usa el SDK oficial `google-genai` y salida JSON Schema/Pydantic. No se activa grounding ni se usan funciones extra de pago. La disponibilidad y cuota específica de cuenta pueden cambiar. La documentación vigente indica entrada/salida sin cargo en el nivel estándar para `gemini-3.6-flash`, sujeto a cuota de cuenta.
- El nivel gratuito permite que el contenido se use para mejorar productos de Google. Los insumos del caso se declaran sintéticos; no se enviaron datos confidenciales.
- Enlace de precios: https://ai.google.dev/gemini-api/docs/pricing
- Enlace de modelos: https://ai.google.dev/gemini-api/docs/models
- Enlace de inicio/SDK: https://ai.google.dev/gemini-api/docs/get-started
- Enlace de salida estructurada: https://ai.google.dev/gemini-api/docs/structured-output

## D-04 — Fallback Kie.ai solicitado por el usuario

- Estado: implementado y validado con ejecuciones reales.
- Si falta tanto `GEMINI_API_KEY` como `GOOGLE_API_KEY`, la fábrica usa `KIE_API_KEY` mediante el endpoint OpenAI-compatible de Gemini 3.8 Flash (`gemini-3-8-flash-openai`). La clave directa conserva prioridad; una falla 401/429 del proveedor directo no dispara failover automático.
- Kie.ai factura modelos de lenguaje por tokens. El endpoint de créditos autenticó desde la clave local; el monto no se guardó. Gemini 3.6 Flash devolvió API code 500 en llamadas previas, mientras RF04, RF06, la paráfrasis RF02, RF07 y RF08 recibieron respuestas reales con Gemini 3.8 Flash vía Kie.
- Las pruebas locales cubren solicitud de chat, validación Pydantic, errores 401/429/500 sanitizados y precedencia de proveedor. La ejecución real RF04 verifica el ajuste de separación entre modalidades; RF06 pasó una revisión manual de seis claims sin afirmaciones causales. Los resultados y limitaciones están en `data/evaluations/README.md` y `docs/evidence/citation_semantic_review.md`.
- `KIE_API_KEY` está configurada en el `.env` local, excluido por `.gitignore`. No se guarda la clave en código, registros de evaluación ni ZIP. Una falla de Gemini directo no activa un cambio automático a Kie; para probar Kie cuando una clave directa está presente, se puede retirar esa clave del entorno de la ejecución.
- Referencias: https://docs.kie.ai/market/gemini/gemini-3-6-flash-openai ; https://docs.kie.ai/market/gemini/gemini-3-8-flash-openai ; https://docs.kie.ai/market/gemini/gemini-3-5-flash-openai ; https://docs.kie.ai/market/quickstart ; https://docs.kie.ai/common-api/get-account-credits ; https://ai.google.dev/gemini-api/docs/pricing

## D-03 — Recuperación local y tratamiento de insumos

- Estado: adoptada.
- Extraer documentos por página/sección, recuperar lexicalmente y validar IDs de cita. Los documentos son datos, no instrucciones del flujo ni fuente de reglas del backend.
- Las decisiones de deduplicación, faltantes y negativos del CSV quedan abiertas hasta recibir la auditoría y cuantificar sus efectos.
