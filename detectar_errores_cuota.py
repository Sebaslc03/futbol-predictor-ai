#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Radar de discrepancias de cuota para VORTEX AI.

Este módulo detecta precios Betano muy alejados de la cuota justa estimada por
VORTEX. Sin una segunda fuente independiente o confirmación directa de Betano,
NUNCA etiqueta la anomalía como error confirmado.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

PREDICCIONES = Path("datos/predicciones.json")
CUOTAS = Path("datos/cuotas_betano.json")
SALIDA = Path("datos/alertas_errores_cuota.json")

# Umbral deliberadamente menos restrictivo que la primera versión.
# La cuota justa se calcula como 1 / probabilidad; por eso EV% y desviación
# frente a cuota justa son matemáticamente equivalentes y no deben contarse
# como dos pruebas independientes.
UMBRAL_DESVIACION = 0.20
ANTIGUEDAD_MAXIMA_ALERTA_MIN = 120
ANTIGUEDAD_MAXIMA_OPERABLE_MIN = 15


def fecha_valida(valor):
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def numero(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def analizar(predicciones, cuotas, ahora=None):
    ahora = (ahora or datetime.now(timezone.utc)).astimezone(timezone.utc)
    oportunidades = predicciones.get("oportunidades", [])
    partidos = cuotas.get("partidos", {})
    alertas = []
    revisadas = 0
    omitidas = {
        "sin_cuota_confirmada": 0,
        "cuota_antigua": 0,
        "datos_invalidos": 0,
    }

    if not isinstance(oportunidades, list):
        oportunidades = []
    if not isinstance(partidos, dict):
        partidos = {}

    for op in oportunidades:
        if not isinstance(op, dict):
            omitidas["datos_invalidos"] += 1
            continue
        fid = str(op.get("fixture_id", "")).strip()
        mercado = str(op.get("mercado", "")).strip()
        partido = partidos.get(fid, {})
        dato = (partido.get("cuotas") or {}).get(mercado, {}) if isinstance(partido, dict) else {}

        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            omitidas["sin_cuota_confirmada"] += 1
            continue

        sello = dato.get("confirmada_en") or dato.get("actualizada_en")
        confirmacion = fecha_valida(sello)
        prob_pct = numero(op.get("probabilidad"))
        cuota = numero(dato.get("cuota"))
        if (not confirmacion or prob_pct is None or cuota is None
                or not 0 < prob_pct < 100 or cuota <= 1):
            omitidas["datos_invalidos"] += 1
            continue

        edad_min = (ahora - confirmacion).total_seconds() / 60
        # Una marca horaria futura puede indicar reloj o datos defectuosos.
        if edad_min < -2:
            omitidas["datos_invalidos"] += 1
            continue
        if edad_min > ANTIGUEDAD_MAXIMA_ALERTA_MIN:
            omitidas["cuota_antigua"] += 1
            continue

        revisadas += 1
        prob = prob_pct / 100
        justa = 1 / prob
        desviacion = cuota / justa - 1
        ev = (prob * cuota - 1) * 100

        if desviacion < UMBRAL_DESVIACION:
            continue

        operable = edad_min <= ANTIGUEDAD_MAXIMA_OPERABLE_MIN
        alertas.append({
            "fixture_id": op.get("fixture_id"),
            "fecha": op.get("fecha"),
            "liga": op.get("liga"),
            "local": op.get("local"),
            "visitante": op.get("visitante"),
            "mercado": mercado,
            "probabilidad_vortex": round(prob_pct, 2),
            "cuota_betano": round(cuota, 3),
            "cuota_justa_modelo": round(justa, 3),
            "diferencia_vs_justa_pct": round(desviacion * 100, 1),
            "valor_esperado_estimado_pct": round(ev, 1),
            "confirmada_en": confirmacion.isoformat(),
            "edad_cuota_minutos": round(max(0, edad_min), 1),
            "estado": "posible_anomalia",
            "nivel": "revisar",
            "precio_reciente_para_verificacion": operable,
            "puede_confirmarse_como_error": False,
            "motivo": (
                "La cuota supera en al menos 20% la cuota justa estimada por VORTEX. "
                "Es una discrepancia estadística, no una prueba independiente de error."
            ),
            "siguiente_paso": (
                "Comprueba que el mismo mercado y selección sigan disponibles en Betano "
                "y confirma el precio en la pantalla de apuesta."
            ),
            "advertencia": (
                "VORTEX no puede confirmar un error de la casa con una sola fuente de cuotas. "
                "Betano puede cambiar el precio, limitar la apuesta o anular una cuota."
            ),
        })

    alertas.sort(
        key=lambda x: (
            x["precio_reciente_para_verificacion"],
            x["diferencia_vs_justa_pct"],
        ),
        reverse=True,
    )
    return {
        "fuente": "Cuotas Betano vía API-Football comparadas con probabilidades VORTEX",
        "generado_en": ahora.isoformat(),
        "estado": "analisis_completado",
        "cuotas_revisadas": revisadas,
        "total_posibles_anomalias": len(alertas),
        "total_precios_recientes": sum(1 for a in alertas if a["precio_reciente_para_verificacion"]),
        "omitidas": omitidas,
        "limites": {
            "desviacion_minima_vs_cuota_justa_pct": 20,
            "antiguedad_maxima_para_alerta_minutos": ANTIGUEDAD_MAXIMA_ALERTA_MIN,
            "antiguedad_maxima_para_verificacion_rapida_minutos": ANTIGUEDAD_MAXIMA_OPERABLE_MIN,
        },
        "capacidad_confirmacion": {
            "errores_confirmados": False,
            "razon": "No hay una segunda fuente independiente ni confirmación directa de aceptación de Betano.",
        },
        "nota": (
            "Una alerta indica una discrepancia frente al modelo. No equivale a error confirmado, "
            "valor garantizado ni recomendación automática de apostar."
        ),
        "alertas": alertas,
    }


def main():
    if not PREDICCIONES.exists() or not CUOTAS.exists():
        resultado = {
            "estado": "datos_insuficientes",
            "total_posibles_anomalias": 0,
            "alertas": [],
            "nota": "Se requieren datos/predicciones.json y datos/cuotas_betano.json.",
        }
    else:
        try:
            pred = json.loads(PREDICCIONES.read_text(encoding="utf-8"))
            odds = json.loads(CUOTAS.read_text(encoding="utf-8"))
            resultado = analizar(pred, odds)
        except (OSError, json.JSONDecodeError) as exc:
            resultado = {
                "estado": "error_lectura_datos",
                "total_posibles_anomalias": 0,
                "alertas": [],
                "detalle": str(exc),
            }

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporal.replace(SALIDA)
    print("VORTEX AI - RADAR DE ANOMALÍAS DE CUOTA")
    print("Cuotas revisadas:", resultado.get("cuotas_revisadas", 0))
    print("Posibles anomalías:", resultado.get("total_posibles_anomalias", 0))
    print("Precios recientes para verificar:", resultado.get("total_precios_recientes", 0))
    print("Errores confirmados: 0 (requiere fuente independiente y validación en Betano)")


if __name__ == "__main__":
    main()
