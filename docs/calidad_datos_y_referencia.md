# Auditoría y referencia cuantitativa de Brío

## Fuente y reproducción

La auditoría cubrió los 4.000 registros de `data/sources/02_Ventas_2026.csv`. El SHA-256 es `05a505ecdee72a7e7ad810f81a45d1438856d8c68224f6d8862edb533cf7719a`, igual al archivo original. La referencia se reproduce con `python auditoria/auditar_ventas.py`; usa la biblioteca estándar y no llama al motor de la aplicación. El detalle por fila está en `auditoria/filas_con_alertas.csv` y las cifras completas en `auditoria/referencia_brio.json`.

## Reglas adoptadas

| Caso | Regla aplicada | Efecto y trazabilidad |
|---|---|---|
| Categorías con diferencias de mayúsculas o espacios | Recortar espacios periféricos; comparar marca sin distinguir mayúsculas. `BRIO` y `Brio` se agrupan como Brío. | La fila 668 (`V00667`) aporta COP 1.229.300 a Norte T1; la fila 2930 (`V02929`, `Sur `) aporta COP 1.046.800 a Sur T2. |
| ID `V01999` repetido en líneas 2000 y 3998 | Contar una vez si el ID y todos los campos fuente son idénticos. Un ID con contenido en conflicto se excluye y requiere conciliación. | Se retiene una copia; duplicarla sumaría COP 1.142.900 de más a Norte T2. |
| Observaciones con mismas dimensiones | Conservarlas si sus IDs son diferentes. | El diccionario permite más de una observación por combinación; deduplicar por dimensiones reduciría ventas y no está justificado. |
| Mes fuera del calendario | Incluir solo `2026-01` a `2026-06`; excluir `2026-13` sin asignarlo a un trimestre. | Fila 4001 (`V03999`, Centro, COP 1.470.000) queda fuera de T1/T2 hasta confirmar su fecha. |
| Métrica vacía o inválida | No imputar. Excluir únicamente el campo inválido, conservar otros valores útiles de la fila y señalar cobertura parcial. | Fila 3999 (`V03997`): venta COP `N/D`, pero 205 unidades válidas. Sur Tradicional T2 tiene 39 de 40 importes válidos. |
| Movimientos negativos | Conservar el valor firmado y marcarlo; no hay metadatos para distinguir devolución o ajuste. | Los únicos negativos observados pertenecen a Luma, así que no alteran esta referencia de Brío. |

## Referencia regional

Marca Brío; venta neta en COP enteros; T1 enero–marzo de 2026; T2 abril–junio de 2026. Diferencia `T2 - T1`; variación `(T2 / T1 - 1) × 100`. El valor porcentual se calcula sobre los totales y se muestra con dos decimales.

| Región | T1 COP | T2 COP | Diferencia COP | Variación | Cobertura COP T1 | Cobertura COP T2 |
|---|---:|---:|---:|---:|---:|---:|
| Sur | 363.431.600 | 253.404.600 | -110.027.000 | -30,27 % | 78/78 | 78/79 |
| Centro | 314.314.900 | 285.924.400 | -28.390.500 | -9,03 % | 78/78 | 78/78 |
| Occidente | 253.170.900 | 239.821.500 | -13.349.400 | -5,27 % | 78/78 | 78/78 |
| Norte | 272.236.000 | 262.773.400 | -9.462.600 | -3,48 % | 81/81 | 81/81 |
| Oriente | 230.096.600 | 240.789.800 | 10.693.200 | +4,65 % | 78/78 | 78/78 |

Sur presenta la mayor caída entre los importes observados. Su total T2 es parcial por una venta neta `N/D`; la aplicación debe mostrar esta advertencia junto al ranking. La tabla preliminar del reporte comercial pone a Centro en -23 %, pero el CSV calcula -9,03 % para Centro y -30,27 % para Sur. La conclusión regional del reporte no se sostiene frente a la referencia del CSV.

## Desglose de Sur por canal

| Canal | T1 COP | T2 COP | Diferencia COP | Variación | Cobertura COP T2 |
|---|---:|---:|---:|---:|---:|
| Moderno | 161.330.800 | 112.504.300 | -48.826.500 | -30,26 % | 39/39 |
| Tradicional | 202.100.800 | 140.900.300 | -61.200.500 | -30,28 % | 39/40 |

## Interpretación y límites

La referencia describe ventas registradas; no prueba causalidad. El único importe Brío no disponible corresponde a Sur, así que el ranking se calcula con 78 de 79 registros COP válidos para T2 y debe calificarse como parcial. La comparación no imputa el dato desconocido. Las observaciones de venta se cuentan por ID; filas con las mismas dimensiones no se colapsan.
