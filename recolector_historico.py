

import json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

CARPETA = Path("datos")

ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"

ARCHIVO_PENDIENTES = CARPETA / "equipos_pendientes.json"
ARCHIVO_CONSULTADOS = CARPETA / "equipos_consultados.json"

ESTADOS_FINALIZADOS = {"FT", "AET", "PEN"}


def leer_json(archivo, defecto):
    if not archivo.exists():
        return defecto

    with archivo.open("r", encoding="utf-8") as f:
        return json.load(f)


def guardar_json(archivo, datos):
    with archivo.open("w", encoding="utf-8") as f:
        json.dump(
            datos,
            f,
            ensure_ascii=False,
            indent=2
        )


def main():
    ahora = datetime.now(
        ZoneInfo("America/Bogota")
    ).isoformat()

    CARPETA.mkdir(parents=True, exist_ok=True)

    # Leer los partidos ya descargados por API-Football
    datos = leer_json(
        ARCHIVO_PARTIDOS,
        {"partidos": []}
    )

    partidos = datos.get("partidos", [])

    # Recuperar el historial acumulado
    anterior = leer_json(
        ARCHIVO_HISTORIAL,
        {"partidos": []}
    )

    historial = {}

    for registro in anterior.get("partidos", []):
        identificador = registro.get("fixture_id")

        if identificador is not None:
            historial[str(identificador)] = registro

    nuevos = 0
    actualizados = 0
    revisados = 0

    for partido in partidos:

        fixture = partido.get("fixture") or {}
        identificador = fixture.get("id")

        if identificador is None:
            continue

        revisados += 1

        estado = (
            fixture.get("status") or {}
        ).get("short")

        # Guardar únicamente partidos finalizados
        if estado not in ESTADOS_FINALIZADOS:
            continue

        goles = partido.get("goals") or {}

        if (
            goles.get("home") is None
            or goles.get("away") is None
        ):
            continue

        equipos = partido.get("teams") or {}
        local = equipos.get("home") or {}
        visitante = equipos.get("away") or {}
        liga = partido.get("league") or {}

        if (
            local.get("id") is None
            or visitante.get("id") is None
        ):
            continue

        descanso = (
            partido.get("score", {}).get("halftime")
            or {}
        )

        clave = str(identificador)
        existia = clave in historial

        registro = {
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
                historial.get(clave, {}).get("capturado_en")
                or ahora
            )
        }

        historial[clave] = registro

        if existia:
            actualizados += 1
        else:
            nuevos += 1

    # Ordenar todos los resultados por fecha
    resultados = sorted(
        historial.values(),
        key=lambda x: x.get("fecha") or ""
    )

    salida = {
        "fuente": "API-Football",
        "metodo": "Acumulacion diaria por fechas disponibles",
        "actualizado_en": ahora,
        "total": len(resultados),
        "partidos": resultados
    }

    guardar_json(
        ARCHIVO_HISTORIAL,
        salida
    )

    # Eliminar las antiguas colas de consultas por equipo.
    # Ya no utilizamos ese procedimiento.
    for archivo in [
        ARCHIVO_PENDIENTES,
        ARCHIVO_CONSULTADOS
    ]:
        if archivo.exists():
            archivo.unlink()

    print("--------------------------------")
    print("RECOLECTOR HISTORICO FINALIZADO")
    print("--------------------------------")
    print("Partidos revisados:", revisados)
    print("Resultados nuevos:", nuevos)
    print("Resultados actualizados:", actualizados)
    print("Historial acumulado:", len(resultados))
    print("Solicitudes API adicionales: 0")
    print("Archivo:", ARCHIVO_HISTORIAL)
    print("--------------------------------")


if __name__ == "__main__":
    main()

