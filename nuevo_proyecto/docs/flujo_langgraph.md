# Flujo explícito de QualaChat · Brío

`AssistantService.ask` conserva su interfaz síncrona y su salida `AssistantResponse`. La coordinación interna se representa con un grafo LangGraph por consulta y un `WorkflowState` tipado. El adaptador del modelo solo propone un `IntentPlan` y, si hay evidencia, una síntesis estructurada. No recibe herramientas de SQL, código ejecutable ni la capacidad de producir cifras oficiales.

```mermaid
flowchart TD
    I[Interpretar plan] --> R{Clasificación y plan}
    R -->|Ambigua| C[Aclaración]
    R -->|Fuera de alcance| O[Fuera de alcance]
    R -->|Error| E[Conservar error]
    R -->|Atendible| V[Validar plan y filtros]
    V -->|Filtro inválido| C
    V -->|Válido| A[Calcular con motor local]
    A --> D[Recuperar evidencia si aplica]
    D -->|Sin evidencia| F[Finalizar]
    D -->|Evidencia recuperada| S[Sintetizar]
    S --> Q[Validar citas contra evidencia]
    Q -->|Citas válidas| F
    Q -->|Fallo con cálculo| P[Final parcial con cálculo y evidencia]
    A -->|Fallo| E
    D -->|Fallo con cálculo| P
    S -->|Fallo con cálculo| P
    E --> F
    P --> F
    C --> F
    O --> F
```

## Estado y límites de confianza

El estado del grafo contiene la pregunta y el contexto de sesión, el plan estructurado, los filtros y agrupaciones validados, el resultado determinista, los fragmentos recuperados, la síntesis, las comprobaciones de cita, el estado final, advertencias y errores recuperables. Los valores calculados solo se producen con `rank_regions` y `compare_periods`; la recuperación reutiliza el corpus y las reglas actuales.

Los filtros se vuelven a comprobar contra las listas permitidas antes de ejecutar análisis. Las citas se validan contra los IDs y temas recuperados. Una síntesis fallida o una cita no respaldada invalida la síntesis, no el resultado calculado ni los fragmentos recuperados. El estado termina como `partial` cuando conserva un cálculo útil; sin cálculo utilizable termina como `error`.

## Progreso visible

`ask(..., on_progress=...)` emite `ProgressUpdate` con etapas y mensajes públicos fijos. Al terminar el cálculo puede incluir una `AssistantResponse` parcial con los valores que ya produjo el motor. Los eventos no incluyen nombres de nodos, argumentos de adaptadores, filtros internos ni instrucciones de herramientas. La respuesta final conserva el contrato de `ask` para llamadas que no necesitan mostrar progreso.

## Decisiones de diseño

- El grafo hace explícitos interpretación, validación, cálculo, recuperación, síntesis y validación de citas, además de las ramas de aclaración, fuera de alcance, parcial y error.
- Los nodos se implementan en `AssistantService` y llaman a las operaciones existentes; `workflow.py` contiene el estado tipado y la topología del grafo.
- La validación de citas ocurre después de sintetizar. Los fallos posteriores al cálculo mantienen análisis, contraste con el reporte, evidencia y advertencias en el resultado parcial.
- Los errores no controlados de una etapa se convierten en un estado recuperable y no cancelan la interfaz. La escritura de trazas es auxiliar y tampoco cambia la respuesta.
