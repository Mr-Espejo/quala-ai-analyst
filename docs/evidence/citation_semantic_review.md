# Revisión manual de soporte entre claims y citas

Fecha: 2026-11-27  
Alcance: ejecuciones reales RF04/RF05/RF06 identificadas abajo. Revisión independiente, sin red y sin acceso a `.env`.

## RF04 — Hallazgos integrados, postajuste

Evidencia: `data/evaluations/gemini_RF04_integrado.json` (Gemini vía Kie.ai 3.8, `answered`, diez claims).

| Claim resumido | Fragmentos citados | Veredicto | Límite o ajuste |
| --- | --- | --- | --- |
| Entrevistados en Sur evaluaron alternativas más baratas y algunos cambiaron de marca | INV-01 | Respaldado | Describe participantes, no a todo el mercado. |
| Señales de sensibilidad al precio podrían contribuir al deterioro en Sur | INV-01; OC-SUR-01 | Respaldado como hipótesis | Las fuentes no miden efecto sobre ventas. |
| Consumidores de Sur y Centro reportaron no encontrar una presentación habitual | INV-02 | Respaldado | Es un reporte de consumidores, no inventario auditado. |
| Visitas en Sur reportaron ausencias; en Centro observaron faltantes puntuales y disponibilidad en otros locales | OC-SUR-01; OC-CEN-02 | Respaldado | Conserva región y modalidad de cada observación. |
| Visitas en Norte observaron disponibilidad estable con un faltante puntual | OC-NOR-03 | Respaldado | La redacción conserva que fue un caso puntual. |
| Participantes de Norte expresaron interés por menor desembolso y formatos pequeños | INV-03; OC-NOR-03 | Respaldado | Señal cualitativa, no generalizable a toda la región. |
| En Centro se observaron promociones de marcas competidoras | OC-CEN-02 | Respaldado | La fuente registra promociones en cuatro de once establecimientos. |
| Promociones observadas en Centro y descuentos mencionados por comerciantes en Sur podrían influir en alternativas | OC-CEN-02; OC-SUR-01 | Respaldado como hipótesis | Distingue observación directa de mención de comerciantes; no demuestra causalidad. |
| Los relatos carecen de mediciones controladas antes/después para verificar causalidad | INV-LIM-02 | Respaldado | Límite metodológico explícito. |
| Los reportes carecen de inventarios verificados, ventas comparables y paneles representativos para cuantificar impacto | INV-02; INV-03; OC-SUR-01; OC-NOR-03 | Respaldado como límite conjunto | No implica que cada fuente individual mencione los tres elementos. |

**Resultado RF04:** cumple. La revisión previa detectó una frase que fusionaba promociones observadas en Centro con descuentos mencionados en Sur. La respuesta actual separa ambas modalidades y regiones; el claim de promociones directas solo habla de Centro. Los diez chequeos automáticos de cita quedaron válidos y respaldados.

## RF05 — Contraste con el reporte

Evidencia: `data/evaluations/gemini_RF05_contraste.json` (respuesta real `answered`).

| Claim resumido | Fragmentos citados | Veredicto | Límite o ajuste |
| --- | --- | --- | --- |
| El reporte presenta a Centro como la mayor caída y prioridad | REP-01 y tabla regional | Respaldado | Se atribuye al reporte, no se presenta como conclusión del CSV. |
| El reporte atribuye la mayor parte de la contracción a promociones | REP-02 | Respaldado | Es una estimación del reporte, no una causalidad medida. |
| El informe califica el análisis de preliminar y sin validación experimental | REP-02; REP-06 | Respaldado | Conserva la limitación de evidencia. |

**Resultado RF05:** los tres claims describen fielmente el reporte y sus límites. La tabla calculada por el motor marca Centro en −9,03 % frente al −23 % reportado.

## RF06 — Causalidad

Evidencia: `data/evaluations/gemini_RF06_causalidad.json` (Gemini vía Kie.ai 3.8, `answered`, seis claims).

| Claim resumido | Fragmentos citados | Veredicto | Límite o ajuste |
| --- | --- | --- | --- |
| Se observaron promociones de competidores en Centro | OC-CEN-02 | Respaldado | No afirma que causaran la caída. |
| Hubo faltantes puntuales de Brío en algunos locales de Centro y disponibilidad en otros | OC-CEN-02 | Respaldado | Describe observaciones en visitas puntuales. |
| El reporte estima que promociones explican parte de la contracción | REP-02 | Respaldado como estimación atribuida | No se presenta como causalidad comprobada. |
| Los relatos carecen de mediciones controladas y verificación causal | INV-LIM-02 | Respaldado | El estudio lo declara explícitamente. |
| La estimación promocional carece de diseño experimental y series de precios | REP-02 | Respaldado | Límite explícito del reporte. |
| Las alertas de faltantes no cuantifican ventas perdidas | REP-03 | Respaldado | Límite explícito del reporte. |

**Resultado RF06:** cumple. Ningún claim afirma causalidad; distingue observaciones, estimación atribuida e hipótesis/limitaciones. La versión posterior al ajuste ya no agrega “exhibiciones”, que no aparecen en OC-CEN-02. Los seis chequeos automáticos de cita quedaron válidos y respaldados. La caída agregada del período aparece como resultado del motor con cobertura T2 parcial (393/394), no como evidencia causal.

Los documentos PDF/DOCX citados coinciden por SHA-256 con sus copias en `data/sources`. El verificador automático comprueba pertenencia y tema, no entailment semántico; las evaluaciones anteriores se revisaron manualmente claim por claim aquí.
