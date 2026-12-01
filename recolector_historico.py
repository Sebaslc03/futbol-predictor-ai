
import json
import os
import sys
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

CARPETA = Path("datos")
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_PENDIENTES = CARPETA / "equipos_pendientes.json"
ARCHIVO_CONSULTADOS = CARPETA / "equipos_consultados.json"

MAX_EQUIPOS_DIA = 80
PARTIDOS_POR_EQUIPO = 10
ESPERA_SEGUNDOS = 6.2
DIAS_ACTUALIZACION = 7

ZONA = timezone(timedelta(hours=-5))


def leer_json(ruta, defecto):
    if not ruta.exists():
        return defecto
    with ruta.open("r", encoding="utf-8") as archivo:
        return json.load(archivo)


def guardar_json(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=2)


def consultar_equipo(clave, equipo_id):
    parametros = urlencode({
        "team": equipo_id,
        "last": PARTIDOS_POR_EQUIPO,
        "timezone": "America/Bogota"
    })

    url = (
        "https://v3.football.api-sports.io/fixtures?"
        + parametros
    )

    solicitud = Request(
        url,
        headers={"x-apisports-key": clave}
    )

    try:
        with urlopen(solicitud, timeout=40) as respuesta:
            datos = json.loads(
                respuesta.read().decode("utf-8")
            )

            restante = respuesta.headers.get(
                "x-ratelimit-requests-remaining"
            )

            return datos, restante, None

    except HTTPError as error:
        contenido = error.read().decode("utf-8", errors="replace")
        try:
            datos = json.loads(contenido)
        except ValueError:
            datos = {"errors": contenido}

        return datos, None, error.code

    except URLError as error:
        return {
            "errors": str(error.reason)
        }, None, None


def convertir_partido(partido, anterior, ahora):
    fixture = partido.get("fixture") or {}
    liga = partido.get("league") or {}
    equipos = partido.get("teams") or {}
    local = equipos.get("home") or {}
    visitante = equipos.get("away") or {}
    goles = partido.get("goals") or {}
    estado = (fixture.get("status") or {}).get("short")

    if estado not in ("FT", "AET", "PEN"):
        return None

    if goles.get("home") is None or goles.get("away") is None:
        return None

    if local.get("id") is None or visitante.get("id") is None:
        return None

    descanso = (
        partido.get("score", {}).get("halftime") or {}
    )

    identificador = fixture.get("id")

    if identificador is None:
        return None

    return {
        "fixture_id": identificador,
        "fecha": fixture.get("date"),
        "liga_id": liga.get("id"),
        "liga": liga.get("name"),
        "pais": liga.get("country"),
        "temporada": liga.get("season"),
        "jornada": liga.get("round"),
        "local_id": local.get("id"),
        "local": local.get("name"),
        "visitante_id": visitante.get("id"),
        "visitante": visitante.get("name"),
        "goles_local": goles.get("home"),
        "goles_visitante": goles.get("away"),
        "descanso_local": descanso.get("home"),
        "descanso_visitante": descanso.get("away"),
        "estado": estado,
        "capturado_en": (
            anterior.get("capturado_en")
            or ahora.isoformat()
        )
    }


def fecha_actualizacion(valor):
    if not valor:
        return None

    try:
        fecha = datetime.fromisoformat(valor)
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha
    except (ValueError, TypeError):
        return None


def main():
    clave = os.environ.get("API_FOOTBALL_KEY")

    if not clave:
        sys.exit("ERROR: Falta configurar API_FOOTBALL_KEY.")

    ahora = datetime.now(ZONA)
    CARPETA.mkdir(parents=True, exist_ok=True)

    datos_partidos = leer_json(ARCHIVO_PARTIDOS, {"partidos": []})
    datos_historial = leer_json(ARCHIVO_HISTORIAL, {"partidos": []})
    datos_pendientes = leer_json(ARCHIVO_PENDIENTES, {"equipos": []})
    datos_consultados = leer_json(ARCHIVO_CONSULTADOS, {"equipos": {}})

    historial = {
        str(p["fixture_id"]): p
        for p in datos_historial.get("partidos", [])
        if p.get("fixture_id") is not None
    }

    consultados = datos_consultados.get("equipos", {})
    pendientes = {}

    for equipo in datos_pendientes.get("equipos", []):
        pendientes[str(equipo["id"])] = equipo

    # Incorporar equipos de los próximos partidos.
    partidos = datos_partidos.get("partidos", [])

    equipos_nuevos = 0

    for partido in partidos:
        fixture = partido.get("fixture") or {}
        estado = (fixture.get("status") or {}).get("short")

        if estado not in ("NS", "TBD"):
            continue

        for lado in ("home", "away"):
            equipo = (
                partido.get("teams", {}).get(lado) or {}
            )

            identificador = equipo.get("id")

            if identificador is None:
                continue

            clave_equipo = str(identificador)
            ultima = fecha_actualizacion(
                consultados.get(clave_equipo)
            )

            vigente = (
                ultima is not None
                and ahora - ultima < timedelta(days=DIAS_ACTUALIZACION)
            )

            if vigente:
                continue

            if clave_equipo not in pendientes:
                pendientes[clave_equipo] = {
                    "id": identificador,
                    "nombre": equipo.get("name", "Equipo desconocido"),
                    "proximo_partido": fixture.get("date", "")
                }
                equipos_nuevos += 1

    # Ordenar primero los equipos con partidos más próximos.
    cola = sorted(
        pendientes.values(),
        key=lambda x: x.get("proximo_partido") or "9999"
    )

    seleccionados = cola[:MAX_EQUIPOS_DIA]

    print("EQUIPOS PENDIENTES:", len(cola))
    print("EQUIPOS NUEVOS:", equipos_nuevos)
    print("LIMITE DE HOY:", len(seleccionados))

    consultados_hoy = 0
    partidos_nuevos = 0
    bloqueados = 0
    detener = False

    for equipo in seleccionados:

        identificador = str(equipo["id"])
        print("Consultando:", equipo["nombre"], identificador)

        # Respetar el límite de solicitudes por minuto.
        time.sleep(ESPERA_SEGUNDOS)

        datos, restante, codigo = consultar_equipo(
            clave, identificador
        )

        if codigo == 429:
            print("Limite de solicitudes alcanzado.")
            break

        if codigo in (401, 403):
            sys.exit(
                f"Error de autorizacion HTTP: {codigo}. "
                "Revisa la API Key y el plan."
            )

        errores = datos.get("errors", [])

        if errores:
            mensaje = json.dumps(errores, ensure_ascii=False)

            if "Free plans do not have access" in mensaje:
                print("Equipo restringido por el plan:", identificador)
                pendientes.pop(identificador, None)
                bloqueados += 1
                continue

            print("Error consultando equipo:", mensaje)
            continue

        # La petición se realizó correctamente.
        consultados[identificador] = ahora.isoformat()
        pendientes.pop(identificador, None)
        consultados_hoy += 1

        for partido in datos.get("response", []):
            anterior = historial.get(
                str((partido.get("fixture") or {}).get("id")),
                {}
            )

            registro = convertir_partido(
                partido, anterior, ahora
            )

            if registro:
                historial[str(registro["fixture_id"])] = registro
                partidos_nuevos += 1

        if restante is not None:
            try:
                if int(restante) <= 5:
                    print("Quedan pocas solicitudes disponibles.")
                    detener = True
            except ValueError:
                pass

        if detener:
            break

    # Guardar el historial acumulado y sin duplicados.
    historicos = sorted(
        historial.values(),
        key=lambda x: x.get("fecha") or ""
    )

    guardar_json(ARCHIVO_HISTORIAL, {
        "fuente": "API-Football",
        "actualizado_en": ahora.isoformat(),
        "total": len(historicos),
        "partidos": historicos
    })

    guardar_json(ARCHIVO_PENDIENTES, {
        "actualizado_en": ahora.isoformat(),
        "total_pendientes": len(pendientes),
        "equipos": sorted(
            pendientes.values(),
            key=lambda x: x.get("proximo_partido") or "9999"
        )
    })

    guardar_json(ARCHIVO_CONSULTADOS, {
        "actualizado_en": ahora.isoformat(),
        "equipos": consultados
    })

    print("--------------------------------")
    print("RECOLECCION HISTORICA FINALIZADA")
    print("Equipos consultados:", consultados_hoy)
    print("Partidos añadidos o actualizados:", partidos_nuevos)
    print("Historial acumulado:", len(historicos))
    print("Equipos pendientes:", len(pendientes))
    print("Equipos bloqueados por plan:", bloqueados)
    print("--------------------------------")


if __name__ == "__main__":
    main()
