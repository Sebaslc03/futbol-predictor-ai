# Auditoría complementaria de cobertura estadística

## Alcance de esta propuesta

Este módulo es deliberadamente de **solo lectura**. Analiza `datos/historico_resultados.json` y genera `datos/auditoria_cobertura_estadisticas.json`. No consulta API-Football, no modifica el histórico, no cambia el motor de predicciones y no envía mensajes.

## Qué mide

- Cobertura por mercado: local, visitante y ambos lados.
- Cobertura por competición y mercado.
- Muestras y promedio descriptivo por equipo separado en rol local/visitante.
- Deduplicación defensiva por `fixture_id`, conservando la captura más reciente.

Los valores cero son observaciones válidas. Los valores ausentes no se convierten en cero. Los promedios son descriptivos, no pronósticos.

## Relación con el recolector existente

`recolector_historico.py` ya recoge córners, tarjetas, tiros, faltas y campos avanzados, conserva valores anteriores y aplica reintentos progresivos. Por eso esta propuesta no crea un segundo recolector ni duplica el planificador de consultas.

## Validación pendiente

- Ejecutar `python -m unittest tests/test_auditoria_cobertura_estadisticas.py` en CI.
- Comparar conteos con `diagnostico_estadisticas.py` usando el mismo histórico.
- Revisar el JSON generado antes de decidir si se conecta al workflow de diagnóstico.

## Fuera de alcance

No se activa ninguna consulta API, no se modifica `actualizar-partidos.yml`, no se altera el límite de 150 consultas, no se cambian filtros ni criterios del motor y no se integra a `main` automáticamente.
