#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluación walk-forward del impacto de jugadores, aislada del motor en vivo.

Solo compara probabilidades base y experimentales previamente registradas.
No consulta APIs, no calcula ajustes, no activa calibraciones ni modifica VORTEX.
Cada fotografía y cada modelo experimental deben ser anteriores al inicio del fixture.
"""
import json
import math
from datetime import datetime, timezone
from pathlib import Path

ARCHIVO_ENTRADA = Path("datos/backtest_contexto_jugadores.json")
ARCHIVO_SALIDA = Path("datos/backtest_impacto_jugadores_resultado.json")
MIN_TRAIN = 100
MIN_TEST = 50
MIN_IMPROVEMENT = 0.02


def fecha(valor):
    try:
        dato = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return dato.replace(tzinfo=timezone.utc) if dato.tzinfo is None else dato.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def numero_probabilidad(valor):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    valor = float(valor)
    return valor if math.isfinite(valor) and 0 < valor < 100 else None


def validar_registros(datos):
    """Conserva pares completos, únicos y sin información posterior al partido."""
    brutos = datos.get("registros", []) if isinstance(datos, dict) else []
    if not isinstance(brutos, list):
        return []
    salida, vistos = [], set()
    for fila in brutos:
        if not isinstance(fila, dict):
            continue
        fixture = str(fila.get("fixture_id") or "").strip()
        kickoff = fecha(fila.get("fecha"))
        captura = fecha(fila.get("contexto_capturado_en"))
        generado = fecha(fila.get("modelo_generado_en"))
        entrenado = fecha(fila.get("modelo_entrenado_hasta"))
        base = fila.get("probabilidades_base")
        experimental = fila.get("probabilidades_experimentales")
        resultados = fila.get("resultados")
        if not fixture or not kickoff or not captura or not generado or not entrenado:
            continue
        if captura >= kickoff or generado >= kickoff or entrenado >= kickoff:
            continue
        if not isinstance(base, dict) or not isinstance(experimental, dict) or not isinstance(resultados, dict):
            continue
        mercados = set(base) & set(experimental) & set(resultados)
        pares = {}
        for mercado in mercados:
            p0 = numero_probabilidad(base.get(mercado))
            p1 = numero_probabilidad(experimental.get(mercado))
            acierto = resultados.get(mercado)
            if p0 is None or p1 is None or not isinstance(acierto, bool):
                continue
            clave = (fixture, str(mercado))
            if clave in vistos:
                continue
            vistos.add(clave)
            pares[str(mercado)] = {
                "base": p0 / 100.0,
                "experimental": p1 / 100.0,
                "acierto": int(acierto),
            }
        if pares:
            salida.append({
                "fixture_id": fixture,
                "fecha": kickoff,
                "pares": pares,
            })
    salida.sort(key=lambda x: (x["fecha"], x["fixture_id"]))
    return salida


def brier(observaciones, clave):
    if not observaciones:
        return None
    return sum((fila[clave] - fila["acierto"]) ** 2 for fila in observaciones) / len(observaciones)


def log_loss(observaciones, clave):
    if not observaciones:
        return None
    eps = 1e-15
    return -sum(
        y * math.log(max(eps, min(1 - eps, fila[clave])))
        + (1 - y) * math.log(max(eps, min(1 - eps, 1 - fila[clave])))
        for fila in observaciones
        for y in [fila["acierto"]]
    ) / len(observaciones)


def evaluar(datos):
    registros = validar_registros(datos)
    mercados = sorted({m for r in registros for m in r["pares"]})
    salida = {}
    total_pares = 0
    mercados_validados = 0

    for mercado in mercados:
        observaciones = [
            {"fixture_id": r["fixture_id"], "fecha": r["fecha"], **r["pares"][mercado]}
            for r in registros if mercado in r["pares"]
        ]
        corte = int(len(observaciones) * 0.8)
        entrenamiento, prueba = observaciones[:corte], observaciones[corte:]
        brier_base = brier(prueba, "base")
        brier_exp = brier(prueba, "experimental")
        mejora = ((brier_base - brier_exp) / brier_base) if brier_base and brier_base > 0 else None
        validado = bool(
            len(entrenamiento) >= MIN_TRAIN
            and len(prueba) >= MIN_TEST
            and mejora is not None
            and mejora >= MIN_IMPROVEMENT
        )
        total_pares += len(observaciones)
        mercados_validados += int(validado)
        if validado:
            motivo = "Mejora Brier >= 2% en bloque temporal reservado; requiere revisión adicional antes de cualquier activación."
        elif len(entrenamiento) < MIN_TRAIN or len(prueba) < MIN_TEST:
            motivo = "Muestra insuficiente; no se valida impacto."
        else:
            motivo = "No mejora Brier al menos 2% en la prueba temporal; se rechaza el ajuste."
        salida[mercado] = {
            "muestra_total": len(observaciones),
            "muestra_entrenamiento": len(entrenamiento),
            "muestra_prueba_temporal": len(prueba),
            "brier_base_prueba": round(brier_base, 6) if brier_base is not None else None,
            "brier_experimental_prueba": round(brier_exp, 6) if brier_exp is not None else None,
            "log_loss_base_prueba": round(log_loss(prueba, "base"), 6) if prueba else None,
            "log_loss_experimental_prueba": round(log_loss(prueba, "experimental"), 6) if prueba else None,
            "mejora_brier_relativa": round(mejora, 4) if mejora is not None else None,
            "validacion_superada": validado,
            "ajuste_en_vivo_activado": False,
            "motivo": motivo,
        }

    return {
        "version": 1,
        "metodo": "comparación pareada walk-forward; separación cronológica 80/20",
        "registros_validos": len(registros),
        "pares_evaluados": total_pares,
        "mercados_evaluados": len(salida),
        "mercados_que_superan_prueba": mercados_validados,
        "minimos": {
            "entrenamiento_por_mercado": MIN_TRAIN,
            "prueba_temporal_por_mercado": MIN_TEST,
            "mejora_brier_relativa": MIN_IMPROVEMENT,
        },
        "estado": "requiere_revision" if mercados_validados else "sin_validacion",
        "ajuste_en_vivo_activado": False,
        "mercados": salida,
        "limitaciones": [
            "La fuente debe contener snapshots de jugadores y probabilidades generadas antes del kickoff.",
            "El modelo experimental debe haber sido entrenado solo con datos anteriores al fixture.",
            "La prueba temporal final no se usa para entrenar ni seleccionar el ajuste.",
            "Una mejora estadística no demuestra rentabilidad: se requieren cuotas prepartido verificadas y ROI separado.",
            "Este módulo no consulta APIs, no modifica probabilidades en vivo ni activa ajustes automáticamente.",
        ],
    }


def main():
    if not ARCHIVO_ENTRADA.exists():
        raise SystemExit(
            f"Falta {ARCHIVO_ENTRADA}. No se puede evaluar impacto sin snapshots prepartido vinculados a resultados."
        )
    datos = json.loads(ARCHIVO_ENTRADA.read_text(encoding="utf-8"))
    resultado = evaluar(datos)
    ARCHIVO_SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO_SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_SALIDA)
    print("Pares evaluados:", resultado["pares_evaluados"])
    print("Mercados que superan la prueba:", resultado["mercados_que_superan_prueba"])
    print("Ajuste en vivo activado:", resultado["ajuste_en_vivo_activado"])
    print("Resultado independiente:", ARCHIVO_SALIDA)


if __name__ == "__main__":
    main()
