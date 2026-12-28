# Adaptador de proveedores de cuotas

Esta carpeta incorpora una capa aislada para seleccionar capturas de cuotas sin
modificar VORTEX, NÉBULA, Telegram ni sus historiales.

## Proveedores acordados

1. **Betano**: proveedor principal.
2. **1xBet**: respaldo cuando Betano no entregue una captura válida.

Para el mismo partido y mercado, se prefiere Betano aunque 1xBet ofrezca una
cuota superior. Si Betano falta, no está confirmada o tiene más de 15 minutos,
se permite utilizar 1xBet. No se aceptan otros proveedores.

## Integración con los colectores existentes

integrar_snapshots.py lee los formatos reales que ya guardan los colectores:

- datos/cuotas_betano.json (Betano, bookmaker ID 32).
- datos/cuotas_1xbet.json (1xBet, bookmaker ID 11).

Solo convierte cuotas con estado="confirmada", ID de casa esperado y sello
de captura verificable. La selección final descarta capturas vencidas y aplica
Betano antes que 1xBet para cada partido y mercado.

Ejecución desde la raíz del repositorio:

```bash
python sistema-cuotas/integrar_snapshots.py
```

El resultado se guarda en datos/cuotas_seleccionadas_sombra.json. También
se pueden indicar rutas distintas con --betano, --1xbet y --salida.

## Seguridad y límites

- No consulta API-Football ni consume solicitudes adicionales.
- No modifica los JSON de origen de Betano o 1xBet.
- No activa ni modifica workflows de producción.
- No cambia VORTEX, NÉBULA, Telegram, cron ni el selector de valor esperado.
- No inventa cuotas: si no hay capturas confirmadas y recientes, devuelve
  sin_cuotas_vigentes.
- No impone un límite de cuota máxima ni una cuota mínima en esta capa.

## Validaciones

- Cuota numérica, finita y mayor que 1.0.
- Fecha ISO-8601 con zona horaria.
- Captura no más de 60 segundos en el futuro.
- Antigüedad máxima predeterminada: 15 minutos.
- Agrupación por identificador de partido y mercado.

## Pruebas

Desde la raíz del repositorio:

```bash
python -m unittest discover -s sistema-cuotas/tests -v
```
