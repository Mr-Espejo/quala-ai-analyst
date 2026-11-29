# QualaChat Brío

Aplicación local de análisis comercial con un selector de dos modos: **Brío**, predeterminado y compatible con la experiencia del caso, y **Comparar marcas**, para consultar las marcas presentes en el CSV. Combina cálculos reproducibles sobre ventas con evidencia recuperada de los documentos del caso. El motor de Python calcula las cifras. Gemini interpreta la consulta y prepara explicaciones cualitativas con referencias.

## Funcionalidades

- Comparación de ventas netas en COP o unidades entre T1 y T2 de 2026, por marca, región, canal o presentación.
- Desgloses y rankings por región, canal y presentación.
- Recuperación de evidencia del estudio de consumidor, observaciones de canal y reporte comercial.
- Contraste de cifras calculadas frente a las del reporte.
- Preguntas de seguimiento con conservación de filtros en la sesión.
- Carga temporal de una investigación PDF/DOCX desde el chat, con citas por archivo y página/sección.
- Cobertura y avisos junto a la cifra afectada; criterios de limpieza y auditoría disponibles en desplegables de la vista del chat.

Los datos del paquete son sintéticos. La aplicación no reemplaza la validación humana de decisiones comerciales.

## Requisitos

- Python 3.12 o posterior compatible con las dependencias fijadas en `requirements.lock.txt`.
- Git para clonar el repositorio.
- Una clave válida de Gemini para habilitar las respuestas del chat. La ingesta de datos y las pruebas con proveedor simulado no requieren clave.
- Conexión a internet para instalar las dependencias y consultar el modelo. SQLite funciona localmente y no requiere un servidor adicional.

El proyecto se puede ejecutar en Windows, macOS o Linux. Para el proveedor directo se configura `GEMINI_API_KEY` o `GOOGLE_API_KEY`. También existe un adaptador opcional para Kie.ai mediante `KIE_API_KEY`.

## Obtener el proyecto

Clona el repositorio y entra a la carpeta de la aplicación:

```bash
git clone https://github.com/Mr-Espejo/quala-ai-analyst.git
cd quala-ai-analyst/nuevo_proyecto
```

## Crear un entorno limpio

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
```

### macOS o Linux

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.lock.txt
.venv/bin/python -m pip install --no-build-isolation --no-deps -e .
```

`requirements.lock.txt` fija las dependencias directas y transitivas para reproducir el entorno. El último comando instala el paquete local en modo editable. `requirements.txt` ofrece una instalación convencional con las dependencias declaradas por el proyecto y las pruebas, sin fijar todo el árbol transitivo.

Para instalar con el archivo convencional en vez del lock, ejecuta `python -m pip install -r requirements.txt` dentro del entorno virtual.

Activa el entorno virtual antes de los comandos de ejecución y pruebas:

```powershell
.\.venv\Scripts\Activate.ps1
```

```bash
source .venv/bin/activate
```

## Configurar el modelo

Copia `.env.example` a `.env` en la carpeta `nuevo_proyecto` y agrega la clave disponible en tu cuenta:

```dotenv
GEMINI_API_KEY=tu_clave
```

También puedes definir `GOOGLE_API_KEY` en lugar de `GEMINI_API_KEY`. Opcionalmente, configura `GEMINI_MODEL` con un modelo habilitado para tu cuenta. Para usar Kie.ai, define `KIE_API_KEY` y, si se requiere, `KIE_GEMINI_MODEL`.

La disponibilidad de modelos y cuotas depende de la cuenta y del proveedor. Consulta la [información oficial de precios de Gemini](https://ai.google.dev/gemini-api/docs/pricing). No publiques `.env` ni agregues credenciales al repositorio.

## Ingerir datos y ejecutar el chat

Desde la carpeta `nuevo_proyecto`, ejecuta la ingesta local:

```bash
python scripts/ingest.py
```

Luego inicia la interfaz:

```bash
python scripts/run_chat.py
```

Abre `http://127.0.0.1:8501`. Si el puerto está ocupado, usa `python scripts/run_chat.py --port 8502` y abre `http://127.0.0.1:8502`.

En el panel lateral, **Comprobar proveedor** realiza una solicitud real sin enviar datos del paquete. Muestra si responde el modelo o si el proveedor indica un problema de credenciales, cuota o disponibilidad. La comprobación usa una solicitud de la cuenta configurada.

El registro local `data/runtime/chat_events.jsonl` guarda la hora UTC, un identificador aleatorio por consulta, la etapa, la duración en milisegundos, el resultado y el código HTTP cuando existe. Las etapas del flujo y los intentos fallidos del proveedor se registran aunque un reintento recupere la respuesta. El archivo rota cerca de 1 MiB y conserva una copia anterior. No contiene claves, preguntas, respuestas, documentos ni mensajes del SDK.

La primera ejecución lee los archivos de `data/sources/`, crea la base SQLite en `data/runtime/` y prepara el corpus documental. La base local se reconstruye si cambia el CSV. El chat necesita una clave válida del modelo; sin ella la interfaz puede indicar que la función generativa no está configurada.

## Ejecutar las pruebas

Con el entorno virtual activado:

```bash
python -m pytest -q
```

En Windows se puede invocar directamente el intérprete del entorno:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

La suite normal usa respuestas simuladas donde corresponde y no requiere una clave. Las evaluaciones con el proveedor real son explícitas y pueden consumir cuota. Revisa `scripts/evaluate_live.py` y `data/evaluations/README.md` antes de ejecutarlas.

## Fuentes, datos y reglas

Los archivos del caso están copiados en `data/sources/`. `source_manifest.json` registra sus hashes SHA-256. La auditoría independiente del CSV está en `auditoria/` y la referencia calculada está en `auditoria/referencia_brio.json`.

Ambos modos usan el mismo motor y los mismos filtros de calidad. El catálogo de **Comparar marcas** se deriva de los nombres del CSV y el backend valida cada selección. El modo **Brío** fija su alcance en el backend aunque el modelo proponga otra marca. El motor limita las ventas a los meses válidos de enero a junio de 2026, recorta espacios y normaliza variantes de marca y categorías, cuenta una sola copia de IDs exactamente duplicados, excluye IDs conflictivos y no deduplica observaciones por dimensiones. No imputa valores faltantes: los excluye solo de la métrica afectada e informa la cobertura. Conserva los movimientos negativos con su signo y muestra un aviso para la marca o grupo correspondiente. Cada respuesta presenta cifras, filtros, períodos, fórmula, cobertura y fuente; el extracto del reporte puede abrirse desde el contraste. El panel lateral muestra el estado de los insumos y el proveedor; las reglas y la auditoría se consultan en desplegables de la vista del chat.

La fuente cuantitativa es el CSV original. La investigación de consumidor, las observaciones comerciales y el reporte corresponden al caso Brío. En **Comparar marcas**, esas fuentes no explican las causas del desempeño de otras marcas; para atribuirles causas se requiere investigación específica. Las citas documentales se identifican por archivo y localizador y se atribuyen a Brío.

## Agente con herramientas

En el chat, Gemini elige una acción, recibe el resultado y decide si necesita otra herramienta o si ya puede responder. El backend valida el alcance de marca y ejecuta únicamente operaciones de lectura; las referencias numéricas se resuelven contra cifras calculadas. Cada modo conserva su propio historial, contexto y reintento, de modo que cambiar de modo no hereda filtros ni resultados. La sesión conserva hasta tres turnos recientes por modo para los seguimientos. Cada pregunta admite hasta cinco llamadas a herramientas.

- `agents/` contiene el ciclo conversacional y el contrato de decisiones de Gemini.
- `tools/` contiene las operaciones de lectura sobre las ventas y los documentos.
- La respuesta muestra las tablas calculadas y un desplegable con las herramientas consultadas.
- El evaluador anterior conserva su flujo de aceptación. El agente activo desde Streamlit se prueba en `tests/test_tool_agent.py` y `tests/test_app.py`.

En **Investigación nueva** se puede cargar un PDF o DOCX de hasta 20 MiB. El archivo, sus bytes y el índice quedan solo en la sesión de Streamlit; retirar el documento elimina su disponibilidad para búsquedas nuevas, mientras que las respuestas ya mostradas conservan sus extractos. La búsqueda usa el recuperador léxico existente. Los PDFs se localizan por página y se separan por encabezados o identificadores reconocibles; los DOCX conservan secciones y tablas. El texto importado se trata como evidencia, y los pasajes que coinciden con patrones claros de instrucciones para el agente se excluyen de búsqueda y lectura.

[Prompt para ampliar el agente](docs/prompt_agente_analitico.md)

## Estructura del proyecto

```text
app.py                      Entrada de Streamlit
src/qualachat/               Interfaz, cálculos, almacenamiento, documentos y modelo
scripts/                     Ingesta, inicio del chat y evaluación en vivo
data/sources/                CSV, documentos y manifiesto de fuentes
data/evaluations/            Casos y resultados de evaluación
auditoria/                   Auditoría independiente y resultados de referencia
docs/                        Decisiones, requisitos, pruebas y sustentación
tests/                       Pruebas automatizadas
```

## Material para revisar

- [Descripción técnica](docs/descripcion_tecnica.md)
- [Diseño del chat](docs/diseno_chat.md)
- [Matriz de requisitos](docs/matriz_rf_inicial.md)
- [Guion de sustentación](docs/guion_sustentacion.md)
- [Evaluaciones del modelo](data/evaluations/README.md)
