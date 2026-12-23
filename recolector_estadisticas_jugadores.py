#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Recolector incremental de estadísticas de jugadores por equipo, liga y temporada.

Por defecto solo muestra el plan. --ejecutar habilita consultas API.
Máximo configurable de páginas por ejecución; no toca históricos, predicciones ni Telegram.
"""
import json
import os
import sys
import shutil
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://v3.football.api-sports.io"
ENTRADA = Path("datos/partidos.json")
SALIDA = Path("datos/estadisticas_jugadores_temporada.json")
ARCHIVO_CUOTAS = Path("datos/cuotas_1xbet.json")
TZ = ZoneInfo("America/Bogota")
MAX_PAGINAS_POR_EJECUCION = max(1, int(os.environ.get("VORTEX_PAGINAS_JUGADORES_TEMPORADA", "20")))
VENTANA_DIAS = 14
REINTENTO_HORAS = 24


def ahora():
    return datetime.now(TZ)


def leer_json(ruta, defecto):
    if not ruta.exists():
        return defecto
    with ruta.open("r", encoding="utf-8") as archivo:
        datos = json.load(archivo)
    if not isinstance(datos, dict):
        raise RuntimeError(f"{ruta} debe contener un objeto JSON.")
    return datos


def normalizar_estados_sin_datos(estado):
    """Evita presentar como completa una temporada consultada sin jugadores."""
    registros = estado.setdefault("competiciones", {})
    corregidos = 0
    for registro in registros.values():
        if not isinstance(registro, dict):
            continue
        jugadores = registro.get("jugadores") or []
        capturados = int(registro.get("jugadores_capturados") or len(jugadores))
        if registro.get("estado") == "completo" and capturados == 0:
            registro["estado"] = "sin_datos_reintentable"
            registro["jugadores_capturados"] = 0
            corregidos += 1
    return corregidos


def guardar_json_seguro(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(ruta.suffix + ".tmp")
    respaldo = ruta.with_suffix(ruta.suffix + ".bak")
    with temporal.open("w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=2)
        archivo.flush()
        os.fsync(archivo.fileno())
    if ruta.exists():
        shutil.copy2(ruta, respaldo)
    temporal.replace(ruta)


def fecha_partido(partido):
    valor = (partido.get("fixture") or {}).get("date")
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return fecha.replace(tzinfo=TZ) if fecha.tzinfo is None else fecha.astimezone(TZ)
    except (TypeError, ValueError):
        return None


def clave_competicion(team_id, league_id, season):
    return f"{team_id}:{league_id}:{season}"


# Orden de prioridad para la cola: primero Colombia; después las ligas
# principales de mayor seguimiento; luego otros torneos de países prioritarios.
PAISES_PRIORITARIOS = [
    "Colombia", "England", "Spain", "Italy", "Germany", "France",
    "Brazil", "Argentina", "Portugal", "Netherlands", "Belgium",
    "Scotland", "Turkey", "Mexico", "USA", "Saudi-Arabia", "Japan",
]
LIGAS_PRINCIPALES = {
    ("England", "Premier League"),
    ("Spain", "La Liga"),
    ("Italy", "Serie A"),
    ("Germany", "Bundesliga"),
    ("France", "Ligue 1"),
    ("Brazil", "Serie A"),
    ("Argentina", "Liga Profesional"),
    ("Argentina", "Primera División"),
    ("Portugal", "Primeira Liga"),
    ("Netherlands", "Eredivisie"),
    ("Belgium", "Jupiler Pro League"),
    ("Scotland", "Premiership"),
    ("Turkey", "Süper Lig"),
    ("Mexico", "Liga MX"),
    ("USA", "Major League Soccer"),
    ("Saudi-Arabia", "Pro League"),
    ("Japan", "J1 League"),
}


def prioridad_candidato(candidato):
    pais = candidato.get("country") or ""
    liga = candidato.get("league_name") or ""
    if pais == "Colombia":
        nivel = 0
    elif (pais, liga) in LIGAS_PRINCIPALES:
        nivel = 1
    elif pais in PAISES_PRIORITARIOS:
        nivel = 2
    else:
        nivel = 3
    try:
        orden_pais = PAISES_PRIORITARIOS.index(pais)
    except ValueError:
        orden_pais = len(PAISES_PRIORITARIOS)
    return nivel, orden_pais


def fixtures_prioritarios_1xbet(partidos, snapshot, momento, max_dias=14):
    """Fixtures con precio 1xBet confirmado recientemente; solo cambia el orden de captura."""
    cuotas = (snapshot or {}).get("partidos") or {}
    prioritarios = set()
    for partido in partidos:
        fixture = partido.get("fixture") or {}
        fid = str(fixture.get("id") or "")
        fecha = fecha_partido(partido)
        if not fid or fecha is None or not momento <= fecha <= momento + timedelta(days=max_dias):
            continue
        registro = cuotas.get(fid) or {}
        for dato in (registro.get("cuotas") or {}).values():
            if not isinstance(dato, dict) or str(dato.get("bookmaker_id")) != "11" or dato.get("estado") != "confirmada":
                continue
            sello = dato.get("confirmada_en") or dato.get("actualizada_en")
            try:
                confirmada = datetime.fromisoformat(str(sello).replace("Z", "+00:00"))
                confirmada = confirmada.replace(tzinfo=TZ) if confirmada.tzinfo is None else confirmada.astimezone(TZ)
            except (TypeError, ValueError):
                continue
            edad = (momento - confirmada).total_seconds() / 3600
            if -0.05 <= edad <= 72:
                prioritarios.add(fid)
                break
    return prioritarios


def candidatos_temporada(partidos, estado, momento, prioritarios_1xbet=None):
    """Une equipos próximos con tareas pendientes persistidas, aunque ya no tengan fixture próximo."""
    candidatos = {}
    registros = estado.get("competiciones") or {}

    # Primero recupera tareas pendientes guardadas: nunca se abandonan al salir
    # un equipo de la ventana de 14 días de próximos partidos.
    for key, previo in registros.items():
        if not isinstance(previo, dict) or (previo.get("estado") == "completo" and int(previo.get("jugadores_capturados") or len(previo.get("jugadores") or [])) > 0):
            continue
        try:
            team_id = int(previo["team_id"])
            league_id = int(previo["league_id"])
            season = int(previo["season"])
        except (KeyError, TypeError, ValueError):
            # Registros antiguos sin identificadores completos se reconstruyen
            # cuando el equipo vuelva a aparecer en próximos partidos.
            continue
        # Si una temporada quedó pendiente porque la API devolvió más páginas,
        # continuar con la siguiente página no es un reintento: es la misma tarea.
        # El cooldown de 24 h se reserva para consultas completas/sin datos.
        continuar_paginacion = (
            previo.get("estado") == "pendiente"
            and previo.get("siguiente_pagina") is not None
        )
        ultimo = previo.get("ultima_consulta")
        if ultimo and not continuar_paginacion:
            try:
                if momento - datetime.fromisoformat(ultimo) < timedelta(hours=REINTENTO_HORAS):
                    continue
            except (TypeError, ValueError):
                pass
        candidatos[key] = {
            "team_id": team_id,
            "league_id": league_id,
            "season": season,
            "team_name": previo.get("team_name"),
            "league_name": previo.get("league_name"),
            "country": previo.get("country"),
            "proximo_fixture": previo.get("proximo_fixture"),
            "fecha_proximo": previo.get("fecha_proximo") or "9999-12-31",
            "ultima_consulta": ultimo or "",
            "continuar_paginacion": previo.get("siguiente_pagina") is not None,
        }

    # Añade equipos nuevos que juegan dentro de los próximos 14 días.
    for partido in partidos:
        if not isinstance(partido, dict):
            continue
        fixture = partido.get("fixture") or {}
        fecha = fecha_partido(partido)
        liga = partido.get("league") or {}
        temporada = liga.get("season")
        liga_id = liga.get("id")
        if fecha is None or not (momento <= fecha <= momento + timedelta(days=VENTANA_DIAS)):
            continue
        if temporada is None or liga_id is None:
            continue
        equipos = partido.get("teams") or {}
        for lado in ("home", "away"):
            equipo = equipos.get(lado) or {}
            team_id = equipo.get("id")
            if team_id is None:
                continue
            key = clave_competicion(team_id, liga_id, temporada)
            previo = registros.get(key, {})
            if (previo.get("estado") == "completo" and int(previo.get("jugadores_capturados") or len(previo.get("jugadores") or [])) > 0) or key in candidatos:
                continue
            continuar_paginacion = (
                previo.get("estado") == "pendiente"
                and previo.get("siguiente_pagina") is not None
            )
            ultimo = previo.get("ultima_consulta")
            if ultimo and not continuar_paginacion:
                try:
                    if momento - datetime.fromisoformat(ultimo) < timedelta(hours=REINTENTO_HORAS):
                        continue
                except (TypeError, ValueError):
                    pass
            candidatos[key] = {
                "team_id": int(team_id),
                "league_id": int(liga_id),
                "season": int(temporada),
                "team_name": equipo.get("name"),
                "league_name": liga.get("name"),
                "country": liga.get("country"),
                "proximo_fixture": fixture.get("id"),
                "fecha_proximo": fecha.isoformat(),
                "ultima_consulta": previo.get("ultima_consulta") or "",
                "continuar_paginacion": previo.get("siguiente_pagina") is not None,
            }
    # Dentro de cada nivel de prioridad, atiende primero la competición
    # que lleva más tiempo sin consultarse. Así las colas grandes rotan y no
    # dependen únicamente de la fecha del próximo partido.
    prioritarios_1xbet = {str(x) for x in (prioritarios_1xbet or set())}
    return sorted(
        candidatos.values(),
        key=lambda x: (
            0 if str(x.get("proximo_fixture") or "") in prioritarios_1xbet else 1,
            *prioridad_candidato(x),
            0 if x.get("continuar_paginacion") else 1,
            x.get("ultima_consulta") or "",
            x["fecha_proximo"],
            x.get("league_name") or "",
        ),
    )


def planificar_paginas(partidos, estado, momento, limite=None, prioritarios_1xbet=None):
    limite = MAX_PAGINAS_POR_EJECUCION if limite is None else max(0, limite)
    if limite == 0:
        return []
    registros = estado.get("competiciones") or {}
    tareas = []
    for candidato in candidatos_temporada(partidos, estado, momento, prioritarios_1xbet):
        key = clave_competicion(candidato["team_id"], candidato["league_id"], candidato["season"])
        previo = registros.get(key, {})
        pagina = int(previo.get("siguiente_pagina") or 1)
        tareas.append((key, candidato, pagina))
        if len(tareas) >= limite:
            break
    return tareas

# Captura extraordinaria y estrictamente limitada a la final de Copa Colombia.
EQUIPOS_FINAL_COLOMBIA = {
    "1136:241:2026": 1136,  # Once Caldas
    "1138:241:2026": 1138,  # América de Cali
}
MAX_CONSULTAS_FINAL_COLOMBIA = 10


def planificar_final_colombia(estado, momento):
    registros = estado.get("competiciones") or {}
    tareas = []
    for key, team_id in EQUIPOS_FINAL_COLOMBIA.items():
        previo = registros.get(key)
        if not isinstance(previo, dict):
            continue
        if int(previo.get("team_id") or 0) != team_id or int(previo.get("league_id") or 0) != 241 or int(previo.get("season") or 0) != 2026:
            continue
        if previo.get("estado") == "completo" and int(previo.get("jugadores_capturados") or len(previo.get("jugadores") or [])) > 0:
            continue
        ultimo = previo.get("ultima_consulta")
        if ultimo:
            try:
                if momento - datetime.fromisoformat(ultimo) < timedelta(hours=REINTENTO_HORAS):
                    continue
            except (TypeError, ValueError):
                pass
        pagina = int(previo.get("siguiente_pagina") or 1)
        total = int(previo.get("paginas_totales") or 1)
        if pagina <= total or not previo.get("jugadores"):
            tareas.append((key, previo, pagina))
    return tareas[:MAX_CONSULTAS_FINAL_COLOMBIA]


def ejecutar_final_colombia():
    if not ENTRADA.exists():
        raise RuntimeError("No existe datos/partidos.json; no se consulta la API.")
    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave or "\n" in clave or "\r" in clave:
        raise RuntimeError("Falta API_FOOTBALL_KEY o contiene saltos de línea.")
    estado = leer_json(SALIDA, {"version": 1, "competiciones": {}})
    normalizar_estados_sin_datos(estado)
    registros = estado.setdefault("competiciones", {})
    momento = ahora()
    tareas = planificar_final_colombia(estado, momento)
    solicitudes = 0
    restantes = None
    for key, previo, pagina_inicial in tareas:
        pagina = pagina_inicial
        consultas_equipo = 0
        while pagina is not None and solicitudes < MAX_CONSULTAS_FINAL_COLOMBIA and consultas_equipo < MAX_CONSULTAS_FINAL_COLOMBIA // len(EQUIPOS_FINAL_COLOMBIA):
            team_id = EQUIPOS_FINAL_COLOMBIA[key]
            parametros = {"team": team_id, "league": 241, "season": 2026, "page": pagina}
            respuesta, paging, restantes = llamada_api(parametros, clave)
            existentes = {str((x.get("player") or {}).get("id")): x for x in previo.get("jugadores", [])}
            for jugador in respuesta:
                player_id = (jugador.get("player") or {}).get("id")
                if player_id is not None:
                    existentes[str(player_id)] = jugador
            previo["jugadores"] = list(existentes.values())
            completadas = set(int(x) for x in previo.get("paginas_completadas", []))
            completadas.add(pagina)
            previo["paginas_completadas"] = sorted(completadas)
            total = int(paging.get("total") or pagina)
            previo["paginas_totales"] = total
            pagina = pagina + 1 if pagina < total else None
            previo["siguiente_pagina"] = pagina
            previo["estado"] = ("completo" if previo["jugadores"] else "sin_datos_reintentable") if pagina is None else "pendiente"
            previo["ultima_consulta"] = ahora().isoformat()
            previo["jugadores_capturados"] = len(previo["jugadores"])
            solicitudes += 1
            consultas_equipo += 1
            estado["actualizado_en"] = ahora().isoformat()
            estado["ultima_ejecucion"] = {
                "modo": "solo_estadisticas_final_colombia",
                "solicitudes": solicitudes,
                "restantes_api": restantes,
                "limite_solicitudes": MAX_CONSULTAS_FINAL_COLOMBIA,
                "equipos_permitidos": [1136, 1138],
            }
            guardar_json_seguro(SALIDA, estado)
            if pagina is None:
                break
    estado["actualizado_en"] = ahora().isoformat()
    estado["ultima_ejecucion"] = {
        "modo": "solo_estadisticas_final_colombia",
        "solicitudes": solicitudes,
        "restantes_api": restantes,
        "limite_solicitudes": MAX_CONSULTAS_FINAL_COLOMBIA,
        "equipos_permitidos": [1136, 1138],
        "equipos_procesados": len(tareas),
    }
    guardar_json_seguro(SALIDA, estado)
    print(json.dumps(estado["ultima_ejecucion"], ensure_ascii=False))


def llamada_api(parametros, clave):
    url = f"{BASE}/players?{urlencode(parametros)}"
    solicitud = Request(url, headers={"x-apisports-key": clave})
    try:
        with urlopen(solicitud, timeout=35) as respuesta:
            cuerpo = json.loads(respuesta.read().decode("utf-8"))
            restantes = respuesta.headers.get("x-ratelimit-requests-remaining")
    except HTTPError as error:
        detalle = error.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"HTTP {error.code} en players: {detalle}")
    except URLError as error:
        raise RuntimeError(f"Conexión fallida en players: {error.reason}")
    if cuerpo.get("errors"):
        raise RuntimeError(f"API-Football players: {cuerpo['errors']}")
    return cuerpo.get("response") or [], cuerpo.get("paging") or {}, restantes


def ejecutar():
    if not ENTRADA.exists():
        raise RuntimeError("No existe datos/partidos.json; se cancela sin consultar la API.")
    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave or "\n" in clave or "\r" in clave:
        raise RuntimeError("Falta API_FOOTBALL_KEY o contiene saltos de línea.")
    partidos = leer_json(ENTRADA, {}).get("partidos")
    if not isinstance(partidos, list):
        raise RuntimeError("datos/partidos.json no contiene una lista.")
    estado = leer_json(SALIDA, {"version": 1, "competiciones": {}})
    normalizar_estados_sin_datos(estado)
    registros = estado.setdefault("competiciones", {})
    momento = ahora()
    snapshot_cuotas = leer_json(ARCHIVO_CUOTAS, {})
    prioritarios_1xbet = fixtures_prioritarios_1xbet(partidos, snapshot_cuotas, momento)
    sello = momento.isoformat()
    tareas = planificar_paginas(partidos, estado, momento, prioritarios_1xbet=prioritarios_1xbet)
    solicitudes = 0
    restantes = None

    for key, candidato, pagina in tareas:
        parametros = {
            "team": candidato["team_id"],
            "league": candidato["league_id"],
            "season": candidato["season"],
            "page": pagina,
        }
        respuesta, paging, restantes = llamada_api(parametros, clave)
        registro = registros.setdefault(key, {
            **candidato, "jugadores": [], "paginas_completadas": [],
            "siguiente_pagina": 1, "estado": "pendiente",
        })
        # Evita duplicados si una página se reintenta tras una interrupción.
        existentes = {str((x.get("player") or {}).get("id")): x for x in registro.get("jugadores", [])}
        for jugador in respuesta:
            player_id = (jugador.get("player") or {}).get("id")
            if player_id is not None:
                existentes[str(player_id)] = jugador
        registro["jugadores"] = list(existentes.values())
        completadas = set(int(x) for x in registro.get("paginas_completadas", []))
        completadas.add(pagina)
        registro["paginas_completadas"] = sorted(completadas)
        total = int(paging.get("total") or pagina)
        registro["paginas_totales"] = total
        registro["siguiente_pagina"] = pagina + 1 if pagina < total else None
        if pagina >= total:
            registro["estado"] = "completo" if registro["jugadores"] else "sin_datos_reintentable"
        else:
            registro["estado"] = "pendiente"
        registro["ultima_consulta"] = sello
        registro["jugadores_capturados"] = len(registro["jugadores"])
        solicitudes += 1

        # Punto de control por página: si una llamada posterior falla o el
        # proceso se interrumpe, las páginas ya recibidas quedan persistidas.
        estado["actualizado_en"] = ahora().isoformat()
        estado["ultima_ejecucion"] = {
            "solicitudes": solicitudes,
            "restantes_api": restantes,
            "limite_paginas": MAX_PAGINAS_POR_EJECUCION,\n            "fixtures_prioritarios_1xbet": len(prioritarios_1xbet),
            "temporadas_en_cola": sum(
                1 for x in registros.values() if x.get("estado") != "completo"
            ),
        }
        guardar_json_seguro(SALIDA, estado)

    estado["actualizado_en"] = sello
    estado["ultima_ejecucion"] = {
        "solicitudes": solicitudes,
        "restantes_api": restantes,
        "limite_paginas": MAX_PAGINAS_POR_EJECUCION,
        "temporadas_en_cola": sum(1 for x in registros.values() if x.get("estado") != "completo"),
    }
    guardar_json_seguro(SALIDA, estado)
    print(json.dumps(estado["ultima_ejecucion"], ensure_ascii=False))


def main():
    if "--solo-final-colombia" in sys.argv:
        estado = leer_json(SALIDA, {"version": 1, "competiciones": {}})
        tareas = planificar_final_colombia(estado, ahora())
        print(f"Plan aislado: {len(tareas)} consultas máximas para Once Caldas y América de Cali; no se consultan otros equipos.")
        for key, registro, pagina in tareas:
            print(f"- {registro.get('team_name')} | equipo {EQUIPOS_FINAL_COLOMBIA[key]} | Copa Colombia 2026 | página {pagina}")
        if "--ejecutar" not in sys.argv:
            print("Modo seguro: no se consumió API-Football.")
            return
        ejecutar_final_colombia()
        return

    partidos = leer_json(ENTRADA, {}).get("partidos", [])
    estado = leer_json(SALIDA, {"version": 1, "competiciones": {}})
    tareas = planificar_paginas(partidos, estado, ahora())
    print(f"Plan sin consultas: {len(tareas)} páginas de estadísticas individuales.")
    for key, candidato, pagina in tareas:
        print(f"- {candidato.get('team_name')} | {candidato.get('league_name')} {candidato['season']} | equipo {candidato['team_id']} | página {pagina}")
    if "--ejecutar" not in sys.argv:
        print("Modo seguro: no se consumió API-Football. Añade --ejecutar para autorizar consultas.")
        return
    ejecutar()


if __name__ == "__main__":
    main()
