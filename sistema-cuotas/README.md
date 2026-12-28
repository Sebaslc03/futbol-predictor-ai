# Adaptador de proveedores de cuotas

Esta carpeta incorpora la primera capa aislada para seleccionar capturas de
cuotas sin modificar VORTEX, NÉBULA, Telegram ni sus historiales.

## Proveedores acordados

1. **Betano**: proveedor principal.
2. **1xBet**: respaldo cuando Betano no entregue una captura válida.

Para el mismo partido y mercado, se prefiere Betano aunque 1xBet ofrezca una
cuota superior. Si la captura de Betano falta, es inválida o tiene más de 15
minutos, se permite utilizar 1xBet. No se aceptan otros proveedores.

## Validaciones

- Cuota numérica, finita y mayor que 1.0.
- Fecha ISO-8601 con zona horaria.
- Captura no más de 60 segundos en el futuro.
- Antigüedad máxima predeterminada: 15 minutos.
- Se agrupa por identificador de partido y nombre de mercado.

## Alcance actual

`proveedores.py` solo ordena y valida capturas que otro proceso le entregue.
No consulta API-Football ni se conecta directamente a Betano o 1xBet. Tampoco
publica selecciones ni envía mensajes. La integración con el colector y con el
selector de valor esperado queda pendiente de pruebas de compatibilidad.

## Pruebas

Desde la raíz del repositorio:

```bash
python -m unittest discover -s sistema-cuotas/tests -v
```
