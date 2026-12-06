#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
VORTEX AI - PRUEBA SEGURA DE ACCESO AL HISTORIAL API-FOOTBALL

- Realiza UNA sola solicitud a /fixtures?team=ID&last=10.
- Usa un equipo que aparezca en datos/partidos.json.
- No modifica ningún archivo.
- No imprime ni expone la clave API.
- Sirve para comprobar si el plan permite consultar los últimos partidos.
"""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ARCHIVO_PARTIDOS = Path("datos/partidos.json")
TIMEZONE = "America/Bogota"


def cargar_partidos():
    if not ARCHIVO_PARTIDOS.exists():
        sys.exit("ERROR: No existe datos/partidos.json")

    try:
        datos = json.loads(ARCHIVO_PARTIDOS.read_text(encoding="utf-8"))
    except Exception as error:
        sys.exit(f"ERROR leyendo partidos.json: {error}")

    partidos = datos.get("partidos") if isinstance(datos, dict) else None
    if not isinstance(partidos, list) or not partidos:
        sys.exit("ERROR: partidos.json no contiene partidos.")

    return partidos


def elegir_equipo(partidos):
    for partido in partidos:
        if not isinstance(partido, dict):
            continue

        equipos = partido.get("teams") or {}
        local = equipos.get("home") or {}
        visitante = equipos.get("away") or {}

        if local.get("id"):
            return local, partido
        if visitante.get("id"):
            return visitante, partido

    sys.exit("ERROR: No se encontró un equipo con ID en partidos.json.")


def main():
    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave:
        sys.exit("ERROR: Falta el secreto API_FOOTBALL_KEY.")

    partidos = cargar_partidos()
    equipo, partido_base = elegir_equipo(partidos)

    team_id = equipo.get("id")
    team_name = equipo.get("name") or "Equipo sin nombre"

    parametros = urlencode({
        "team": team_id,
        "last": 10,
        "timezone": TIMEZONE
    })
    url = f"https://v3.football.api-sports.io/fixtures?{parametros}"

    solicitud = Request(
        url,
        headers={"x-apisports-key": clave}
    )

    print("VORTEX AI - PRUEBA DE HISTORIAL")
    print("--------------------------------")
    print("Equipo consultado:", team_name)
    print("ID del equipo:", team_id)
    print("Parámetro: last=10")
    print("Solicitudes API previstas: 1")
    print("--------------------------------")

    try:
        with urlopen(solicitud, timeout=30) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))
            restantes = respuesta.headers.get(
                "x-ratelimit-requests-remaining", "No disponible"
            )
    except HTTPError as error:
        cuerpo = error.read().decode("utf-8", errors="replace")
        print("RESULTADO: ERROR HTTP", error.code)
        print("DETALLE:", cuerpo[:1200])
        sys.exit(0)
    except URLError as error:
        print("ERROR DE CONEXIÓN:", error.reason)
        sys.exit(1)
    except Exception as error:
        print("ERROR INESPERADO:", error)
        sys.exit(1)

    errores = datos.get("errors")
    if errores:
        print("RESULTADO: LA API RECHAZÓ LA CONSULTA")
        print("DETALLE:", json.dumps(errores, ensure_ascii=False))
        print("SOLICITUDES RESTANTES:", restantes)
        sys.exit(0)

    resultados = datos.get("response", [])
    if not isinstance(resultados, list):
        print("ERROR: La respuesta no contiene una lista válida.")
        sys.exit(1)

    finalizados = []
    for item in resultados:
        fixture = item.get("fixture") or {}
        estado = (fixture.get("status") or {}).get("short")
        if estado in {"FT", "AET", "PEN"}:
            finalizados.append(item)

    print("RESULTADO: CONSULTA ACEPTADA")
    print("Partidos devueltos:", len(resultados))
    print("Partidos finalizados:", len(finalizados))
    print("Solicitudes restantes:", restantes)
    print("--------------------------------")

    for item in resultados[:10]:
        fixture = item.get("fixture") or {}
        equipos = item.get("teams") or {}
        goles = item.get("goals") or {}
        liga = item.get("league") or {}
        estado = (fixture.get("status") or {}).get("short", "?")
        local = (equipos.get("home") or {}).get("name", "?")
        visitante = (equipos.get("away") or {}).get("name", "?")
        print(
            f"{fixture.get('date', '?')} | {liga.get('name', '?')} | "
            f"{local} {goles.get('home')} - {goles.get('away')} "
            f"{visitante} | {estado}"
        )

    print("--------------------------------")
    print("PRUEBA TERMINADA. No se modificó ningún archivo.")


if __name__ == "__main__":
    main()
