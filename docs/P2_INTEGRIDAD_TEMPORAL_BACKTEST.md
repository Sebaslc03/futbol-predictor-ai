# P2 — Integridad temporal del backtest estadístico

## Objetivo
Corregir el conjunto de entrenamiento histórico para que una estadística de un partido anterior solo se utilice si su timestamp real de captura (capturado_en) es estrictamente anterior al kickoff del partido que se evalúa.

## Regla temporal
- La fecha del partido por sí sola no demuestra cuándo la estadística estuvo disponible.
- Cada observación de entrenamiento debe tener capturado_en válido.
- Se excluyen timestamps ausentes, inválidos, iguales al kickoff o posteriores.
- Los partidos de una misma fecha continúan evaluándose antes de incorporar sus resultados al historial.
- Los resultados estadísticos del partido objetivo solo se usan como etiqueta, nunca como predictor de sí mismo.

## Alcance de esta corrección
- Solo modifica el backtest estadístico offline y sus pruebas.
- No modifica el motor de predicciones en producción, los filtros, las cuotas, Telegram, VORTEX oficial ni NÉBULA.
- No consulta API-Football ni ejecuta colectores/workflows de captura.
- No publica picks ni calcula ROI sin cuotas históricas verificadas.

## Interpretación
La aplicación del filtro puede reducir drásticamente el número de partidos evaluables. Esa reducción es deliberada: si el repositorio no conserva un timestamp prepartido demostrable, la observación no se considera disponible en ese momento histórico.

## Validación pendiente
La CI debe ejecutar las pruebas unitarias y el backtest debe regenerarse en un entorno controlado para medir la muestra resultante. Ningún factor contextual se aprueba por esta corrección.
