# Centro de Inteligencia por Partido — contrato v1

## Objetivo

Definir una ficha común y auditable para VORTEX y, en una fase posterior,
NÉBULA. La ficha reúne evidencias sin convertir la mera disponibilidad de un
dato en una señal predictiva.

## Alcance de esta primera entrega

- Contrato normalizado para diez áreas: equipos, jugadores, alineaciones,
  bajas, córners, tarjetas, faltas, árbitro, tiros y cuotas.
- Cada evidencia conserva estado, fuente y fecha de captura.
- Evidencias vencidas, inválidas o no consultadas no se exponen como datos
  utilizables.
- El módulo es local y puro: no hace solicitudes HTTP, no usa API-Football,
  no ejecuta workflows, no escribe archivos y no modifica probabilidades,
  filtros, Telegram ni los motores existentes.
- La ficha marca explícitamente que no está habilitada para decisión automática.

## Contrato de entrada

Cada sección puede recibir:

```python
{
    "estado": "disponible",
    "fuente": "API-Football",
    "capturado_en": "2026-12-28T14:50:00Z",
    "max_edad_minutos": 30,
    "dato": {"...": "..."}
}
```

Estados permitidos: `disponible`, `sin_datos`, `no_consultado`,
`vencido`, `invalido`.

Una evidencia disponible exige fuente, fecha ISO-8601 y dato no nulo.
Si incluye `max_edad_minutos`, la evidencia que exceda ese límite pasa a
`vencido`. Fechas futuras o metadatos incompletos pasan a `invalido`.
Los datos no disponibles se conservan como estado/motivo, pero su payload se
oculta para evitar que otro consumidor los interprete como observaciones reales.

## Próxima integración (no incluida en esta PR)

1. Adaptadores de solo lectura para `datos/datos_jugadores.json`,
   `datos/estadisticas_jugadores_temporada.json`, estadísticas de equipos,
   árbitros y snapshots de cuotas.
2. Resolver fixture/temporada/equipo/jugador con identificadores, nunca solo
   nombres.
3. Crear capturas prepartido inmutables y enlazarlas a los resultados finales.
4. Entrenar y evaluar por mercado con validación temporal y comparación
   pareada: modelo base frente a modelo + contexto.
5. Activar variables solo si mejoran métricas fuera de muestra y mantienen
   los controles existentes.
6. Consumir el contrato desde VORTEX primero; replicar después en NÉBULA con
   su propio modelo y evaluación.

## Pruebas

Ejecutar:

```bash
python -m unittest tests.test_centro_inteligencia_partido -v
```

No se deben añadir consultas API ni ejecutar colectores para probar este módulo.
