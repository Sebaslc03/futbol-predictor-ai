# P2 — Matriz de pruebas sintéticas (offline)

Estado: diseño; no ejecutado. No usar datos reales ni consultar proveedores.

## Reloj temporal

Kickoff objetivo K = 2027-01-10T20:00:00Z.

| Caso | Entrada | Resultado esperado |
|---|---|---|
| T01 | retrieved_at = K - 1 segundo | elegible temporalmente |
| T02 | retrieved_at = K | rechazado |
| T03 | retrieved_at = K + 1 segundo | rechazado |
| T04 | retrieved_at sin zona | rechazado |
| T05 | observed_at > retrieved_at | rechazado |
| T06 | observed_at ausente, retrieved_at < K | retrieval_only |
| T07 | zona -05:00 equivalente a UTC | comparación por instante |

## Valores y estados

| Caso | Entrada | Resultado esperado |
|---|---|---|
| V01 | home=0, away=0, available | valores válidos |
| V02 | home=null, away=0, partial | no evidencia completa |
| V03 | empty | ausencia, no cero |
| V04 | not_queried | desconocido |
| V05 | error | no elegible |
| V06 | booleanos como valores | inválido |
| V07 | valores negativos o no finitos | inválido |

## Historial y deduplicación

| Caso | Entrada | Resultado esperado |
|---|---|---|
| H01 | 3 local, 3 visitante, 8 misma liga | cumple mínimos |
| H02 | 2 local, 3 visitante, 8 misma liga | no cumple |
| H03 | 3 local, 3 visitante, 7 misma liga | no cumple |
| H04 | 8 referencias de otra liga | no cuentan como referencia oficial |
| H05 | fixture duplicado | contar una sola vez |
| H06 | fixture objetivo incluido en antecedentes | excluir |
| H07 | antecedente no finalizado antes de K | excluir resultado final |

## Integridad y auditoría

- Dos respuestas idénticas: misma clave lógica, sin doble conteo.
- Payload distinto: conservar ambos snapshots con trazabilidad.
- No sobrescribir observaciones anteriores.
- Registrar fuente, familia, ventana, hash y timestamps.
- Mantener modo sombra y decisión automática deshabilitada.

## Límites

Esta matriz es un diseño de pruebas, no una implementación ejecutada. Los tests automáticos deben incorporarse únicamente después de definir el adaptador del esquema P2 y su relación con el validador del PR #121. No autoriza API, cron, Telegram ni producción.
