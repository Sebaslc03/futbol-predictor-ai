# Plan de contexto completo para VORTEX

## Principio rector

Betano y 1xBet son fuentes de precios y mercados. API-Football es fuente de datos técnicos y de partido. VORTEX combina fuentes, contexto, validación y EV. NÉBULA conserva su propio motor y aprende en sombra. Ninguna fuente de cuotas se interpreta como estadística técnica y ningún factor contextual publica una señal sin validación histórica.

## 1. Separación oficial de fuentes

| Fuente | Uso permitido | Prohibido |
|---|---|---|
| Betano | Precio, mercado, implied probability, comparación y EV | Inferir alineaciones, lesiones, disciplina o rendimiento |
| 1xBet | Precio secundario/de respaldo, disponibilidad y timestamp | Inferir estadísticas técnicas desde cuotas |
| API-Football | Fixtures, estadísticas, lineups, injuries, players, events, árbitros, H2H y standings según cobertura | Crear por sí sola una señal de apuesta |
| VORTEX | Probabilidad validada, contexto, precio y decisión | Aprobar sin muestra, calibración y cuota verificable |
| NÉBULA | Motor independiente en sombra; captura contexto, cierre de resultados y experimentación | Alterar VORTEX mientras el peso contextual esté en cero |

## 2. Inventario de cobertura inicial

Las cifras siguientes son la línea base aportada para esta planificación y deben reproducirse mediante una auditoría automatizada antes de usarse como métricas oficiales de producción.

### Histórico cerrado: `datos/historico_resultados.json`

| Variable | Observaciones informadas |
|---|---:|
| Córners | 9.286 |
| Amarillas | 9.278 |
| Faltas | 8.286 |
| Tiros totales | 9.258 |
| Tiros a puerta | 9.288 |
| Rojas | 4.536 |

Se informa un total de 21.364 registros históricos cerrados revisados, con 4.721 bloques estadísticos procesables. La cobertura debe medirse por liga, mercado, rol local/visitante y período. Un valor faltante es desconocido, nunca cero imputado.

### Jugadores y alineaciones

| Bloque | Línea base informada |
|---|---:|
| Fixtures con registro en `datos/datos_jugadores.json` | 1.617 |
| Alineaciones disponibles | 92 |
| Bajas disponibles | 104 |
| Rendimiento individual de partido | 90 |
| Competiciones con estadísticas de temporada | 346 |
| Completas / reintentables / pendientes | 230 / 114 / 2 |
| Filas de jugadores de temporada | Aproximadamente 7.086 |

`contexto_jugadores.py` debe conservar el modo seguro: dossier disponible, `ajuste_probabilidades.aplicado=false` hasta que el impacto individual supere validación histórica fuera de muestra.

### Árbitros

El nombre del árbitro no basta para aplicar un factor. Antes de usarlo se requiere historial normalizado y cerrado con faltas, amarillas, rojas, tiros, competición y contexto; medir cobertura y muestra mínima consistente por competición. Hasta entonces, el árbitro es dato descriptivo/desconocido, nunca ajuste predictivo.

## 3. Dossier normalizado

Ruta objetivo: `datos/contexto_partido/{fixture_id}.json`.

El dossier debe separar identidad del partido, evidencias y disponibilidad. Esquema conceptual mínimo:

```json
{
  "fixture_id": 0,
  "fecha_utc": null,
  "liga_id": null,
  "equipo_local": {"id": null, "nombre": null},
  "equipo_visitante": {"id": null, "nombre": null},
  "forma": {"local": {}, "visitante": {}},
  "h2h": {"partidos": []},
  "alineacion": {"local": {}, "visitante": {}},
  "bajas": {"local": [], "visitante": []},
  "jugadores": {"local": [], "visitante": []},
  "arbitro": {"nombre": null, "disciplina": null},
  "mercados": {
    "corners": {"local": {}, "visitante": {}},
    "tarjetas": {"local": {}, "visitante": {}},
    "faltas": {"local": {}, "visitante": {}},
    "tiros": {"local": {}, "visitante": {}}
  },
  "disponibilidad": {},
  "ajuste": {
    "aplicado": false,
    "motivo": "Contexto en sombra; sin impacto aprobado en validación walk-forward."
  }
}
```

Reglas de evidencia:
- Cada bloque/variable registra fuente, timestamp UTC, identificador de origen y estado.
- Estados diferenciados: disponible, sin_datos, no_consultado, vencido e invalido.
- Ausencia no es cero; no rellenar datos desconocidos con promedios sin marcar explícitamente que son estimaciones.
- No inferir titulares, lesiones, sanciones ni árbitros.
- El dossier se mantiene separado de `datos/predicciones.json`.
- Los snapshots usados por NÉBULA quedan ligados al pronóstico y son inmutables para permitir auditoría posterior.
- El contexto no reescribe la probabilidad base.

## 4. Mapa contextual por mercado

| Factor | Córners | Amarillas | Faltas | Tiros/goles |
|---|---|---|---|---|
| Titulares y formación | Anchura y presión | Rotación/experiencia | Intensidad de mediocampo | Creación y finalización |
| Bajas/sanciones por posición | Extremos/centrales | Marcadores/mediocampo | Perfiles y duelos | Tiradores/creativos |
| Córners a favor/en contra por localía | Directo | No directo | No directo | Apoyo de presión |
| Amarillas por equipo/jugador | No directo | Directo | Auxiliar | No directo |
| Historial disciplinar del árbitro | No | Directo si hay muestra | Directo si hay muestra | No |
| Faltas cometidas/recibidas | No directo | Auxiliar | Directo | No |
| Tiros, posesión, bloqueos y xG | Presión | No | Contexto indirecto | Directo |
| Forma, localía y H2H reciente | Contextual | Contextual | Contextual | Contextual |

No aplicar factores fuera de su mercado ni convertir correlaciones en causalidad.

## 5. Flujo de captura y características

Endpoints posibles según plan y cobertura del proveedor:
- `/fixtures`: fixture, estado, equipos, liga, fecha y árbitro.
- `/fixtures/statistics`: córners, faltas, tarjetas, tiros, posesión.
- `/fixtures/events`: tarjetas, sustituciones y minutos.
- `/injuries`: lesiones y sanciones reportadas.
- `/fixtures/lineups`: formación, titulares, suplentes y posiciones.
- `/players` o `/players/squads`: estadísticas individuales según cobertura.
- `/standings` y `/fixtures/headtohead`: tabla y H2H cuando estén disponibles.

La integración debe reutilizar los colectores y cachés existentes. Antes de cualquier ejecución real, estimar solicitudes API y solicitar autorización; esta PR no debe ejecutar colectores ni consumir API.

Ingeniería de características: separar local/visitante; últimos 5, últimos 10 y temporada; media y tendencia; rivales de ritmo similar; disponibilidad por posición; comparación con rival; bandera de cobertura y frescura. Cada característica debe tener definición, fuente y tratamiento explícito de faltantes.

## 6. Validación temporal por mercado

Comparar el mismo conjunto de partidos y etiquetas entre:
1. Modelo base actual.
2. Modelo base + bloque contextual candidato.

Usar walk-forward cronológico, sin fuga temporal ni información posterior al kickoff. Medir Brier, Log Loss, ECE, Brier skill frente a tasa base y acierto por banda. Separar por mercado, liga, rol local/visitante y período. Conservar tamaño de muestra y número de eventos positivos/negativos.

Un factor solo se aprueba si mejora fuera de muestra, mantiene calibración y satisface los mismos requisitos de muestra/calidad que el mercado. Si no mejora, queda como diagnóstico. No relajar umbrales.

## 7. Ajuste conservador

Un factor aprobado:
- tiene peso pequeño, acotado y versionado;
- no puede habilitar un mercado que no está validado;
- conserva probabilidad base y probabilidad ajustada por separado;
- registra factor, peso, fuente, timestamp, cobertura y confianza;
- puede apagarse de forma independiente;
- se evalúa de nuevo ante cambio de liga, temporada o distribución.

NÉBULA mantiene su peso contextual en cero hasta que su propia validación independiente cumpla criterios.

## 8. Decisión con cuotas

El contexto puede modificar una probabilidad solo después de ser aprobado. Después se cruza con precio real:

`EV = p * cuota - 1`

Mantener sin cambios:
- cuota mínima 1,50;
- EV mínimo 3%;
- precio confirmado con timestamp y edad máxima 10 minutos;
- fixture entre 0 y 72 horas;
- mercado y probabilidad validados;
- línea, lado y mercado exactos;
- control de margen de la casa antes de comparar probabilidades;
- control de correlación entre selecciones antes de formar combos.

Una alineación, lesión o árbitro nunca salta los filtros de precio ni de calidad.

## 9. Etapas de ejecución

### P0 — Inventario y cobertura
- Panel por liga y mercado para córners, amarillas, faltas, tiros, alineaciones, bajas y árbitro.
- Auditar nulos y cobertura; priorizar faltas y tarjetas donde exista fuente.
- No fabricar cobertura para ligas sin datos.

### P1 — Contexto en sombra
- Construir `datos/contexto_partido/{fixture_id}.json`.
- Mostrar dossier y disponibilidad, sin ajustar probabilidades.
- Valorar bajas por posición e importancia, no por conteo bruto.
- Guardar snapshot de contexto de cada pronóstico NÉBULA.

### P2 — Backtest por mercado
- Córners: ataque propio + defensa rival + localía.
- Amarillas: equipo, jugador relevante y árbitro con muestra.
- Faltas: estilos, duelos y tendencia arbitral.
- Tiros: posesión, tiros, bloqueos y xG disponible.
- Comparación pareada base vs base+contexto.

### P3 — Factores aprobados
- Habilitar solo factores que mejoren skill y calibración fuera de muestra.
- Factores negativos permanecen en diagnóstico.
- Pesos independientes por mercado; no transferir factores entre mercados.

### P4 — Decisión con cuotas
- Descontar margen, verificar línea exacta, casa, timestamp y EV.
- Formar combos solo con selecciones simples válidas y controlar correlación.

## 10. Exclusiones explícitas

- No usar cuotas como estadísticas técnicas.
- No tratar cuotas históricas como precios vigentes.
- No rebajar cuota mínima, EV, muestra, Brier, ECE ni frescura.
- No inventar árbitro, alineación o baja.
- No aplicar lesiones sin evidencia por posición y mercado.
- No mezclar tarjetas genéricas con amarillas si la fuente no distingue el tipo.
- No lanzar colectores ni solicitudes API en pruebas de esta fase.
- No cambiar producción, Telegram ni probabilidades base desde el dossier.

## Alcance de PR #117

La PR actual introduce el contrato local y auditable para las evidencias. Este documento fija el plan P0–P4 y la especificación de integración. No implementa aún adaptadores API, panel, modelo contextual, ajustes probabilísticos ni publicación de señales. Esas tareas deben llegar en PRs pequeñas, con pruebas y validación independiente.
