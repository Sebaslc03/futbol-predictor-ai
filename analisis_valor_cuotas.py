#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cruza resultados cerrados con cuotas Betano archivadas y confirmadas.

Informe exclusivamente diagnóstico: no modifica predicciones, mercados ni filtros
de Telegram. Solo calcula ROI cuando la auditoría conserva una cuota Betano
explícitamente confirmada para esa selección.
"""
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

AUDITORIA = Path("datos/auditoria_predicciones.json")
SALIDA = Path("datos/analisis_valor_cuotas.json")
MIN_MUESTRA_SEGMENTO = 30
MIN_MUESTRA_GLOBAL = 100

RANGOS_CUOTA = [
    ("1.01–1.49", 1.01, 1.50),
    ("1.50–1.79", 1.50, 1.80),
    ("1.80–2.09", 1.80, 2.10),
    ("2.10–2.49", 2.10, 2.50),
    ("2.50+", 2.50, float("inf")),
]
RANGOS_PROBABILIDAD = [
    ("Menos de 60%", 0, 60),
    ("60–69.9%", 60, 70),
    ("70–74.9%", 70, 75),
    ("75–79.9%", 75, 80),
    ("80–89.9%", 80, 90),
    ("90–100%", 90, 100.000001),
]


def numero(valor):
    if isinstance(valor, bool):
        return None
    try:
        n = float(valor)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def registros_cerrados(datos):
    registros = datos.get("registros", []) if isinstance(datos, dict) else []
    salida, vistos = [], set()
    for r in registros if isinstance(registros, list) else []:
        if not isinstance(r, dict) or r.get("estado") not in ("Acertada", "Fallida"):
            continue
        if not isinstance(r.get("acierto"), bool):
            continue
        p = numero(r.get("probabilidad"))
        cuota = numero(r.get("cuota_betano"))
        # No inferir que una cuota fue confirmada por ser una alerta Telegram.
        if p is None or not 0 < p < 100 or cuota is None or cuota <= 1:
            continue
        if str(r.get("cuota_betano_estado") or "").strip().lower() != "confirmada":
            continue
        fid = str(r.get("fixture_id") or "").strip()
        mercado = str(r.get("mercado") or "").strip().casefold()
        clave = (fid, mercado)
        if clave in vistos:
            continue
        vistos.add(clave)
        salida.append({**r, "_p": p / 100, "_cuota": cuota, "_y": int(r["acierto"])})
    return salida


def metricas(registros):
    n = len(registros)
    if not n:
        return {
            "muestra": 0, "aciertos": 0, "fallos": 0,
            "acierto_observado_pct": None, "probabilidad_media_pct": None,
            "cuota_media": None, "acierto_necesario_pct": None,
            "valor_esperado_medio_pct": None, "roi_unidad_pct": None,
            "muestra_suficiente": False,
        }
    wins = sum(r["_y"] for r in registros)
    roi_unidad = sum((r["_cuota"] - 1) if r["_y"] else -1 for r in registros) / n * 100
    ev_medio = sum(r["_p"] * r["_cuota"] - 1 for r in registros) / n * 100
    cuota_media = sum(r["_cuota"] for r in registros) / n
    return {
        "muestra": n,
        "aciertos": wins,
        "fallos": n - wins,
        "acierto_observado_pct": round(wins / n * 100, 2),
        "probabilidad_media_pct": round(sum(r["_p"] for r in registros) / n * 100, 2),
        "cuota_media": round(cuota_media, 3),
        "acierto_necesario_pct": round(sum(1 / r["_cuota"] for r in registros) / n * 100, 2),
        "valor_esperado_medio_pct": round(ev_medio, 2),
        "roi_unidad_pct": round(roi_unidad, 2),
        "muestra_suficiente": n >= MIN_MUESTRA_SEGMENTO,
    }


def agrupar_rangos(registros, rangos, campo):
    salida = {}
    for etiqueta, minimo, maximo in rangos:
        if campo == "cuota":
            subset = [r for r in registros if minimo <= r["_cuota"] < maximo]
        else:
            subset = [r for r in registros if minimo <= r["_p"] * 100 < maximo]
        salida[etiqueta] = metricas(subset)
    return salida


def analizar(datos):
    cerrados = [
        r for r in (datos.get("registros", []) if isinstance(datos, dict) else [])
        if isinstance(r, dict) and r.get("estado") in ("Acertada", "Fallida")
        and isinstance(r.get("acierto"), bool)
    ]
    evaluables = registros_cerrados(datos)
    telegram = [r for r in evaluables if (
        r.get("origen") == "Telegram"
        or r.get("telegram_enviado") is True
        or r.get("modelo_origen") == "Oportunidad enviada por Telegram"
    )]
    global_metricas = metricas(evaluables)
    return {
        "version": 1,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "fuente": "datos/auditoria_predicciones.json",
        "casa": "Betano",
        "criterio": "Solo pronósticos cerrados con cuota_betano_estado=confirmada y cuota archivada válida; deduplicado por fixture y mercado.",
        "total_cerrados_con_resultado": len(cerrados),
        "total_cerrados_con_cuota_confirmada": len(evaluables),
        "telegram_con_cuota_confirmada": len(telegram),
        "global": global_metricas,
        "por_rango_cuota": agrupar_rangos(evaluables, RANGOS_CUOTA, "cuota"),
        "por_rango_probabilidad": agrupar_rangos(evaluables, RANGOS_PROBABILIDAD, "probabilidad"),
        "cruce_probabilidad_cuota": {
            p_label: {
                q_label: metricas([
                    r for r in evaluables
                    if p_min <= r["_p"] * 100 < p_max
                    and q_min <= r["_cuota"] < q_max
                ])
                for q_label, q_min, q_max in RANGOS_CUOTA
            }
            for p_label, p_min, p_max in RANGOS_PROBABILIDAD
        },
        "politica": {
            "minimo_muestra_por_segmento": MIN_MUESTRA_SEGMENTO,
            "minimo_muestra_global_para_evaluar_decisiones": MIN_MUESTRA_GLOBAL,
            "muestra_global_suficiente": len(evaluables) >= MIN_MUESTRA_GLOBAL,
            "decision_automatica_habilitada": False,
            "modifica_filtros_telegram": False,
            "activa_mercados_nuevos": False,
            "nota": "EV es una estimación basada en la probabilidad registrada, no una garantía. No se toma ninguna decisión si falta muestra o cuota histórica confirmada.",
        },
    }


def main():
    if not AUDITORIA.exists():
        raise SystemExit("Falta datos/auditoria_predicciones.json")
    datos = json.loads(AUDITORIA.read_text(encoding="utf-8"))
    resultado = analizar(datos)
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(SALIDA)
    print("Análisis de valor por cuotas Betano actualizado.")
    print("Pronósticos cerrados:", resultado["total_cerrados_con_resultado"])
    print("Con cuota Betano confirmada:", resultado["total_cerrados_con_cuota_confirmada"])
    print("ROI histórico:", resultado["global"]["roi_unidad_pct"])
    print("Decisiones automáticas: desactivadas; filtros Telegram intactos.")


if __name__ == "__main__":
    main()
