# Auditoría independiente de ventas y referencia de Brío

## Alcance y reproducción

Fuente: `data/sources/02_Ventas_2026.csv`; filas de datos: **4,000**; SHA-256: `05a505ecdee72a7e7ad810f81a45d1438856d8c68224f6d8862edb533cf7719a`.
La referencia se calcula con Python estándar (`csv`, `decimal`), sin llamar al futuro motor. Cada fila conserva su número físico de origen; el detalle de anomalías está en `filas_con_alertas.csv`.

Comando desde la raíz del repositorio: `python auditoria/auditar_ventas.py` (usa por defecto `data/sources/02_Ventas_2026.csv`; acepta `--csv RUTA`).

## Esquema y cobertura

Campos recibidos: `registro_id, mes, marca, region, canal, punto_venta_id, presentacion, unidades, venta_neta_cop`. Esquema esperado coincide: **True**.

| Campo | Faltantes | Valores únicos | Observaciones |
|---|---:|---:|---|
| `registro_id` | 0 | 3999 |  |
| `mes` | 0 | 7 | `2026-01`=666; `2026-02`=666; `2026-03`=666; `2026-04`=668; `2026-05`=667; `2026-06`=666; `2026-13`=1 |
| `marca` | 0 | 6 | `BRIO`=1; `Brio`=788; `Luma`=805; `Nativa`=798; `Rizo`=786; `Senda`=822 |
| `region` | 0 | 6 | `Centro`=794; `Norte`=793; `Occidente`=804; `Oriente`=816; `Sur`=792; `Sur `=1 |
| `canal` | 0 | 3 | `Moderno`=1999; `Moderno `=1; `Tradicional`=2000 |
| `punto_venta_id` | 0 | 123 |  |
| `presentacion` | 0 | 2 | `Familiar`=1502; `Individual`=2498 |
| `unidades` | 1 | 581 |  |
| `venta_neta_cop` | 0 | 3255 |  |

Períodos observados (`mes`): 2026-01 a 2026-06, más `2026-13` (fuera de calendario). El conteo por mes aparece en la tabla de valores de `mes`.
Hay **395** grupos de registros que comparten mes, marca, región, canal, punto de venta y presentación con IDs distintos (**395** filas por encima de una fila por grupo). El contexto permite varias observaciones en la misma combinación; no se deduplican por dimensiones.

## IDs, duplicados y calidad

- `registro_id` repetidos: **1** ID; copia exacta: **1**; conflicto entre filas: **0**.
- Filas con algún indicador de calidad: **9**. Números faltantes/no enteros/negativos: **4** campo-fila.
- Mes fuera de formato/rango: **1**.
- ID `V01999` en líneas [2000, 3998]: la repetición es idéntica campo por campo; se conserva una copia.
- Línea 3359, `V03358` (Luma, Norte, 2026-06): `unidades=(vacío)` (missing).
- Línea 3999, `V03997` (Brio, Sur, 2026-05): `venta_neta_cop=N/D` (non_integer).
- Línea 4000, `V03998` (Luma, Centro, 2026-04): `unidades=-90` (negative).
- Línea 4000, `V03998` (Luma, Centro, 2026-04): `venta_neta_cop=-1000000` (negative).
- Línea 668, `V00667`: `BRIO` / `Norte` / `Tradicional` / `2026-02`; casing_marca_brio.
- Línea 2613, `V02612`: `Nativa` / `Occidente` / `Moderno ` / `2026-04`; espacios_canal.
- Línea 2930, `V02929`: `Brio` / `Sur ` / `Tradicional` / `2026-05`; espacios_region.
- Línea 4001, `V03999`: `Brio` / `Centro` / `Tradicional` / `2026-13`; mes_fuera_de_formato_o_rango.

### Filas anómalas con efecto en Brío

| Línea / ID | Dato | Regla propuesta | Consecuencia |
|---|---|---|---|
| 668 / `V00667` | marca `BRIO`, T1 Norte, 1.229.300 COP | Normalizar marca sin distinguir mayúsculas. | Si se exige coincidencia literal `Brio`, se pierde una venta válida de T1. |
| 2000 y 3998 / `V01999` | mismo ID y mismos 9 campos; 2026-04 Norte Tradicional Familiar, 1.142.900 COP | Contar una sola vez como copia repetida. | Contarlo dos veces infla T2; no cambia la región ganadora en esta muestra, sí el total de Norte. |
| 2930 / `V02929` | región `Sur ` con espacio final; 1.046.800 COP | Recortar espacios de categorías. | La coincidencia literal divide Sur y omite el registro. |
| 3999 / `V03997` | mayo Sur, `venta_neta_cop=N/D`, unidades 205 | No imputar; excluir de COP y marcar cobertura incompleta; mantener unidades válidas. | La suma COP no puede incluir un importe desconocido. |
| 4001 / `V03999` | `mes=2026-13`, Centro, 1.470.000 COP | Excluir de T1/T2 hasta confirmar la fecha. | No hay base para asignarlo a junio u otro mes. |
| 4000 / `V03998` | Luma, Centro, -90 unidades y -1.000.000 COP | Mantener el valor numérico con alerta mientras no haya regla de notas crédito/devoluciones. | No afecta el agregado filtrado a Brío; su semántica de negocio está sin confirmar. |
| 3359 / `V03358` | Luma, junio, unidades vacías; COP=935.000 | COP sigue disponible; unidades quedan sin valor y con cobertura incompleta. | No afecta venta neta de Brío. |

## Referencia independiente: Brío, venta neta COP

Filtros: marca Brío (normalización de casing y espacios), meses válidos enero–junio 2026, T1 y T2; se retiene una sola copia del ID idéntico; combinaciones de dimensiones con IDs distintos se conservan. `N/D` no se imputa.
Variación = `(T2 / T1 - 1) × 100`; diferencia = `T2 - T1`. COP es entero. La suma es parcial en los segmentos que contienen el `N/D`; las columnas de filas muestran valores válidos / filas observadas.

| Región | T1 COP | T2 COP | Diferencia COP | Variación | COP T1 válidas/filas | COP T2 válidas/filas |
|---|---:|---:|---:|---:|---:|---:|
| Sur | 363.431.600 | 253.404.600 | -110.027.000 | -30.27% | 78/78 | 78/79 |
| Centro | 314.314.900 | 285.924.400 | -28.390.500 | -9.03% | 78/78 | 78/78 |
| Occidente | 253.170.900 | 239.821.500 | -13.349.400 | -5.27% | 78/78 | 78/78 |
| Norte | 272.236.000 | 262.773.400 | -9.462.600 | -3.48% | 81/81 | 81/81 |
| Oriente | 230.096.600 | 240.789.800 | 10.693.200 | 4.65% | 78/78 | 78/78 |

**Mayor caída porcentual:** Sur (-30.27%).
Cobertura de importes válidos Brío en T1/T2 (con reglas de referencia): 786 filas incluidas; 1 valores de venta neta inválidos/excluidos.

## Desglose por región y canal

| Región | Canal | T1 COP | T2 COP | Diferencia | Variación | COP T2 válidas/filas |
|---|---|---:|---:|---:|---:|---:|
| Centro | Moderno | 144.625.100 | 131.503.100 | -13.122.000 | -9.07% | 39/39 |
| Centro | Tradicional | 169.689.800 | 154.421.300 | -15.268.500 | -9.00% | 39/39 |
| Norte | Moderno | 124.819.200 | 120.485.700 | -4.333.500 | -3.47% | 42/42 |
| Norte | Tradicional | 147.416.800 | 142.287.700 | -5.129.100 | -3.48% | 39/39 |
| Occidente | Moderno | 107.163.900 | 101.399.600 | -5.764.300 | -5.38% | 39/39 |
| Occidente | Tradicional | 146.007.000 | 138.421.900 | -7.585.100 | -5.20% | 39/39 |
| Oriente | Moderno | 98.599.000 | 103.222.400 | 4.623.400 | 4.69% | 39/39 |
| Oriente | Tradicional | 131.497.600 | 137.567.400 | 6.069.800 | 4.62% | 39/39 |
| Sur | Moderno | 161.330.800 | 112.504.300 | -48.826.500 | -30.26% | 39/39 |
| Sur | Tradicional | 202.100.800 | 140.900.300 | -61.200.500 | -30.28% | 39/40 |

## Desglose por presentación

| Presentación | T1 COP | T2 COP | Diferencia | Variación | COP T2 válidas/filas |
|---|---:|---:|---:|---:|---:|
| Familiar | 219.235.200 | 195.468.600 | -23.766.600 | -10.84% | 150/150 |
| Individual | 1.214.014.800 | 1.087.245.100 | -126.769.700 | -10.44% | 243/244 |

## Sensibilidad de decisiones de tratamiento

Escenarios alternativos sirven para mostrar materialidad; no son reglas aprobadas. El de deduplicación dimensional está expresamente marcado como incorrecto por el diccionario. El cambio regional compara cada escenario con la referencia propuesta.

| Escenario | Región con mayor caída | Cambio de totales vs. referencia |
|---|---|---|
| `baseline_normalized_dedup_exact_id` | Sur (-30.27%) | Referencia propuesta. Total: T1 0, T2 0 |
| `keep_repeated_id_copy` | Sur (-30.27%) | Cuenta ambas copias idénticas de V01999. Norte: T1 0, T2 +1.142.900; Total: T1 0, T2 +1.142.900 |
| `do_not_normalize_case_or_space` | Sur (-30.56%) | Pierde BRIO y Sur con espacio; categorías quedarían fragmentadas. Norte: T1 -1.229.300, T2 0; Sur: T1 0, T2 -1.046.800; Sur : T1 0, T2 +1.046.800; Total: T1 -1.229.300, T2 0 |
| `force_invalid_2026_13_to_june` | Sur (-30.27%) | Asigna sin evidencia el registro de mes inválido a T2. Centro: T1 0, T2 +1.470.000; Total: T1 0, T2 +1.470.000 |
| `incorrectly_deduplicate_on_business_dimensions` | Sur (-30.27%) | Descarta observaciones distintas de la misma combinación. Centro: T1 -7.137.500, T2 -6.525.100; Norte: T1 -21.299.600, T2 -20.638.400; Occidente: T1 -5.447.900, T2 -5.182.400; Oriente: T1 -5.064.600, T2 -5.286.300; Sur: T1 -12.719.700, T2 -8.870.700; Total: T1 -51.669.300, T2 -46.502.900 |
| `strict_brand_case_and_untrimmed_region` | Sur (-30.56%) | Filtro literal de marca y espacio de región. Norte: T1 -1.229.300, T2 0; Sur: T1 0, T2 -1.046.800; Sur : T1 0, T2 +1.046.800; Total: T1 -1.229.300, T2 0 |
| `impute_missing_cop_as_zero` | Sur (-30.27%) | Convierte N/D a COP 0; la suma no cambia porque 0 no aporta importe, pero el valor imputado no está respaldado. Total: T1 0, T2 0 |

## Decisión de calidad recomendada

1. Normalizar espacios periféricos de categorías y canonizar Brio/BRIO a Brio; conservar en el reporte los valores fuente y filas de origen.
2. Tratar el ID como clave de fila: eliminar una repetición solo cuando `registro_id` y todos los campos fuente sean idénticos. Si el mismo ID difiere en algún campo, poner ese grupo en cuarentena y exigir conciliación.
3. No deduplicar por dimensiones comerciales: el contexto admite múltiples observaciones en una misma combinación.
4. Aceptar solo meses válidos en el período solicitado; `2026-13` queda fuera hasta confirmar el dato.
5. No imputar `N/D` o vacíos. Excluir únicamente el valor faltante de la métrica y reportar cobertura incompleta; conservar otros campos válidos de la fila.
6. Preservar números negativos como están y marcarlos hasta aclarar si representan devoluciones o ajustes. No afectan la referencia de Brío porque el negativo observado pertenece a Luma.

## Limitaciones

No hay metadatos sobre devoluciones, notas crédito ni una política de imputación; el CSV por sí solo no permite inferirlos. La referencia es descriptiva y no prueba causalidad. La fila `N/D` está en Sur, canal Tradicional y presentación Individual: cada total T2 excluye ese importe y muestra cobertura COP de 78/79 en Sur, 39/40 en Sur-Tradicional y 77/78 en Individual.
