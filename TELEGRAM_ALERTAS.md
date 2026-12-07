# Alertas de VORTEX AI por Telegram

## Qué hace
El workflow consulta cada 15 minutos el archivo ya generado \`datos/predicciones.json\`. No llama a API-Football ni consume cuota de ese proveedor.

Envía oportunidades prepartido que cumplan:
- Probabilidad estimada mínima del 75 %.
- Confianza del modelo Media, Alta o Muy alta.
- Fecha de inicio futura.
- Datos de predicción recientes (máximo 36 horas).
- Mercado e identificador de partido presentes.

Cada oportunidad se envía una sola vez. El registro queda en \`datos/alertas_telegram_enviadas.json\`.

Esta primera versión no envía alertas en directo: no reutiliza predicciones prepartido como si fueran cálculos en vivo. Tampoco garantiza que una apuesta sea ganadora ni que Betano mantenga una cuota.

## Configuración inicial

1. En Telegram, busca el bot oficial **@BotFather**.
2. Envía \`/newbot\`, sigue los pasos y guarda el token que te entregue. No lo publiques ni lo compartas en el chat.
3. Abre el chat de tu nuevo bot y pulsa **Iniciar** o envíale \`/start\`.
4. Obtén tu identificador de chat privado de forma segura. Puedes consultarlo con un bot de utilidad de IDs de Telegram o mediante la API de Telegram usando tu token; no publiques la respuesta.
5. En GitHub abre el repositorio **Settings → Secrets and variables → Actions → New repository secret**.
6. Crea estos dos secretos:
   - \`TELEGRAM_BOT_TOKEN\`: token entregado por BotFather.
   - \`TELEGRAM_CHAT_ID\`: identificador del chat donde recibirás los mensajes.
7. En **Actions**, habilita los workflows si GitHub lo solicita. Ejecuta una vez **Alertas VORTEX AI por Telegram** para probar la conexión cuando ya estén guardados los secretos.

## Ajustes
El workflow usa 75 % como umbral, 36 horas como antigüedad máxima del archivo y un máximo de 10 alertas nuevas por ejecución. Se pueden ajustar en las variables del workflow.

Si no hay oportunidades nuevas o los datos están vencidos, no envía mensajes. Si los secretos no están configurados, termina sin error y explica qué falta en el log.
