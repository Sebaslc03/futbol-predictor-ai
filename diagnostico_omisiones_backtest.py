#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnóstico offline P0 de disponibilidad del modelo por familia.

Instrumenta temporalmente las funciones de análisis durante el backtest existente.
No modifica sus reglas, no consulta API y no altera el artefacto v3.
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


def clave(local, visitante, fecha, liga):
    fecha = fecha.isoformat() if isinstance(fecha, datetime) else str(fecha)
    return str(local), str(visitante), fecha, str(liga)


def motivos_muestra(resultado, familia):
    muestras = resultado.get("muestras") or {}
    minimo_equipo = (motor.MIN_PARTIDOS_CORNERS_EQUIPO if familia == "corners"
                     else motor.MIN_PARTIDOS_EQUIPO)
    minimo_referencia = (motor.MIN_PARTIDOS_CORNERS_REFERENCIA if familia == "corners"
                         else motor.MIN_PARTIDOS_REFERENCIA)
    fallos = []
    if int(muestras.get("local") or 0) < minimo_equipo:
        fallos.append("muestra_local_insuficiente")
    if int(muestras.get("visitante") or 0) < minimo_equipo:
        fallos.append("muestra_visitante_insuficiente")
    if int(muestras.get("referencia") or 0) < minimo_referencia:
        fallos.append("referencia_insuficiente")
    return fallos or ["modelo_no_disponible_pese_a_muestras_minimas"]


def ejecutar(datos):
    brutos = datos if isinstance(datos, list) else datos.get("partidos", [])
    objetivos = []
    normalizados_sin_estadisticas = 0
    registros_no_normalizables = 0
    registros_duplicados_fixture_omitidos = 0
    fixtures_vistos = set()
    for bruto in brutos:
        partido = motor.normalizar_historico(bruto)
        if partido is None:
            registros_no_normalizables += 1
            continue
        if not partido.get("estadisticas"):
            normalizados_sin_estadisticas += 1
            continue
        fixture_id = partido.get("fixture_id")
        if fixture_id is not None:
            fixture_key = str(fixture_id)
            if fixture_key in fixtures_vistos:
                registros_duplicados_fixture_omitidos += 1
                continue
            fixtures_vistos.add(fixture_key)
        k = clave(partido["local_id"], partido["visitante_id"],
                  partido["fecha"], partido.get("liga_id"))
        objetivos.append(partido)

    # El backtest ordena por fecha y fixture_id antes de evaluar. Se replica
    # ese orden para asociar cada llamada al objetivo correcto, incluso cuando
    # dos fixtures sin ID comparten equipos, fecha y competición.
    objetivos.sort(key=lambda p: (p["fecha"], str(p.get("fixture_id") or "")))

    llamadas = defaultdict(list)
    corners_original = motor.analizar_corners
    conteo_original = motor.analizar_conteo

    def analizar_corners(*args, **kwargs):
        resultado = corners_original(*args, **kwargs)
        k = clave(args[0], args[1], args[2], args[3])
        # Cada llamada de córners inicia el grupo de un objetivo. El backtest
        # ejecuta este análisis una vez por partido antes de los otros conteos.
        llamadas[k].append({"corners": resultado})
        return resultado

    def analizar_conteo(*args, **kwargs):
        resultado = conteo_original(*args, **kwargs)
        k = clave(args[0], args[1], args[2], args[3])
        campo = args[4]
        familia = next((nombre for nombre, (_, campo_familia) in FAMILIAS.items()
                        if campo_familia == campo), None)
        if familia:
            if llamadas[k]:
                llamadas[k][-1][familia] = resultado
            else:
                # Salvaguarda diagnóstica: registra la llamada sin asociarla
                # silenciosamente a otro fixture.
                llamadas[k].append({familia: resultado})
        return resultado

    motor.analizar_corners = analizar_corners
    motor.analizar_conteo = analizar_conteo
    try:
        informe = backtest.ejecutar_backtest(datos)
    finally:
        motor.analizar_corners = corners_original
        motor.analizar_conteo = conteo_original

    resumen = {}
    objetivos_sin_llamadas = 0
    llamadas_faltantes_por_familia = Counter()
    for familia, (nombre, campo) in FAMILIAS.items():
        resumen[familia] = {
            "nombre": nombre, "objetivos_evaluados": 0,
            "estadistica_ambos_lados": 0, "estadistica_solo_local": 0,
            "estadistica_solo_visitante": 0, "estadistica_ningun_lado": 0,
            "modelo_disponible": 0, "modelo_no_disponible": 0,
            "fallback_equipo_otras_competiciones": 0, "fallback_referencia_global": 0,
            "motivos_modelo": Counter(), "por_competicion": defaultdict(Counter),
            "por_equipo": defaultdict(Counter),
        }

    for partido in objetivos:
        k = clave(partido["local_id"], partido["visitante_id"],
                  partido["fecha"], partido.get("liga_id"))
        grupos = llamadas.get(k, [])
        llamadas_objetivo = grupos.pop(0) if grupos else {}
        if not llamadas_objetivo:
            objetivos_sin_llamadas += 1
        for familia_esperada in FAMILIAS:
            if familia_esperada not in llamadas_objetivo:
                llamadas_faltantes_por_familia[familia_esperada] += 1
        liga = str(partido.get("liga_id") or "sin_liga")
        est = partido.get("estadisticas") or {}
        for familia, (_, campo) in FAMILIAS.items():
            fila = resumen[familia]
            fila["objetivos_evaluados"] += 1
            local = motor.numero((est.get("local") or {}).get(campo))
            visitante = motor.numero((est.get("visitante") or {}).get(campo))
            if local is not None and visitante is not None:
                fila["estadistica_ambos_lados"] += 1
            elif local is not None:
                fila["estadistica_solo_local"] += 1
            elif visitante is not None:
                fila["estadistica_solo_visitante"] += 1
            else:
                fila["estadistica_ningun_lado"] += 1

        for familia, resultado in llamadas_objetivo.items():
            fila = resumen.get(familia)
            if fila is None:
                continue
            cont = fila["por_competicion"][liga]
            if resultado.get("disponible"):
                fila["modelo_disponible"] += 1
                cont["modelo_disponible"] += 1
                muestras = resultado.get("muestras") or {}
                if muestras.get("origen_equipo") == "otras_competiciones_mismo_rol":
                    fila["fallback_equipo_otras_competiciones"] += 1
                    cont["fallback_equipo_otras_competiciones"] += 1
                if muestras.get("origen_referencia") == "global":
                    fila["fallback_referencia_global"] += 1
                    cont["fallback_referencia_global"] += 1
            else:
                fila["modelo_no_disponible"] += 1
                cont["modelo_no_disponible"] += 1
                for motivo in motivos_muestra(resultado, familia):
                    fila["motivos_modelo"][motivo] += 1
                    cont[motivo] += 1
                muestras = resultado.get("muestras") or {}
                local_n = int(muestras.get("local") or 0)
                visitante_n = int(muestras.get("visitante") or 0)
                referencia_n = int(muestras.get("referencia") or 0)
                fila["por_equipo"][k[0]]["objetivo_local"] += 1
                fila["por_equipo"][k[1]]["objetivo_visitante"] += 1
                fila["por_equipo"][k[0]]["muestras_local_acumuladas"] += local_n
                fila["por_equipo"][k[1]]["muestras_visitante_acumuladas"] += visitante_n
                minimo_equipo = (motor.MIN_PARTIDOS_CORNERS_EQUIPO if familia == "corners"
                                 else motor.MIN_PARTIDOS_EQUIPO)
                minimo_referencia = (motor.MIN_PARTIDOS_CORNERS_REFERENCIA if familia == "corners"
                                     else motor.MIN_PARTIDOS_REFERENCIA)
                if local_n < minimo_equipo:
                    fila["por_equipo"][k[0]]["local_insuficiente"] += 1
                if visitante_n < minimo_equipo:
                    fila["por_equipo"][k[1]]["visitante_insuficiente"] += 1
                if referencia_n < minimo_referencia:
                    fila["por_equipo"][k[0]]["referencia_insuficiente_en_partido"] += 1
                    fila["por_equipo"][k[1]]["referencia_insuficiente_en_partido"] += 1

    familias = {}
    for familia, fila in resumen.items():
        familias[familia] = {
            k: v for k, v in fila.items()
            if k not in ("motivos_modelo", "por_competicion", "por_equipo")
        }
        familias[familia]["motivos_modelo"] = dict(fila["motivos_modelo"])
        familias[familia]["por_competicion"] = {
            liga: dict(contadores) for liga, contadores in fila["por_competicion"].items()
        }
        familias[familia]["por_equipo"] = {
            equipo: dict(contadores) for equipo, contadores in fila["por_equipo"].items()
        }

    return {
        "version": 2,
        "tipo": "diagnostico_offline_solo_lectura",
        "partidos_con_estadisticas_normalizados": len(objetivos),
        "objetivos_sin_llamadas_motor": objetivos_sin_llamadas,
        "llamadas_faltantes_por_familia": dict(llamadas_faltantes_por_familia),
        "llamadas_motor_sin_objetivo": sum(len(grupos) for grupos in llamadas.values()),
        "partidos_con_pronostico_backtest": informe.get("partidos_con_pronosticos_generados", 0),
        "partidos_sin_pronostico_backtest": informe.get("partidos_sin_muestra_suficiente", 0),
        "registros_fuente_no_normalizables": registros_no_normalizables,
        "partidos_normalizados_sin_estadisticas": normalizados_sin_estadisticas,
        "registros_duplicados_fixture_omitidos": registros_duplicados_fixture_omitidos,
        "familias": familias,
        "limitaciones": [
            "La asociación de llamadas replica el orden cronológico y el primer registro por fixture_id del backtest; las claves repetidas se consumen como cola, no se colapsan en un diccionario.",
            "Los objetivos evaluados son partidos normalizados con al menos una estadística, igual que la entrada efectiva del backtest; la completitud se informa por familia y por lado.",
            "Los contadores de llamadas sin objetivo permiten detectar cualquier desalineación entre el instrumento y el backtest.",
            "La completitud del dato objetivo no equivale a antecedentes suficientes para predecir.",
            "Los motivos describen los contadores devueltos por el motor; no prueban por sí solos fallos de continuidad de IDs.",
            "Las líneas Más/Menos comparten el mismo partido y no son observaciones independientes.",
            "capturado_en no reconstruye la hora real de observación del proveedor.",
            "No modifica el backtest v3, el motor, Telegram ni calibracion_probabilidades.json."
        ]
    }


def main():
    if not ENTRADA.exists():
        raise SystemExit(f"Falta el histórico requerido: {ENTRADA}")
    datos = json.loads(ENTRADA.read_text(encoding="utf-8"))
    resultado = ejecutar(datos)
    SALIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Diagnóstico P0 generado:", SALIDA)
    for fila in resultado["familias"].values():
        print(f"{fila['nombre']}: {fila['modelo_disponible']} disponibles; "
              f"{fila['modelo_no_disponible']} no disponibles; "
              f"estadística completa en {fila['estadistica_ambos_lados']} objetivos")


if __name__ == "__main__":
    main()
