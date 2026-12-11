#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backtest cronológico independiente de VORTEX AI.

Reconstruye probabilidades de goles usando exclusivamente partidos anteriores
al encuentro evaluado. No modifica auditoría en vivo, Telegram ni calibración.
No calcula ROI porque el histórico no contiene cuotas prepartido verificadas.
"""
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import motor_predicciones as motor

ARCHIVO_ENTRADA = Path("datos/historico_resultados.json")
ARCHIVO_SALIDA = Path("datos/backtest_historico.json")
MERCADOS = (
    "Más de 1.5 goles",
    "Más de 2.5 goles",
    "Menos de 3.5 goles",
    "Ambos marcan: Sí",
)
MIN_EQUIPO = motor.MIN_PARTIDOS_EQUIPO
MIN_REFERENCIA = motor.MIN_PARTIDOS_REFERENCIA
MAX_EQUIPO = motor.MAX_PARTIDOS_EQUIPO


def resultado_real(partido):
    gl, gv = partido["goles_local"], partido["goles_visitante"]
    return {
        "Más de 1.5 goles": gl + gv >= 2,
        "Más de 2.5 goles": gl + gv >= 3,
        "Menos de 3.5 goles": gl + gv <= 3,
        "Ambos marcan: Sí": gl > 0 and gv > 0,
    }


def probabilidades_previas(partido, equipos, ligas):
    fecha = partido["fecha"]
    local = [
        r for r in equipos.get(partido["local_id"], [])
        if r["rol"] == "local" and r["fecha"] < fecha
    ]
    visitante = [
        r for r in equipos.get(partido["visitante_id"], [])
        if r["rol"] == "visitante" and r["fecha"] < fecha
    ]
    local.sort(key=lambda r: r["fecha"], reverse=True)
    visitante.sort(key=lambda r: r["fecha"], reverse=True)
    local = local[:MAX_EQUIPO]
    visitante = visitante[:MAX_EQUIPO]
    referencia = [
        r for r in ligas.get(str(partido.get("liga_id")), [])
        if r["fecha"] < fecha
    ]
    if len(local) < MIN_EQUIPO or len(visitante) < MIN_EQUIPO or len(referencia) < MIN_REFERENCIA:
        return None

    base_local = motor.promedio([r["goles_local"] for r in referencia])
    base_visitante = motor.promedio([r["goles_visitante"] for r in referencia])
    ataque_local = motor.media_ajustada(local, "favor", base_local)
    defensa_visitante = motor.media_ajustada(visitante, "contra", base_local)
    ataque_visitante = motor.media_ajustada(visitante, "favor", base_visitante)
    defensa_local = motor.media_ajustada(local, "contra", base_visitante)
    valores = (base_local, base_visitante, ataque_local, defensa_visitante,
               ataque_visitante, defensa_local)
    if any(v is None for v in valores) or base_local <= 0 or base_visitante <= 0:
        return None

    lambda_local = max(0.10, min(
        base_local * ((ataque_local / base_local + defensa_visitante / base_local) / 2.0), 3.5
    ))
    lambda_visitante = max(0.10, min(
        base_visitante * ((ataque_visitante / base_visitante + defensa_local / base_visitante) / 2.0), 3.5
    ))
    _, mercados = motor.calcular_probabilidades(lambda_local, lambda_visitante)
    return {
        nombre: round(mercados[nombre] * 100, 1)
        for nombre in MERCADOS
    }, {"local": len(local), "visitante": len(visitante), "referencia": len(referencia)}


def agregar_partido(partido, equipos, ligas):
    fecha = partido["fecha"]
    lid = str(partido.get("liga_id")) if partido.get("liga_id") is not None else None
    if lid is not None:
        ligas[lid].append({
            "fecha": fecha,
            "goles_local": partido["goles_local"],
            "goles_visitante": partido["goles_visitante"],
        })
    equipos[partido["local_id"]].append({
        "fecha": fecha, "rol": "local",
        "favor": partido["goles_local"], "contra": partido["goles_visitante"],
    })
    equipos[partido["visitante_id"]].append({
        "fecha": fecha, "rol": "visitante",
        "favor": partido["goles_visitante"], "contra": partido["goles_local"],
    })


def metricas(registros):
    """Métricas de resultado y fiabilidad; no convierten el backtest en ROI."""
    salida = {}
    for mercado in MERCADOS:
        grupo = [
            r for r in registros
            if mercado in r.get("probabilidades", {})
            and isinstance(r.get("resultados", {}).get(mercado), bool)
        ]
        if not grupo:
            salida[mercado] = {
                "muestra": 0, "aciertos": 0, "fallos": 0,
                "acierto_pct": None, "brier": None, "log_loss": None,
                "error_calibracion_ece": None, "bandas_fiabilidad": [],
            }
            continue

        observaciones = []
        for registro in grupo:
            p = float(registro["probabilidades"][mercado]) / 100.0
            if not math.isfinite(p) or not 0 <= p <= 1:
                continue
            y = int(registro["resultados"][mercado])
            observaciones.append((p, y))

        if not observaciones:
            salida[mercado] = {
                "muestra": 0, "aciertos": 0, "fallos": 0,
                "acierto_pct": None, "brier": None, "log_loss": None,
                "error_calibracion_ece": None, "bandas_fiabilidad": [],
            }
            continue

        n = len(observaciones)
        aciertos = sum(y for _, y in observaciones)
        brier = sum((p - y) ** 2 for p, y in observaciones) / n
        epsilon = 1e-15
        log_loss = -sum(
            y * math.log(max(epsilon, p))
            + (1 - y) * math.log(max(epsilon, 1 - p))
            for p, y in observaciones
        ) / n

        bandas = []
        error_calibracion = 0.0
        for indice in range(10):
            inferior = indice / 10
            superior = (indice + 1) / 10
            bloque = [
                (p, y) for p, y in observaciones
                if inferior <= p < superior
                or (indice == 9 and p == 1.0)
            ]
            if not bloque:
                continue
            media_predicha = sum(p for p, _ in bloque) / len(bloque)
            frecuencia_real = sum(y for _, y in bloque) / len(bloque)
            error = abs(media_predicha - frecuencia_real)
            error_calibracion += len(bloque) / n * error
            bandas.append({
                "rango": f"{indice * 10}-{(indice + 1) * 10}%",
                "muestra": len(bloque),
                "probabilidad_media_pct": round(media_predicha * 100, 2),
                "frecuencia_real_pct": round(frecuencia_real * 100, 2),
                "error_absoluto_pct": round(error * 100, 2),
            })

        salida[mercado] = {
            "muestra": n,
            "aciertos": aciertos,
            "fallos": n - aciertos,
            "acierto_pct": round(aciertos / n * 100, 1),
            "brier": round(brier, 6),
            "log_loss": round(log_loss, 6),
            "error_calibracion_ece": round(error_calibracion, 6),
            "bandas_fiabilidad": bandas,
            "nota_fiabilidad": (
                "ECE y bandas son diagnósticos retrospectivos; con muestras pequeñas "
                "pueden variar mucho y no demuestran rentabilidad."
            ),
        }
    return salida


def ejecutar_backtest(datos):
    brutos = datos if isinstance(datos, list) else datos.get("partidos", [])
    normalizados = []
    vistos = set()
    for bruto in brutos:
        partido = motor.normalizar_historico(bruto)
        if partido is None:
            continue
        fid = partido.get("fixture_id")
        if fid is not None and str(fid) in vistos:
            continue
        if fid is not None:
            vistos.add(str(fid))
        normalizados.append(partido)
    normalizados.sort(key=lambda p: (p["fecha"], str(p.get("fixture_id") or "")))

    equipos = defaultdict(list)
    ligas = defaultdict(list)
    registros = []
    omitidos = 0
    indice = 0
    while indice < len(normalizados):
        fecha = normalizados[indice]["fecha"]
        fin = indice
        while fin < len(normalizados) and normalizados[fin]["fecha"] == fecha:
            fin += 1
        bloque = normalizados[indice:fin]

        # Primero se pronostican todos los partidos de la fecha; ninguno
        # puede utilizar resultados de otro partido disputado en esa fecha.
        for partido in bloque:
            calculo = probabilidades_previas(partido, equipos, ligas)
            if calculo is None:
                omitidos += 1
                continue
            probabilidades, muestras = calculo
            registros.append({
                "fixture_id": partido.get("fixture_id"),
                "fecha": fecha.isoformat(),
                "liga_id": partido.get("liga_id"),
                "local_id": partido["local_id"],
                "visitante_id": partido["visitante_id"],
                "local": partido.get("local"),
                "visitante": partido.get("visitante"),
                "probabilidades": probabilidades,
                "resultados": resultado_real(partido),
                "muestras_previas": muestras,
            })
        # Solo después de evaluar toda la fecha se incorporan sus resultados.
        for partido in bloque:
            agregar_partido(partido, equipos, ligas)
        indice = fin

    return {
        "version": 1,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "metodo": "walk-forward cronológico; partidos de una misma fecha se evalúan antes de incorporarlos",
        "fuente": "datos/historico_resultados.json",
        "partidos_historicos_validos": len(normalizados),
        "pronosticos_backtest_generados": len(registros),
        "partidos_sin_muestra_suficiente": omitidos,
        "mercados": metricas(registros),
        "registros": registros,
        "limitaciones": [
            "Resultados descriptivos de backtest; no son pronósticos enviados ni resultados de Telegram.",
            "No se incorporan a auditoria_predicciones.json ni a calibracion_probabilidades.json.",
            "No se calcula ROI: no hay cuotas históricas prepartido verificadas.",
            "No se evalúan córners, tarjetas, tiros ni faltas en esta primera fase.",
            "Los partidos con la misma fecha/hora se evalúan sin usar resultados del mismo bloque temporal."
        ],
    }


def main():
    if not ARCHIVO_ENTRADA.exists():
        raise SystemExit(f"Falta {ARCHIVO_ENTRADA}")
    datos = json.loads(ARCHIVO_ENTRADA.read_text(encoding="utf-8"))
    resultado = ejecutar_backtest(datos)
    ARCHIVO_SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO_SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_SALIDA)
    print("Partidos históricos válidos:", resultado["partidos_historicos_validos"])
    print("Backtests generados:", resultado["pronosticos_backtest_generados"])
    print("Sin muestra suficiente:", resultado["partidos_sin_muestra_suficiente"])
    for mercado, info in resultado["mercados"].items():
        print(f"{mercado}: {info['muestra']} muestras | acierto {info['acierto_pct']}% | Brier {info['brier']}")
    print("Salida independiente:", ARCHIVO_SALIDA)


if __name__ == "__main__":
    main()
