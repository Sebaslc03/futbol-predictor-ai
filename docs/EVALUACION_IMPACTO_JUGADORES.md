# Evaluación experimental del impacto de jugadores

## Propósito y límites

Este módulo compara, por mercado, probabilidades base frente a probabilidades experimentales que ya hayan sido calculadas en modo walk-forward. No calcula el impacto de un jugador, no consulta API-Football, no modifica el motor en vivo y nunca activa un ajuste automáticamente.

El histórico walk-forward actual contiene 2.134 partidos, pero no comparte fixture IDs con las 25 capturas actuales de contexto de jugadores. Por tanto, hoy no existe una muestra histórica pareada que permita afirmar que las ausencias o alineaciones mejoran las predicciones. No se debe fabricar esa relación.

## Captura automática incorporada\n\nEl motor registra ahora, al generar cada predicción de un fixture futuro, una captura inmutable en `datos/backtest_contexto_jugadores.json`. Se guarda el contexto local disponible, las probabilidades base y el corte temporal máximo del histórico usado antes del kickoff. Cada fixture se captura una sola vez; las ejecuciones posteriores no sustituyen la primera captura. Las probabilidades experimentales y los resultados permanecen vacíos: no se inventan ni se rellenan hasta que exista un modelo experimental independiente y el partido haya finalizado. Esta captura usa exclusivamente archivos locales y no consume API-Football.\n\n## Captura futura necesaria

La fuente opcional `datos/backtest_contexto_jugadores.json` debe contener:

```json
{
  "version": 1,
  "metodo": "walk-forward contexto jugadores",
  "registros": [
    {
      "fixture_id": "ID_UNICO",
      "fecha": "2026-12-20T18:00:00-05:00",
      "contexto_capturado_en": "2026-12-20T15:00:00-05:00",
      "modelo_generado_en": "2026-12-20T15:05:00-05:00",
      "modelo_entrenado_hasta": "2026-12-19T23:59:59-05:00",
      "snapshot_contexto": {
        "bajas": [],
        "alineaciones": {},
        "estadisticas_jugadores": {}
      },
      "probabilidades_base": {
        "Más de 2.5 goles": 61.2
      },
      "probabilidades_experimentales": {
        "Más de 2.5 goles": 62.1
      },
      "resultados": {
        "Más de 2.5 goles": true
      }
    }
  ]
}
```

Las marcas de tiempo de captura, generación y entrenamiento deben ser estrictamente anteriores al kickoff. El resultado se incorpora solo después de finalizar el partido. Los campos de probabilidades deben representar el mismo mercado y fixture.

## Criterios de evaluación

- Deduplicación por fixture y mercado.
- Solo resultados booleanos cerrados y probabilidades finitas entre 0 y 100.
- Separación cronológica: 80% entrenamiento y 20% prueba reservada.
- Mínimo 100 observaciones de entrenamiento y 50 de prueba por mercado.
- Mejora relativa de Brier de al menos 2% en la prueba temporal.
- Se reportan también Log Loss base y experimental.
- Aunque un mercado supere los controles, queda en estado de revisión; no se conecta al motor en vivo.

## Ejecución manual local

Cuando exista una fuente con snapshots pareados, ejecutar:

```bash
python backtest_impacto_jugadores.py
```

La salida independiente es `datos/backtest_impacto_jugadores_resultado.json`. Si la fuente no existe, el programa se detiene sin modificar datos.

## Separación de sistemas

Este trabajo no modifica predicciones, cuotas, tarjetas, combos, Telegram, auditoría, histórico de resultados ni calibración general. Tampoco consume solicitudes API.
