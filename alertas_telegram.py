#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Envía por Telegram oportunidades prepartido ya calculadas por VORTEX AI.

No consulta proveedores deportivos. Lee datos/predicciones.json y mantiene
un registro idempotente para no repetir alertas en ejecuciones posteriores.
"""
import hashlib
import html
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
ARCHIVO_PRED = ROOT / "datos" / "predicciones.json"
ARCHIVO_ESTADO = ROOT / "datos" / "alertas_telegram_enviadas.json"
UMBRAL_PROBABILIDAD = float(os.getenv("VORTEX_ALERTA_MIN_PROBABILIDAD", "75"))
MAX_EDAD_HORAS = float(os.getenv("VORTEX_ALERTA_MAX_EDAD_HORAS", "36"))
MAX_ALERTAS_POR_EJECUCION = int(os.getenv("VORTEX_ALERTA_MAX_POR_EJECUCION", "10"))
CONFIANZAS_VALIDAS = {"media", "alta", "muy alta", "media-alta"}


def leer_json(ruta, defecto):
    if not ruta.exists():
        return defecto
    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def fecha_iso(valor):
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def clave_oportunidad(item):
    base = "|".join(str(item.get(k, "")) for k in (
        "fixture_id", "fecha", "local", "visitante", "mercado"
    ))
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def seleccionar_oportunidades(datos, ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    generado = fecha_iso(datos.get("generado_en"))
    if generado is None:
        raise ValueError("predicciones.json no contiene generado_en válido.")
    edad_horas = (ahora - generado).total_seconds() / 3600
    if edad_horas < -1 or edad_horas > MAX_EDAD_HORAS:
        print(f"Datos de predicción vencidos o con fecha futura ({edad_horas:.1f} h); no se envían alertas.")
        return []

    oportunidades = datos.get("oportunidades", [])
    if not isinstance(oportunidades, list):
        raise ValueError("El campo oportunidades no es una lista.")

    salida = []
    for item in oportunidades:
        if not isinstance(item, dict):
            continue
        try:
            prob = float(item.get("probabilidad"))
        except (TypeError, ValueError):
            continue
        if prob < UMBRAL_PROBABILIDAD:
            continue
        confianza = str(item.get("confianza_modelo", item.get("confianza", ""))).strip().lower()
        if confianza not in CONFIANZAS_VALIDAS:
            continue
        inicio = fecha_iso(item.get("fecha"))
        # Esta primera versión avisa solo antes del inicio. No presenta
        # predicciones prepartido como análisis actualizado en directo.
        if inicio is None or inicio <= ahora:
            continue
        if not item.get("fixture_id") or not item.get("mercado"):
            continue
        salida.append(item)

    salida.sort(key=lambda x: (
        -float(x.get("probabilidad", 0)),
        fecha_iso(x.get("fecha")) or datetime.max.replace(tzinfo=timezone.utc)
    ))
    return salida[:MAX_ALERTAS_POR_EJECUCION]


def construir_mensaje(item):
    local = html.escape(str(item.get("local", "Local")))
    visitante = html.escape(str(item.get("visitante", "Visitante")))
    liga = html.escape(str(item.get("liga", "Liga no especificada")))
    mercado = html.escape(str(item.get("mercado", "Mercado")))
    fecha = fecha_iso(item.get("fecha"))
    fecha_txt = fecha.astimezone().strftime("%d/%m/%Y %H:%M UTC") if fecha else "No disponible"
    prob = float(item.get("probabilidad", 0))
    confianza = html.escape(str(item.get("confianza_modelo", item.get("confianza", "No especificada"))))
    cuota = item.get("cuota_betano")
    if isinstance(cuota, (int, float)) and cuota > 1:
        cuota_txt = f"{cuota:.2f}"
    else:
        cuota_txt = "Pendiente de confirmar en Betano"
    estado = html.escape(str(item.get("estado", ""))
                         or "Oportunidad calculada por VORTEX AI")
    return (
        "⚡ <b>VORTEX AI | OPORTUNIDAD DETECTADA</b>\n\n"
        f"⚽ <b>{local} vs {visitante}</b>\n"
        f"🏆 {liga}\n"
        f"🎯 <b>Mercado:</b> {mercado}\n"
        f"📊 <b>Probabilidad estimada:</b> {prob:.1f}%\n"
        f"🧠 <b>Confianza del modelo:</b> {confianza}\n"
        f"💹 <b>Cuota Betano:</b> {cuota_txt}\n"
        f"🕒 <b>Inicio:</b> {fecha_txt}\n\n"
        f"ℹ️ {estado}\n"
        "⚠️ Estimación estadística, no garantía de acierto. Verifica que el mercado "
        "y la cuota sigan disponibles antes de decidir."
    )


def enviar_telegram(token, chat_id, mensaje):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    cuerpo = urlencode({
        "chat_id": chat_id,
        "text": mensaje,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true"
    }).encode("utf-8")
    solicitud = Request(url, data=cuerpo, headers={
        "Content-Type": "application/x-www-form-urlencoded"
    }, method="POST")
    try:
        with urlopen(solicitud, timeout=25) as respuesta:
            resultado = json.loads(respuesta.read().decode("utf-8"))
    except HTTPError as exc:
        detalle = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram respondió HTTP {exc.code}: {detalle[:500]}") from exc
    except URLError as exc:
        raise RuntimeError(f"No se pudo conectar con Telegram: {exc}") from exc
    if not resultado.get("ok"):
        raise RuntimeError(f"Telegram no confirmó el envío: {resultado}")
    return True


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram no configurado. Añade TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en GitHub Secrets.")
        return 0
    # Una ejecución manual de Actions envía un diagnóstico real de Telegram.
    # Las ejecuciones programadas siguen enviando únicamente oportunidades válidas.
    if os.getenv("VORTEX_TELEGRAM_TEST", "0").strip() == "1":
        prueba = (
            "✅ <b>VORTEX AI | CONEXIÓN TELEGRAM CONFIRMADA</b>\\n\\n"
            "El bot pudo enviar este mensaje y GitHub recibió confirmación de Telegram.\\n"
            "🔔 Las alertas automáticas están configuradas para revisar oportunidades cada 15 minutos.\\n\\n"
            "Este es un mensaje técnico de prueba; no representa una apuesta ni una predicción."
        )
        enviar_telegram(token, chat_id, prueba)
        print("Telegram confirmó el envío del mensaje de prueba.")
        return 0
    if not ARCHIVO_PRED.exists():
        raise RuntimeError("No existe datos/predicciones.json.")
    datos = leer_json(ARCHIVO_PRED, {})
    estado = leer_json(ARCHIVO_ESTADO, {"enviadas": []})
    enviadas = set(estado.get("enviadas", []))
    candidatas = seleccionar_oportunidades(datos)
    nuevas = [x for x in candidatas if clave_oportunidad(x) not in enviadas]
    if not nuevas:
        print("No hay nuevas oportunidades que cumplan los filtros.")
        return 0

    total = 0
    for item in nuevas:
        enviar_telegram(token, chat_id, construir_mensaje(item))
        enviadas.add(clave_oportunidad(item))
        total += 1
        print(f"Alerta enviada: {item.get('local')} vs {item.get('visitante')} | {item.get('mercado')}")

    # Limitar el historial para que el archivo no crezca indefinidamente.
    estado["enviadas"] = list(enviadas)[-5000:]
    estado["actualizado_en"] = datetime.now(timezone.utc).isoformat()
    ARCHIVO_ESTADO.parent.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO_ESTADO.with_suffix(".tmp")
    temporal.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_ESTADO)
    print(f"Total de alertas nuevas enviadas: {total}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"ERROR alertas Telegram: {error}", file=sys.stderr)
        sys.exit(1)
