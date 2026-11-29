# Orquestación de QualaChat con LangGraph

## Ruta activa en la interfaz

La interfaz de Streamlit construye `AssistantService(..., agentic=True)`. Esa configuración sigue vigente: ahora `AssistantService.ask()` llama a `run_agent()`, que delega en `run_agent_graph()`. El runtime compila el grafo compartido con `build_assistant_graph({}, agentic_nodes=runtime.nodes())` y ejecuta el ciclo de herramientas mediante LangGraph. Por tanto, las consultas del chat principal sí pasan por el grafo; ya no ejecutan un bucle de herramientas independiente.

`build_assistant_graph(nodes, agentic_nodes=None)` conserva dos entradas al mismo builder: con `agentic_nodes`, compila el ciclo que usa la interfaz; sin ese mapping, compila el flujo planner que conservan los callers no agentic.

## Ciclo de herramientas en el grafo

```mermaid
flowchart TD
    S[START] --> D[agent_decide]
    D -->|query_sales / search_sources / read_source / compare_report| T[agent_execute_tool]
    D -->|answer| V[agent_validate_answer]
    D -->|retry| D
    D -->|clarify / out_of_scope / finalize| F[agent_finalize]
    D -->|error| E[agent_handle_error]
    T -->|retry| D
    T -->|error| E
    T -->|finalize| F
    V -->|retry| D
    V -->|error| E
    V -->|finalize| F
    E --> F
    F --> X[END]
```

Las etiquetas de las aristas se derivan del campo `agent_route` del estado. `agent_route` es un valor de enrutamiento, no un nodo: `workflow.py` lo traduce a las aristas condicionales después de `agent_decide`, `agent_execute_tool` y `agent_validate_answer`.

| Nodo | Responsabilidad actual |
| --- | --- |
| `agent_decide` | Solicita una acción estructurada al adaptador con la pregunta, contexto reciente, catálogo de fuentes, observaciones previas y presupuesto restante. Valida la acción y evita repetir llamadas idénticas. |
| `agent_execute_tool` | Ejecuta una única acción permitida: `query_sales`, `search_sources`, `read_source` o `compare_report`. Usa funciones del backend con argumentos validados; agrega resultados, evidencia y referencias al estado. |
| `agent_validate_answer` | Valida referencias numéricas, citas, claims y tablas seleccionadas. Si la respuesta no pasa los controles, pide una nueva decisión mientras queda presupuesto; si pasa, marca la ruta para finalizar. |
| `agent_handle_error` | Convierte un fallo en resultado recuperable. Si ya hay cálculos, conserva esos resultados y produce estado parcial; si no, produce error. |
| `agent_finalize` | Construye `AssistantResponse`, registra la traza de ejecución y emite el evento de finalización. |

El builder enruta acciones de herramienta a `agent_execute_tool` y luego vuelve a `agent_decide` si el estado indica `retry`. Las respuestas pasan primero por `agent_validate_answer`; una respuesta corregible vuelve a decidir y una validada va a `agent_finalize`. Los errores pasan por `agent_handle_error` antes de finalizar. El ciclo mantiene los límites actuales de cinco llamadas a herramientas y ocho decisiones.

## Estado y límites de confianza

`WorkflowState` es el estado tipado compartido por ambos flujos. Para el ciclo agentic contiene, entre otros datos, pregunta, modo, contexto, acción actual, observaciones, resultados, fragmentos de evidencia, referencias numéricas y documentales, herramientas ejecutadas, presupuesto y contadores, errores, estado final y respuesta.

El estado incluye `mode` y el contexto de alcance preparado por el backend. En modo Brío, los cálculos quedan limitados a Brío y puede ejecutarse el contraste del reporte. En modo Comparar marcas, se usa el catálogo del CSV y el reporte o la investigación cualitativa de Brío no se emplean para atribuir causas a otra marca. Los fragmentos de documentos subidos a la sesión entran en el corpus entregado al runtime y pueden buscarse, abrirse y citarse con su fuente y localizador.

El modelo elige entre acciones estructuradas; el backend valida argumentos y ejecuta las herramientas. Las cifras provienen de `query_sales` o del contraste local, no del texto libre del modelo. Los números de la respuesta deben resolver a referencias de resultados o aparecer en la evidencia citada. No se habilitan SQL libre ni ejecución de código generado.

Las rutas de respuesta incluyen aclaración, fuera de alcance, respuesta válida, reparación, error y respuesta parcial. Una acción inválida, duplicada o no permitida no se ejecuta. Los fallos de herramienta o proveedor conservan los resultados y evidencia disponibles; al agotarse el presupuesto, el grafo termina con la mejor respuesta recuperable.

## Progreso que recibe Streamlit

`app.py` entrega `on_progress` a `AssistantService.ask()`. Los handlers emiten `ProgressUpdate` con mensajes fijos para etapas como interpretación, cálculo, búsqueda de fuentes y validación. Tras un cálculo, el runtime puede emitir una respuesta parcial que ya contiene el resultado local. Al terminar, `agent_finalize` emite la respuesta final.

La interfaz muestra esos mensajes y respuestas parciales, no el estado interno del grafo. No se exponen prompts, argumentos de herramientas, observaciones intermedias, nombres internos de nodos ni diagnósticos privados del proveedor.

## Flujo planner para callers no agentic

Si `build_assistant_graph` se invoca sin `agentic_nodes`, conserva el flujo planner existente:

`interpret → validate → calculate → retrieve → synthesize → validate_citations → finalize`

Ese camino usa `IntentPlan`, valida filtros, calcula con el motor local, recupera evidencia y valida las citas antes de finalizar. Sus ramas de aclaración, fuera de alcance, error y respuesta parcial siguen disponibles para los callers que no usan el ciclo agentic.

## Ubicación de responsabilidades

- `workflow.py` define `WorkflowState`, el builder y las aristas condicionales de los dos flujos.
- `agents/graph_runtime.py` prepara el estado agentic, proporciona los handlers y ejecuta el grafo compilado.
- `agents/analyst.py` conserva el punto de entrada `run_agent()` y delega en `run_agent_graph()`; también comparte contratos y utilidades del agente.
- `service.py` conserva la interfaz de `AssistantService.ask()` y enruta según `agentic`.
- `app.py` activa el ciclo agentic y entrega modo, contexto, corpus de sesión y callback de progreso.
- `tests/test_workflow.py`, `tests/test_tool_agent.py`, `tests/test_multibrand_modes.py` y `tests/test_app.py` cubren ramas del grafo y capacidades de la interfaz.
