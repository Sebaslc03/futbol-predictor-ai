#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Informe reproducible de rendimiento por origen, mercado y competición.

VORTEX rendimiento v1: salida informativa, sin bloquear selecciones automáticamente.
ROI solo usa cuotas confirmadas; Telegram se informa como subconjunto del motor.

No cambia pronósticos, cuotas, tarjetas ni filtros de Telegram. Los segmentos
con poca muestra se describen como insuficientes y nunca se bloquean solos.
"""
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

AUDITORIA = Path("datos/auditoria_predicciones.json")
SALIDA = Path("datos/analisis_rendimiento.json")
MIN_MUESTRA_ALERTA = 30


def numero(valor):
    if isinstance(valor, bool):
        return None
    try:
        n = float(valor)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def cerrados_validos(datos):
    registros = datos.get("registros", []) if isinstance(datos, dict) else []
    salida = []
    vistos = set()
    for r in registros if isinstance(registros, list) else []:
        if not isinstance(r, dict) or r.get("estado") not in ("Acertada", "Fallida"):
            continue
        acierto = r.get("acierto")
        prob = numero(r.get("probabilidad"))
        if not isinstance(acierto, bool) or prob is None or not 0 < prob < 100:
            continue
        # Un partido/mercado cuenta una sola vez en cada segmento.
        clave = (str(r.get("fixture_id")), str(r.get("mercado") or "").strip().casefold())
        if clave in vistos:
            continue
        vistos.add(clave)
        salida.append({**r, "_prob": prob, "_acierto": int(acierto)})
    return salida


def metricas(registros):
    n = len(registros)
    if not n:
        return {"muestra": 0, "aciertos": 0, "fallos": 0, "acierto_pct": None,
                "brier": None, "log_loss": None, "roi_unidad_pct": None,
                "muestra_suficiente": False, "interpretacion": "Sin resultados evaluables."}
    wins = sum(r["_acierto"] for r in registros)
    brier = sum((r["_prob"] / 100 - r["_acierto"]) ** 2 for r in registros) / n
    eps = 1e-6
    ll = 0.0
    for r in registros:
        p = min(1-eps, max(eps, r["_prob"] / 100))
        y = r["_acierto"]
        ll += -(y * math.log(p) + (1-y) * math.log(1-p))
    profit = []
    for r in registros:
        # ROI solo con snapshots de cuota confirmados por la fuente o con
        # envíos Telegram, que necesariamente pasaron la validación de cuota.
        estado_cuota = str(r.get("cuota_betano_estado") or "").lower()
        cuota_verificada = (
            estado_cuota == "confirmada"
            or r.get("origen") == "Telegram"
            or r.get("telegram_enviado") is True
            or r.get("modelo_origen") == "Oportunidad enviada por Telegram"
        )
        odds = numero(r.get("cuota_betano"))
        if cuota_verificada and odds is not None and odds > 1:
            profit.append((odds - 1) if r["_acierto"] else -1.0)
    roi = (sum(profit) / len(profit) * 100) if profit else None
    suficiente = n >= MIN_MUESTRA_ALERTA
    return {
        "muestra": n, "aciertos": wins, "fallos": n-wins,
        "acierto_pct": round(wins / n * 100, 2),
        "brier": round(brier, 5), "log_loss": round(ll / n, 5),
        "muestra_cuotas_roi": len(profit),
        "roi_unidad_pct": round(roi, 2) if roi is not None else None,
        "muestra_suficiente": suficiente,
        "interpretacion": (
            "Muestra mínima alcanzada; revisar tendencia, no implica bloqueo automático."
            if suficiente else
            f"Muestra insuficiente para decisiones: faltan {MIN_MUESTRA_ALERTA-n} resultados."
        ),
    }


def agrupar(registros, campo, etiqueta_sin_dato):
    grupos = defaultdict(list)
    for r in registros:
        valor = str(r.get(campo) or etiqueta_sin_dato).strip()
        grupos[valor].append(r)
    return {nombre: metricas(items) for nombre, items in sorted(
        grupos.items(), key=lambda par: (-len(par[1]), par[0].casefold())
    )}


def analizar(datos):
    registros = cerrados_validos(datos)
    # Telegram es un subconjunto de los pronósticos del motor, no una
    # categoría excluyente. Un mismo pronóstico cuenta una vez en Motor y,
    # si fue enviado, también una vez en Telegram.
    telegram = [r for r in registros if (
        r.get("origen") == "Telegram"
        or r.get("modelo_origen") == "Oportunidad enviada por Telegram"
        or r.get("telegram_enviado") is True
    )]
    return {
        "version": 1,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "fuente": "datos/auditoria_predicciones.json",
        "criterio": "Solo estados Acertada/Fallida con probabilidad numérica válida; deduplicado por fixture y mercado.",
        "total_cerrados_validos": len(registros),
        "telegram": {
            "total_cerrados_validos": len(telegram),
            "metricas": metricas(telegram),
            "por_mercado": agrupar(telegram, "mercado", "Sin mercado"),
            "por_liga": agrupar(telegram, "liga", "Liga no especificada"),
        },
        "motor": {
            "total_cerrados_validos": len(registros),
            "metricas": metricas(registros),
            "por_mercado": agrupar(registros, "mercado", "Sin mercado"),
            "por_liga": agrupar(registros, "liga", "Liga no especificada"),
            "nota": "Incluye todas las oportunidades evaluadas por el motor, también las que posteriormente se enviaron a Telegram.",
        },
        "global": {
            "metricas": metricas(registros),
            "por_mercado": agrupar(registros, "mercado", "Sin mercado"),
            "por_liga": agrupar(registros, "liga", "Liga no especificada"),
        },
        "politica": {
            "minimo_para_senalar_segmento": MIN_MUESTRA_ALERTA,
            "bloqueo_automatico_por_liga_o_mercado": False,
            "nota": "No se desactiva ninguna liga ni mercado con muestras pequeñas. La calibración y el filtro de alertas siguen siendo controles separados.",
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
    print("Informe de rendimiento actualizado.")
    print("Cerrados válidos:", resultado["total_cerrados_validos"])
    print("Telegram cerrados:", resultado["telegram"]["total_cerrados_validos"])
    print("Telegram acierto:", resultado["telegram"]["metricas"]["acierto_pct"])
    print("No se modificaron pronósticos ni filtros.")


if __name__ == "__main__":
    main()
