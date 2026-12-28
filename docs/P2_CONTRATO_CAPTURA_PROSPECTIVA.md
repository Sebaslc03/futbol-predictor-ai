# P2 — Contrato de captura prospectiva (diseño, no activado)

## Estado y alcance

Este documento define el contrato de datos para una futura captura prospectiva de estadísticas prepartido. Es una especificación documental: **no implementa un recolector, no programa tareas, no consulta API-Football y no activa ninguna captura**.

Depende del diagnóstico P1 de cobertura temporal. El objetivo es construir evidencia observable antes del inicio de cada partido y poder demostrar, después, qué información estaba realmente disponible en cada instante.

## Principios no negociables

1. **Inmutabilidad:** cada observación es un snapshot nuevo. Nunca sobrescribir una captura anterior ni completar retrospectivamente sus campos.
2. **Dos relojes distintos:** guardar `observed_at` (momento de observación declarado por la fuente, si existe) y `retrieved_at` (momento UTC en que el sistema recibió la respuesta). No confundirlos con `kickoff_at`.
3. **Prueba temporal estricta:** un snapshot solo puede alimentar una predicción objetivo si su timestamp de disponibilidad verificable es estrictamente anterior al kickoff objetivo. Igualdad, timestamp ausente, inválido o sin zona horaria = no elegible.
4. **Sin retrodatación:** si la fuente no entrega `observed_at`, `retrieved_at` demuestra cuándo el sistema lo conoció; no demuestra cuándo el proveedor produjo originalmente el dato. Registrar la limitación explícitamente.
5. **Separación por fuente:** estadísticas técnicas provienen de la fuente estadística autorizada; cuotas y precios nunca rellenan estadísticas técnicas. Mantener `source`, `source_record_id` y `payload_hash`.
6. **Desconocido no es cero:** ausente, nulo, no consultado, respuesta vacía y valor numérico cero son estados diferentes.
7. **Sin extrapolación silenciosa:** historial de otro torneo puede ser una señal auxiliar del mismo equipo y rol, pero se etiqueta `otra_competicion_mismo_rol`; nunca cuenta como referencia oficial de la competición objetivo.
8. **Sombra únicamente:** snapshots y diagnósticos no publican picks, no modifican VORTEX/NÉBULA, no cambian filtros y no envían mensajes.

## Ventanas propuestas

Las ventanas son objetivos de observación relativos al kickoff, no una autorización para programar ni ejecutar llamadas:

| Ventana | Objetivo |
|---|---|
| T-168 h | Primera línea base |
| T-72 h | Actualización temprana |
| T-24 h | Revisión de disponibilidad |
| T-12 h | Actualización intermedia |
| T-6 h | Actualización próxima |
| T-1 h | Última observación prepartido |

- Cada ventana debe tener tolerancia y política de reintento configuradas explícitamente antes de implementarse.
- Reintentos sugeridos para una ventana fallida: +15 min y +60 min, siempre cancelando al alcanzar el límite de seguridad prepartido definido.
- No hacer polling continuo ni llamadas duplicadas por fixture/familia/ventana.
- Si el partido cambia de kickoff, conservar el kickoff observado anteriormente y registrar la nueva versión; recalcular ventanas sin alterar snapshots previos.
- Un partido iniciado o con kickoff pasado queda cerrado para captura prepartido.

## Esquema mínimo de cada snapshot

```json
{
  "schema_version": 1,
  "fixture_id": 0,
  "league_id": 0,
  "season": 0,
  "home_team_id": 0,
  "away_team_id": 0,
  "kickoff_at": "2027-01-01T18:00:00Z",
  "family": "corners",
  "source": "api_football",
  "source_record_id": null,
  "payload": {"raw_provider_response": "redacted_or_minimized"},
  "observed_at": null,
  "retrieved_at": "2026-12-31T18:00:00Z",
  "window": "T-24h",
  "status": "available",
  "values": {
    "home": 0,
    "away": 0
  },
  "timestamp_quality": "retrieval_only",
  "payload_hash": "sha256:...",
  "request_id": "req-20270101-0001"
}
```

Los valores del ejemplo son ilustrativos, no datos reales. `fixture_id`, IDs de equipos y liga deben ser identificadores válidos del proveedor; nunca inventados.

### Estados permitidos

- `available`: ambos lados tienen valores numéricos válidos.
- `partial`: existe información para un lado o solo parte de los campos requeridos.
- `empty`: consulta respondida sin estadísticas.
- `not_queried`: no se realizó consulta.
- `error`: error de proveedor o transporte, con código resumido.
- `invalid`: estructura, identificadores o timestamp no válidos.

### Calidad temporal

- `provider_observed`: existe `observed_at` válido, con zona horaria, y no es posterior a `retrieved_at`.
- `retrieval_only`: solo se conoce `retrieved_at`; sirve para demostrar cuándo el sistema conoció el dato, no para atribuir antigüedad al proveedor.
- `invalid`: timestamps ausentes, no parseables, ingenuos (sin zona horaria), contradictorios o imposibles.

## Elegibilidad de evidencia para un objetivo

Para un objetivo con kickoff `K`, un snapshot puede entrar en el conjunto de evidencia solo si:

- fixture distinto del objetivo;
- mismo equipo y rol compatible para la muestra de equipo;
- misma competición para la referencia oficial;
- familia estadística y estructura completas;
- timestamp verificable con zona horaria;
- `retrieved_at < K` y, cuando exista, `observed_at < K`;
- kickoff del partido antecedente también es estrictamente anterior a `K`;
- el antecedente ya había finalizado antes de `K` si la estadística representa un resultado final.

Si el dato es una estadística en vivo o parcial, debe etiquetarse aparte y nunca mezclarse con resultados finales históricos. Para el backtest principal se recomienda usar solo antecedentes finalizados.

Se conservan los mínimos existentes: 3 partidos previos del equipo en rol local, 3 en rol visitante y 8 referencias de la misma competición. No reducirlos automáticamente. El apoyo de otra competición se reporta por separado.

## Evidencia histórica finalizada (distinta del snapshot objetivo)

Los antecedentes usados para calcular 3 local / 3 visitante / 8 de competición no se validan como snapshots prepartido. Sus estadísticas finales pueden conocerse después del partido, pero solo cuentan si el partido antecedente comenzó antes de finalizar, terminó antes de la recuperación, y la recuperación ocurrió estrictamente antes del kickoff del objetivo: `kickoff_at < finished_at <= retrieved_at < K`. Si existe `observed_at`, debe ser válido y estar entre `finished_at` y `retrieved_at`; la calidad temporal debe concordar con su presencia.

Cada antecedente histórico elegible exige `source` no vacío, `source_record_id` explícito (puede ser null si el proveedor no lo ofrece), `request_id` no vacío, `payload`, `payload_hash` y `timestamp_quality`, además de IDs, estado `available` y valores completos. El hash cubre todos los campos del registro excepto el propio `payload_hash`; cualquier cambio posterior invalida la evidencia.

**Límite de seguridad:** un hash recalculable por quien fabrica el registro solo detecta modificaciones respecto del sello presentado; no autentica que el proveedor haya originado el contenido. La autenticidad requiere conservar la respuesta recibida en un almacenamiento de auditoría confiable e inmutable, con control de acceso y trazabilidad de captura. Hasta que exista ese mecanismo, estos registros sintéticos sirven para probar el contrato, no para afirmar procedencia real.

## Idempotencia, auditoría y límites

- Conservar `payload` bruto minimizado y sin secretos. Calcular `payload_hash` como SHA-256 del snapshot completo (todos sus campos, incluido `payload`, `values` y metadatos de identidad, fuente, ventana y tiempo), excluyendo únicamente el propio campo `payload_hash`. Serializar en JSON canónico (claves ordenadas, separadores compactos, UTF-8 y sin NaN/Infinity). Modificar cualquier campo sellado invalida el hash.
- Clave lógica de deduplicación: `fixture_id + family + window + source + payload_hash`.
- Una respuesta nueva con payload distinto genera otro snapshot, no una actualización destructiva.
- Registrar ventana prevista, hora real de ejecución, duración, estado HTTP resumido, coste/request count y razón de omisión.
- No guardar secretos, API keys ni cabeceras de autorización en snapshots, logs o artefactos.
- Retención y límites de peticiones deben definirse antes de activar; el recolector debe tener un presupuesto diario duro y detenerse al alcanzarlo.
- No repetir consultas para datos ya disponibles y vigentes.
- Los errores de proveedor no deben provocar fallback a datos inventados ni convertir ausencias en cero.

## Puertas antes de cualquier activación

La futura implementación requiere revisión y aprobación explícita para:

1. proveedor, endpoints, coste y presupuesto máximo;
2. frecuencia, ventanas, tolerancias y política de reintento;
3. almacenamiento, retención y límites de artefactos;
4. pruebas con fixtures sintéticos y validación de timestamps;
5. ejecución manual controlada en modo sombra;
6. revisión de cobertura, coste real y calidad temporal antes de considerar automatización.

La puerta offline P2 verifica esquema, hash de integridad, timestamps, valores y mínimos de historial. Su resultado elegible se etiqueta exclusivamente `shadow_only`; no activa llamadas API, cron, Actions programadas, producción ni publicaciones de apuestas.

## Criterios de aceptación para la implementación futura

- [ ] Prueba que rechaza timestamp sin zona horaria.
- [ ] Prueba que rechaza captura igual o posterior al kickoff.
- [ ] Prueba que diferencia `observed_at` de `retrieved_at`.
- [ ] Prueba que preserva snapshots históricos y deduplica reintentos idénticos.
- [ ] Prueba que distingue `empty`, `not_queried`, `partial` y valor cero.
- [ ] Prueba que no mezcla roles ni referencias de competiciones distintas.
- [ ] Prueba que bloquea captura tras el kickoff.
- [ ] Presupuesto diario y corte duro verificados sin consultar un proveedor real.
- [ ] Modo sombra sin cambios en motor, cuotas, Telegram ni decisiones automáticas.
