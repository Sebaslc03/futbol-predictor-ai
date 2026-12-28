# P1 — Dossier automático en sombra (solo lectura)

## Alcance
Este paso añade un adaptador local que transforma dos fuentes ya existentes
(`datos/historico_resultados.json` y `datos/datos_jugadores.json`) al contrato
v1 de `centro_inteligencia_partido.py`.

## Controles temporales
- Requiere fecha de inicio ISO-8601 y `capturado_en` real del fixture; no inventa la hora de captura al generar el dossier.
- Solo incorpora partidos finalizados cuya fecha y captura sean anteriores
  al inicio del encuentro objetivo.
- Excluye alineaciones/bajas capturadas después del inicio para evitar fuga
  temporal.
- El rendimiento individual postpartido no se reutiliza como contexto prepartido.
- Rechaza como evidencia de equipos un fixture sin IDs, nombres o timestamp de captura prepartido.
- Tolera bloques de alineaciones/bajas ausentes o mal formados sin interrumpir el dossier.
- No convierte ausencias en cero y no calcula probabilidades.

## Separación de fuentes
- Historial técnico: únicamente el archivo local de resultados.
- Jugadores/alineaciones/bajas: únicamente el archivo local de jugadores.
- Cuotas: quedan `no_consultado`; se requiere un adaptador independiente que
  conserve proveedor y timestamp (Betano principal, 1xBet respaldo).
- Árbitro: queda `no_consultado` hasta validar su fuente y cobertura.

## Seguridad operativa
- Sin HTTP, API-Football, Telegram, workflows ni escritura de archivos.
- Sin cambios a motor, filtros, probabilidades, cuotas o NÉBULA.
- La salida lleva `modo=sombra_solo_lectura` y decisión automática deshabilitada.
- La función recibe datos ya cargados; no contiene un CLI ni se conecta a
  producción. Su ejecución debe hacerse en pruebas controladas.

## Pruebas
`python -m unittest discover -s tests -p 'test_construir_dossiers_sombra.py' -v`

## Limitaciones conocidas
Los bloques de mercado conservan las observaciones históricas disponibles;
no son promedios, features validadas ni estimaciones predictivas. La
normalización de claves de estadísticas y la integración de fixtures reales
requieren una siguiente etapa con muestras verificadas por esquema.
