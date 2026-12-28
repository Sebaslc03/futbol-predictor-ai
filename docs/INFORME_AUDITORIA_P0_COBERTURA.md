# Informe P0 — auditoría inicial de cobertura

**Fecha de auditoría:** 2026-12-28  
**Alcance:** lectura de archivos existentes en `main`; sin llamadas a API-Football, sin ejecutar colectores y sin modificar datos de producción.  
**Propósito:** reproducir las cifras de cobertura compartidas para VORTEX antes de diseñar el panel por liga y mercado.

## 1. Fuentes examinadas

| Archivo | SHA del blob en `main` | Actualización declarada |
|---|---|---|
| `datos/historico_resultados.json` | `d812d055a9bc40ab319a7b7b7459b8e7dd0e5404` | 2026-12-28 03:11:25 -05:00 |
| `datos/datos_jugadores.json` | `c4ebc4b1089187b71cb4da9342c283dd114a3f8b` | 2026-12-28 09:46:33 -05:00 |
| `datos/estadisticas_jugadores_temporada.json` | `888acfe0853da096c64bdd7c7972895406ed09c5` | 2026-12-28 09:01:24 -05:00 |

Los SHA identifican exactamente las versiones leídas durante esta auditoría. Los datos de `main` no se modificaron.

## 2. Histórico de partidos y estadísticas de equipo

| Indicador | Resultado reproducido |
|---|---:|
| Registros declarados | 21.364 |
| Registros realmente presentes | 21.364 |
| Registros con objeto `estadisticas` | 4.721 (22,10%) |
| Registros sin bloque estadístico | 16.643 (77,90%) |

Las cifras de observaciones de equipo coinciden exactamente con la línea base compartida:

| Mercado/variable | Observaciones local + visitante | Partidos con ambos lados |
|---|---:|---:|
| Córners | 9.286 | 4.643 |
| Amarillas | 9.278 | 4.639 |
| Faltas | 8.286 | 4.143 |
| Tiros totales | 9.258 | 4.629 |
| Tiros a puerta | 9.288 | 4.644 |
| Rojas | 4.536 | 2.268 |

**Mapeo de campos:** tiros a puerta se almacena como `tiros_arco`; las demás variables aparecen como `corners`, `amarillas`, `faltas`, `tiros_totales` y `rojas`, bajo `estadisticas.local` y `estadisticas.visitante`.

### Lectura importante

- Las observaciones por mercado se reprodujeron sin contar valores ausentes como cero.
- La cobertura de faltas es inferior a la de córners, amarillas y tiros: 4.143 partidos con ambos lados frente a 4.643 para córners.
- Las rojas tienen menor cobertura: 2.268 partidos con ambos lados.
- Tener un objeto `estadisticas` no garantiza que todas las variables estén presentes. La disponibilidad debe medirse por campo y por lado.
- La cobertura global sigue siendo limitada: el bloque estadístico existe en el 22,10% de los 21.364 registros.

## 3. Contexto de jugadores

En `datos/datos_jugadores.json` se reprodujo:

| Indicador | Línea base compartida | Conteo actual |
|---|---:|---:|
| Fixtures registrados | 1.617 | 1.617 |
| Alineaciones disponibles | 92 | 93 |
| Bajas disponibles | 104 | 104 |
| Rendimiento individual disponible | 90 | 90 |

La diferencia de alineaciones es de **+1** frente a la cifra compartida. Se considera un conteo dinámico del archivo, no un error por sí solo.

Estados de los registros de fixture:
- Alineaciones: 93 disponibles, 117 consultadas sin datos y 1.407 sin registro de ese bloque.
- Bajas: 104 disponibles, 1.422 consultadas sin datos y 91 sin registro de ese bloque.
- Rendimiento individual: 90 disponibles, 195 sin datos y 1.332 sin registro de ese bloque.

**Interpretación:** “sin datos” y “sin registro/no consultado” son estados distintos. No deben fusionarse ni convertirse en ceros.

### Cifras todavía no reproducidas

El archivo `datos/estadisticas_jugadores_temporada.json` sí permite reproducir el desglose actual. Se encontraron **351 competiciones/equipos-temporada**, con 230 en estado `completo`, 116 en `sin_datos_reintentable` y 5 en `pendiente`. El archivo contiene **7.146 filas de jugadores** en total, distribuidas en 235 registros de competición con jugadores. Frente a la línea base compartida (346 / 230 / 114 / 2 y ~7.086 filas), el estado actual presenta +5 registros, +2 reintentables, +3 pendientes y +60 filas. Estos son conteos del archivo actual; no implican que todas las filas tengan estadísticas completas o minutos jugados.

## 4. Conclusiones P0

1. **Confirmado:** 21.364 registros históricos.
2. **Confirmado:** 4.721 registros con objeto estadístico.
3. **Confirmadas exactamente:** las seis cantidades de observaciones compartidas.
4. **Confirmado con diferencia:** 93 alineaciones disponibles, frente a 92 en la línea base.
5. **Confirmado:** 104 bajas y 90 registros de rendimiento individual disponibles.
6. **Confirmado con diferencias frente a la línea base:** 351 registros de competición/equipo-temporada, 230 completos, 116 reintentables, 5 pendientes y 7.146 filas de jugadores.
7. **Pendiente:** panel exhaustivo por liga y mercado; esta primera pasada establece la auditoría global y orienta la siguiente consulta.

## 5. Siguiente trabajo seguro

- Construir el inventario por liga y mercado usando los archivos ya almacenados.
- Distinguir filas de jugadores capturadas de jugadores con minutos/estadísticas útiles para cada variable.
- Medir por separado registros, observaciones local/visitante, faltantes, estados y fechas.
- Mantener P1 en sombra: ningún ajuste probabilístico, publicación o cambio en Telegram.
- No ejecutar API-Football ni workflows de recolección sin autorización explícita.

**Estado de decisión:** P0 global parcialmente reproducido. No habilita señales nuevas ni cambios en filtros, probabilidades, VORTEX o NÉBULA.
