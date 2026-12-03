import json
import os
import sys
import time
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

CARPETA = Path("datos")

ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"

ARCHIVO_PENDIENTES = CARPETA / "equipos_pendientes.json"
ARCHIVO_CONSULTADOS = CARPETA / "equipos_consultados.json"

ESTADOS_FINALIZADOS = {"FT", "AET", "PEN"}

# 🔥 LÍMITES DE SEGURIDAD PARA LA API
MAX_PETICIONES_POR_EJECUCION = 15  # Solo descargaremos 15 partidos nuevos por día
SEGUNDOS_DE_ESPERA = 6             # Espera 6 segundos entre cada descarga


def leer_json(archivo, defecto):
    if not archivo.exists():
        return defecto
    with archivo.open("r", encoding="utf-8") as f:
        return json.load(f)


def guardar_json(archivo, datos):
    with archivo.open("w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


def obtener_estadisticas(partido_id, clave_api):
    url = f"https://v3.football.api-sports.io/fixtures/statistics?fixture={partido_id}"
    solicitud = Request(url, headers={"x-apisports-key": clave_api})

    try:
        with urlopen(solicitud, timeout=20) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8"))
            if datos.get("errors"):
                print(f"⚠️ Error API en estadísticas del partido {partido_id}: {datos['errors']}")
                return None
            return datos.get("response", [])
    except HTTPError as e:
        if e.code == 429:
            return "LIMITE_ALCANZADO"
        print(f"⚠️ Error HTTP {e.code} en partido {partido_id}")
        return None
    except Exception as e:
        print(f"⚠️ Error al conectar para partido {partido_id}: {e}")
        return None


def extraer_estadisticas(response_stats, local_id, visitante_id):
    stats_finales = {
        "local": {"corners": 0, "amarillas": 0, "rojas": 0, "tiros_arco": 0, "tiros_totales": 0},
        "visitante": {"corners": 0, "amarillas": 0, "rojas": 0, "tiros_arco": 0, "tiros_totales": 0}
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
            valor = stat.get("value")
            
            if isinstance(valor, str):
                valor = valor.replace("%", "")
            
            try:
                valor = int(valor)
            except (ValueError, TypeError):
                valor = 0

            if tipo == "Corner Kicks":
                stats_finales[destino]["corners"] = valor
            elif tipo == "Yellow Cards":
                stats_finales[destino]["amarillas"] = valor
            elif tipo == "Red Cards":
                stats_finales[destino]["rojas"] = valor
            elif tipo == "Shots on Goal":
                stats_finales[destino]["tiros_arco"] = valor
            elif tipo == "Total Shots":
                stats_finales[destino]["tiros_totales"] = valor

    return stats_finales


def main():
    ahora = datetime.now(ZoneInfo("America/Bogota")).isoformat()
    clave_api = os.environ.get("API_FOOTBALL_KEY")

    if not clave_api:
        sys.exit("❌ ERROR: Falta la clave API_FOOTBALL_KEY en las variables de entorno.")

    CARPETA.mkdir(parents=True, exist_ok=True)

    datos = leer_json(ARCHIVO_PARTIDOS, {"partidos": []})
    partidos = datos.get("partidos", [])

    anterior = leer_json(ARCHIVO_HISTORIAL, {"partidos": []})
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

        descanso = (partido.get("score", {}).get("halftime") or {})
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
            "capturado_en": (historial.get(clave, {}).get("capturado_en") or ahora)
        }

        # Si ya tiene estadísticas, las conservamos y no gastamos API
        if existia and historial[clave].get("estadisticas") is not None:
            registro["estadisticas"] = historial[clave]["estadisticas"]
        else:
            # Si ya alcanzamos el límite de descargas de hoy, saltamos este partido
            if peticiones_estadisticas >= MAX_PETICIONES_POR_EJECUCION or limite_alcanzado:
                registro["estadisticas"] = None # Se descargará mañana
            else:
                print(f"🔍 Descargando estadísticas: {local.get('name')} vs {visitante.get('name')}")
                respuesta_stats = obtener_estadisticas(identificador, clave_api)
                
                if respuesta_stats == "LIMITE_ALCANZADO":
                    print("🚨 API-Football bloqueó la petición (Límite diario/minuto alcanzado).")
                    print("⏸️ Pausando descargas por hoy. Se reanudará mañana.")
                    limite_alcanzado = True
                    registro["estadisticas"] = None
                elif respuesta_stats is not None:
                    peticiones_estadisticas += 1
                    stats_limpias = extraer_estadisticas(respuesta_stats, local.get("id"), visitante.get("id"))
                    registro["estadisticas"] = stats_limpias
                    time.sleep(SEGUNDOS_DE_ESPERA) # Pausa de 6 segundos
                else:
                    registro["estadisticas"] = None

        historial[clave] = registro

        if existia:
            actualizados += 1
        else:
            nuevos += 1

    resultados = sorted(historial.values(), key=lambda x: x.get("fecha") or "")

    salida = {
        "fuente": "API-Football",
        "metodo": "Acumulacion diaria + Estadisticas detalladas",
        "actualizado_en": ahora,
        "total": len(resultados),
        "partidos": resultados
    }

    guardar_json(ARCHIVO_HISTORIAL, salida)

    for archivo in [ARCHIVO_PENDIENTES, ARCHIVO_CONSULTADOS]:
        if archivo.exists():
            archivo.unlink()

    print("--------------------------------")
    print("✅ RECOLECTOR HISTORICO FINALIZADO")
    print("--------------------------------")
    print("Partidos revisados:", revisados)
    print("Resultados nuevos:", nuevos)
    print("Resultados actualizados:", actualizados)
    print("Historial acumulado:", len(resultados))
    print("Peticiones extra hechas hoy:", peticiones_estadisticas)
    print("Archivo:", ARCHIVO_HISTORIAL)
    print("--------------------------------")


if __name__ == "__main__":
    main()  # <-- Ojo, aquí ya está corregido el doble paréntesis
