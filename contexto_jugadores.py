#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contexto verificable de jugadores para el motor VORTEX AI.

No consulta APIs. Lee únicamente los JSON locales y nunca modifica probabilidades:
el ajuste de impacto queda desactivado hasta disponer de alineaciones/bajas fiables
y una calibración histórica específica.
"""

import json
from pathlib import Path

ARCHIVO_ESTADISTICAS = Path("datos/estadisticas_jugadores_temporada.json")
ARCHIVO_DATOS_FIXTURE = Path("datos/datos_jugadores.json")


def cargar_json_opcional(ruta):
    try:
        with Path(ruta).open("r", encoding="utf-8") as archivo:
            contenido = json.load(archivo)
        return contenido if isinstance(contenido, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _numero(valor):
    if valor is None or isinstance(valor, bool):
        return None
    try:
        numero = float(str(valor).replace("%", "").strip())
        return numero if numero >= 0 and numero < float("inf") else None
    except (TypeError, ValueError):
        return None


def _sumar(registros, ruta):
    total = 0.0
    encontrados = 0
    for registro in registros:
        valor = registro
        for clave in ruta:
            valor = valor.get(clave) if isinstance(valor, dict) else None
        valor = _numero(valor)
        if valor is not None:
            total += valor
            encontrados += 1
    return round(total, 1) if encontrados else None


def _detalle_jugadores(registro):
    """Conserva métricas individuales verificadas; no sustituye datos ausentes por cero."""
    jugadores = registro.get("jugadores")
    if not isinstance(jugadores, list):
        return []
    salida = []
    rutas = {
        "minutos": ("games", "minutes"),
        "apariciones": ("games", "appearences"),
        "valoracion": ("games", "rating"),
        "goles": ("goals", "total"),
        "asistencias": ("goals", "assists"),
        "tiros_totales": ("shots", "total"),
        "tiros_a_puerta": ("shots", "on"),
        "amarillas": ("cards", "yellow"),
        "rojas": ("cards", "red"),
    }
    for jugador in jugadores:
        if not isinstance(jugador, dict):
            continue
        estadisticas = jugador.get("statistics")
        if not isinstance(estadisticas, list) or not estadisticas or not isinstance(estadisticas[0], dict):
            continue
        fila = estadisticas[0]
        persona = jugador.get("player") or {}
        if not isinstance(persona, dict):
            persona = {}
        detalle = {"id": persona.get("id"), "nombre": persona.get("name")}
        for campo, ruta in rutas.items():
            valor = fila
            for clave in ruta:
                valor = valor.get(clave) if isinstance(valor, dict) else None
            detalle[campo] = _numero(valor)
        salida.append(detalle)
    return salida


def _estadisticas_equipo(registro):
    jugadores = registro.get("jugadores")
    if not isinstance(jugadores, list) or not jugadores:
        return None
    filas = []
    for jugador in jugadores:
        if not isinstance(jugador, dict):
            continue
        estadisticas = jugador.get("statistics")
        if not isinstance(estadisticas, list) or not estadisticas:
            continue
        fila = estadisticas[0]
        if isinstance(fila, dict):
            filas.append(fila)
    if not filas:
        return None

    minutos = [_numero((x.get("games") or {}).get("minutes")) for x in filas]
    rating = [_numero((x.get("games") or {}).get("rating")) for x in filas]
    rating_validos = [x for x in rating if x is not None]
    apariciones = [
        _numero((x.get("games") or {}).get("appearences"))
        for x in filas
    ]
    apariciones_validas = [x for x in apariciones if x is not None]

    def suma(ruta):
        return _sumar(filas, ruta)

    return {
        "jugadores_con_estadisticas": len(filas),
        "jugadores_con_minutos": sum(1 for x in minutos if x is not None and x > 0),
        "minutos_totales": round(sum(x for x in minutos if x is not None), 1),
        "apariciones_acumuladas": round(sum(apariciones_validas), 1) if apariciones_validas else None,
        "goles": suma(("goals", "total")),
        "asistencias": suma(("goals", "assists")),
        "tiros_totales": suma(("shots", "total")),
        "tiros_a_puerta": suma(("shots", "on")),
        "tarjetas_amarillas": suma(("cards", "yellow")),
        "tarjetas_rojas": suma(("cards", "red")),
        "valoracion_media": round(sum(rating_validos) / len(rating_validos), 2) if rating_validos else None,
        "detalle_jugadores": _detalle_jugadores(registro),
    }


def construir_indice_temporada(datos):
    indice = {}
    competiciones = datos.get("competiciones") if isinstance(datos, dict) else {}
    if not isinstance(competiciones, dict):
        return indice
    for registro in competiciones.values():
        if not isinstance(registro, dict):
            continue
        team_id = registro.get("team_id")
        league_id = registro.get("league_id")
        season = registro.get("season")
        if team_id is None or league_id is None or season is None:
            continue
        resumen = _estadisticas_equipo(registro)
        if resumen is None:
            continue
        indice[(str(team_id), str(league_id), str(season))] = {
            "equipo": registro.get("team_name"),
            "competicion": registro.get("league_name"),
            "temporada": season,
            **resumen,
        }
    return indice


def _estado_bloque(registro, clave):
    bloque = registro.get(clave)
    if not isinstance(bloque, dict):
        return {"estado": "no_consultado", "cantidad": None, "jugadores": []}
    estado = str(bloque.get("estado") or "sin_datos").lower()
    datos = bloque.get("datos")
    if estado != "disponible" or not isinstance(datos, list):
        return {"estado": estado, "cantidad": None, "jugadores": []}
    return {"estado": "disponible", "datos": datos}


def _bajas_por_equipo(registro, team_id):
    bloque = _estado_bloque(registro, "bajas")
    if bloque["estado"] != "disponible":
        return {"estado": bloque["estado"], "cantidad": None, "jugadores": []}
    encontrados = []
    for item in bloque["datos"]:
        if not isinstance(item, dict):
            continue
        equipo = item.get("team") or {}
        if equipo.get("id") is None or str(equipo.get("id")) != str(team_id):
            continue
        jugador = item.get("player") or {}
        if not jugador:
            continue
        encontrados.append({
            "id": jugador.get("id"),
            "nombre": jugador.get("name"),
            "tipo": item.get("type"),
            "motivo": item.get("reason"),
        })
    return {
        "estado": "disponible",
        "cantidad": len(encontrados),
        "jugadores": encontrados,
    }


def _alineacion_por_equipo(registro, team_id):
    bloque = _estado_bloque(registro, "alineacion")
    if bloque["estado"] != "disponible":
        return {"estado": bloque["estado"], "titulares": None, "suplentes": None, "formacion": None, "jugadores": []}
    for item in bloque["datos"]:
        if not isinstance(item, dict):
            continue
        equipo = item.get("team") or {}
        if equipo.get("id") is None or str(equipo.get("id")) != str(team_id):
            continue
        titulares = item.get("startXI") or []
        suplentes = item.get("substitutes") or []
        nombres = []
        for grupo, rol in ((titulares, "titular"), (suplentes, "suplente")):
            for fila in grupo:
                jugador = (fila or {}).get("player") or {}
                if jugador:
                    nombres.append({
                        "id": jugador.get("id"),
                        "nombre": jugador.get("name"),
                        "rol": rol,
                        "posicion": jugador.get("pos"),
                    })
        return {
            "estado": "disponible",
            "titulares": len(titulares),
            "suplentes": len(suplentes),
            "formacion": item.get("formation"),
            "jugadores": nombres,
        }
    return {"estado": "sin_datos_equipo", "titulares": None, "suplentes": None, "formacion": None, "jugadores": []}


def contexto_para_partido(fixture_id, local_id, visitante_id, liga_id, temporada,
                          indice_temporada, datos_fixtures):
    fixtures = datos_fixtures.get("fixtures") if isinstance(datos_fixtures, dict) else {}
    registro = fixtures.get(str(fixture_id), {}) if isinstance(fixtures, dict) else {}
    salida = {"local": {}, "visitante": {}}
    for lado, team_id in (("local", local_id), ("visitante", visitante_id)):
        clave = (str(team_id), str(liga_id), str(temporada))
        salida[lado] = {
            "estadisticas_temporada": indice_temporada.get(clave),
            "bajas": _bajas_por_equipo(registro, team_id),
            "alineacion": _alineacion_por_equipo(registro, team_id),
        }
    hay_datos = any(
        lado["estadisticas_temporada"] is not None
        or lado["bajas"]["estado"] == "disponible"
        or lado["alineacion"]["estado"] == "disponible"
        for lado in salida.values()
    )
    salida["disponible"] = hay_datos
    salida["estadisticas_individuales_disponibles"] = any(
        bool((lado.get("estadisticas_temporada") or {}).get("detalle_jugadores"))
        for lado in salida.values() if isinstance(lado, dict)
    )
    salida["bajas_verificadas"] = any(
        lado["bajas"]["estado"] == "disponible"
        for lado in (salida["local"], salida["visitante"])
    )
    salida["alineacion_verificada"] = any(
        lado["alineacion"]["estado"] == "disponible"
        for lado in (salida["local"], salida["visitante"])
    )
    if salida["alineacion_verificada"] or salida["bajas_verificadas"]:
        salida["nivel_datos"] = "contexto_prepartido_verificado"
    elif salida["estadisticas_individuales_disponibles"]:
        salida["nivel_datos"] = "estadisticas_individuales_temporada"
    elif hay_datos:
        salida["nivel_datos"] = "estadisticas_agregadas_temporada"
    else:
        salida["nivel_datos"] = "sin_contexto_disponible"
    salida["ajuste_probabilidades"] = {
        "aplicado": False,
        "motivo": "Sin calibración histórica validada del impacto individual; el contexto se informa, pero no altera las probabilidades.",
    }
    return salida
