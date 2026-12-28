#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnóstico offline P0 de omisiones por familia del backtest estadístico.

No consulta API, no modifica el backtest ni escribe sobre sus artefactos.
Ejecutar: python diagnostico_omisiones_backtest.py
"""
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import backtest_estadisticas as backtest
import motor_predicciones as motor

ENTRADA = Path("datos/historico_resultados.json")
SALIDA = Path("datos/diagnostico_omisiones_backtest.json")
FAMILIAS = {
    "corners": ("Córners", "corners"),
    "tarjetas_amarillas": ("Amarillas", "amarillas"),
    "tiros_a_puerta": ("Tiros a puerta", "tiros_arco"),
    "tiros_totales": ("Tiros totales", "tiros_totales"),
    "faltas": ("Faltas", "faltas"),
}


def clave_partido(local_id, visitante_id, fecha, liga_id):
    if isinstance(fecha, datetime):
        fecha = fecha.isoformat()
    return (str(local_id), str(visitante_id), str(fecha), str(liga_id))


def clasificar_fallo(analisis):
    muestras = analisis.get("muestras") or {}
    local = int(muestras.get("local") or 0)
    visitante = int(muestras.get("visitante") or 0)
    referencia = int(muestras.get("referencia") or 0)
    fallos = []
    if local < 3:
        fallos.append("muestra_local_insuficiente")
    if visitante < 3:
        fallos.append("muestra_visitante_insuficiente")
    if referencia < 8:
        fallos.append("referencia_competicion_insuficiente")
    if not fallos:
        fallos.append("calculo_no_disponible_con_muestras_minimas")
    return fallos


def ejecutar(datos):
    brutos = datos if isinstance(datos, list) else datos.get("partidos", [])
    objetivos = {}
    for bruto in brutos:
        partido = motor.normalizar_historico(bruto)
        if not partido:
            continue
        fecha = partido.get("fecha")
        if not isinstance(fecha, datetime):
            continue
        key = clave_partido(partido["local_id"], partido["visitante_id"],
                            fecha, partido.get("liga_id"))
        objetivos[key] = partido

    capturas = defaultdict(list)
    originales = {
        "corners": motor.analizar_corners,
        "conteo": motor.analizar_conteo,
    }

    def envolver_corners(*args, **kwargs):
        resultado = originales["corners"](*args, **kwargs)
        key = clave_partido(args[0], args[1], args[2], args[3])
        capturas[key].append(("corners", resultado))
        return resultado

    def envolver_conteo(*args, **kwargs):
        resultado = originales["conteo"](*args, **kwargs)
        key = clave_partido(args[0], args[1], args[2], args[3])
        campo = args[4]
        familia = next((k for k, (_, c) in FAMILIAS.items() if c == campo), campo)
        capturas[key].append((familia, resultado))
        return resultado

    motor.analizar_corners = envolver_corners
    motor.analizar_conteo = envolver_conteo
    try:
        informe = backtest.ejecutar_backtest(datos)
    finally:
        motor.analizar_corners = originales["corners"]
        motor.analizar_conteo = originales["conteo"]

    resumen = {
        k: {"nombre": nombre, "evaluados": 0, "disponibles": 0,
            "sin_estadistica_ambos_lados": 0, "solo_local": 0,
            "solo_visitante": 0, "fallos": Counter(), "por_competicion": defaultdict(Counter)}
        for k, (nombre, _) in FAMILIAS.items()
    }
    partidos_con_stats = 0
    for key, partido in objetivos.items():
        estadisticas = partido.get("estadisticas") or {}
        if not estadisticas:
            continue
        partidos_con_stats += 1
        liga = str(partido.get("liga_id") or "sin_liga")
        for familia, (_, campo) in FAMILIAS.items():
            fila = resumen[familia]
            fila["evaluados"] += 1
            local = (estadisticas.get("local") or {}).get(campo)
            visitante = (estadisticas.get("visitante") or {}).get(campo)
            tiene_local = local is not None
            tiene_visitante = visitante is not None
            if not tiene_local and not tiene_visitante:
                fila["sin_estadistica_ambos_lados"] += 1
                fila["fallos"]["estadistica_ambos_lados_ausente"] += 1
                fila["por_competicion"][liga]["estadistica_ambos_lados_ausente"] += 1
            elif tiene_local and not tiene_visitante:
                fila["solo_local"] += 1
                fila["fallos"]["estadistica_solo_local"] += 1
                fila["por_competicion"][liga]["estadistica_solo_local"] += 1
            elif tiene_visitante and not tiene_local:
                fila["solo_visitante"] += 1
                fila["fallos"]["estadistica_solo_visitante"] += 1
                fila["por_competicion"][liga]["estadistica_solo_visitante"] += 1

        for familia, analisis in capturas.get(key, []):
            if familia not in resumen:
                continue
            fila = resumen[familia]
            if analisis.get("disponible"):
                fila["disponibles"] += 1
                fila["por_competicion"][liga]["disponible"] += 1
            else:
                causas = clasificar_fallo(analisis)
                for causa in causas:
                    fila["fallos"][causa] += 1
                    fila["por_competicion"][liga][causa] += 1

    familias = {}
    for clave, fila in resumen.items():
        familias[clave] = {
            "nombre": fila["nombre"],
            "evaluados": fila["evaluados"],
            "modelo_disponible": fila["modelo_disponible"],\n            "objetivo_completo": fila["objetivo_completo"],\n            "evaluable": fila["evaluable"],
            "sin_estadistica_ambos_lados": fila["sin_estadistica_ambos_lados"],
            "solo_local": fila["solo_local"],
            "solo_visitante": fila["solo_visitante"],
            "no_disponibles_por_modelo": max(0, fila["evaluados"] - fila["modelo_disponible"]),
            "motivos": dict(fila["fallos"]),
            "por_competicion": {liga: dict(contadores)
                                for liga, contadores in fila["por_competicion"].items()},
        }
    return {
        "version": 1,
        "tipo": "diagnostico_offline_solo_lectura",
        "fuente": str(ENTRADA),
        "partidos_con_estadisticas_normalizados": partidos_con_stats,
        "partidos_con_pronosticos_backtest": informe.get("partidos_con_pronosticos_generados", 0),
        "partidos_sin_pronostico_backtest": informe.get("partidos_sin_muestra_suficiente", 0),
        "familias": familias,
        "limitaciones": [
            "Los contadores por familia no son muestras independientes entre líneas Más/Menos.",
            "La disponibilidad de estadística objetivo y la disponibilidad del modelo son puertas distintas.",
            "Los motivos de muestra se derivan de los conteos que devuelve el motor; no prueban por sí solos la causa raíz de continuidad de IDs.",
            "El archivo histórico no permite reconstruir la hora real de observación del proveedor cuando solo existe capturado_en.",
            "No modifica el backtest v3, el motor, Telegram ni calibracion_probabilidades.json.",
        ],
    }


def main():
    if not ENTRADA.exists():
        raise SystemExit(f"Falta {ENTRADA}")
    datos = json.loads(ENTRADA.read_text(encoding="utf-8"))
    resultado = ejecutar(datos)
    SALIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Diagnóstico P0 generado:", SALIDA)
    print("Partidos con estadísticas:", resultado["partidos_con_estadisticas_normalizados"])
    for fila in resultado["familias"].values():
        print(f"{fila['nombre']}: modelo disponible {fila['modelo_disponible']}/{fila['evaluados']}; "
              f"objetivo completo {fila['objetivo_completo']}; evaluable {fila['evaluable']}")


if __name__ == "__main__":
    main()
