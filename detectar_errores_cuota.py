#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Detector prudente de precios Betano anómalos frente al modelo VORTEX.

No declara un error confirmado: sin una segunda fuente independiente ni
confirmación directa de Betano, solo puede detectar discrepancias sospechosas.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

PREDICCIONES = Path("datos/predicciones.json")
CUOTAS = Path("datos/cuotas_betano.json")
SALIDA = Path("datos/alertas_errores_cuota.json")
UMBRAL_DIFERENCIA = 0.35
UMBRAL_EV = 20.0


def fecha_valida(valor):
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha
    except (TypeError, ValueError):
        return None


def analizar(predicciones, cuotas, ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    oportunidades = predicciones.get("oportunidades", [])
    partidos = cuotas.get("partidos", {})
    alertas = []
    revisadas = 0

    for op in oportunidades if isinstance(oportunidades, list) else []:
        fid = str(op.get("fixture_id", ""))
        mercado = str(op.get("mercado", "")).strip()
        partido = partidos.get(fid, {})
        dato = (partido.get("cuotas") or {}).get(mercado, {})
        if not dato or dato.get("estado") != "confirmada":
            continue

        sello = dato.get("confirmada_en") or dato.get("actualizada_en")
        confirmacion = fecha_valida(sello)
        if not confirmacion or (ahora - confirmacion).total_seconds() > 7200:
            continue

        try:
            prob = float(op.get("probabilidad")) / 100
            cuota = float(dato.get("cuota"))
        except (TypeError, ValueError):
            continue
        if not (0 < prob < 1 and cuota > 1):
            continue

        revisadas += 1
        justa = 1 / prob
        diferencia = cuota / justa - 1
        ev = (prob * cuota - 1) * 100
        if diferencia < UMBRAL_DIFERENCIA or ev < UMBRAL_EV:
            continue

        alertas.append({
            "fixture_id": op.get("fixture_id"),
            "fecha": op.get("fecha"),
            "liga": op.get("liga"),
            "local": op.get("local"),
            "visitante": op.get("visitante"),
            "mercado": mercado,
            "probabilidad_vortex": round(prob * 100, 2),
            "cuota_betano": round(cuota, 3),
            "cuota_justa_modelo": round(justa, 3),
            "diferencia_vs_justa_pct": round(diferencia * 100, 1),
            "valor_esperado_estimado_pct": round(ev, 1),
            "confirmada_en": confirmacion.isoformat(),
            "estado": "posible_anomalia",
            "motivo": "Cuota Betano al menos 35% superior a la cuota justa del modelo y valor esperado estimado >=20%.",
            "advertencia": "No es prueba de error de Betano. Verifica el precio en la casa antes de apostar."
        })

    alertas.sort(key=lambda x: x["diferencia_vs_justa_pct"], reverse=True)
    return {
        "fuente": "Cuotas Betano vía API-Football + probabilidades VORTEX",
        "generado_en": ahora.isoformat(),
        "estado": "analisis_completado",
        "cuotas_revisadas": revisadas,
        "total_posibles_anomalias": len(alertas),
        "limites": {
            "diferencia_minima_vs_cuota_justa_pct": 35,
            "valor_esperado_minimo_pct": 20,
            "antiguedad_maxima_cuota_minutos": 120
        },
        "nota": "Estas alertas son discrepancias estadísticas, no errores confirmados ni garantía de aceptación de la apuesta.",
        "alertas": alertas
    }


def main():
    if not PREDICCIONES.exists() or not CUOTAS.exists():
        resultado = {
            "estado": "datos_insuficientes",
            "total_posibles_anomalias": 0,
            "alertas": [],
            "nota": "Se requieren datos/predicciones.json y datos/cuotas_betano.json."
        }
    else:
        pred = json.loads(PREDICCIONES.read_text(encoding="utf-8"))
        odds = json.loads(CUOTAS.read_text(encoding="utf-8"))
        resultado = analizar(pred, odds)

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(SALIDA)
    print("VORTEX AI - DETECTOR DE ANOMALÍAS")
    print("Cuotas revisadas:", resultado.get("cuotas_revisadas", 0))
    print("Posibles anomalías:", resultado.get("total_posibles_anomalias", 0))
    print("No se etiquetan errores como confirmados.")


if __name__ == "__main__":
    main()
