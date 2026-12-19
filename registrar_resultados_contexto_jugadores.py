#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Añade resultados reales a probabilidades base; el impacto de contexto se filtra aparte.

Lee únicamente los resultados locales consolidados por seguimiento_predicciones.
No consulta APIs, no genera probabilidades experimentales y no modifica el motor.
Los resultados ya escritos nunca se sobrescriben.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from seguimiento_predicciones import construir_resultados, evaluar
from auditar_backtest_contexto_jugadores import contextos_prepartido

ROOT = Path(__file__).resolve().parent
ARCHIVO = ROOT / "datos" / "backtest_contexto_jugadores.json"

TOLERANCIA_FECHA_RESULTADO_HORAS = 6


def fechas_compatibles(fecha_snapshot, fecha_resultado):
    """Exige fechas parseables y cercanas para vincular un marcador a un snapshot."""
    if not fecha_snapshot or not fecha_resultado:
        return False
    try:
        a = datetime.fromisoformat(str(fecha_snapshot).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(fecha_resultado).replace("Z", "+00:00"))
        if a.tzinfo is None:
            a = a.replace(tzinfo=timezone.utc)
        if b.tzinfo is None:
            b = b.replace(tzinfo=timezone.utc)
        diferencia = abs((a.astimezone(timezone.utc) - b.astimezone(timezone.utc)).total_seconds())
        return diferencia <= TOLERANCIA_FECHA_RESULTADO_HORAS * 3600
    except (TypeError, ValueError, OverflowError):
        return False



def enriquecer(datos, resultados, evaluar_mercado, ahora=None):
    """Vincula por fixture_id solo si existe contexto verificable prepartido."""
    ahora = ahora or datetime.now(timezone.utc)
    if ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=timezone.utc)
    ahora = ahora.astimezone(timezone.utc)

    if not isinstance(datos, dict) or not isinstance(datos.get("registros"), list):
        raise ValueError("El histórico de snapshots tiene una estructura inválida.")
    if not isinstance(resultados, dict):
        raise ValueError("La fuente de resultados no contiene un mapa válido.")

    agregados = sin_resultado = omitidos = sin_contexto = fecha_incompatible = 0
    for fila in datos["registros"]:
        if not isinstance(fila, dict):
            omitidos += 1
            continue

        fixture = str(fila.get("fixture_id") or "").strip()
        if not fixture:
            omitidos += 1
            continue

        # El resultado real permite evaluar las probabilidades base aunque
        # falte contexto de jugadores. La auditoría de impacto mantiene su
        # filtro estricto y solo compara fixtures con contexto prepartido válido.
        if not contextos_prepartido(fila):
            sin_contexto += 1

        if fila.get("estado") == "cuarentena_fecha_incompatible":
            fecha_incompatible += 1
            continue

        resultado = resultados.get(fixture)
        if not isinstance(resultado, dict):
            sin_resultado += 1
            continue

        if not fechas_compatibles(fila.get("fecha"), resultado.get("fecha")):
            guardados_previos = fila.get("resultados")
            detalles_previos = fila.get("resultados_detalle")
            if guardados_previos or detalles_previos:
                fila["resultados_en_cuarentena"] = {
                    "motivo": "fecha_snapshot_y_fecha_resultado_no_coinciden_o_faltan",
                    "fecha_snapshot": fila.get("fecha"),
                    "fecha_resultado": resultado.get("fecha"),
                    "resultados": guardados_previos if isinstance(guardados_previos, dict) else {},
                    "resultados_detalle": detalles_previos if isinstance(detalles_previos, dict) else {},
                    "cuarentenado_en": ahora.isoformat(),
                }
            fila["resultados"] = {}
            fila["resultados_detalle"] = {}
            fila["estado"] = "cuarentena_fecha_incompatible"
            fecha_incompatible += 1
            continue

        base = fila.get("probabilidades_base")
        if not isinstance(base, dict) or not base:
            omitidos += 1
            continue

        guardados = fila.get("resultados")
        if not isinstance(guardados, dict):
            guardados = {}
            fila["resultados"] = guardados
        detalle = fila.get("resultados_detalle")
        if not isinstance(detalle, dict):
            detalle = {}
            fila["resultados_detalle"] = detalle

        for mercado in base:
            if mercado in guardados:
                continue
            try:
                acierto = evaluar_mercado(mercado, resultado)
            except (KeyError, TypeError, ValueError):
                acierto = None
            if not isinstance(acierto, bool):
                continue
            guardados[mercado] = acierto
            detalle[mercado] = {
                "fixture_id": fixture,
                "goles_local": resultado.get("goles_local"),
                "goles_visitante": resultado.get("goles_visitante"),
                "registrado_en": ahora.isoformat(),
                "fuente": "resultados_locales_consolidados",
            }
            agregados += 1

        if guardados:
            fila["estado"] = (
                "resultado_parcial" if len(guardados) < len(base)
                else "resultado_y_probabilidad_base_evaluables"
            )

    if agregados:
        datos["actualizado_resultados_en"] = ahora.isoformat()
    return {
        "resultados_mercado_agregados": agregados,
        "fixtures_sin_resultado": sin_resultado,
        "fixtures_fecha_incompatible": fecha_incompatible,
        "snapshots_sin_contexto_prepartido_valido": sin_contexto,
        "snapshots_omitidos": omitidos,
        "snapshots_totales": len(datos["registros"]),
    }


def main():
    if not ARCHIVO.exists():
        raise SystemExit(f"No existe {ARCHIVO}; no se crea un histórico vacío.")
    try:
        datos = json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"No se puede leer el histórico sin riesgo: {exc}") from exc

    resultados = construir_resultados()
    resumen = enriquecer(datos, resultados, evaluar)
    temporal = ARCHIVO.with_suffix(ARCHIVO.suffix + ".tmp")
    temporal.write_text(
        json.dumps(datos, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporal.replace(ARCHIVO)
    print(json.dumps(resumen, ensure_ascii=False))


if __name__ == "__main__":
    main()
