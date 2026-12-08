#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Descarga partidos de ayer, hoy y mañana desde API-Football."""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


def filtrar_partidos_por_liga(partidos, league_ids):
    """Devuelve solo partidos de las competiciones priorizadas."""
    permitidas = {str(x) for x in (league_ids or [])}
    return [
        partido for partido in partidos
        if isinstance(partido, dict)
        and str(((partido.get("league") or {}).get("id"))) in permitidas
    ]


def main():
    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave:
        sys.exit("ERROR: Falta API_FOOTBALL_KEY.")

    hoy = datetime.now(ZoneInfo("America/Bogota")).date()
    fechas = [hoy - timedelta(days=1), hoy, hoy + timedelta(days=1)]
    partidos_por_id = {}
    restantes = "No disponible"

    for fecha in fechas:
        fecha_texto = fecha.isoformat()
        parametros = urlencode({"date": fecha_texto, "timezone": "America/Bogota"})
        url = "https://v3.football.api-sports.io/fixtures?" + parametros
        solicitud = Request(url, headers={"x-apisports-key": clave})
        print("Consultando fecha:", fecha_texto)
        try:
            with urlopen(solicitud, timeout=40) as respuesta:
                datos = json.loads(respuesta.read().decode("utf-8"))
                restantes = respuesta.headers.get("x-ratelimit-requests-remaining", restantes)
        except HTTPError as error:
            cuerpo = error.read().decode("utf-8", errors="replace")
            sys.exit(f"ERROR HTTP {error.code} en {fecha_texto}: {cuerpo[:500]}")
        except URLError as error:
            sys.exit(f"ERROR DE CONEXION: {error.reason}")

        if datos.get("errors"):
            sys.exit(f"ERROR API en {fecha_texto}: {datos['errors']}")
        resultados = datos.get("response", [])
        if not isinstance(resultados, list):
            sys.exit("ERROR: Respuesta de partidos no válida.")
        for partido in resultados:
            identificador = (partido.get("fixture") or {}).get("id")
            if identificador is not None:
                partidos_por_id[str(identificador)] = partido
        print("Partidos recibidos:", len(resultados))

    # Limita la base operativa a competiciones seleccionadas para dedicar
    # el presupuesto de consultas a ligas con prioridad estadística.
    ruta_config = Path("datos/ligas_prioritarias.json")
    try:
        config = json.loads(ruta_config.read_text(encoding="utf-8"))
        ligas_prioritarias = {str(x) for x in config.get("league_ids", [])}
    except (OSError, json.JSONDecodeError) as error:
        sys.exit(f"ERROR leyendo {ruta_config}: {error}")
    if not ligas_prioritarias:
        sys.exit("ERROR: la lista de ligas prioritarias está vacía.")

    partidos = filtrar_partidos_por_liga(partidos_por_id.values(), ligas_prioritarias)
    carpeta = Path("datos")
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "partidos.json"
    if partidos:
        resultado = {
            "fuente": "API-Football",
            "actualizado_en": datetime.now(ZoneInfo("America/Bogota")).isoformat(),
            "dias_consultados": len(fechas),
            "fechas_consultadas": [fecha.isoformat() for fecha in fechas],
            "total": len(partidos),
            "partidos": partidos,
        }
        temporal = ruta.with_suffix(".tmp")
        temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
        temporal.replace(ruta)
    else:
        print("No llegaron partidos. Se conserva el archivo anterior.")

    print("--------------------------------")
    print("DESCARGA COMPLETADA")
    print("FECHAS:", fechas[0], "a", fechas[-1])
    print("PARTIDOS UNICOS:", len(partidos))
    print("SOLICITUDES RESTANTES:", restantes)
    print("--------------------------------")


if __name__ == "__main__":
    main()
