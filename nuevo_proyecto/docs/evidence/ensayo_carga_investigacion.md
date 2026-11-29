# Ensayo de carga de investigación en sesión

Se probó la interfaz Streamlit con el proveedor real configurado como **Gemini vía Kie.ai**, modelo `gemini-3-8-flash-openai`. La consulta previa a la carga no encontró evidencia sobre el hallazgo de prueba. Después se cargó `qualachat_demo_investigation.docx`: la interfaz confirmó **2 fragmentos** y Gemini usó el hallazgo `QAL-77` para responder.

La respuesta y una paráfrasis recuperaron el mismo pasaje. La cita quedó verificada y su control **Abrir extracto citado** mostró:

> “En los hogares participantes, varios consumidores mostraron preferencia por los recipientes retornables de Brío, porque los consideraron adecuados para reutilizar en más de una ocasión.”

Referencia visible: `qualachat_demo_investigation.docx` · sección **Investigación piloto de Brío / QAL-77** · ID `up-86e3bf97edb1`. La investigación de prueba no forma parte del corpus original. La paráfrasis medida quedó en rango 1, con score léxico **1,243** frente a **0,705** para el siguiente fragmento; por eso no se añadieron embeddings.

Al retirar el archivo, la UI indicó que no había documento activo y conservó las respuestas anteriores con sus extractos. Una consulta nueva inició `search_sources`, pero el proveedor devolvió dos decisiones inválidas (`value_error`) y no completó una respuesta. Las pruebas automatizadas verifican que, una vez omitido el índice retirado, ni la búsqueda ni `read_source` devuelven su fragmento. Esa respuesta inválida es la limitación observada en la comprobación interactiva posterior al retiro.

## Regresión de Brío

La suite completa pasó: **121 pruebas**. `test_brio_reference.py` conserva el ranking regional **Sur, Centro, Occidente, Norte, Oriente** y los resultados auditados:

- COP: T1 **1.433.250.000**, T2 **1.282.713.700**, variación **-10,50 %**.
- Unidades: T1 **142.833**, T2 **127.943**, variación **-10,42 %**.

## Límites

- El PDF debe contener texto extraíble; no se aplica OCR a páginas escaneadas. Los DOCX conservan secciones y tablas; los PDF nuevos se separan por página y encabezados o identificadores reconocibles.
- El tamaño máximo es **20 MiB** y el índice vive solo en la sesión de Streamlit.
- La recuperación es léxica: la paráfrasis ensayada funcionó con rango 1, pero preguntas sin términos o equivalencias compartidas pueden quedar fuera. La cuarentena cubre patrones claros de instrucciones incrustadas y las instrucciones del modelo tratan las fuentes como datos; el filtro no sustituye una defensa exhaustiva frente a cualquier prompt injection.

Los registros operativos persisten solo metadatos permitidos, como etapas, duraciones, acciones y códigos de error; no reciben preguntas, respuestas, texto documental ni credenciales. El DOCX de demostración fue temporal y se retiró al terminar el ensayo.
