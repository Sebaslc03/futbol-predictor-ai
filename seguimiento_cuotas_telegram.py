#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auditoría independiente de movimientos de cuotas 1xBet tras enviar a Telegram.

La cuota original, probabilidad y EV se leen como datos inmutables. Este módulo
solo añade snapshots de seguimiento en datos/seguimiento_cuotas_telegram.json.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ESTADO_TELEGRAM = Path("datos/resultados_telegram_estado.json")
CUOTAS_1XBET = Path("datos/cuotas_1xbet.json")
SALIDA = Path("datos/seguimiento_cuotas_telegram.json")
CASA = "1xbet"
BOOKMAKER_ID = "11"


def fecha_iso(valor):
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def numero_cuota(valor):
    try:
        cuota = float(valor)
        return round(cuota, 3) if 1 < cuota < 10000 else None
    except (TypeError, ValueError, OverflowError):
        return None


def variacion_pct(original, actual):
    original = numero_cuota(original)
    actual = numero_cuota(actual)
    if original is None or actual is None:
        return None
    return round((actual / original - 1) * 100, 2)


def construir_seguimiento(estado_telegram, cuotas, anterior=None, ahora=None):
    """Actualiza snapshots sin modificar los datos originales del pronóstico."""
    ahora = fecha_iso(ahora or datetime.now(timezone.utc).isoformat())
    anterior = anterior if isinstance(anterior, dict) else {}
    registros_previos = anterior.get("selecciones", {})
    if not isinstance(registros_previos, dict):
        registros_previos = {}
    salida = dict(registros_previos)
    partidos = cuotas.get("partidos", {}) if isinstance(cuotas, dict) else {}
    predicciones = estado_telegram.get("predicciones", []) if isinstance(estado_telegram, dict) else []
    procesadas = 0

    for pick in predicciones if isinstance(predicciones, list) else []:
        if not isinstance(pick, dict):
            continue
        casa = str(pick.get("cuota_casa") or pick.get("combo_casa") or "").strip().casefold()
        bookmaker_id = str(pick.get("cuota_bookmaker_id") or "")
        if casa != CASA or bookmaker_id != BOOKMAKER_ID:
            continue

        pick_id = str(pick.get("id") or "").strip()
        fixture_id = str(pick.get("fixture_id") or "").strip()
        mercado = str(pick.get("mercado") or "").strip()
        if not pick_id or not fixture_id or not mercado:
            continue

        original = numero_cuota(pick.get("cuota"))
        registro = dict(salida.get(pick_id, {}))
        if not registro:
            registro = {
                "id": pick_id,
                "fixture_id": fixture_id,
                "local": pick.get("local"),
                "visitante": pick.get("visitante"),
                "liga": pick.get("liga"),
                "mercado": mercado,
                "casa": "1xBet",
                "cuota_original": original,
                "cuota_original_capturada_en": fecha_iso(
                    pick.get("cuota_capturada_en")
                    or pick.get("cuota_1xbet_confirmada_en")
                    or pick.get("enviada_en")
                ),
                "enviada_en": fecha_iso(pick.get("enviada_en")),
                "probabilidad_original": pick.get("probabilidad"),
                "ev_original_pct": pick.get("valor_esperado_pct"),
                "historial": [],
            }
        # No reemplazar jamás la referencia original por el precio actual.
        registro.setdefault("cuota_original", original)
        registro.setdefault("cuota_original_capturada_en", fecha_iso(pick.get("cuota_capturada_en")))
        registro.setdefault("enviada_en", fecha_iso(pick.get("enviada_en")))

        partido = partidos.get(fixture_id, {}) if isinstance(partidos, dict) else {}
        mercados = partido.get("cuotas", {}) if isinstance(partido, dict) else {}
        dato = mercados.get(mercado, {}) if isinstance(mercados, dict) else {}
        dato = dato if isinstance(dato, dict) else {}
        estado_actual = str(dato.get("estado") or "").strip().lower()
        es_1xbet = str(dato.get("bookmaker_id") or "") == BOOKMAKER_ID
        confirmada = estado_actual == "confirmada" and es_1xbet
        precio_actual = numero_cuota(dato.get("cuota")) if es_1xbet else None
        sello_confirmacion = fecha_iso(dato.get("confirmada_en") or dato.get("actualizada_en"))
        if confirmada and precio_actual is not None and sello_confirmacion:
            estado_actual = "confirmada"
        else:
            confirmada = False
            precio_actual = None
            estado_actual = estado_actual or str(
                (partido.get("estado_mercados") or {}).get(mercado, "sin_confirmacion_actual")
            ).strip().lower()

        # Compactar snapshots consecutivos idénticos: una hora de reconfirmación
        # nueva no representa un movimiento si el precio y el estado no cambiaron.
        historial = []
        for snapshot in registro.get("historial", []):
            if not isinstance(snapshot, dict):
                continue
            clave = (snapshot.get("estado"), snapshot.get("cuota"))
            clave_previa = (
                historial[-1].get("estado"), historial[-1].get("cuota")
            ) if historial else None
            if clave == clave_previa:
                historial[-1] = snapshot
            else:
                historial.append(snapshot)

        ultimo = historial[-1] if historial else None
        clave_snapshot = (estado_actual, precio_actual)
        clave_ultimo = (ultimo.get("estado"), ultimo.get("cuota")) if isinstance(ultimo, dict) else None

        if clave_snapshot != clave_ultimo:
            historial.append({
                "observado_en": ahora,
                "estado": estado_actual,
                "cuota": precio_actual,
                "confirmada_en": sello_confirmacion if confirmada else None,
                "variacion_vs_original_pct": variacion_pct(registro.get("cuota_original"), precio_actual),
                "motivo": None if confirmada else dato.get("motivo_estado"),
            })

        registro["historial"] = historial
        registro["estado_actual"] = estado_actual
        registro["cuota_actual_confirmada"] = precio_actual
        registro["cuota_actual_confirmada_en"] = sello_confirmacion if confirmada else None
        registro["variacion_vs_original_pct"] = variacion_pct(registro.get("cuota_original"), precio_actual)
        registro["ultima_revision_en"] = ahora
        registro["estado_pronostico"] = str(pick.get("estado") or "PENDIENTE").upper()
        salida[pick_id] = registro
        procesadas += 1

    return {
        "actualizado_en": ahora,
        "casa": "1xBet",
        "total_selecciones_seguidas": len(salida),
        "selecciones_procesadas_en_ejecucion": procesadas,
        "selecciones": salida,
    }


def cargar_json(ruta, defecto):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defecto


def guardar_json(ruta, datos):
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(ruta.suffix + ".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporal.replace(ruta)


def main():
    estado = cargar_json(ESTADO_TELEGRAM, {})
    cuotas = cargar_json(CUOTAS_1XBET, {})
    anterior = cargar_json(SALIDA, {})
    resultado = construir_seguimiento(estado, cuotas, anterior)
    guardar_json(SALIDA, resultado)
    print(
        "Seguimiento de cuotas 1xBet guardado: "
        f"{resultado['selecciones_procesadas_en_ejecucion']} selecciones procesadas; "
        f"{resultado['total_selecciones_seguidas']} en historial."
    )


if __name__ == "__main__":
    main()
