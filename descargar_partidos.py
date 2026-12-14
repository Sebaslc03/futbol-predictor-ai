#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Descarga partidos de ayer y los próximos siete días desde API-Football."""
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


def marcar_cupo_agotado(detalle):
    mensaje = "API_FOOTBALL_KEY alcanzó el límite diario; se conservan los últimos datos descargados."
    print("AVISO:", mensaje, detalle)
    ruta_env = os.environ.get("GITHUB_ENV")
    if ruta_env:
        with open(ruta_env, "a", encoding="utf-8") as archivo:
            archivo.write("VORTEX_API_QUOTA_EXHAUSTED=true\\n")


def es_limite_diario(detalle):
    texto = str(detalle).lower()
    return "request limit for the day" in texto or "rate limit" in texto


def fechas_consulta(hoy, dias_futuros=7, dias_pasados=1):
    """Fechas inclusivas para ampliar cobertura sin aumentar consultas sin control."""
    futuros = max(1, min(14, int(dias_futuros)))
    pasados = max(0, min(2, int(dias_pasados)))
    return [hoy + timedelta(days=desfase) for desfase in range(-pasados, futuros + 1)]


def main():
    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave:
        sys.exit("ERROR: Falta API_FOOTBALL_KEY.")

    hoy = datetime.now(ZoneInfo("America/Bogota")).date()
    try:
        dias_futuros = int(os.environ.get("VORTEX_FIXTURES_DIAS_FUTUROS", "7"))
    except (TypeError, ValueError):
        dias_futuros = 7
    fechas = fechas_consulta(hoy, dias_futuros=dias_futuros, dias_pasados=1)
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
            if es_limite_diario(cuerpo):
                marcar_cupo_agotado(cuerpo[:300])
                return
            sys.exit(f"ERROR HTTP {error.code} en {fecha_texto}: {cuerpo[:500]}")
        except URLError as error:
            sys.exit(f"ERROR DE CONEXION: {error.reason}")

        if datos.get("errors"):
            detalle = datos["errors"]
            if es_limite_diario(detalle):
                marcar_cupo_agotado(detalle)
                return
            sys.exit(f"ERROR API en {fecha_texto}: {detalle}")
        resultados = datos.get("response", [])
        if not isinstance(resultados, list):
            sys.exit("ERROR: Respuesta de partidos no válida.")
        for partido in resultados:
            identificador = (partido.get("fixture") or {}).get("id")
            if identificador is not None:
                partidos_por_id[str(identificador)] = partido
        print("Partidos recibidos:", len(resultados))

    # Conserva todos los partidos de las competiciones que devuelve API-Football.
    # La selección final exige muestras estadísticas y cuotas Betano verificadas.
    partidos = [p for p in partidos_por_id.values() if isinstance(p, dict)]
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
            "total_competiciones": len({str((p.get("league") or {}).get("id")) for p in partidos if (p.get("league") or {}).get("id") is not None}),
            "partidos": partidos,
        }
        temporal = ruta.with_suffix(".tmp")
        temporal.write_text(json.dumps(resultado, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        temporal.replace(ruta)
    else:
        print("No llegaron partidos. Se conserva el archivo anterior.")

    print("--------------------------------")
    print("DESCARGA COMPLETADA")
    print("FECHAS:", fechas[0], "a", fechas[-1], "| días futuros:", len(fechas) - 1)
    print("PARTIDOS UNICOS:", len(partidos))
    print("COMPETICIONES DISPONIBLES:", len({str((p.get("league") or {}).get("id")) for p in partidos if (p.get("league") or {}).get("id") is not None}))
    print("SOLICITUDES RESTANTES:", restantes)
    print("--------------------------------")


if __name__ == "__main__":
    main()
