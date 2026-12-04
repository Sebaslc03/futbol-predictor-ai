#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Motor de predicciones de FÚTBOL PREDICTOR AI.
Modelo experimental de goles (Poisson) y córners (Poisson ajustado).
Solo utiliza estadísticas presentes en el historial; no inventa datos.
"""

import json
import math
import sys
from pathlib import Path
from datetime import datetime, timezone

CARPETA = Path("datos")
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_SALIDA = CARPETA / "predicciones.json"

MAX_PARTIDOS_EQUIPO = 10
MIN_PARTIDOS_EQUIPO = 5
MIN_PARTIDOS_REFERENCIA = 15
MIN_PARTIDOS_CORNERS_EQUIPO = 5
MIN_PARTIDOS_CORNERS_GLOBAL = 15
UMBRAL_PROBABILIDAD = 0.70
FUERZA_AJUSTE = 4


def cargar_json(ruta):
    if not ruta.exists():
        raise FileNotFoundError(f"No existe el archivo: {ruta}")
    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def convertir_fecha(fecha):
    if not fecha:
        return None
    try:
        resultado = datetime.fromisoformat(str(fecha).replace("Z", "+00:00"))
        if resultado.tzinfo is None:
            resultado = resultado.replace(tzinfo=timezone.utc)
        return resultado.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def numero(valor):
    """Convierte valores numéricos seguros; devuelve None si no hay dato."""
    if valor is None or isinstance(valor, bool):
        return None
    try:
        valor = float(valor)
        if not math.isfinite(valor) or valor < 0:
            return None
        return valor
    except (TypeError, ValueError):
        return None


def promedio(valores):
    valores_validos = [numero(v) for v in valores]
    valores_validos = [v for v in valores_validos if v is not None]
    return sum(valores_validos) / len(valores_validos) if valores_validos else 0.0


def poisson(lam, max_valor=20):
    lam = max(0.001, float(lam))
    probabilidades = []
    p = math.exp(-lam)
    probabilidades.append(p)
    for k in range(1, max_valor + 1):
        p = p * lam / k
        probabilidades.append(p)
    # Agrupa la cola restante en el último valor para que la suma sea 1.
    suma = sum(probabilidades)
    probabilidades[-1] += max(0.0, 1.0 - suma)
    return probabilidades


def calcular_probabilidad_over_under(media_esperada, linea):
    """Para líneas .5, over significa superar la parte entera de la línea."""
    if media_esperada <= 0:
        return 0.0, 1.0
    distribucion = poisson(media_esperada, max(20, int(linea) + 10))
    limite = int(linea)
    prob_under = sum(distribucion[:limite + 1])
    prob_over = max(0.0, 1.0 - prob_under)
    return prob_over, prob_under


def cuota_justa(probabilidad):
    return round(1.0 / probabilidad, 2) if probabilidad and probabilidad > 0 else None


def media_ajustada(registros, campo, referencia, fuerza=FUERZA_AJUSTE):
    valores = [numero(r.get(campo)) for r in registros]
    valores = [v for v in valores if v is not None]
    if not valores:
        return referencia
    return (sum(valores) + fuerza * referencia) / (len(valores) + fuerza)


def obtener_muestra(historial_equipos, equipo_id, fecha_partido, rol):
    registros = historial_equipos.get(str(equipo_id), [])
    anteriores = [
        r for r in registros
        if r.get("fecha") is not None and r["fecha"] < fecha_partido
    ]
    anteriores.sort(key=lambda r: r["fecha"], reverse=True)
    recientes = anteriores[:MAX_PARTIDOS_EQUIPO]
    especificos = [r for r in recientes if r.get("rol") == rol]
    muestra = especificos if len(especificos) >= 2 else recientes
    return muestra, len(anteriores)


def obtener_base(competicion, fecha_partido, historial_ligas, historial_global):
    partidos_liga = [
        p for p in historial_ligas.get(str(competicion), [])
        if p.get("fecha") is not None and p["fecha"] < fecha_partido
    ]
    partidos_globales = [
        p for p in historial_global
        if p.get("fecha") is not None and p["fecha"] < fecha_partido
    ]

    if len(partidos_liga) >= 10:
        referencia = partidos_liga
        origen = "competición"
    elif len(partidos_globales) >= 30:
        referencia = partidos_globales
        origen = "global"
    else:
        referencia = partidos_globales
        origen = "referencia provisional"

    if referencia:
        base_local = promedio([p["goles_local"] for p in referencia])
        base_visitante = promedio([p["goles_visitante"] for p in referencia])
        base_local = max(0.4, min(base_local, 3.5))
        base_visitante = max(0.4, min(base_visitante, 3.5))
    else:
        base_local, base_visitante = 1.35, 1.10

    return base_local, base_visitante, len(referencia), origen


def calcular_probabilidades(lambda_local, lambda_visitante):
    local = poisson(lambda_local)
    visitante = poisson(lambda_visitante)
    victoria_local = empate = victoria_visitante = ambos_marcan = 0.0
    totales = [0.0] * 41
    marcador = (0, 0)
    prob_marcador = -1.0

    for goles_local, p_local in enumerate(local):
        for goles_visitante, p_visitante in enumerate(visitante):
            prob = p_local * p_visitante
            if goles_local > goles_visitante:
                victoria_local += prob
            elif goles_local == goles_visitante:
                empate += prob
            else:
                victoria_visitante += prob
            if goles_local > 0 and goles_visitante > 0:
                ambos_marcan += prob
            totales[min(goles_local + goles_visitante, 40)] += prob
            if prob > prob_marcador:
                prob_marcador = prob
                marcador = (goles_local, goles_visitante)

    def prob_mas(linea):
        return sum(totales[int(linea) + 1:])

    mercados = {
        "Victoria local": victoria_local,
        "Empate": empate,
        "Victoria visitante": victoria_visitante,
        "Doble oportunidad 1X": victoria_local + empate,
        "Doble oportunidad X2": empate + victoria_visitante,
        "Doble oportunidad 12": victoria_local + victoria_visitante,
        "Más de 1.5 goles": prob_mas(1),
        "Menos de 1.5 goles": 1 - prob_mas(1),
        "Más de 2.5 goles": prob_mas(2),
        "Menos de 2.5 goles": 1 - prob_mas(2),
        "Más de 3.5 goles": prob_mas(3),
        "Menos de 3.5 goles": 1 - prob_mas(3),
        "Ambos marcan: Sí": ambos_marcan,
        "Ambos marcan: No": 1 - ambos_marcan,
    }
    return marcador, mercados


def extraer_corners(partido):
    """Devuelve córners solo si ambos equipos tienen un valor real disponible."""
    stats = partido.get("estadisticas")
    if not isinstance(stats, dict):
        return None, None
    local = stats.get("local") or {}
    visitante = stats.get("visitante") or {}
    if not isinstance(local, dict) or not isinstance(visitante, dict):
        return None, None
    corners_local = numero(local.get("corners"))
    corners_visitante = numero(visitante.get("corners"))
    if corners_local is None or corners_visitante is None:
        return None, None
    return corners_local, corners_visitante


def construir_historial(partidos_historicos):
    historial_equipos = {}
    historial_ligas = {}
    historial_global = []
    historial_corners_equipos = {}
    historial_corners_global = []

    for partido in partidos_historicos:
        fecha = convertir_fecha(partido.get("fecha"))
        goles_local = numero(partido.get("goles_local"))
        goles_visitante = numero(partido.get("goles_visitante"))
        if fecha is None or goles_local is None or goles_visitante is None:
            continue

        local_id = partido.get("local_id")
        visitante_id = partido.get("visitante_id")
        liga_id = partido.get("liga_id")
        registro_base = {
            "fecha": fecha,
            "goles_local": goles_local,
            "goles_visitante": goles_visitante,
        }
        historial_global.append(registro_base)
        if liga_id is not None:
            historial_ligas.setdefault(str(liga_id), []).append(registro_base)
        if local_id is not None:
            historial_equipos.setdefault(str(local_id), []).append({
                "fecha": fecha, "rol": "local",
                "favor": goles_local, "contra": goles_visitante,
            })
        if visitante_id is not None:
            historial_equipos.setdefault(str(visitante_id), []).append({
                "fecha": fecha, "rol": "visitante",
                "favor": goles_visitante, "contra": goles_local,
            })

        corners_local, corners_visitante = extraer_corners(partido)
        if corners_local is not None and corners_visitante is not None:
            historial_corners_global.append({
                "fecha": fecha,
                "total": corners_local + corners_visitante,
            })
            if local_id is not None:
                historial_corners_equipos.setdefault(str(local_id), []).append({
                    "fecha": fecha, "rol": "local",
                    "favor": corners_local, "contra": corners_visitante,
                })
            if visitante_id is not None:
                historial_corners_equipos.setdefault(str(visitante_id), []).append({
                    "fecha": fecha, "rol": "visitante",
                    "favor": corners_visitante, "contra": corners_local,
                })

    return (historial_equipos, historial_ligas, historial_global,
            historial_corners_equipos, historial_corners_global)


def obtener_corners_previos(historial, equipo_id, fecha_partido, rol):
    registros = [
        r for r in historial.get(str(equipo_id), [])
        if r.get("fecha") is not None
        and r["fecha"] < fecha_partido
        and r.get("rol") == rol
    ]
    registros.sort(key=lambda r: r["fecha"], reverse=True)
    return registros[:MAX_PARTIDOS_EQUIPO]


def analizar_corners(local_id, visitante_id, fecha_partido,
                     historial_equipos, historial_global):
    resultado = {
        "disponible": False,
        "media_esperada": None,
        "muestras": {"local": 0, "visitante": 0, "global": 0},
        "mercados": [],
        "sugerencias": [],
        "motivo": "No hay suficientes estadísticas históricas verificables de córners.",
    }

    global_previos = [
        r for r in historial_global
        if r.get("fecha") is not None and r["fecha"] < fecha_partido
    ]
    muestra_local = obtener_corners_previos(
        historial_equipos, local_id, fecha_partido, "local"
    )
    muestra_visitante = obtener_corners_previos(
        historial_equipos, visitante_id, fecha_partido, "visitante"
    )
    resultado["muestras"] = {
        "local": len(muestra_local),
        "visitante": len(muestra_visitante),
        "global": len(global_previos),
    }

    if (len(muestra_local) < MIN_PARTIDOS_CORNERS_EQUIPO
            or len(muestra_visitante) < MIN_PARTIDOS_CORNERS_EQUIPO
            or len(global_previos) < MIN_PARTIDOS_CORNERS_GLOBAL):
        return resultado

    media_global = promedio([r["total"] for r in global_previos])
    referencia_equipo = media_global / 2
    corners_local = media_ajustada(
        muestra_local, "favor", referencia_equipo
    )
    corners_visitante = media_ajustada(
        muestra_visitante, "favor", referencia_equipo
    )
    media_partido = max(1.0, min(corners_local + corners_visitante, 20.0))

    resultado.update({
        "disponible": True,
        "media_esperada": round(media_partido, 2),
        "motivo": (
            "Estimación basada en córners históricos de ambos equipos "
            "y una referencia global previa a la fecha del partido."
        ),
    })

    for linea in [7.5, 8.5, 9.5, 10.5, 11.5]:
        p_over, p_under = calcular_probabilidad_over_under(media_partido, linea)
        justa_over = cuota_justa(p_over)
        justa_under = cuota_justa(p_under)
        resultado["mercados"].append({
            "linea": linea,
            "prob_over": round(p_over * 100, 1),
            "prob_under": round(p_under * 100, 1),
            "cuota_justa_over": justa_over,
            "cuota_justa_under": justa_under,
        })
        if p_over >= UMBRAL_PROBABILIDAD:
            resultado["sugerencias"].append({
                "mercado": f"Más de {linea} córners",
                "probabilidad": round(p_over * 100, 1),
                "cuota_justa": justa_over,
                "requiere_comparar_cuota_real": True,
            })
        if p_under >= UMBRAL_PROBABILIDAD:
            resultado["sugerencias"].append({
                "mercado": f"Menos de {linea} córners",
                "probabilidad": round(p_under * 100, 1),
                "cuota_justa": justa_under,
                "requiere_comparar_cuota_real": True,
            })
    return resultado


def construir_motor():
    historico = cargar_json(ARCHIVO_HISTORIAL)
    datos_partidos = cargar_json(ARCHIVO_PARTIDOS)
    partidos_historicos = historico.get("partidos", [])
    partidos_futuros = datos_partidos.get("partidos", [])

    (historial_equipos, historial_ligas, historial_global,
     historial_corners_equipos, historial_corners_global) = construir_historial(
        partidos_historicos
    )

    predicciones = []
    estados_no_analizables = {
        "FT", "AET", "PEN", "CANC", "ABD", "AWD", "WO",
        "1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT",
    }

    for partido in partidos_futuros:
        fixture = partido.get("fixture") or {}
        estado = ((fixture.get("status") or {}).get("short") or "").upper()
        if estado in estados_no_analizables:
            continue

        equipos = partido.get("teams") or {}
        local = equipos.get("home") or {}
        visitante = equipos.get("away") or {}
        liga = partido.get("league") or {}
        local_id, visitante_id = local.get("id"), visitante.get("id")
        liga_id = liga.get("id")
        fecha_partido = convertir_fecha(fixture.get("date"))

        if local_id is None or visitante_id is None or fecha_partido is None:
            continue

        muestra_local, cantidad_local = obtener_muestra(
            historial_equipos, local_id, fecha_partido, "local"
        )
        muestra_visitante, cantidad_visitante = obtener_muestra(
            historial_equipos, visitante_id, fecha_partido, "visitante"
        )
        base_local, base_visitante, referencia_n, origen = obtener_base(
            liga_id, fecha_partido, historial_ligas, historial_global
        )
        minimo_muestras = min(cantidad_local, cantidad_visitante)
        suficiente = (
            minimo_muestras >= MIN_PARTIDOS_EQUIPO
            and referencia_n >= MIN_PARTIDOS_REFERENCIA
        )

        goles_esperados = None
        marcador_probable = None
        mercados_ordenados = []
        candidatos = []
        confianza = "Baja"
        estado_modelo = "Datos insuficientes"
        explicacion = (
            "No hay suficientes partidos anteriores de ambos equipos "
            "y de referencia para publicar probabilidades de goles."
        )

        if suficiente:
            ataque_local = media_ajustada(muestra_local, "favor", base_local)
            defensa_visitante = media_ajustada(
                muestra_visitante, "contra", base_local
            )
            ataque_visitante = media_ajustada(
                muestra_visitante, "favor", base_visitante
            )
            defensa_local = media_ajustada(
                muestra_local, "contra", base_visitante
            )

            lambda_local = max(0.15, min(
                base_local * (
                    (ataque_local / base_local)
                    + (defensa_visitante / base_local)
                ) / 2, 3.5
            ))
            lambda_visitante = max(0.15, min(
                base_visitante * (
                    (ataque_visitante / base_visitante)
                    + (defensa_local / base_visitante)
                ) / 2, 3.5
            ))

            marcador, mercados = calcular_probabilidades(
                lambda_local, lambda_visitante
            )
            goles_esperados = {
                "local": round(lambda_local, 2),
                "visitante": round(lambda_visitante, 2),
                "total": round(lambda_local + lambda_visitante, 2),
            }
            marcador_probable = f"{marcador[0]} - {marcador[1]}"
            mercados_ordenados = [
                {
                    "mercado": nombre,
                    "probabilidad": round(prob * 100, 1),
                    "cuota_justa": cuota_justa(prob),
                }
                for nombre, prob in sorted(
                    mercados.items(), key=lambda item: item[1], reverse=True
                )
            ]
            candidatos = [
                {
                    "mercado": nombre,
                    "probabilidad": round(prob * 100, 1),
                    "cuota_justa": cuota_justa(prob),
                    "requiere_cuota": True,
                }
                for nombre, prob in mercados.items()
                if prob >= UMBRAL_PROBABILIDAD
            ]
            candidatos.sort(
                key=lambda item: item["probabilidad"], reverse=True
            )

            if minimo_muestras >= 8 and referencia_n >= 30:
                confianza = "Media"
            else:
                confianza = "Limitada"
            estado_modelo = "Muestra suficiente para evaluación"
            explicacion = (
                f"Modelo Poisson ajustado con {cantidad_local} partidos "
                f"previos del local, {cantidad_visitante} del visitante y "
                f"{referencia_n} partidos de referencia ({origen})."
            )

        analisis_corners = analizar_corners(
            local_id, visitante_id, fecha_partido,
            historial_corners_equipos, historial_corners_global
        )

        predicciones.append({
            "fixture_id": fixture.get("id"),
            "fecha": fixture.get("date"),
            "liga": liga.get("name"),
            "pais": liga.get("country"),
            "local": local.get("name"),
            "visitante": visitante.get("name"),
            "goles_esperados": goles_esperados,
            "marcador_mas_probable": marcador_probable,
            "muestras": {
                "local": cantidad_local,
                "visitante": cantidad_visitante,
                "referencia": referencia_n,
                "origen_referencia": origen,
            },
            "confianza": confianza,
            "estado_modelo": estado_modelo,
            "explicacion": explicacion,
            "mercados": mercados_ordenados,
            "candidatos_para_comparar_cuotas": candidatos,
            "analisis_corners": analisis_corners,
            "analisis_tarjetas": {
                "disponible": False,
                "motivo": "El historial actual no aporta una muestra verificable de tarjetas.",
            },
            "analisis_tiros": {
                "disponible": False,
                "motivo": "El historial actual no aporta una muestra verificable de tiros.",
            },
            "analisis_faltas": {
                "disponible": False,
                "motivo": "El historial actual no aporta una muestra verificable de faltas.",
            },
        })

    resultado = {
        "modelo": "Poisson ajustado + análisis histórico de córners",
        "version": 4,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "partidos_historicos_utilizados": len(historial_global),
        "partidos_con_datos_de_corners": len(historial_corners_global),
        "partidos_analizados": len(predicciones),
        "partidos_con_datos_insuficientes": sum(
            p["confianza"] == "Baja" for p in predicciones
        ),
        "partidos_con_candidatos": sum(
            bool(p["candidatos_para_comparar_cuotas"]) for p in predicciones
        ),
        "nota": (
            "Probabilidades estadísticas experimentales, no garantías. "
            "Las cuotas justas son estimaciones del modelo y deben compararse "
            "con cuotas reales. Los mercados sin historial suficiente no se "
            "calculan ni se rellenan con valores inventados."
        ),
        "predicciones": predicciones,
    }

    CARPETA.mkdir(parents=True, exist_ok=True)
    ARCHIVO_SALIDA.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("MOTOR DE PREDICCIONES EJECUTADO (V4)")
    print("Partidos históricos válidos:", len(historial_global))
    print("Partidos históricos con córners:", len(historial_corners_global))
    print("Partidos analizados:", len(predicciones))
    print("Partidos con datos insuficientes:", resultado["partidos_con_datos_insuficientes"])
    print("Partidos con candidatos:", resultado["partidos_con_candidatos"])
    print("Archivo generado:", ARCHIVO_SALIDA)


if __name__ == "__main__":
    try:
        construir_motor()
    except Exception as error:
        print("ERROR EN EL MOTOR:", error)
        sys.exit(1)s.exit(1)
