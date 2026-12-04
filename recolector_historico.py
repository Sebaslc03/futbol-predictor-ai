
import json
import os
import sys
import time
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from urllib.error import HTTPError

CARPETA = Path("datos")

ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"

ESTADOS_FINALIZADOS = {"FT", "AET", "PEN"}

# Límites de seguridad
MAX_PETICIONES_POR_EJECUCION = 15
SEGUNDOS_DE_ESPERA = 6


def leer_json(archivo, defecto):
    if not archivo.exists():
        return defecto

    try:
        with archivo.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        print(f"⚠️ No se pudo leer {archivo}: {e}")
        return defecto


def guardar_json(archivo, datos):
    temporal = archivo.with_suffix(archivo.suffix + ".tmp")

    with temporal.open("w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)

    temporal.replace(archivo)


def es_limite_diario(errores):
    texto = json.dumps(errores, ensure_ascii=False).lower()

    indicadores = [
        "request limit",
        "requests limit",
        "reached the request limit",
        "limit of requests",
        "daily limit",
        "quota",
        "rate limit"
    ]

    return any(indicador in texto for indicador in indicadores)


def obtener_estadisticas(partido_id, clave_api):
    url = (
        "https://v3.football.api-sports.io/"
        f"fixtures/statistics?fixture={partido_id}"
    )

    solicitud = Request(
        url,
        headers={"x-apisports-key": clave_api}
    )

    try:
        with urlopen(solicitud, timeout=20) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))

            errores = datos.get("errors")

            if errores:
                print(
                    f"⚠️ Error API en estadísticas del partido "
                    f"{partido_id}: {errores}"
                )

                if es_limite_diario(errores):
                    return "LIMITE_DIARIO"

                return None

            return datos.get("response", [])

    except HTTPError as e:
        cuerpo = ""

        try:
            cuerpo = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass

        print(f"⚠️ Error HTTP {e.code}: {cuerpo[:300]}")

        if e.code == 429:
            return "LIMITE_DIARIO"

        return None

    except Exception as e:
        print(
            f"⚠️ Error de conexión en partido "
            f"{partido_id}: {e}"
        )
        return None


def extraer_estadisticas(response_stats, local_id, visitante_id):
    stats_finales = {
        "local": {
            "corners": None,
            "amarillas": None,
            "rojas": None,
            "tiros_arco": None,
            "tiros_totales": None
        },
        "visitante": {
            "corners": None,
            "amarillas": None,
            "rojas": None,
            "tiros_arco": None,
            "tiros_totales": None
        }
    }

    equivalencias = {
        "Corner Kicks": "corners",
        "Yellow Cards": "amarillas",
        "Red Cards": "rojas",
        "Shots on Goal": "tiros_arco",
        "Total Shots": "tiros_totales"
    }

    for equipo_stats in response_stats:
        team_id = equipo_stats.get("team", {}).get("id")

        if team_id == local_id:
            destino = "local"
        elif team_id == visitante_id:
            destino = "visitante"
        else:
            continue

        for stat in equipo_stats.get("statistics", []):
            tipo = stat.get("type")
            campo = equivalencias.get(tipo)

            if not campo:
                continue

            valor = stat.get("value")

            if isinstance(valor, str):
                valor = valor.replace("%", "").strip()

            try:
                stats_finales[destino][campo] = int(valor)
            except (ValueError, TypeError):
                stats_finales[destino][campo] = None

    return stats_finales


def main():
    ahora = datetime.now(
        ZoneInfo("America/Bogota")
    ).isoformat()

    clave_api = os.environ.get("API_FOOTBALL_KEY")

    if not clave_api:
        sys.exit(
            "❌ ERROR: Falta API_FOOTBALL_KEY "
            "en las variables de entorno."
        )

    CARPETA.mkdir(parents=True, exist_ok=True)

    datos = leer_json(
        ARCHIVO_PARTIDOS,
        {"partidos": []}
    )

    partidos = datos.get("partidos", [])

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
    peticiones_estadisticas = 0
    limite_alcanzado = False

    for partido in partidos:
        fixture = partido.get("fixture") or {}
        identificador = fixture.get("id")

        if identificador is None:
            continue

        revisados += 1

        estado = (fixture.get("status") or {}).get("short")

        if estado not in ESTADOS_FINALIZADOS:
            continue

        goles = partido.get("goals") or {}

        if goles.get("home") is None or goles.get("away") is None:
            continue

        equipos = partido.get("teams") or {}
        local = equipos.get("home") or {}
        visitante = equipos.get("away") or {}
        liga = partido.get("league") or {}

        if local.get("id") is None or visitante.get("id") is None:
            continue

        descanso = (
            partido.get("score", {}).get("halftime") or {}
        )

        clave = str(identificador)
        existia = clave in historial

        registro_anterior = historial.get(clave, {})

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
                registro_anterior.get("capturado_en") or ahora
            )
        }

        # Conservar estadísticas anteriores.
        estadisticas_anteriores = registro_anterior.get(
            "estadisticas"
        )

        if estadisticas_anteriores is not None:
            registro["estadisticas"] = estadisticas_anteriores

        elif limite_alcanzado:
            registro["estadisticas"] = None

        elif peticiones_estadisticas >= MAX_PETICIONES_POR_EJECUCION:
            print("⏸️ Se alcanzó el máximo de consultas de esta ejecución.")
            registro["estadisticas"] = None

        else:
            print(
                f"🔍 Consultando estadísticas: "
                f"{local.get('name')} vs {visitante.get('name')}"
            )

            # Contar cada intento, incluso si la API responde con error.
            peticiones_estadisticas += 1

            respuesta_stats = obtener_estadisticas(
                identificador,
                clave_api
            )

            if respuesta_stats == "LIMITE_DIARIO":
                print("--------------------------------")
                print("🚨 CUOTA DIARIA DE API AGOTADA")
                print("⏸️ Se detienen las consultas inmediatamente.")
                print("📁 Se conservarán los datos anteriores.")
                print("--------------------------------")

                limite_alcanzado = True
                registro["estadisticas"] = None

            elif respuesta_stats is not None:
                registro["estadisticas"] = extraer_estadisticas(
                    respuesta_stats,
                    local.get("id"),
                    visitante.get("id")
                )

                time.sleep(SEGUNDOS_DE_ESPERA)

            else:
                registro["estadisticas"] = None

                print(
                    "⚠️ No se obtuvieron estadísticas. "
                    "Se conservará el resultado del partido."
                )

        historial[clave] = registro

        if existia:
            actualizados += 1
        else:
            nuevos += 1

    resultados = sorted(
        historial.values(),
        key=lambda x: x.get("fecha") or ""
    )

    salida = {
        "fuente": "API-Football",
        "metodo": "Acumulación diaria + estadísticas detalladas",
        "actualizado_en": ahora,
        "total": len(resultados),
        "partidos": resultados
    }

    guardar_json(ARCHIVO_HISTORIAL, salida)

    print("--------------------------------")
    print("✅ RECOLECTOR HISTÓRICO FINALIZADO")
    print("--------------------------------")
    print("Partidos revisados:", revisados)
    print("Resultados nuevos:", nuevos)
    print("Resultados actualizados:", actualizados)
    print("Historial acumulado:", len(resultados))
    print("Intentos de estadísticas:", peticiones_estadisticas)
    print("Cuota agotada:", "SÍ" if limite_alcanzado else "NO")
    print("Archivo:", ARCHIVO_HISTORIAL)
    print("--------------------------------")


if __name__ == "__main__":
    main()
corregido el doble paréntesis
