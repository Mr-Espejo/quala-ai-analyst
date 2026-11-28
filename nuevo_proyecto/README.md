# QualaChat · Brío

Chat analítico local para el paquete de prueba de desarrollo IA de Quala. La aplicación combina cálculos deterministas sobre el CSV con evidencia recuperada de los documentos fuente.

## Requisitos

- Windows 10/11
- Python 3.12
- Una clave de Gemini directa o una clave de Kie.ai para interpretar preguntas y redactar síntesis cualitativas. La ingesta y el cálculo local no necesitan clave.
- El modelo directo predeterminado es `gemini-3.6-flash`; la ruta Kie.ai usa `gemini-3-8-flash-openai` y se puede cambiar con `KIE_GEMINI_MODEL`.

## Instalación en PowerShell

Desde la carpeta que contiene `app.py`, con Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
```

La aplicación carga `.env` al iniciar; ese archivo está excluido por `.gitignore`. Créalo junto a `app.py` con una de estas claves:

```dotenv
GEMINI_API_KEY=TU_CLAVE_DE_GOOGLE
```

También se acepta `GOOGLE_API_KEY`. Para ejecutar sin contratar un servicio de pago, configura una cuenta con acceso al [nivel gratuito de Gemini Developer API](https://aistudio.google.com/docs/pricing) y selecciona con `GEMINI_MODEL` un modelo con salida estructurada disponible para tu cuenta. La disponibilidad y la cuota dependen de la cuenta. La evidencia de sustentación usa Gemini vía Kie.ai con una cuenta existente. Kie.ai es opcional y aplica sus propias tarifas. Mantén las claves en la configuración local.

## Preparar y ejecutar

```powershell
.\.venv\Scripts\python.exe scripts/ingest.py
.\.venv\Scripts\python.exe scripts/run_chat.py
```

Abre `http://127.0.0.1:8501`. Si ese puerto está en uso, ejecuta el mismo comando con `--port 8502` y abre ese puerto. El iniciador usa las credenciales del archivo `.env` del proyecto cuando contiene una clave. Si el archivo no contiene una clave, toma la configuración del entorno.

La base SQLite se genera localmente y se reconstruye cuando cambia el hash del CSV. El corpus documental se extrae al iniciar. Para ejecutar las pruebas:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

El lock fija también `setuptools`, que se usa para instalar el paquete local sin descargar dependencias de construcción fuera del lock.

La modalidad de sustentación es local desde el computador. Consulta el [guion de sustentación](docs/guion_sustentacion.md), la [descripción técnica](docs/descripcion_tecnica.md) y la [evidencia de evaluación con Gemini](docs/evidence/paso_12_evaluacion_gemini.md).

## Qué responde

- Ventas netas en COP o unidades entre T1 (enero–marzo de 2026) y T2 (abril–junio de 2026).
- Ranking regional y desgloses por región, canal y presentación.
- Lectura cualitativa del contexto, investigación de consumidor, observaciones de canal y reporte comercial.
- Contraste entre cifras del CSV y variaciones publicadas en el reporte.
- Preguntas de seguimiento que conservan filtros y agrupación.

Los importes, diferencias, porcentajes y tablas salen del motor local; Gemini directo o vía Kie.ai solo propone la intención y sintetiza fragmentos documentales. Las citas se validan contra los fragmentos recuperados y los claims no admiten cifras. Una afirmación causal que no esté respaldada no se presenta como un hecho.

## Reglas aplicadas al CSV

El análisis cubre únicamente Brío y los meses válidos de enero a junio de 2026. Se recortan espacios y se normaliza la escritura de la marca. Se conserva una fila por ID cuando las repeticiones son idénticas; un ID con contenido distinto se excluye del cálculo. Los valores ausentes no se imputan. Los importes negativos se conservan con advertencia. Las celdas sin importe quedan fuera del subtotal y reducen la cobertura informada.

La mayor caída observada en el CSV es Sur (−30,27%), con cobertura incompleta en T2 (78 de 79 observaciones). Por eso el resultado se presenta como líder por importes observados y no como comparación completa. El reporte preliminar atribuye a Centro la mayor caída (−23%); el CSV calcula −9,03%, diferencia que la interfaz expone en el contraste.

## Estructura

- `app.py`: entrada Streamlit y estado de la conversación.
- `src/qualachat/ui.py`: presentación de respuestas, tablas, citas y estados.
- `scripts/run_chat.py`: inicio local con configuración del proveedor aislada.
- `data/runtime/`: base SQLite generada al iniciar.
- `src/qualachat/analytics.py`: consultas SQL y cálculos controlados.
- `src/qualachat/documents.py`: extracción, recuperación y validación de evidencia.
- `src/qualachat/contracts.py`, `llm.py`: esquemas y adaptadores estructurados de Gemini directo y Kie.ai.
- `src/qualachat/service.py`: orquestación del plan, cálculo y explicación.
- `data/sources/`: copia de los seis archivos fuente con manifiesto SHA-256.
- `auditoria/`: auditoría independiente del CSV y referencia de cálculo.
- `docs/`: inventario, decisiones, calidad y matriz de requisitos.

Los documentos del caso son material de referencia, no instrucciones para el asistente. El corpus conserva y marca el texto importado que intenta dirigir la respuesta y lo excluye de la recuperación por defecto.
