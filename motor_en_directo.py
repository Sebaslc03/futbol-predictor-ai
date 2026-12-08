#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VORTEX AI - análisis conservador de goles en directo.

Usa únicamente historial previo de la misma competición y el mismo rol.
No inventa estadísticas en vivo ni genera mercados de córners/tarjetas/tiros
cuando todavía no existe un modelo en directo validado para esas métricas.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import motor_predicciones as motor

CARPETA = Path("datos")
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_DIRECTO = CARPETA / "en_directo.json"
ARCHIVO_SALIDA = CARPETA / "predicciones_en_directo.json"

ESTADOS_VALIDOS = {"1H", "HT", "2H", "INT"}
MIN_EQUIPO = 5
MIN_LIGA = 15
LINEAS = (0.5, 1.5, 2.5, 3.5)


def cargar(ruta, predeterminado=None):
    if not ruta.exists():
        return predeterminado
    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def probabilidad_over(media, goles_actuales, linea):
    """P(total final > línea) a partir de los goles que faltan."""
    if media <= 0:
        return 100.0 if goles_actuales > linea else 0.0
    dist = motor.poisson(media, 20)
    minimo = int(linea - goles_actuales) + 1
    if minimo <= 0:
        return 100.0
    return round(sum(dist[minimo:]) * 100, 1)


def analizar_partido(partido, historial_equipos, historial_ligas, ahora):
    fixture = partido.get("fixture") or {}
    estado = str((fixture.get("status") or {}).get("short") or "").upper()
    minuto = (fixture.get("status") or {}).get("elapsed")
    extra = (fixture.get("status") or {}).get("extra")
    equipos = partido.get("teams") or {}
    local = equipos.get("home") or {}
    visitante = equipos.get("away") or {}
    liga = partido.get("league") or {}
    goles = partido.get("goals") or {}

    if estado not in ESTADOS_VALIDOS:
        return None
    if not isinstance(minuto, int) or minuto < 1 or minuto >= 90:
        return None

    local_id, visitante_id, liga_id = local.get("id"), visitante.get("id"), liga.get("id")
    gl, gv = motor.numero(goles.get("home")), motor.numero(goles.get("away"))
    if local_id is None or visitante_id is None or liga_id is None or gl is None or gv is None:
        return None
    if str(local_id) == str(visitante_id):
        return None

    muestra_local, total_local = motor.muestra_rol(
        historial_equipos, local_id, ahora, "local"
    )
    muestra_visitante, total_visitante = motor.muestra_rol(
        historial_equipos, visitante_id, ahora, "visitante"
    )
    referencia = motor.referencia_competicion(historial_ligas, liga_id, ahora)

    salida = {
        "fixture_id": fixture.get("id"),
        "local": local.get("name"),
        "visitante": visitante.get("name"),
        "liga": liga.get("name"),
        "pais": liga.get("country"),
        "estado": estado,
        "minuto": minuto,
        "marcador": {"local": int(gl), "visitante": int(gv)},
        "disponible": False,
        "confianza": "Baja",
        "mercados": [],
        "muestras": {
            "local_casa": len(muestra_local),
            "visitante_fuera": len(muestra_visitante),
            "competicion": len(referencia),
        },
    }

    if (len(muestra_local) < MIN_EQUIPO
            or len(muestra_visitante) < MIN_EQUIPO
            or len(referencia) < MIN_LIGA):
        salida["motivo"] = (
            "Datos insuficientes: se requieren al menos 5 partidos previos "
            "del local en casa, 5 del visitante fuera y 15 de la misma competición."
        )
        return salida

    base_local = motor.promedio([r["goles_local"] for r in referencia])
    base_visitante = motor.promedio([r["goles_visitante"] for r in referencia])
    ataque_local = motor.media_ajustada(muestra_local, "favor", base_local)
    defensa_visitante = motor.media_ajustada(muestra_visitante, "contra", base_local)
    ataque_visitante = motor.media_ajustada(muestra_visitante, "favor", base_visitante)
    defensa_local = motor.media_ajustada(muestra_local, "contra", base_visitante)

    valores = (base_local, base_visitante, ataque_local, defensa_visitante,
               ataque_visitante, defensa_local)
    if any(v is None for v in valores) or base_local <= 0 or base_visitante <= 0:
        salida["motivo"] = "La referencia histórica no permite calcular una media válida."
        return salida

    lambda_local = max(0.10, min(
        base_local * ((ataque_local / base_local + defensa_visitante / base_local) / 2), 3.5
    ))
    lambda_visitante = max(0.10, min(
        base_visitante * ((ataque_visitante / base_visitante + defensa_local / base_visitante) / 2), 3.5
    ))

    # Escalado temporal simple: no suma goles ya anotados y no usa datos futuros.
    fraccion = max(0.0, min(1.0, (90 - minuto) / 90))
    restantes_local = lambda_local * fraccion
    restantes_visitante = lambda_visitante * fraccion
    media_restante = restantes_local + restantes_visitante
    goles_actuales = int(gl + gv)

    mercados = []
    for linea in LINEAS:
        over = probabilidad_over(media_restante, goles_actuales, linea)
        under = round(100.0 - over, 1)
        mercados.append({
            "linea": linea,
            "mercado": f"Goles totales {linea}",
            "mas_de": over,
            "menos_de": under,
            "cuota_justa_mas": motor.cuota_justa(over / 100) if over > 0 else None,
            "cuota_justa_menos": motor.cuota_justa(under / 100) if under > 0 else None,
        })

    salida.update({
        "disponible": True,
        "confianza": (
            "Alta" if len(muestra_local) >= 8 and len(muestra_visitante) >= 8
            and len(referencia) >= 30 else "Media"
        ),
        "goles_esperados_restantes": {
            "local": round(restantes_local, 2),
            "visitante": round(restantes_visitante, 2),
            "total": round(media_restante, 2),
        },
        "mercados": mercados,
        "motivo": (
            f"Poisson en directo con {len(muestra_local)} partidos previos del local en casa, "
            f"{len(muestra_visitante)} del visitante fuera y {len(referencia)} de la competición. "
            "El cálculo descuenta el tiempo transcurrido y conserva el marcador actual."
        ),
    })
    return salida


def construir():
    historico = cargar(ARCHIVO_HISTORIAL, {})
    partidos = cargar(ARCHIVO_PARTIDOS, {})
    directo = cargar(ARCHIVO_DIRECTO, {})
    combinados, diagnostico = motor.combinar_historiales(
        motor.obtener_lista(historico), motor.obtener_lista(partidos)
    )
    historial_equipos, historial_ligas, _, _ = motor.construir_historial(combinados)
    ahora = datetime.now(timezone.utc)

    analisis = []
    for partido in motor.obtener_lista(directo):
        resultado = analizar_partido(partido, historial_equipos, historial_ligas, ahora)
        if resultado is not None:
            analisis.append(resultado)

    analisis.sort(key=lambda x: (
        not x.get("disponible", False),
        -x.get("minuto", 0),
        str(x.get("liga", "")),
        str(x.get("local", "")),
    ))
    resultado = {
        "fuente": "VORTEX AI - modelo en directo",
        "version": 1,
        "actualizado_en": ahora.isoformat(),
        "total_partidos_evaluados": len(analisis),
        "total_con_modelo": sum(1 for x in analisis if x.get("disponible")),
        "total_sin_datos": sum(1 for x in analisis if not x.get("disponible")),
        "criterio": "Solo goles restantes; historial previo de mismo rol y competición. Sin mercados de córners, tarjetas o tiros en directo.",
        "partidos": analisis,
    }
    CARPETA.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO_SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_SALIDA)

    print("VORTEX AI - MOTOR EN DIRECTO")
    print("Partidos evaluados:", len(analisis))
    print("Con modelo:", resultado["total_con_modelo"])
    print("Sin datos suficientes:", resultado["total_sin_datos"])
    print("Historial combinado:", diagnostico.get("total_combinado", 0))
    print("Archivo:", ARCHIVO_SALIDA)


if __name__ == "__main__":
    construir()
