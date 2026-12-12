#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VORTEX AI - análisis conservador de partidos en directo.

Calcula goles restantes y mercados estadísticos solo con datos recientes
y una muestra histórica suficiente de la misma competición. Los eventos
de tarjetas rojas se cuentan desde la cronología real, sin inventar eventos
ni publicar probabilidades sin un modelo histórico validado.
"""

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import motor_predicciones as motor

CARPETA = Path("datos")
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_DIRECTO = CARPETA / "en_directo.json"
ARCHIVO_SALIDA = CARPETA / "predicciones_en_directo.json"

ESTADOS_VALIDOS = {"1H", "HT", "2H"}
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
    if goles_actuales > linea:
        return 100.0
    if media <= 0:
        return 0.0
    dist = motor.poisson(media, 20)
    minimo = math.floor(linea - goles_actuales) + 1
    return round(sum(dist[minimo:]) * 100, 1)


CAMPOS_STATS = {
    "corners": {
        "api": "Corner Kicks",
        "nombre": "Córners totales",
        "lineas": (7.5, 8.5, 9.5, 10.5),
    },
    "amarillas": {
        "api": "Yellow Cards",
        "nombre": "Tarjetas amarillas",
        "lineas": (2.5, 3.5, 4.5, 5.5),
    },
    "tiros_totales": {
        "api": "Total Shots",
        "nombre": "Tiros totales",
        "lineas": (19.5, 21.5, 23.5, 25.5),
    },
    "tiros_arco": {
        "api": "Shots on Goal",
        "nombre": "Tiros a puerta",
        "lineas": (7.5, 8.5, 9.5, 10.5),
    },
    "faltas": {
        "api": "Fouls",
        "nombre": "Faltas totales",
        "lineas": (18.5, 20.5, 22.5, 24.5, 26.5),
    },
}
MIN_MUESTRA_STATS_LIGA = 15
MAX_EDAD_STATS_MINUTOS = 45


def numero_estadistica(valor):
    if valor is None or valor == "" or isinstance(valor, bool):
        return None
    try:
        numero = float(str(valor).replace("%", "").strip())
        return numero if math.isfinite(numero) and numero >= 0 else None
    except (TypeError, ValueError):
        return None


def contar_tarjetas_rojas_eventos(partido):
    """Cuenta expulsiones registradas por el endpoint de eventos del fixture."""
    eventos = partido.get("events")
    if not isinstance(eventos, list):
        return None
    total = 0
    for evento in eventos:
        if not isinstance(evento, dict):
            continue
        if str(evento.get("type") or "").strip().casefold() != "card":
            continue
        detalle = str(evento.get("detail") or "").strip().casefold()
        if "red" in detalle or "second yellow" in detalle:
            total += 1
    return total


def extraer_stats_partido(partido):
    """Devuelve totales de ambos equipos solo si ambos lados reportan el dato."""
    respuesta = {}
    bloques = partido.get("estadisticas")
    if not isinstance(bloques, list):
        return respuesta
    por_equipo = {}
    for bloque in bloques:
        if not isinstance(bloque, dict):
            continue
        equipo_id = (bloque.get("team") or {}).get("id")
        if equipo_id is None:
            continue
        valores = {}
        for dato in bloque.get("statistics") or []:
            if not isinstance(dato, dict):
                continue
            for campo, config in CAMPOS_STATS.items():
                if dato.get("type") == config["api"]:
                    valores[campo] = numero_estadistica(dato.get("value"))
        por_equipo[str(equipo_id)] = valores

    equipos = partido.get("teams") or {}
    local_id = (equipos.get("home") or {}).get("id")
    visitante_id = (equipos.get("away") or {}).get("id")
    if local_id is None or visitante_id is None:
        return respuesta
    local = por_equipo.get(str(local_id), {})
    visitante = por_equipo.get(str(visitante_id), {})
    for campo in CAMPOS_STATS:
        a, b = local.get(campo), visitante.get(campo)
        if a is not None and b is not None:
            respuesta[campo] = a + b
    return respuesta


def referencias_stats_competicion(historial):
    """Promedios finales por competición usando solo partidos con ambos lados."""
    referencias = {}
    for registro in historial:
        if not isinstance(registro, dict):
            continue
        liga_id = registro.get("liga_id")
        if liga_id is None:
            continue
        estado = str(registro.get("estado") or "FT").upper()
        if estado not in {"FT", "AET", "PEN"}:
            continue
        stats = registro.get("estadisticas")
        if not isinstance(stats, dict):
            continue
        local = stats.get("local") or {}
        visitante = stats.get("visitante") or {}
        clave = str(liga_id)
        for campo in CAMPOS_STATS:
            a, b = numero_estadistica(local.get(campo)), numero_estadistica(visitante.get(campo))
            if a is None or b is None:
                continue
            referencias.setdefault(clave, {}).setdefault(campo, []).append(a + b)
    return referencias


def probabilidad_over_estadistica(media_restante, actual, linea):
    if actual > linea:
        return 100.0
    if media_restante <= 0:
        return 0.0
    minimo = math.floor(linea - actual) + 1
    distribucion = motor.poisson(media_restante, 60)
    return round(min(1.0, sum(distribucion[minimo:])) * 100, 1)


def analizar_estadisticas_en_directo(partido, referencias, ahora):
    fixture = partido.get("fixture") or {}
    estado = str((fixture.get("status") or {}).get("short") or "").upper()
    minuto = (fixture.get("status") or {}).get("elapsed")
    liga_id = (partido.get("league") or {}).get("id")
    if estado not in ESTADOS_VALIDOS or not isinstance(minuto, int) or not 1 <= minuto <= 90:
        return {"disponible": False, "motivo": "Partido no está en juego."}

    sello = partido.get("estadisticas_actualizadas_en")
    if not sello:
        return {"disponible": False, "motivo": "Aún no hay una consulta reciente de estadísticas."}
    try:
        consultado = datetime.fromisoformat(str(sello).replace("Z", "+00:00"))
        if consultado.tzinfo is None:
            consultado = consultado.replace(tzinfo=timezone.utc)
        edad = (ahora - consultado.astimezone(timezone.utc)).total_seconds() / 60
    except (ValueError, TypeError):
        return {"disponible": False, "motivo": "No se pudo verificar la antigüedad de las estadísticas."}
    if edad < -2 or edad > MAX_EDAD_STATS_MINUTOS:
        return {"disponible": False, "motivo": "Las estadísticas están desactualizadas."}

    actuales = extraer_stats_partido(partido)
    if not actuales:
        return {"disponible": False, "motivo": "La API todavía no entrega estadísticas utilizables."}
    if minuto >= 90:
        return {
            "disponible": False,
            "edad_estadisticas_minutos": round(max(0, edad), 1),
            "actuales": actuales,
            "mercados": [],
            "campos_sin_muestra": list(CAMPOS_STATS),
            "motivo": "Partido en minuto 90 o tiempo añadido: se muestran estadísticas actuales, pero no se proyectan mercados futuros.",
        }

    liga_ref = referencias.get(str(liga_id), {})
    mercados = []
    omitidos = []
    for campo, config in CAMPOS_STATS.items():
        muestra = liga_ref.get(campo, [])
        if len(muestra) < MIN_MUESTRA_STATS_LIGA:
            omitidos.append(config["nombre"])
            continue
        actual = actuales.get(campo)
        if actual is None:
            omitidos.append(config["nombre"])
            continue

        promedio_liga = sum(muestra) / len(muestra)
        # El ritmo observado pesa más a medida que avanza el partido,
        # pero nunca desplaza por completo la referencia histórica.
        proyeccion_ritmo = actual * 90 / max(minuto, 1)
        peso_ritmo = min(0.60, (minuto / 90) * 0.60)
        proyeccion_final = promedio_liga * (1 - peso_ritmo) + proyeccion_ritmo * peso_ritmo
        proyeccion_final = max(actual, min(promedio_liga * 2.0, proyeccion_final))
        restante = max(0.0, proyeccion_final - actual)

        for linea in config["lineas"]:
            over = probabilidad_over_estadistica(restante, actual, linea)
            mercados.append({
                "campo": campo,
                "mercado": config["nombre"],
                "linea": linea,
                "actual": round(actual, 1),
                "mas_de": over,
                "menos_de": round(100.0 - over, 1),
                "proyeccion_final": round(actual + restante, 1),
                "muestra_competicion": len(muestra),
                "media_competicion": round(promedio_liga, 2),
                "confianza": "Media" if len(muestra) >= 30 else "Baja",
            })

    return {
        "disponible": bool(mercados),
        "edad_estadisticas_minutos": round(max(0, edad), 1),
        "actuales": actuales,
        "mercados": mercados,
        "campos_sin_muestra": omitidos,
        "motivo": (
            "Estimaciones basadas en estadísticas en vivo y promedios históricos de la misma competición."
            if mercados else
            "No hay una muestra histórica suficiente de esta competición para esos mercados."
        ),
    }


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
        "tarjetas_rojas_eventos": contar_tarjetas_rojas_eventos(partido),
        "disponible": False,
        "confianza": "Baja",
        "mercados": [],
        "mercados_estadisticos": [],
        "estadisticas_live": {},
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
    referencias_stats = referencias_stats_competicion(motor.obtener_lista(historico))

    analisis = []
    for partido in motor.obtener_lista(directo):
        resultado = analizar_partido(partido, historial_equipos, historial_ligas, ahora)
        if resultado is not None:
            stats_live = analizar_estadisticas_en_directo(partido, referencias_stats, ahora)
            resultado["mercados_estadisticos"] = stats_live.get("mercados", [])
            resultado["estadisticas_live"] = {
                "disponible": stats_live.get("disponible", False),
                "edad_minutos": stats_live.get("edad_estadisticas_minutos"),
                "actuales": stats_live.get("actuales", {}),
                "motivo": stats_live.get("motivo"),
                "campos_sin_muestra": stats_live.get("campos_sin_muestra", []),
            }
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
        "total_con_stats_modelo": sum(
            1 for x in analisis if x.get("mercados_estadisticos")
        ),
        "total_mercados_estadisticos": sum(
            len(x.get("mercados_estadisticos", [])) for x in analisis
        ),
        "total_sin_datos": sum(
            1 for x in analisis
            if not x.get("disponible") and not x.get("mercados_estadisticos")
        ),
        "criterio": "Goles restantes y, cuando hay estadísticas recientes y al menos 15 partidos históricos de la misma competición, proyecciones de córners, amarillas y tiros totales/a puerta.",
        "partidos": analisis,
    }
    CARPETA.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO_SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(ARCHIVO_SALIDA)

    print("VORTEX AI - MOTOR EN DIRECTO")
    print("Partidos evaluados:", len(analisis))
    print("Con modelo de goles:", resultado["total_con_modelo"])
    print("Con mercados de estadísticas:", resultado["total_con_stats_modelo"])
    print("Mercados estadísticos calculados:", resultado["total_mercados_estadisticos"])
    print("Sin datos suficientes:", resultado["total_sin_datos"])
    print("Historial combinado:", diagnostico.get("total_combinado", 0))
    print("Archivo:", ARCHIVO_SALIDA)


if __name__ == "__main__":
    construir()
