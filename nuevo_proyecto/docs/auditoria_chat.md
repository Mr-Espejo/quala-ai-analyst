# Auditoría del chat de Quala

## Fallo reproducido y corrección

La terminal heredaba una clave de Kie.ai distinta de la configurada en el archivo local del proyecto. Un arranque directo desde ese entorno reprodujo HTTP 401 al enviar una consulta. El servidor que ya estaba abierto en el puerto 8501 respondió al ranking en Chrome, de modo que el fallo dependía de cómo se iniciaba el proceso.

`scripts/run_chat.py` fija el directorio del proyecto y, cuando su archivo `.env` contiene una credencial, usa esa configuración para el proceso del chat. Si no hay clave local se usa la configuración del entorno. Un rechazo 401 o 403 muestra en la interfaz cómo revisar la configuración y reiniciar. Las credenciales se mantienen fuera de la consola y de las pruebas.

## Organización del código

| Ruta | Responsabilidad |
| --- | --- |
| `app.py` | Entrada Streamlit y estado de conversación. |
| `src/qualachat/ui.py` | Presentación de cifras, citas, avisos y estados. |
| `src/qualachat/service.py` | Coordinar el modelo, los cálculos y el RAG. |
| `src/qualachat/analytics.py`, `storage.py`, `documents.py` | Analítica, ingesta y recuperación documental. |
| `data/sources/`, `data/runtime/`, `data/evaluations/` | Insumos, base SQLite generada y evidencia de evaluación. |
| `scripts/run_chat.py` | Inicio local con configuración propia del proyecto. |

## Verificación

- Arranque nuevo en `http://127.0.0.1:8502` con el iniciador nuevo y Gemini real.
- Chrome de escritorio confirmó Sur con −30,27 % y el aviso de 78 importes utilizables sobre 79.
- Chrome con viewport de 390 px confirmó el contraste, la apertura de la fuente del PDF y el seguimiento conservando Sur, Familiar y Moderno.
- La suite automatizada terminó con 89 pruebas aprobadas, incluidas dos pruebas nuevas sobre precedencia de credenciales.

## Mejoras posteriores

1. Incorporar una comprobación explícita de conectividad del proveedor separada del estado de configuración. Registrar código HTTP y duración por etapa, omitiendo claves y contenido privado.
2. Automatizar una prueba de navegador para el arranque y los estados de autenticación. Mantener pruebas con proveedor simulado para regresiones y un ensayo real separado para disponibilidad.
3. Añadir preguntas de paráfrasis al conjunto de evaluación y comparar los extractos recuperados con las fuentes esperadas antes de cambiar la estrategia de búsqueda.
