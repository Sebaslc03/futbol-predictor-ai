#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Captura aislada de alineaciones, bajas y rendimiento individual por fixture.

Por seguridad, solo muestra el plan por defecto. La opción --ejecutar habilita
consultas API explícitas. No modifica partidos.json, históricos, predicciones ni Telegram.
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
SALIDA = Path("datos/datos_jugadores.json")
ARCHIVO_CUOTAS = Path("datos/cuotas_1xbet.json")
TZ = ZoneInfo("America/Bogota")
MAX_FIXTURES_POR_EJECUCION = int(os.environ.get("VORTEX_JUGADORES_MAX_FIXTURES", "4"))
VENTANA_ALINEACION_MIN = 120
REINTENTO_ALINEACION_MIN = 15
VENTANA_BAJAS_DIAS = 7
REINTENTO_BAJAS_HORAS = 24
ESTADOS_FINALIZADOS = {"FT", "AET", "PEN", "AWD", "WO"}


def ahora():
    return datetime.now(TZ)


def fecha_fixture(partido):
    valor = ((partido.get("fixture") or {}).get("date"))
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return fecha.replace(tzinfo=TZ) if fecha.tzinfo is None else fecha.astimezone(TZ)
    except (TypeError, ValueError):
        return None


def cargar_json(ruta, defecto):
    if not ruta.exists():
        return defecto
    with ruta.open("r", encoding="utf-8") as archivo:
        datos = json.load(archivo)
    if not isinstance(datos, dict):
        raise RuntimeError(f"{ruta} debe contener un objeto JSON.")
    return datos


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


def fixtures_prioritarios_1xbet(partidos, snapshot, momento, max_dias=7):
    """Fixtures con precio 1xBet confirmado recientemente; solo ordena, no consulta API."""
    cuotas = (snapshot or {}).get("partidos") or {}
    prioritarios = set()
    for partido in partidos:
        fixture = partido.get("fixture") or {}
        fid = str(fixture.get("id") or "")
        fecha = fecha_fixture(partido)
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


def planificar(partidos, estado, momento, prioritarios_1xbet=None, solo_alineaciones=False):
    """Devuelve fixtures próximos para alineación y finalizados para stats individuales."""
    registros = estado.get("fixtures") or {}
    proximos, finalizados = [], []
    for partido in partidos:
        if not isinstance(partido, dict):
            continue
        fixture = partido.get("fixture") or {}
        fid = fixture.get("id")
        if fid is None:
            continue
        fecha = fecha_fixture(partido)
        if fecha is None:
            continue
        short = str((fixture.get("status") or {}).get("short") or "").upper()
        previo = registros.get(str(fid), {})
        if short in {"NS", "TBD", "1H", "HT", "2H", "ET", "BT"} and fecha - timedelta(minutes=VENTANA_ALINEACION_MIN) <= momento <= fecha + timedelta(minutes=90):
            # Una alineación ya disponible es definitiva para este fixture:
            # no volver a consumir API en cada ciclo de 15 minutos.
            alineacion = previo.get("alineacion") or {}
            if alineacion.get("estado") == "disponible":
                continue
            sello = previo.get("alineacion_consultada_en")
            if not sello or momento - datetime.fromisoformat(sello) >= timedelta(minutes=REINTENTO_ALINEACION_MIN):
                proximos.append((fecha, partido))
        elif short in ESTADOS_FINALIZADOS and fecha >= momento - timedelta(days=2):
            estado_individual = previo.get("rendimiento_individual_estado")
            ultimo_individual = previo.get("rendimiento_individual_consultado_en")
            if estado_individual == "disponible" or estado_individual == "sin_datos_definitivo":
                continue
            if estado_individual == "sin_datos_reintentable" and ultimo_individual:
                try:
                    if momento - datetime.fromisoformat(ultimo_individual) < timedelta(hours=24):
                        continue
                except (TypeError, ValueError):
                    pass
            finalizados.append((fecha, partido))
    prioritarios_1xbet = {str(x) for x in (prioritarios_1xbet or set())}
    proximos.sort(key=lambda x: (str((x[1].get("fixture") or {}).get("id")) not in prioritarios_1xbet, x[0]))
    finalizados.sort(key=lambda x: (str((x[1].get("fixture") or {}).get("id")) not in prioritarios_1xbet, -x[0].timestamp()))
    limite = max(1, MAX_FIXTURES_POR_EJECUCION)
    tareas_alineacion = [("alineacion", p) for _, p in proximos]
    tareas_rendimiento = [] if solo_alineaciones else [("rendimiento_individual", p) for _, p in finalizados]

    if solo_alineaciones:
        if len(tareas_alineacion) <= limite:
            return tareas_alineacion
        # Rotación determinista por intervalo de 15 minutos: evita consultar
        # siempre los mismos dos fixtures cuando la API aún no publica XI.
        slot = int(momento.timestamp() // (15 * 60))
        inicio = (slot * limite) % len(tareas_alineacion)
        return [
            tareas_alineacion[(inicio + offset) % len(tareas_alineacion)]
            for offset in range(limite)
        ]

    # Evita que una cola de partidos próximos consuma las cuatro plazas y
    # deje sin consultar indefinidamente el rendimiento de partidos finalizados.
    if tareas_alineacion and tareas_rendimiento:
        cupo_rendimiento = (limite + 1) // 2
        cupo_alineacion = limite - cupo_rendimiento
        seleccionadas = tareas_rendimiento[:cupo_rendimiento] + tareas_alineacion[:cupo_alineacion]
        restantes = tareas_rendimiento[cupo_rendimiento:] + tareas_alineacion[cupo_alineacion:]
        return (seleccionadas + restantes)[:limite]
    return (tareas_rendimiento or tareas_alineacion)[:limite]


def fixtures_para_bajas(partidos, momento, estado_datos=None, prioritarios_1xbet=None):
    """Selecciona bajas por fixture; prioriza Colombia y respeta cooldown individual."""
    elegibles = []
    prioritarios_1xbet = {str(x) for x in (prioritarios_1xbet or set())}
    registros = (estado_datos or {}).get("fixtures") or {}
    for indice, partido in enumerate(partidos):
        fecha = fecha_fixture(partido)
        fid = (partido.get("fixture") or {}).get("id")
        estado = str(((partido.get("fixture") or {}).get("status") or {}).get("short") or "").upper()
        if fid is None or not fecha or estado not in {"NS", "TBD"} or not momento <= fecha <= momento + timedelta(days=VENTANA_BAJAS_DIAS):
            continue
        previo = registros.get(str(fid), {})
        ultimo = previo.get("bajas_consultadas_en")
        if ultimo:
            try:
                if momento - datetime.fromisoformat(ultimo) < timedelta(hours=REINTENTO_BAJAS_HORAS):
                    continue
            except (TypeError, ValueError):
                pass
        pais = ((partido.get("league") or {}).get("country") or "")
        prioridad_pais = 0 if pais == "Colombia" else 1
        prioridad_cuota = 0 if str(fid) in prioritarios_1xbet else 1
        elegibles.append((prioridad_cuota, prioridad_pais, fecha, indice, str(fid)))
    elegibles.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return [item[4] for item in elegibles[:20]]


def fixture_para_baja_unica(partidos, fixture_id, momento, estado_datos=None):
    """Valida un único fixture y su cooldown sin ampliar la consulta a otros partidos."""
    objetivo = str(fixture_id).strip()
    if not objetivo.isdigit():
        raise RuntimeError("El ID de fixture para bajas debe ser numérico.")
    encontrados = [
        p for p in partidos
        if str(((p.get("fixture") or {}).get("id"))) == objetivo
    ]
    if len(encontrados) != 1:
        raise RuntimeError(f"El fixture {objetivo} no existe de forma única en datos/partidos.json.")
    partido = encontrados[0]
    fixture = partido.get("fixture") or {}
    fecha = fecha_fixture(partido)
    estado = str((fixture.get("status") or {}).get("short") or "").upper()
    if ((partido.get("league") or {}).get("country") or "") != "Colombia":
        raise RuntimeError(f"El fixture {objetivo} no pertenece a Colombia; se cancela la captura aislada.")
    if estado not in {"NS", "TBD"} or fecha is None:
        raise RuntimeError(f"El fixture {objetivo} no está pendiente; no se consultan bajas.")
    if not momento <= fecha <= momento + timedelta(days=VENTANA_BAJAS_DIAS):
        raise RuntimeError(f"El fixture {objetivo} está fuera de la ventana de captura de bajas.")
    previo = ((estado_datos or {}).get("fixtures") or {}).get(objetivo, {})
    ultimo = previo.get("bajas_consultadas_en")
    if ultimo:
        try:
            if momento - datetime.fromisoformat(ultimo) < timedelta(hours=REINTENTO_BAJAS_HORAS):
                raise RuntimeError(f"El fixture {objetivo} sigue dentro del cooldown de 24 horas.")
        except ValueError:
            pass
    return partido


def ejecutar_solo_bajas_fixture(fixture_id):
    """Realiza exactamente una consulta injuries para un único fixture colombiano."""
    if not ENTRADA.exists():
        raise RuntimeError("No existe datos/partidos.json; no se consulta la API.")
    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave or "\n" in clave or "\r" in clave:
        raise RuntimeError("Falta API_FOOTBALL_KEY o contiene saltos de línea.")
    partidos = cargar_json(ENTRADA, {"partidos": []}).get("partidos")
    if not isinstance(partidos, list):
        raise RuntimeError("datos/partidos.json no contiene una lista.")
    estado = cargar_json(SALIDA, {"version": 1, "fixtures": {}, "bajas_actualizadas_en": None})
    momento = ahora()
    partido = fixture_para_baja_unica(partidos, fixture_id, momento, estado)
    fid = str(fixture_id).strip()
    respuesta, restantes = llamada_api("injuries", {"fixture": fid}, clave)
    sello = momento.isoformat()
    registro = estado.setdefault("fixtures", {}).setdefault(fid, {})
    registro["bajas"] = marca_respuesta(respuesta)
    registro["bajas_consultadas_en"] = sello
    estado["actualizado_en"] = sello
    estado["ultima_ejecucion"] = {
        "modo": "solo_bajas_fixture",
        "solicitudes": 1,
        "restantes_api": restantes,
        "fixture": fid,
        "fixtures_bajas": 1,
        "limite_solicitudes": 1,
    }
    guardar_json_seguro(SALIDA, estado)
    print(json.dumps(estado["ultima_ejecucion"], ensure_ascii=False))


def llamada_api(endpoint, parametros, clave):
    url = f"{BASE}/{endpoint}?{urlencode(parametros)}"
    solicitud = Request(url, headers={"x-apisports-key": clave})
    try:
        with urlopen(solicitud, timeout=35) as respuesta:
            cuerpo = json.loads(respuesta.read().decode("utf-8"))
            restantes = respuesta.headers.get("x-ratelimit-requests-remaining")
    except HTTPError as error:
        detalle = error.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"HTTP {error.code} en {endpoint}: {detalle}")
    except URLError as error:
        raise RuntimeError(f"Conexión fallida en {endpoint}: {error.reason}")
    if cuerpo.get("errors"):
        raise RuntimeError(f"API-Football {endpoint}: {cuerpo['errors']}")
    return cuerpo.get("response") or [], restantes


def marca_respuesta(datos, estado_disponible="disponible"):
    return {"estado": estado_disponible if datos else "sin_datos", "datos": datos}


def ejecutar(solo_alineaciones=False):
    if not ENTRADA.exists():
        raise RuntimeError("No existe datos/partidos.json; no se consulta la API.")
    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave or "\n" in clave or "\r" in clave:
        raise RuntimeError("Falta API_FOOTBALL_KEY o contiene saltos de línea.")
    datos_partidos = cargar_json(ENTRADA, {"partidos": []})
    partidos = datos_partidos.get("partidos")
    if not isinstance(partidos, list):
        raise RuntimeError("datos/partidos.json no contiene una lista.")
    estado = cargar_json(SALIDA, {"version": 1, "fixtures": {}, "bajas_actualizadas_en": None})
    registros = estado.setdefault("fixtures", {})
    momento = ahora()
    snapshot_cuotas = {} if solo_alineaciones else cargar_json(ARCHIVO_CUOTAS, {})
    # La captura frecuente de alineaciones no depende de cuotas ni consulta bajas.
    prioritarios_1xbet = (
        set() if solo_alineaciones
        else fixtures_prioritarios_1xbet(partidos, snapshot_cuotas, momento)
    )
    sello = momento.isoformat()
    solicitudes = 0
    restantes = None

    # Una sola consulta agrupada de bajas para hasta 20 fixtures próximos.
    ids = [] if solo_alineaciones else fixtures_para_bajas(partidos, momento, estado, prioritarios_1xbet)
    debe_actualizar_bajas = bool(ids)
    if debe_actualizar_bajas:
        respuesta, restantes = llamada_api("injuries", {"ids": "-".join(ids)}, clave)
        solicitudes += 1
        por_fixture = {}
        for baja in respuesta:
            fid = (baja.get("fixture") or {}).get("id")
            if fid is not None:
                por_fixture.setdefault(str(fid), []).append(baja)
        for fid in ids:
            registro = registros.setdefault(fid, {})
            registro["bajas"] = marca_respuesta(por_fixture.get(fid, []))
            registro["bajas_consultadas_en"] = sello
        estado["bajas_actualizadas_en"] = sello

    tareas = planificar(
        partidos, estado, momento, prioritarios_1xbet,
        solo_alineaciones=solo_alineaciones,
    )
    if solo_alineaciones and not tareas:
        print(json.dumps({
            "modo": "solo_alineaciones",
            "solicitudes": 0,
            "alineaciones_pendientes": 0,
            "sin_trabajo": True,
        }, ensure_ascii=False))
        return

    tareas_procesadas = 0
    alineaciones_disponibles = 0
    for tipo, partido in tareas:
        if tareas_procesadas >= MAX_FIXTURES_POR_EJECUCION:
            break
        fixture = partido.get("fixture") or {}
        fid = str(fixture["id"])
        if tipo == "alineacion":
            respuesta, restantes = llamada_api("fixtures/lineups", {"fixture": fid}, clave)
            solicitudes += 1
            tareas_procesadas += 1
            if respuesta:
                registro = registros.setdefault(fid, {})
                registro["alineacion"] = marca_respuesta(respuesta)
                registro["alineacion_consultada_en"] = sello
                alineaciones_disponibles += 1
            elif not solo_alineaciones:
                registro = registros.setdefault(fid, {})
                registro["alineacion"] = marca_respuesta(respuesta)
                registro["alineacion_consultada_en"] = sello
        else:
            registro = registros.setdefault(fid, {})
            respuesta, restantes = llamada_api("fixtures/players", {"fixture": fid}, clave)
            registro["rendimiento_individual"] = marca_respuesta(respuesta)
            registro["rendimiento_individual_estado"] = "disponible" if respuesta else "sin_datos_reintentable"
            registro["rendimiento_individual_consultado_en"] = sello
            solicitudes += 1
            tareas_procesadas += 1

    # Las respuestas vacías de alineaciones no se persisten: el siguiente ciclo
    # de 15 minutos puede volver a consultar sin generar commits vacíos.
    if solo_alineaciones and alineaciones_disponibles == 0:
        print(json.dumps({
            "modo": "solo_alineaciones",
            "solicitudes": solicitudes,
            "alineaciones_disponibles": 0,
            "sin_datos_reintentables": tareas_procesadas,
            "sin_cambios_persistentes": True,
        }, ensure_ascii=False))
        return

    estado["actualizado_en"] = sello
    estado["ultima_ejecucion"] = {
        "modo": "solo_alineaciones" if solo_alineaciones else "completo",
        "solicitudes": solicitudes,
        "restantes_api": restantes,
        "fixtures_bajas": len(ids) if debe_actualizar_bajas else 0,
        "alineaciones_consultadas": tareas_procesadas if solo_alineaciones else sum(1 for tipo, _ in tareas[:tareas_procesadas] if tipo == "alineacion"),
        "alineaciones_disponibles": alineaciones_disponibles,
        "limite_fixtures": MAX_FIXTURES_POR_EJECUCION,
        "fixtures_prioritarios_1xbet": len(prioritarios_1xbet),
    }
    guardar_json_seguro(SALIDA, estado)
    print(json.dumps(estado["ultima_ejecucion"], ensure_ascii=False))


def main():
    if "--solo-alineaciones" in sys.argv:
        partidos = cargar_json(ENTRADA, {"partidos": []}).get("partidos", [])
        estado = cargar_json(SALIDA, {"version": 1, "fixtures": {}, "bajas_actualizadas_en": None})
        tareas = planificar(partidos, estado, ahora(), solo_alineaciones=True)
        print(f"Plan de alineaciones: {len(tareas)} fixtures dentro de ventana; no se consultan bajas ni estadísticas individuales.")
        for _, partido in tareas:
            fixture = partido.get("fixture") or {}
            equipos = partido.get("teams") or {}
            print(f"- alineacion: {fixture.get('id')} | {(equipos.get('home') or {}).get('name')} vs {(equipos.get('away') or {}).get('name')}")
        if "--ejecutar" in sys.argv:
            ejecutar(solo_alineaciones=True)
        else:
            print("Modo seguro: no se consumió API-Football. Añade --ejecutar para autorizar la captura.")
        return

    if "--solo-bajas-fixture" in sys.argv:
        indice = sys.argv.index("--solo-bajas-fixture")
        if indice + 1 >= len(sys.argv):
            raise RuntimeError("Falta el ID después de --solo-bajas-fixture.")
        fixture_id = sys.argv[indice + 1]
        if "--ejecutar" not in sys.argv:
            partidos = cargar_json(ENTRADA, {"partidos": []}).get("partidos", [])
            estado = cargar_json(SALIDA, {"version": 1, "fixtures": {}})
            partido = fixture_para_baja_unica(partidos, fixture_id, ahora(), estado)
            equipos = partido.get("teams") or {}
            print(f"Plan seguro: una sola consulta de bajas para fixture {fixture_id} | {(equipos.get('home') or {}).get('name')} vs {(equipos.get('away') or {}).get('name')}. No se consultó la API.")
            return
        ejecutar_solo_bajas_fixture(fixture_id)
        return

    partidos = cargar_json(ENTRADA, {"partidos": []}).get("partidos", [])
    estado = cargar_json(SALIDA, {"version": 1, "fixtures": {}, "bajas_actualizadas_en": None})
    momento = ahora()
    tareas = planificar(partidos, estado, momento)
    ids = fixtures_para_bajas(partidos, momento, estado)
    print(f"Plan sin consultas: {len(ids)} fixtures que necesitan consulta de bajas; {len(tareas)} tareas individuales.")
    for tipo, partido in tareas:
        fixture = partido.get("fixture") or {}
        equipos = partido.get("teams") or {}
        print(f"- {tipo}: {fixture.get('id')} | {(equipos.get('home') or {}).get('name')} vs {(equipos.get('away') or {}).get('name')}")
    if "--ejecutar" not in sys.argv:
        print("Modo seguro: no se consumió API-Football. Añade --ejecutar para autorizar consultas.")
        return
    ejecutar()


if __name__ == "__main__":
    main()
