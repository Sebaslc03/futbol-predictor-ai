# P3 — Contrato de captura prospectiva de estadísticas prepartido

## Estado
Diseño documental. **No está conectado a producción ni autoriza consultas, colectores o workflows.** La captura real queda bloqueada hasta aprobar expresamente el presupuesto de API y el plan operativo.

## Motivo
La auditoría del histórico encontró 4.721 registros con estadísticas, pero 0 con `capturado_en` estrictamente anterior al kickoff. Esos registros sirven como resultados/etiquetas posteriores, no como evidencia de que la información estaba disponible antes del partido. No deben alimentar un backtest prepartido.

## Principio temporal obligatorio
Para cada partido objetivo, una observación solo puede entrar al contexto prepartido si se cumplen todas estas condiciones:

1. El identificador del fixture coincide exactamente con el partido de origen.
2. `kickoff_utc` es una fecha válida y normalizada a UTC.
3. `captured_at_utc` es válido y **estrictamente menor** que `kickoff_utc`.
4. `source_observed_at_utc` es válido y no es posterior a `captured_at_utc`.
5. La fuente y el tipo de dato están identificados.
6. El registro no está marcado como inválido, vencido o posterior al inicio.

La fecha del partido, la fecha de actualización del archivo o el momento de descarga actual nunca sustituyen al timestamp real de captura.

## Contrato mínimo propuesto

Cada snapshot futuro debe conservar, como mínimo:

| Campo | Regla |
|---|---|
| `schema_version` | Versión explícita del contrato. |
| `fixture_id` | ID estable del proveedor para el partido. |
| `fixture_kickoff_utc` | Kickoff del fixture en ISO-8601 UTC. |
| `captured_at_utc` | Instante en que el sistema recibió y persistió el snapshot, UTC. |
| `source_observed_at_utc` | Instante de referencia informado por la fuente, si existe. Nunca inventarlo. |
| `source` | Proveedor real del dato técnico. |
| `data_type` | Tipo de información: estadísticas de equipo, alineación, bajas, etc. |
| `status` | `available`, `no_data`, `not_consulted`, `stale` o `invalid`. |
| `payload` | Datos recibidos sin reinterpretar ni completar valores ausentes. |
| `payload_hash` | Huella del contenido para detectar cambios, si se implementa. |

Ejemplo ilustrativo (no es un registro real):

```json
{
  "schema_version": 1,
  "fixture_id": 123456,
  "fixture_kickoff_utc": "2027-01-10T20:00:00Z",
  "captured_at_utc": "2027-01-10T19:50:00Z",
  "source_observed_at_utc": "2027-01-10T19:49:30Z",
  "source": "api_football",
  "data_type": "team_statistics",
  "status": "available",
  "payload": {
    "home": {},
    "away": {}
  },
  "payload_hash": "sha256:..."
}
```

Los objetos vacíos del ejemplo son ilustrativos; en una captura real, `available` exige contenido verificable. Si no hay dato, se registra `no_data`; nunca se transforma la ausencia en cero.

## Política de snapshots

- Append-only: cada captura genera un registro nuevo; no se sobrescribe la evidencia anterior.
- Idempotencia: una repetición técnica de la misma captura no debe duplicar el mismo snapshot.
- Correcciones: conservar el registro original y añadir una nueva versión con su propio timestamp.
- Separación por fuente: estadísticas técnicas no se mezclan con cuotas. Betano es fuente principal de precios y 1xBet respaldo; ninguna de las dos se usa como fuente técnica.
- Capturas posteriores al kickoff pueden guardarse para resultados/auditoría, pero quedan excluidas del contexto prepartido.
- Alineaciones y bajas se someten a la misma regla temporal; una alineación publicada después del inicio no puede retroalimentar un pronóstico prepartido.

## Freshness y ventanas

La frescura se evalúa contra el kickoff y contra la política propia de cada dato. Para cualquier dato que alimente una decisión prepartido, el sistema debe conservar el instante de captura y rechazarlo si supera la ventana aprobada. La regla operativa actual de cuotas (máximo 10 minutos) no debe trasladarse automáticamente a estadísticas técnicas sin definir y validar una política específica.

Como diseño inicial para evaluar —no como programación autorizada— se pueden estudiar snapshots técnicos en ventanas relativas al kickoff (por ejemplo, 24 h, 6 h, 60 min y 15 min antes). La frecuencia definitiva debe calcularse según cobertura, coste por endpoint y límites del plan, y aprobarse antes de activar cualquier consulta.

## Validación y bloqueo

Un validador futuro debe producir, por fixture y tipo de dato:

- cantidad de snapshots recibidos;
- cantidad temporalmente válidos;
- cantidad descartada por captura igual/posterior al kickoff;
- cantidad con timestamp ausente o inválido;
- antigüedad del último snapshot prepartido;
- estado de cobertura, sin convertir ausencia en cero.

El validador debe fallar de forma cerrada: si falta un timestamp obligatorio, no habilita el dato para backtest ni decisión. Las pruebas deben cubrir capturas anteriores, iguales, posteriores, ausentes, inválidas, zonas horarias equivalentes, fixture incorrecto y datos vacíos.

## Criterios para pasar a implementación

1. Aprobar por separado presupuesto y número máximo de consultas API.
2. Confirmar endpoints y cobertura real para cada tipo de dato.
3. Implementar almacenamiento append-only fuera de los archivos productivos existentes.
4. Añadir pruebas temporales y de idempotencia con fixtures sintéticos.
5. Ejecutar un piloto limitado y medir coste, latencia, cobertura y frescura.
6. Comparar el resultado con el contrato; no publicar factores hasta tener muestra prospectiva suficiente y validación walk-forward.
7. Solicitar autorización explícita antes de activar workflows o conectar estos datos al motor.

## Fuera de alcance

Este documento no modifica VORTEX, NÉBULA, probabilidades, filtros, cuotas, Telegram, dashboards ni workflows. No ejecuta llamadas a API-Football, no inicia colectores y no crea picks. La PR #119 de integridad temporal P2 ya fue fusionada en main; este contrato P3 se mantiene como trabajo separado.
