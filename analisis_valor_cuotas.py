#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cruza resultados cerrados con snapshots históricos de cuotas Betano.

Solo incluye cuotas cuyo instante de captura puede vincularse temporalmente
al envío real de Telegram o a la generación del pronóstico del motor.
No modifica filtros, mercados ni decisiones automáticas.
"""
import json
import math
from datetime import datetime, timezone
from pathlib import Path

AUDITORIA = Path("datos/auditoria_predicciones.json")
SALIDA = Path("datos/analisis_valor_cuotas.json")
MIN_MUESTRA_SEGMENTO = 30
MIN_MUESTRA_GLOBAL = 100
MAX_DIFERENCIA_SNAPSHOT_MINUTOS = 20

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
    except (TypeError, ValueError, OverflowError):
        return None


def fecha(valor):
    if not valor:
        return None
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def seleccionar_snapshot(r):
    """Prefiere la cuota guardada al enviar Telegram; nunca usa cuotas posteriores."""
    es_telegram = (
        r.get("origen") == "Telegram"
        or r.get("telegram_enviado") is True
        or r.get("modelo_origen") == "Oportunidad enviada por Telegram"
    )
    if es_telegram:
        cuota = numero(r.get("telegram_cuota_betano"))
        capturada = fecha(r.get("telegram_cuota_confirmada_en"))
        enviada = fecha(r.get("telegram_enviado_en"))
        if cuota is not None and cuota > 1 and capturada and enviada:
            diferencia = abs((capturada - enviada).total_seconds()) / 60
            if diferencia <= MAX_DIFERENCIA_SNAPSHOT_MINUTOS:
                return cuota, capturada.isoformat(), "snapshot_telegram"
        # Compatibilidad con registros Telegram antiguos: solo aceptar el campo
        # principal si su sello también está presente y cercano al envío.
        cuota = numero(r.get("cuota_betano"))
        capturada = fecha(r.get("cuota_betano_capturada_en"))
        if cuota is not None and cuota > 1 and capturada and enviada:
            diferencia = abs((capturada - enviada).total_seconds()) / 60
            if diferencia <= MAX_DIFERENCIA_SNAPSHOT_MINUTOS:
                return cuota, capturada.isoformat(), "snapshot_telegram_legacy"
        return None

    cuota = numero(r.get("cuota_betano"))
    capturada = fecha(r.get("cuota_betano_capturada_en"))
    generada = fecha(r.get("generada_en"))
    if cuota is None or cuota <= 1 or not capturada or not generada:
        return None
    diferencia = abs((capturada - generada).total_seconds()) / 60
    if diferencia > MAX_DIFERENCIA_SNAPSHOT_MINUTOS:
        return None
    return cuota, capturada.isoformat(), "snapshot_motor"


def registros_cerrados(datos):
    registros = datos.get("registros", []) if isinstance(datos, dict) else []
    salida, vistos = [], set()
    for r in registros if isinstance(registros, list) else []:
        if not isinstance(r, dict) or r.get("estado") not in ("Acertada", "Fallida"):
            continue
        if not isinstance(r.get("acierto"), bool):
            continue
        if str(r.get("cuota_betano_estado") or "").strip().lower() != "confirmada":
            continue
        snapshot = seleccionar_snapshot(r)
        if snapshot is None:
            continue
        p = numero(r.get("telegram_probabilidad")) if snapshot[2].startswith("snapshot_telegram") else None
        if p is None:
            p = numero(r.get("probabilidad"))
        if p is None or not 0 < p < 100:
            continue
        fid = str(r.get("fixture_id") or "").strip()
        mercado = str(r.get("mercado") or "").strip().casefold()
        clave = (fid, mercado)
        if clave in vistos:
            continue
        vistos.add(clave)
        salida.append({
            **r, "_p": p / 100, "_cuota": snapshot[0], "_y": int(r["acierto"]),
            "_snapshot_en": snapshot[1], "_fuente_snapshot": snapshot[2],
        })
    return salida



def registros_telegram_sin_hora(datos):
    """Métricas provisionales: cuota guardada y resultado cerrado, pero sin sello de captura.

    Se mantienen separadas del rendimiento verificable. Nunca se atribuye la hora
    de envío a la captura de cuota ni se usa una cuota actual para completar el dato.
    """
    registros = datos.get("registros", []) if isinstance(datos, dict) else []
    salida, vistos = [], set()
    for r in registros if isinstance(registros, list) else []:
        if not isinstance(r, dict):
            continue
        es_telegram = (
            r.get("origen") == "Telegram"
            or r.get("telegram_enviado") is True
            or r.get("modelo_origen") == "Oportunidad enviada por Telegram"
        )
        if not es_telegram or r.get("estado") not in ("Acertada", "Fallida"):
            continue
        if not isinstance(r.get("acierto"), bool):
            continue
        if seleccionar_snapshot(r) is not None:
            continue
        if str(r.get("cuota_betano_estado") or "").strip().lower() != "confirmada":
            continue
        cuota = numero(r.get("telegram_cuota_betano"))
        if cuota is None:
            cuota = numero(r.get("cuota_betano"))
        prob = numero(r.get("telegram_probabilidad"))
        if prob is None:
            prob = numero(r.get("probabilidad"))
        if cuota is None or cuota <= 1 or prob is None or not 0 < prob < 100:
            continue
        fid = str(r.get("fixture_id") or "").strip()
        mercado = str(r.get("mercado") or "").strip().casefold()
        clave = (fid, mercado)
        if clave in vistos:
            continue
        vistos.add(clave)
        salida.append({
            **r,
            "_p": prob / 100,
            "_cuota": cuota,
            "_y": int(r["acierto"]),
        })
    return salida


def registros_telegram_pendientes_con_snapshot(datos):
    """Cuenta alertas Telegram aún abiertas con cuota y captura verificables.

    No las mezcla con el ROI: todavía no tienen resultado y no deben contarse
    como aciertos ni fallos.
    """
    registros = datos.get("registros", []) if isinstance(datos, dict) else []
    salida, vistos = [], set()
    for r in registros if isinstance(registros, list) else []:
        if not isinstance(r, dict) or r.get("estado") != "Pendiente":
            continue
        es_telegram = (
            r.get("origen") == "Telegram"
            or r.get("telegram_enviado") is True
            or r.get("modelo_origen") == "Oportunidad enviada por Telegram"
        )
        if not es_telegram:
            continue
        if str(r.get("cuota_betano_estado") or "").strip().lower() != "confirmada":
            continue
        snapshot = seleccionar_snapshot(r)
        if snapshot is None:
            continue
        prob = numero(r.get("telegram_probabilidad"))
        if prob is None:
            prob = numero(r.get("probabilidad"))
        if prob is None or not 0 < prob < 100:
            continue
        fid = str(r.get("fixture_id") or "").strip()
        mercado = str(r.get("mercado") or "").strip()
        clave = (fid, mercado.casefold())
        if clave in vistos:
            continue
        vistos.add(clave)
        salida.append({
            "fixture_id": r.get("fixture_id"),
            "partido": "{} - {}".format(r.get("local", "Local"), r.get("visitante", "Visitante")),
            "mercado": mercado,
            "probabilidad_pct": prob,
            "cuota": snapshot[0],
            "captura_en": snapshot[1],
            "enviada_en": r.get("telegram_enviado_en"),
            "estado": "Pendiente",
        })
    salida.sort(key=lambda x: (x.get("enviada_en") or "", str(x.get("fixture_id") or "")))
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
    roi = sum((r["_cuota"] - 1) if r["_y"] else -1 for r in registros) / n * 100
    ev = sum(r["_p"] * r["_cuota"] - 1 for r in registros) / n * 100
    return {
        "muestra": n,
        "aciertos": wins,
        "fallos": n - wins,
        "acierto_observado_pct": round(wins / n * 100, 2),
        "probabilidad_media_pct": round(sum(r["_p"] for r in registros) / n * 100, 2),
        "cuota_media": round(sum(r["_cuota"] for r in registros) / n, 3),
        "acierto_necesario_pct": round(sum(1 / r["_cuota"] for r in registros) / n * 100, 2),
        "valor_esperado_medio_pct": round(ev, 2),
        "roi_unidad_pct": round(roi, 2),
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


def agrupar_por_mercado(registros):
    """Separa mercados exactos para evitar que el rendimiento global oculte pérdidas."""
    grupos = {}
    for registro in registros:
        nombre = str(registro.get("mercado") or "Mercado sin nombre").strip()
        grupos.setdefault(nombre, []).append(registro)
    salida = {}
    for nombre, filas in sorted(grupos.items(), key=lambda par: (-len(par[1]), par[0].casefold())):
        salida[nombre] = {
            "global": metricas(filas),
            "por_rango_cuota": agrupar_rangos(filas, RANGOS_CUOTA, "cuota"),
        }
    return salida


def analizar(datos):
    cerrados = [
        r for r in (datos.get("registros", []) if isinstance(datos, dict) else [])
        if isinstance(r, dict) and r.get("estado") in ("Acertada", "Fallida")
        and isinstance(r.get("acierto"), bool)
    ]
    evaluables = registros_cerrados(datos)
    telegram = [r for r in evaluables if r["_fuente_snapshot"].startswith("snapshot_telegram")]
    motor = [r for r in evaluables if r["_fuente_snapshot"] == "snapshot_motor"]
    telegram_sin_hora = registros_telegram_sin_hora(datos)
    telegram_pendientes = registros_telegram_pendientes_con_snapshot(datos)
    return {
        "version": 4,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "fuente": "datos/auditoria_predicciones.json",
        "casa": "Betano",
        "criterio": (
            "Solo resultados cerrados con cuota confirmada y timestamp verificable. "
            "Para Telegram se usa el snapshot guardado al envío y se exige proximidad "
            "máxima de 20 minutos entre captura y envío. Para el motor, entre captura "
            "y generación. No se reutilizan cuotas actuales en partidos pasados."
        ),
        "total_cerrados_con_resultado": len(cerrados),
        "total_cerrados_con_cuota_y_hora_verificables": len(evaluables),
        "telegram_con_snapshot_verificable": len(telegram),
        "telegram_pendientes_con_snapshot_verificable": {
            "muestra": len(telegram_pendientes),
            "por_rango_cuota": {
                etiqueta: sum(minimo <= r["cuota"] < maximo for r in telegram_pendientes)
                for etiqueta, minimo, maximo in RANGOS_CUOTA
            },
            "registros": telegram_pendientes,
            "nota": (
                "Alertas Telegram enviadas con cuota y hora de captura verificables, "
                "pero aún pendientes de resultado. No forman parte del ROI hasta cerrarse."
            ),
        },
        "telegram_con_cuota_confirmada_pero_sin_hora_captura": {
            "muestra": len(telegram_sin_hora),
            "metricas_provisionales_no_verificadas": metricas(telegram_sin_hora),
            "por_rango_cuota": agrupar_rangos(telegram_sin_hora, RANGOS_CUOTA, "cuota"),
            "por_mercado": agrupar_por_mercado(telegram_sin_hora),
            "nota": (
                "Cuotas registradas como confirmadas, pero sin timestamp de captura. "
                "Se muestran solo como diagnóstico provisional; no forman parte del ROI "
                "verificado ni justifican cambios de filtros."
            ),
        },
        "snapshots_excluidos_por_falta_de_hora_o_desfase": max(0, len(cerrados) - len(evaluables)),
        # Poblaciones separadas: el rendimiento general no debe ocultar
        # el comportamiento de los avisos realmente enviados por Telegram.
        "global": metricas(evaluables),
        "por_rango_cuota": agrupar_rangos(evaluables, RANGOS_CUOTA, "cuota"),
        "por_rango_probabilidad": agrupar_rangos(evaluables, RANGOS_PROBABILIDAD, "probabilidad"),
        "por_mercado": agrupar_por_mercado(evaluables),
        "telegram_verificado": {
            "muestra": len(telegram),
            "global": metricas(telegram),
            "por_rango_cuota": agrupar_rangos(telegram, RANGOS_CUOTA, "cuota"),
            "por_rango_probabilidad": agrupar_rangos(telegram, RANGOS_PROBABILIDAD, "probabilidad"),
            "por_mercado": agrupar_por_mercado(telegram),
        },
        "motor_verificado": {
            "muestra": len(motor),
            "global": metricas(motor),
            "por_rango_cuota": agrupar_rangos(motor, RANGOS_CUOTA, "cuota"),
            "por_rango_probabilidad": agrupar_rangos(motor, RANGOS_PROBABILIDAD, "probabilidad"),
            "por_mercado": agrupar_por_mercado(motor),
        },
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
            "nota": "El EV usa la probabilidad registrada; no garantiza rentabilidad. No se habilitan cambios sin muestra y validación temporal.",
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
    print("Con cuota y hora verificables:", resultado["total_cerrados_con_cuota_y_hora_verificables"])
    print("ROI histórico:", resultado["global"]["roi_unidad_pct"])
    print("Decisiones automáticas: desactivadas; filtros Telegram intactos.")


if __name__ == "__main__":
    main()
