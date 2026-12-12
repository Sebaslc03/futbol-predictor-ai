#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evalúa y notifica por Telegram el resultado de cada pronóstico enviado."""
import html
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from seguimiento_predicciones import (
    construir_resultados,
    construir_estados_partidos,
    evaluar,
    estado_terminal_sin_resultado,
)

ROOT = Path(__file__).resolve().parent
ARCHIVO_ORIGEN = ROOT / "datos" / "predicciones_telegram_enviadas.json"
ARCHIVO_ESTADO = ROOT / "datos" / "resultados_telegram_estado.json"


def cargar_origen():
    if not ARCHIVO_ORIGEN.exists():
        return {"predicciones": []}
    datos = json.loads(ARCHIVO_ORIGEN.read_text(encoding="utf-8"))
    if not isinstance(datos, dict) or not isinstance(datos.get("predicciones"), list):
        raise RuntimeError("El archivo de alertas Telegram tiene una estructura inválida.")
    return datos


def cargar():
    if not ARCHIVO_ESTADO.exists():
        return {"predicciones": []}
    datos = json.loads(ARCHIVO_ESTADO.read_text(encoding="utf-8"))
    if not isinstance(datos, dict) or not isinstance(datos.get("predicciones"), list):
        raise RuntimeError("El archivo de resultados Telegram tiene una estructura inválida.")
    return datos


def enviar(token, chat_id, mensaje):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    cuerpo = urlencode({
        "chat_id": chat_id,
        "text": mensaje,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    solicitud = Request(url, data=cuerpo, headers={
        "Content-Type": "application/x-www-form-urlencoded"
    }, method="POST")
    with urlopen(solicitud, timeout=30) as respuesta:
        resultado = json.loads(respuesta.read().decode("utf-8"))
    if not resultado.get("ok"):
        raise RuntimeError(f"Telegram no confirmó el resultado: {resultado}")
    return resultado


def mensaje_resultado(registro, resultado, estado):
    local = html.escape(str(registro.get("local") or "Local"))
    visitante = html.escape(str(registro.get("visitante") or "Visitante"))
    liga = html.escape(str(registro.get("liga") or "Liga no especificada"))
    mercado = html.escape(str(registro.get("mercado") or "Mercado"))
    prob = float(registro.get("probabilidad") or 0)
    cuota = registro.get("cuota_betano")
    cuota_txt = f"{float(cuota):.2f}" if cuota is not None else "No registrada"
    if resultado:
        marcador = (
            f"{int(resultado['goles_local'])} - "
            f"{int(resultado['goles_visitante'])}"
        )
    else:
        marcador = "Sin marcador oficial disponible"
    etiquetas = {
        "GANADA": "🟢 GANADA",
        "PERDIDA": "🔴 PERDIDA",
        "ANULADA": "⚪ ANULADA",
        "APLAZADA": "🟡 APLAZADA",
        "CANCELADA": "⚪ CANCELADA",
        "ABANDONADA": "🟠 ABANDONADA",
    }
    estado_txt = etiquetas.get(estado, estado)
    return (
        f"📣 <b>VORTEX AI | RESULTADO FINAL</b>\n\n"
        f"⚽ <b>{local} vs {visitante}</b>\n"
        f"🏆 {liga}\n"
        f"📍 <b>Marcador:</b> {marcador}\n"
        f"🎯 <b>Mercado:</b> {mercado}\n"
        f"💹 <b>Cuota Betano enviada:</b> {cuota_txt}\n"
        f"📊 <b>Probabilidad estimada:</b> {prob:.1f}%\n\n"
        f"<b>Resultado de la predicción: {estado_txt}</b>\n"
        "ℹ️ Evaluación basada en el resultado/estadística final disponible de API-Football."
    )


def guardar(datos):
    datos["actualizado_en"] = datetime.now(timezone.utc).isoformat()
    temporal = ARCHIVO_ESTADO.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_ESTADO)


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en GitHub Secrets.")

    origen = cargar_origen()
    datos = cargar()
    resultados = construir_resultados()
    estados_partidos = construir_estados_partidos()
    evaluadas = 0
    pendientes = 0

    estados_guardados = {
        str(r.get("id")): r
        for r in datos["predicciones"]
        if isinstance(r, dict) and r.get("id") is not None
    }
    for original in origen["predicciones"]:
        if not isinstance(original, dict):
            continue
        clave = str(original.get("id") or "")
        if not clave:
            continue
        registro = estados_guardados.get(clave)
        if registro is None:
            registro = dict(original)
            # Migración sin duplicados: respetar notificaciones que el sistema
            # anterior ya confirmó en el archivo de origen.
            registro["notificada"] = bool(original.get("notificada"))
            datos["predicciones"].append(registro)
            estados_guardados[clave] = registro
        if registro.get("notificada"):
            continue
        # cerrar() sincroniza primero el estado oficial desde la auditoría.
        # Por eso también debemos procesar GANADA/PERDIDA ya sincronizadas,
        # aunque todavía no se haya enviado su mensaje a Telegram.
        estados_procesables = {
            "PENDIENTE", "PENDIENTE_ESTADISTICA",
            "GANADA", "PERDIDA", "CANCELADA", "ABANDONADA",
        }
        estado_guardado = str(registro.get("estado") or "").upper()
        if estado_guardado not in estados_procesables:
            continue

        fid = str(registro.get("fixture_id"))
        resultado = resultados.get(fid)
        estado_final = None

        if resultado:
            acierto = evaluar(registro.get("mercado"), resultado)
            if acierto is None:
                # No convertir falta de estadísticas en una derrota.
                registro["estado"] = "PENDIENTE_ESTADISTICA"
                registro["detalle_estado"] = "Partido finalizado, pero falta la estadística necesaria para evaluar este mercado."
                pendientes += 1
                continue
            estado_final = "GANADA" if acierto else "PERDIDA"
        else:
            codigo = estados_partidos.get(fid, {}).get("estado")
            terminal = estado_terminal_sin_resultado(codigo)
            if terminal == "Cancelada":
                estado_final = "CANCELADA"
            elif terminal == "Abandonada":
                estado_final = "ABANDONADA"
            elif terminal == "Sin datos para evaluar":
                registro["estado"] = "PENDIENTE_ESTADISTICA"
                registro["detalle_estado"] = "El proveedor marca el partido como finalizado, pero no hay datos suficientes."
                pendientes += 1
                continue
            elif estado_guardado in ("GANADA", "PERDIDA", "CANCELADA", "ABANDONADA"):
                # Respaldo para estados terminales ya sincronizados desde la
                # auditoría cuando el resultado no está en el índice local.
                estado_final = estado_guardado
            else:
                pendientes += 1
                continue

        texto = mensaje_resultado(registro, resultado, estado_final)
        enviar(token, chat_id, texto)
        registro["estado"] = estado_final
        registro["notificada"] = True
        registro["notificada_en"] = datetime.now(timezone.utc).isoformat()
        if resultado:
            registro["marcador_final"] = {
                "local": resultado["goles_local"],
                "visitante": resultado["goles_visitante"],
            }
            registro["estadisticas_finales"] = resultado.get("estadisticas", {})
        else:
            registro["estado_fuente"] = estados_partidos.get(fid, {}).get("estado")
        evaluadas += 1
        # Persistir cada notificación confirmada para evitar duplicados si falla una posterior.
        guardar(datos)
        print(f"Resultado enviado: {registro.get('local')} vs {registro.get('visitante')} | {estado_final}")

    guardar(datos)
    print(f"Seguimiento Telegram: {evaluadas} resultados notificados; {pendientes} siguen pendientes.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"ERROR resultados Telegram: {error}", file=sys.stderr)
        sys.exit(1)
