

import json
import os
import sys
import time
import shutil
from pathlib import Path
from datetime import datetime, timedelta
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
DIAS_ENTRE_REINTENTOS = 7

CAMPOS_ESTADISTICAS = [
    "corners",
    "amarillas",
    "rojas",
    "tiros_arco",
    "tiros_totales"
]


def ahora_bogota():
    return datetime.now(
        ZoneInfo("America/Bogota")
    ).isoformat()


def leer_json(archivo, defecto):
    """
    Si el archivo existe pero está dañado, detiene el programa.
    Nunca devuelve un historial vacío ante un error de lectura.
    """
    if not archivo.exists():
        return defecto

    try:
        with archivo.open("r", encoding="utf-8") as f:
            datos = json.load(f)

    except (json.JSONDecodeError, OSError) as e:
        raise RuntimeError(
            f"No se puede leer {archivo}. "
            f"Se cancela para proteger los datos. Error: {e}"
        )

    if not isinstance(datos, dict):
        raise RuntimeError(
            f"El archivo {archivo} no contiene un objeto JSON válido."
        )

    if not isinstance(datos.get("partidos"), list):
        raise RuntimeError(
            f"El archivo {archivo} no contiene una lista válida de partidos."
        )

    return datos


def guardar_json_seguro(archivo, datos):
    """
    Guarda primero en un temporal.
    Conserva una copia de seguridad antes de reemplazar el original.
    """
    temporal = archivo.with_suffix(archivo.suffix + ".tmp")
    respaldo = archivo.with_suffix(archivo.suffix + ".bak")

    try:
        with temporal.open("w", encoding="utf-8") as f:
            json.dump(
                datos,
                f,
                ensure_ascii=False,
                indent=2
            )
            f.flush()
            os.fsync(f.fileno())

        if archivo.exists():
            shutil.copy2(archivo, respaldo)

        temporal.replace(archivo)

    except Exception:
        if temporal.exists():
            temporal.unlink()
        raise


def convertir_numero(valor):
    if valor is None:
        return None

    if isinstance(valor, str):
        valor = valor.replace("%", "").strip()

    try:
        return int(float(valor))
    except (ValueError, TypeError):
        return None


def fusionar_estadisticas(anteriores, nuevas):
    """
    Los valores numéricos nuevos sustituyen los anteriores.
    Los valores None nunca borran un dato numérico existente.
    """
    if not isinstance(anteriores, dict):
        anteriores = {}

    if not isinstance(nuevas, dict):
        nuevas = {}

    resultado = {}

    for equipo in ("local", "visitante"):
        resultado[equipo] = {}

        datos_antiguos = anteriores.get(equipo) or {}
        datos_nuevos = nuevas.get(equipo) or {}

        for campo in CAMPOS_ESTADISTICAS:
            valor_nuevo = convertir_numero(
                datos_nuevos.get(campo)
            )

            valor_anterior = convertir_numero(
                datos_antiguos.get(campo)
            )

            if valor_nuevo is not None:
                resultado[equipo][campo] = valor_nuevo
            else:
                resultado[equipo][campo] = valor_anterior

    if not any(
        valor is not None
        for equipo in resultado.values()
        for valor in equipo.values()
    ):
        return None

    return resultado


def estado_estadisticas(estadisticas):
    if not isinstance(estadisticas, dict):
        return "sin_datos"

    local = estadisticas.get("local") or {}
    visitante = estadisticas.get("visitante") or {}

    corners_local = convertir_numero(local.get("corners"))
    corners_visitante = convertir_numero(
        visitante.get("corners")
    )

    if corners_local is None or corners_visitante is None:
        return "incompletas"

    return "disponibles"


def necesita_consulta(registro, ahora):
    estadisticas = registro.get("estadisticas")

    if estado_estadisticas(estadisticas) == "disponibles":
        return False

    ultimo_intento = registro.get(
        "estadisticas_consultadas_en"
    )

    if not ultimo_intento:
        return True

    try:
        fecha_intento = datetime.fromisoformat(ultimo_intento)
        fecha_actual = datetime.fromisoformat(ahora)

        if fecha_actual - fecha_intento >= timedelta(
            days=DIAS_ENTRE_REINTENTOS
        ):
            return True

    except (ValueError, TypeError):
        return True

    return False


def combinar_registros(anterior, nuevo):
    """
    Fusiona dos registros del mismo partido.
    Conserva datos anteriores cuando los nuevos vienen vacíos.
    """
    resultado = dict(anterior)

    for campo, valor in nuevo.items():
        if valor is not None:
            resultado[campo] = valor
        elif campo not in resultado:
            resultado[campo] = None

    estadisticas = fusionar_estadisticas(
        anterior.get("estadisticas"),
        nuevo.get("estadisticas")
    )

    resultado["estadisticas"] = estadisticas
    resultado["estadisticas_estado"] = estado_estadisticas(
        estadisticas
    )

    if nuevo.get("estadisticas_consultadas_en"):
        resultado["estadisticas_consultadas_en"] = (
            nuevo["estadisticas_consultadas_en"]
        )

    resultado["capturado_en"] = (
        anterior.get("capturado_en")
        or nuevo.get("capturado_en")
    )

    return resultado


def es_limite_diario(errores):
    texto = json.dumps(
        errores,
        ensure_ascii=False
    ).lower()

    indicadores = [
        "request limit",
        "requests limit",
        "reached the request limit",
        "limit of requests",
        "daily limit",
        "quota",
        "rate limit"
    ]

    return any(
        indicador in texto
        for indicador in indicadores
    )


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
            datos = json.loads(
                respuesta.read().decode("utf-8")
            )

            errores = datos.get("errors")

            if errores:
                print(
                    f"Error API en partido {partido_id}: {errores}"
                )

                if es_limite_diario(errores):
                    return "LIMITE_DIARIO"

                return None

            return datos.get("response", [])

    except HTTPError as e:
        cuerpo = ""

        try:
            cuerpo = e.read().decode(
                "utf-8",
                errors="replace"
            )
        except Exception:
            pass

        print(f"Error HTTP {e.code}: {cuerpo[:300]}")

        if e.code == 429:
            return "LIMITE_DIARIO"

        return None

    except Exception as e:
        print(
            f"Error de conexión en partido {partido_id}: {e}"
        )
        return None


def extraer_estadisticas(
    response_stats,
    local_id,
    visitante_id
):
    estadisticas = {
        "local": {
            campo: None for campo in CAMPOS_ESTADISTICAS
        },
        "visitante": {
            campo: None for campo in CAMPOS_ESTADISTICAS
        }
    }

    equivalencias = {
        "Corner Kicks": "corners",
        "Yellow Cards": "amarillas",
        "Red Cards": "rojas",
        "Shots on Goal": "tiros_arco",
        "Total Shots": "tiros_totales"
    }

    equipos_encontrados = set()

    for equipo_stats in response_stats:
        team_id = (
            equipo_stats.get("team") or {}
        ).get("id")

        if team_id == local_id:
            destino = "local"
        elif team_id == visitante_id:
            destino = "visitante"
        else:
            continue

        equipos_encontrados.add(destino)

        for stat in equipo_stats.get("statistics", []):
            campo = equivalencias.get(stat.get("type"))

            if not campo:
                continue

            estadisticas[destino][campo] = convertir_numero(
                stat.get("value")
            )

    if not equipos_encontrados:
        return None

    return estadisticas


def crear_registro(partido, anterior, ahora):
    fixture = partido.get("fixture") or {}
    equipos = partido.get("teams") or {}
    local = equipos.get("home") or {}
    visitante = equipos.get("away") or {}
    liga = partido.get("league") or {}
    goles = partido.get("goals") or {}

    descanso = (
        partido.get("score", {}).get("halftime") or {}
    )

    identificador = fixture.get("id")

    if identificador is None:
        return None

    if local.get("id") is None or visitante.get("id") is None:
        return None

    if goles.get("home") is None or goles.get("away") is None:
        return None

    estado = (fixture.get("status") or {}).get("short")

    if estado not in ESTADOS_FINALIZADOS:
        return None

    nuevo = {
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
            (anterior or {}).get("capturado_en") or ahora
        )
    }

    return combinar_registros(
        anterior or {},
        nuevo
    )


def construir_historial(anterior):
    """
    Fusiona duplicados del historial sin descartar
    estadísticas que existan en cualquiera de ellos.
    """
    historial = {}

    for registro in anterior.get("partidos", []):
        if not isinstance(registro, dict):
            continue

        identificador = registro.get("fixture_id")

        if identificador is None:
            continue

        clave = str(identificador)

        if clave in historial:
            historial[clave] = combinar_registros(
                historial[clave],
                registro
            )
        else:
            historial[clave] = registro

    return historial


def main():
    solo_local = "--solo-local" in sys.argv

    ahora = ahora_bogota()

    print("--------------------------------")
    print("VORTEX AI - RECOLECTOR HISTÓRICO")
    print("--------------------------------")

    if solo_local:
        print("MODO LOCAL: no consulta la API y no guarda cambios.")
        clave_api = None
    else:
        clave_api = os.environ.get("API_FOOTBALL_KEY")

        if not clave_api:
            sys.exit(
                "ERROR: Falta API_FOOTBALL_KEY."
            )

    CARPETA.mkdir(parents=True, exist_ok=True)

    # Ambos archivos se leen antes de modificar cualquier dato.
    datos = leer_json(
        ARCHIVO_PARTIDOS,
        {"partidos": []}
    )

    anterior = leer_json(
        ARCHIVO_HISTORIAL,
        {"partidos": []}
    )

    partidos = datos["partidos"]

    historial = construir_historial(anterior)

    nuevos = 0
    actualizados = 0
    revisados = 0
    intentos = 0
    estadisticas_nuevas = 0
    limite_alcanzado = False

    for partido in partidos:
        if not isinstance(partido, dict):
            continue

        fixture = partido.get("fixture") or {}
        identificador = fixture.get("id")

        if identificador is None:
            continue

        revisados += 1

        clave = str(identificador)
        existia = clave in historial

        registro_anterior = historial.get(clave, {})

        registro = crear_registro(
            partido,
            registro_anterior,
            ahora
        )

        if registro is None:
            continue

        if not solo_local and not limite_alcanzado:
            if necesita_consulta(registro, ahora):
                if intentos < MAX_PETICIONES_POR_EJECUCION:
                    local = partido.get("teams", {}).get("home", {})
                    visitante = partido.get("teams", {}).get("away", {})

                    print(
                        "Consultando estadísticas:",
                        local.get("name"),
                        "vs",
                        visitante.get("name")
                    )

                    intentos += 1

                    respuesta = obtener_estadisticas(
                        identificador,
                        clave_api
                    )

                    if respuesta == "LIMITE_DIARIO":
                        limite_alcanzado = True
                        print("CUOTA DIARIA AGOTADA. Se detienen consultas.")

                    elif respuesta is not None:
                        nuevas = extraer_estadisticas(
                            respuesta,
                            local.get("id"),
                            visitante.get("id")
                        )

                        if nuevas is not None:
                            registro["estadisticas"] = (
                                fusionar_estadisticas(
                                    registro.get("estadisticas"),
                                    nuevas
                                )
                            )

                            registro["estadisticas_estado"] = (
                                estado_estadisticas(
                                    registro["estadisticas"]
                                )
                            )

                            registro["estadisticas_consultadas_en"] = ahora

                            estadisticas_nuevas += 1

                        else:
                            registro["estadisticas_consultadas_en"] = ahora

                        time.sleep(SEGUNDOS_DE_ESPERA)

                    else:
                        print(
                            "No se obtuvieron estadísticas. "
                            "Se conserva la información anterior."
                        )

                else:
                    print(
                        "Se alcanzó el máximo de consultas "
                        "de esta ejecución."
                    )

        historial[clave] = combinar_registros(
            registro_anterior,
            registro
        )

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
        "metodo": "Acumulación protegida + fusión de estadísticas",
        "actualizado_en": ahora,
        "total": len(resultados),
        "partidos": resultados
    }

    if solo_local:
        print("--------------------------------")
        print("PRUEBA LOCAL FINALIZADA")
        print("--------------------------------")
        print("Partidos revisados:", revisados)
        print("Resultados nuevos detectados:", nuevos)
        print("Resultados existentes:", actualizados)
        print("Historial que se conservaría:", len(resultados))
        print("No se consultó la API.")
        print("No se modificó ningún archivo.")
        return

    guardar_json_seguro(
        ARCHIVO_HISTORIAL,
        salida
    )

    print("--------------------------------")
    print("RECOLECTOR HISTÓRICO FINALIZADO")
    print("--------------------------------")
    print("Partidos revisados:", revisados)
    print("Resultados nuevos:", nuevos)
    print("Resultados actualizados:", actualizados)
    print("Historial acumulado:", len(resultados))
    print("Consultas realizadas:", intentos)
    print("Estadísticas recibidas:", estadisticas_nuevas)
    print("Cuota agotada:", "SÍ" if limite_alcanzado else "NO")
    print("Copia de seguridad:", ARCHIVO_HISTORIAL.with_suffix(".json.bak"))
    print("--------------------------------")


if __name__ == "__main__":
    main()
