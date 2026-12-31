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
    resultado_corresponde_a_pronostico,
)

ROOT = Path(__file__).resolve().parent
ARCHIVO_ORIGEN = ROOT / "datos" / "predicciones_telegram_enviadas.json"
ARCHIVO_ESTADO = ROOT / "datos" / "resultados_telegram_estado.json"
ARCHIVO_ENVIOS = ROOT / "datos" / "alertas_telegram_enviadas.json"


def cargar_origen():
    if not ARCHIVO_ORIGEN.exists():
        return {"predicciones": []}
    datos = json.loads(ARCHIVO_ORIGEN.read_text(encoding="utf-8"))
    if not isinstance(datos, dict) or not isinstance(datos.get("predicciones"), list):
        raise RuntimeError("El archivo de alertas Telegram tiene una estructura inválida.")
    return datos


def cargar_envios_confirmados():
    if not ARCHIVO_ENVIOS.exists():
        return {"historial_envios": []}
    datos = json.loads(ARCHIVO_ENVIOS.read_text(encoding="utf-8"))
    if not isinstance(datos, dict) or not isinstance(datos.get("historial_envios"), list):
        raise RuntimeError("El registro de envíos Telegram tiene una estructura inválida.")
    return datos


def combo_tiene_envio_confirmado(selecciones, historial_envios):
    """Exige tres patas del mismo combo y un único mensaje Telegram confirmado."""
    selecciones = list(selecciones)
    if len(selecciones) != 3:
        return False
    combo_ids = {str(x.get("combo_id") or "") for x in selecciones}
    message_ids = {str(x.get("telegram_message_id") or "") for x in selecciones}
    chat_ids = {str(x.get("telegram_chat_id") or "") for x in selecciones}
    if len(combo_ids) != 1 or "" in combo_ids:
        return False
    if len(message_ids) != 1 or "" in message_ids or len(chat_ids) != 1 or "" in chat_ids:
        return False
    if not all(x.get("telegram_send_confirmed") is True for x in selecciones):
        return False
    combo_id = next(iter(combo_ids))
    message_id = next(iter(message_ids))
    chat_id = next(iter(chat_ids))
    ledger = [
        x for x in historial_envios
        if isinstance(x, dict) and str(x.get("combo_id") or "") == combo_id
        and x.get("telegram_send_confirmed") is True
        and str(x.get("telegram_message_id") or "") == message_id
        and str(x.get("telegram_chat_id") or "") == chat_id
    ]
    return len(ledger) == 3 and len({str(x.get("id") or "") for x in ledger}) == 3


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


def etiqueta_casa_cuota(registro):
    casa = str(
        registro.get("cuota_casa")
        or ("1xBet" if registro.get("cuota_1xbet") is not None else "Casa no registrada")
    )
    return f"{casa} · histórica" if casa in {"Bet365", "Betano"} else casa


def mensaje_resultado(registro, resultado, estado):
    local = html.escape(str(registro.get("local") or "Local"))
    visitante = html.escape(str(registro.get("visitante") or "Visitante"))
    liga = html.escape(str(registro.get("liga") or "Liga no especificada"))
    mercado = html.escape(str(registro.get("mercado") or "Mercado"))
    prob = float(registro.get("probabilidad") or 0)
    cuota = registro.get("cuota", registro.get("cuota_1xbet", registro.get("cuota_betano")) )
    casa_cuota = html.escape(etiqueta_casa_cuota(registro))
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
        f"💹 <b>Cuota {casa_cuota} enviada:</b> {cuota_txt}\n"
        f"📊 <b>Probabilidad estimada:</b> {prob:.1f}%\n\n"
        f"<b>Resultado de la predicción: {estado_txt}</b>\n"
        "ℹ️ Evaluación basada en el resultado/estadística final disponible de API-Football."
    )



ESTADOS_TERMINALES = {"GANADA", "PERDIDA", "CANCELADA", "ABANDONADA", "ANULADA"}


def formatear_marcador(goles):
    """Muestra los goles sin decimales innecesarios (3.0 -> 3)."""
    if goles is None:
        return "?"
    try:
        numero = float(goles)
    except (TypeError, ValueError):
        return html.escape(str(goles))
    if numero.is_integer():
        return str(int(numero))
    return str(goles)


def etiqueta_estado(estado):
    return {
        "GANADA": "🟢 GANADA",
        "PERDIDA": "🔴 PERDIDA",
        "ANULADA": "⚪ ANULADA",
        "CANCELADA": "⚪ CANCELADA",
        "ABANDONADA": "🟠 ABANDONADA",
    }.get(str(estado or "").upper(), "🟡 PENDIENTE")


def combo_ya_notificado(selecciones):
    """Evita repetir un resultado ya confirmado en cualquier registro del combo."""
    selecciones = list(selecciones)
    if not selecciones:
        return False
    if any(
        x.get("combo_resultado_notificado") or x.get("combo_resultado_notificado_en")
        for x in selecciones
    ):
        return True
    # Compatibilidad con estados ya marcados por versiones anteriores.
    return all(x.get("notificada") and x.get("notificada_en") for x in selecciones)


def estado_global_combo(selecciones):
    estados = [str(x.get("estado") or "PENDIENTE").upper() for x in selecciones]
    if any(x == "PERDIDA" for x in estados):
        return "PERDIDO"
    if any(x in {"CANCELADA", "ABANDONADA", "ANULADA"} for x in estados):
        return "ANULADO"
    if estados and all(x == "GANADA" for x in estados):
        return "GANADO"
    return "PENDIENTE"


def mensaje_resultado_combo(selecciones):
    selecciones = list(selecciones)
    numero = next((x.get("combo_numero") for x in selecciones if x.get("combo_numero")), None)
    etiqueta_numero = f"COMBO #{int(numero):02d}" if numero is not None else "COMBO"
    estado_combo = estado_global_combo(selecciones)
    etiquetas_combo = {
        "GANADO": "🟢 <b>COMBO GANADO</b>",
        "PERDIDO": "🔴 <b>COMBO PERDIDO</b>",
        "ANULADO": "⚪ <b>COMBO ANULADO</b>",
        "PENDIENTE": "🟡 <b>COMBO PENDIENTE</b>",
    }
    cuota = next((x.get("combo_cuota_total") for x in selecciones
                  if x.get("combo_cuota_total") is not None), None)
    cuota_txt = f"{float(cuota):.2f}" if cuota is not None else "No registrada"
    partes = [
        "📣 <b>VORTEX AI | RESULTADO DEL COMBO</b>",
        f"🧾 <b>{etiqueta_numero}</b>",
        f"🎯 Selecciones: {len(selecciones)} | Cuota combinada referencial: <b>{cuota_txt}</b>",
        "",
    ]
    for i, registro in enumerate(selecciones, 1):
        local = html.escape(str(registro.get("local") or "Local"))
        visitante = html.escape(str(registro.get("visitante") or "Visitante"))
        liga = html.escape(str(registro.get("liga") or "Liga no especificada"))
        mercado = html.escape(str(registro.get("mercado") or "Mercado"))
        cuota_leg = registro.get("cuota", registro.get("cuota_1xbet", registro.get("cuota_betano")))
        casa_leg = html.escape(etiqueta_casa_cuota(registro))
        cuota_leg_txt = f"{float(cuota_leg):.2f}" if cuota_leg is not None else "N/D"
        marcador = registro.get("marcador_final")
        if isinstance(marcador, dict) and marcador.get("local") is not None:
            goles_local = formatear_marcador(marcador.get("local"))
            goles_visitante = formatear_marcador(marcador.get("visitante"))
            marcador_txt = f"{goles_local}-{goles_visitante}"
        else:
            marcador_txt = "Sin marcador oficial"
        partes.extend([
            f"<b>{i}. {local} vs {visitante}</b>",
            f"🏆 {liga} | ⚽ {marcador_txt}",
            f"🎯 {mercado} | Cuota {casa_leg}: {cuota_leg_txt}",
            f"Resultado: <b>{etiqueta_estado(registro.get('estado'))}</b>",
            "",
        ])
    partes.append(etiquetas_combo[estado_combo])
    if estado_combo == "GANADO":
        partes.append(f"💹 Cuota combinada ganadora: <b>{cuota_txt}</b>")
    elif estado_combo == "PERDIDO":
        partes.append("📉 Al menos una selección fue perdida; el combo queda perdido.")
    elif estado_combo == "ANULADO":
        partes.append("ℹ️ Hay una selección anulada/cancelada; revisa las reglas de liquidación.")
    partes.append("ℹ️ Resultados evaluados con datos oficiales disponibles de API-Football.")
    return "\n".join(partes)


def evaluar_seleccion(registro, resultados, estados_partidos):
    """Actualiza una selección; nunca envía una notificación individual."""
    estado_guardado = str(registro.get("estado") or "").upper()
    if estado_guardado in ESTADOS_TERMINALES:
        return True
    fid = str(registro.get("fixture_id"))
    resultado = resultados.get(fid)
    if resultado:
        if not resultado_corresponde_a_pronostico(registro, resultado):
            registro["detalle_estado"] = (
                "Resultado omitido: la fecha del encuentro no coincide con la predicción "
                "o el partido todavía no había comenzado."
            )
            return False
        acierto = evaluar(registro.get("mercado"), resultado)
        if acierto is None:
            registro["estado"] = "PENDIENTE_ESTADISTICA"
            registro["detalle_estado"] = "Partido finalizado, pero falta la estadística necesaria para evaluar este mercado."
            return False
        registro["estado"] = "GANADA" if acierto else "PERDIDA"
        registro["marcador_final"] = {
            "local": resultado["goles_local"],
            "visitante": resultado["goles_visitante"],
        }
        registro["estadisticas_finales"] = resultado.get("estadisticas", {})
        registro["estado_fuente"] = "API-Football"
        return True
    codigo = estados_partidos.get(fid, {}).get("estado")
    terminal = estado_terminal_sin_resultado(codigo)
    if terminal == "Cancelada":
        registro["estado"] = "CANCELADA"
        registro["estado_fuente"] = codigo
        return True
    if terminal == "Abandonada":
        registro["estado"] = "ABANDONADA"
        registro["estado_fuente"] = codigo
        return True
    if terminal == "Sin datos para evaluar":
        registro["estado"] = "PENDIENTE_ESTADISTICA"
        registro["detalle_estado"] = "El proveedor marca el partido como finalizado, pero no hay datos suficientes."
    return False


def guardar(datos):
    datos["actualizado_en"] = datetime.now(timezone.utc).isoformat()
    temporal = ARCHIVO_ESTADO.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_ESTADO)



def main():
    # La evaluación de resultados funciona de forma independiente del envío.
    # Solo se requieren credenciales cuando el interruptor de Telegram está activo.
    envio_activo = os.getenv("VORTEX_TELEGRAM_RESULTADOS_ACTIVO") == "1"
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if envio_activo and (not token or not chat_id):
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en GitHub Secrets.")

    origen = cargar_origen()
    envios_confirmados = cargar_envios_confirmados().get("historial_envios", [])
    datos = cargar()
    resultados = construir_resultados()
    estados_partidos = construir_estados_partidos()
    estados_guardados = {
        str(r.get("id")): r for r in datos["predicciones"]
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
            registro["notificada"] = False
            datos["predicciones"].append(registro)
            estados_guardados[clave] = registro
        evaluar_seleccion(registro, resultados, estados_partidos)

    guardar(datos)

    grupos = {}
    sin_combo = 0
    for registro in datos["predicciones"]:
        if not isinstance(registro, dict):
            continue
        combo_id = registro.get("combo_id")
        if not combo_id:
            sin_combo += 1
            continue
        grupos.setdefault(str(combo_id), []).append(registro)

    grupos_ordenados = sorted(
        grupos.items(),
        key=lambda item: min(str(x.get("enviada_en") or "") for x in item[1])
    )
    numeros_existentes = {
        str(combo_id): next(
            (int(x["combo_numero"]) for x in selecciones if x.get("combo_numero")),
            None
        )
        for combo_id, selecciones in grupos_ordenados
    }
    siguiente_numero = max(
        (n for n in numeros_existentes.values() if n is not None), default=0
    ) + 1
    for combo_id, selecciones in grupos_ordenados:
        numero = numeros_existentes.get(str(combo_id))
        if numero is None:
            numero = siguiente_numero
            siguiente_numero += 1
        for registro in selecciones:
            registro["combo_numero"] = numero

    guardar(datos)

    # Modo de evaluación únicamente: guardar liquidaciones y salir sin enviar
    # mensajes, sin consultar ni modificar credenciales de Telegram.
    if not envio_activo:
        pendientes = sum(
            1 for registro in datos["predicciones"]
            if str(registro.get("estado") or "").upper() not in ESTADOS_TERMINALES
        )
        terminales = len(datos["predicciones"]) - pendientes
        print(
            f"Evaluación automática completada sin envíos Telegram: "
            f"{terminales} terminales; {pendientes} pendientes."
        )
        return 0

    combos_enviados = 0
    combos_pendientes = 0
    for combo_id, selecciones in grupos_ordenados:
        if not combo_tiene_envio_confirmado(selecciones, envios_confirmados):
            print(f"Combo bloqueado: falta confirmación trazable del mensaje original ({combo_id}).")
            combos_pendientes += 1
            continue
        if combo_ya_notificado(selecciones):
            print(f"Combo omitido por protección anti-duplicados: {combo_id}")
            continue
        esperado = max([int(x.get("combo_selecciones") or 3) for x in selecciones] or [3])
        if len(selecciones) != esperado or not all(
            str(x.get("estado") or "").upper() in ESTADOS_TERMINALES
            for x in selecciones
        ):
            combos_pendientes += 1
            continue

        enviar(token, chat_id, mensaje_resultado_combo(selecciones))
        sello = datetime.now(timezone.utc).isoformat()
        for registro in selecciones:
            registro["notificada"] = True
            registro["notificada_en"] = sello
            registro["combo_resultado_notificado"] = True
            registro["combo_resultado_notificado_en"] = sello
        guardar(datos)
        combos_enviados += 1
        print(f"Resultado de combo enviado: {combo_id} | {estado_global_combo(selecciones)}")

    guardar(datos)
    print(
        f"Seguimiento Telegram por combos: {combos_enviados} combos notificados; "
        f"{combos_pendientes} combos pendientes; {sin_combo} registros antiguos sin combo omitidos."
    )
    return 0


if __name__ == "__main__":
    # main() evalúa siempre; el interruptor interno controla exclusivamente
    # si se permite enviar notificaciones de resultados a Telegram.
    try:
        sys.exit(main())
    except Exception as error:
        print(f"ERROR resultados Telegram: {error}", file=sys.stderr)
        sys.exit(1)
