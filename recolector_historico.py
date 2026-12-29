

#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
VORTEX AI - RECOLECTOR HISTÓRICO PROGRESIVO

- Consulta los últimos 20 partidos de cada equipo mediante API-Football.
- Procesa un lote rotativo de equipos en cada ejecución.
- Acumula resultados finalizados sin duplicar fixture_id.
- Conserva estadísticas anteriores cuando la API no devuelve datos nuevos.
- Consulta estadísticas detalladas de forma limitada para proteger la cuota.
- Mantiene el historial y el cursor de equipos en archivos separados.
"""

import json
import os
import sys
import time
import shutil
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

CARPETA = Path("datos")
ARCHIVO_PARTIDOS = CARPETA / "partidos.json"
ARCHIVO_HISTORIAL = CARPETA / "historico_resultados.json"
ARCHIVO_ESTADO = CARPETA / "estado_recolector.json"

ESTADOS_FINALIZADOS = {"FT", "AET", "PEN", "AWD", "WO"}
CAMPOS_ESTADISTICAS = [
    # Mercados ya utilizados por el motor
    "corners", "amarillas", "rojas", "tiros_arco", "tiros_totales", "faltas",
    # Estadísticas adicionales de API-Football.
    "xg", "posesion", "pases_totales", "pases_precisos", "porcentaje_pases",
    "tiros_bloqueados", "tiros_dentro_area", "tiros_fuera_area",
    "tiros_fuera", "paradas_portero", "fuera_juego", "goles_prevenidos"
]
# Las tarjetas rojas pueden venir como null por falta de cobertura del proveedor;
# no bloqueamos el resto de modelos ni reconsultamos indefinidamente por ese campo.
# Campos principales que determinan que una consulta ya produjo una muestra útil.
# Faltas y tarjetas rojas son opcionales: algunas ligas/partidos no las publican.
# No deben bloquear el avance del recolector ni provocar que repita siempre
# los mismos 35 partidos en cada ejecución.
CAMPOS_ESTADISTICAS_REQUERIDOS = [
    "corners", "amarillas", "tiros_arco", "tiros_totales"
]

# Límites por ejecución. Con el plan Pro se avanza por lotes,
# sin intentar consultar todos los equipos en una sola ejecución.
SEGUNDOS_ENTRE_ESTADISTICAS = 1
DIAS_REINTENTO_ESTADISTICAS = (1, 7, 30)
RUTA_LIGAS_PRIORITARIAS = CARPETA / "ligas_prioritarias.json"
MAX_EQUIPOS_POR_EJECUCION = int(os.environ.get("VORTEX_EQUIPOS_POR_EJECUCION", "35"))
MAX_ESTADISTICAS_POR_EJECUCION = int(os.environ.get("VORTEX_ESTADISTICAS_POR_EJECUCION", "150"))
API_BASE = "https://v3.football.api-sports.io"


def ahora_bogota():
    return datetime.now(ZoneInfo("America/Bogota"))


def leer_json(archivo, defecto):
    if not archivo.exists():
        return defecto
    try:
        with archivo.open("r", encoding="utf-8") as f:
            datos = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        raise RuntimeError(
            f"No se puede leer {archivo}. Se cancela para proteger los datos: {e}"
        )
    if not isinstance(datos, dict):
        raise RuntimeError(f"{archivo} no contiene un objeto JSON válido.")
    return datos


def guardar_json_seguro(archivo, datos):
    temporal = archivo.with_suffix(archivo.suffix + ".tmp")
    respaldo = archivo.with_suffix(archivo.suffix + ".bak")
    try:
        with temporal.open("w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        if archivo.exists():
            shutil.copy2(archivo, respaldo)
        temporal.replace(archivo)
    except Exception:
        if temporal.exists():
            temporal.unlink()
        raise


def numero(valor):
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, str):
        valor = valor.replace("%", "").strip()
    try:
        convertido = float(valor)
        return convertido if convertido == convertido and abs(convertido) != float("inf") else None
    except (ValueError, TypeError):
        return None


def fusionar_estadisticas(anteriores, nuevas):
    anteriores = anteriores if isinstance(anteriores, dict) else {}
    nuevas = nuevas if isinstance(nuevas, dict) else {}
    resultado = {}
    for lado in ("local", "visitante"):
        resultado[lado] = {}
        viejo = anteriores.get(lado) or {}
        nuevo = nuevas.get(lado) or {}
        for campo in CAMPOS_ESTADISTICAS:
            v_nuevo = numero(nuevo.get(campo))
            v_viejo = numero(viejo.get(campo))
            resultado[lado][campo] = v_nuevo if v_nuevo is not None else v_viejo
    if not any(v is not None for lado in resultado.values() for v in lado.values()):
        return None
    return resultado


def estado_estadisticas(estadisticas):
    """Marca el registro como disponible cuando están los cuatro indicadores principales en ambos lados.

    Los datos parciales siguen siendo utilizables por los modelos que sí tengan
    muestras. Faltas y tarjetas rojas son opcionales porque la cobertura varía
    según competición; su ausencia no debe bloquear el cursor histórico.
    """
    if not isinstance(estadisticas, dict):
        return "sin_datos"
    local = estadisticas.get("local") or {}
    visitante = estadisticas.get("visitante") or {}
    for campo in CAMPOS_ESTADISTICAS_REQUERIDOS:
        if numero(local.get(campo)) is None or numero(visitante.get(campo)) is None:
            return "incompletas"
    return "disponibles"


def dias_espera_reintento_estadisticas(registro):
    """Espera progresiva para no consultar diariamente fixtures sin cobertura."""
    try:
        intentos = max(1, int((registro or {}).get("estadisticas_intentos") or 1))
    except (TypeError, ValueError):
        intentos = 1
    indice = min(intentos - 1, len(DIAS_REINTENTO_ESTADISTICAS) - 1)
    return DIAS_REINTENTO_ESTADISTICAS[indice]


def necesita_consulta_estadisticas(registro, ahora):
    if estado_estadisticas(registro.get("estadisticas")) == "disponibles":
        return False
    ultimo = registro.get("estadisticas_consultadas_en")
    if not ultimo:
        return True
    try:
        anterior = datetime.fromisoformat(ultimo)
        actual = datetime.fromisoformat(ahora)
        espera = dias_espera_reintento_estadisticas(registro)
        return actual - anterior >= timedelta(days=espera)
    except (ValueError, TypeError):
        return True


def ordenar_por_antiguedad_reintento(candidatos):
    """Evita que los reintentos recientes monopolicen los lotes de estadísticas.

    Los fixtures nunca consultados van primero; después, los que llevan más
    tiempo esperando. El orden de prioridad por liga/mercado se conserva como
    desempate estable.
    """
    def clave(registro):
        ultimo = registro.get("estadisticas_consultadas_en")
        if not ultimo:
            return float("-inf")
        try:
            fecha = datetime.fromisoformat(str(ultimo).replace("Z", "+00:00"))
            if fecha.tzinfo is None:
                fecha = fecha.replace(tzinfo=ZoneInfo("UTC"))
            return fecha.timestamp()
        except (TypeError, ValueError, OverflowError):
            return float("-inf")

    return sorted(candidatos, key=clave)


def _fecha_disponibilidad_utc(valor):
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        fecha = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError):
        return None
    if fecha.tzinfo is None or fecha.utcoffset() is None:
        return None
    return fecha.astimezone(timezone.utc)


def fusionar_disponibilidad_estadisticas(anterior, nuevo):
    """Conserva la evidencia cronológicamente más antigua por lado y campo."""
    resultado = {"local": {}, "visitante": {}}
    for lado in ("local", "visitante"):
        viejo = (anterior or {}).get(lado) if isinstance(anterior, dict) else {}
        reciente = (nuevo or {}).get(lado) if isinstance(nuevo, dict) else {}
        viejo = viejo if isinstance(viejo, dict) else {}
        reciente = reciente if isinstance(reciente, dict) else {}
        for campo in set(viejo) | set(reciente):
            candidatos = [x for x in (viejo.get(campo), reciente.get(campo)) if _fecha_disponibilidad_utc(x)]
            if candidatos:
                resultado[lado][campo] = min(candidatos, key=lambda x: _fecha_disponibilidad_utc(x))
    return resultado if any(resultado[lado] for lado in resultado) else None


def registrar_disponibilidad_estadisticas(registro, nuevas_stats, ahora):
    """Registra primera disponibilidad por lado/campo; cero es un valor válido."""
    if not isinstance(registro, dict) or not isinstance(nuevas_stats, dict):
        return
    disponibilidad = fusionar_disponibilidad_estadisticas(
        registro.get("estadisticas_disponibilidad"), None
    ) or {"local": {}, "visitante": {}}
    for lado in ("local", "visitante"):
        valores = nuevas_stats.get(lado)
        if not isinstance(valores, dict):
            continue
        for campo, valor in valores.items():
            if numero(valor) is not None and not disponibilidad[lado].get(campo):
                disponibilidad[lado][campo] = ahora
    if any(disponibilidad[lado] for lado in disponibilidad):
        registro["estadisticas_disponibilidad"] = disponibilidad


def combinar_registros(anterior, nuevo):
    resultado = dict(anterior or {})
    for campo, valor in (nuevo or {}).items():
        if campo not in {"estadisticas", "estadisticas_disponibilidad"} and valor is not None:
            resultado[campo] = valor
    disponibilidad = fusionar_disponibilidad_estadisticas(
        (anterior or {}).get("estadisticas_disponibilidad"),
        (nuevo or {}).get("estadisticas_disponibilidad"),
    )
    if disponibilidad:
        resultado["estadisticas_disponibilidad"] = disponibilidad
    estadisticas = fusionar_estadisticas(
        (anterior or {}).get("estadisticas"),
        (nuevo or {}).get("estadisticas")
    )
    resultado["estadisticas"] = estadisticas
    resultado["estadisticas_estado"] = estado_estadisticas(estadisticas)
    if (nuevo or {}).get("estadisticas_consultadas_en"):
        resultado["estadisticas_consultadas_en"] = nuevo["estadisticas_consultadas_en"]
    resultado["capturado_en"] = (
        (anterior or {}).get("capturado_en")
        or (nuevo or {}).get("capturado_en")
    )
    return resultado


def construir_historial(anterior):
    historial = {}
    for registro in anterior.get("partidos", []):
        if not isinstance(registro, dict) or registro.get("fixture_id") is None:
            continue
        clave = str(registro["fixture_id"])
        historial[clave] = (
            combinar_registros(historial[clave], registro)
            if clave in historial else registro
        )
    return historial


def crear_registro(partido, anterior, ahora):
    fixture = partido.get("fixture") or {}
    equipos = partido.get("teams") or {}
    local = equipos.get("home") or {}
    visitante = equipos.get("away") or {}
    liga = partido.get("league") or {}
    goles = partido.get("goals") or {}
    descanso = (partido.get("score") or {}).get("halftime") or {}
    fid = fixture.get("id")
    estado = ((fixture.get("status") or {}).get("short") or "").upper()

    if fid is None or local.get("id") is None or visitante.get("id") is None:
        return None
    if estado not in ESTADOS_FINALIZADOS:
        return None
    if goles.get("home") is None or goles.get("away") is None:
        return None

    nuevo = {
        "fixture_id": fid,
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
        "capturado_en": (anterior or {}).get("capturado_en") or ahora,
        "estadisticas": partido.get("statistics"),
    }
    return combinar_registros(anterior or {}, nuevo)


def llamada_api(endpoint, parametros, clave):
    url = f"{API_BASE}/{endpoint}?{urlencode(parametros)}"
    req = Request(url, headers={"x-apisports-key": clave})
    try:
        with urlopen(req, timeout=35) as respuesta:
            cuerpo = json.loads(respuesta.read().decode("utf-8"))
            restantes = respuesta.headers.get("x-ratelimit-requests-remaining")
    except HTTPError as e:
        texto = e.read().decode("utf-8", errors="replace")
        if e.code == 429:
            return None, "CUOTA_O_LIMITE", None
        raise RuntimeError(f"HTTP {e.code} en {endpoint}: {texto[:500]}")
    except URLError as e:
        raise RuntimeError(f"Error de conexión en {endpoint}: {e.reason}")

    if cuerpo.get("errors"):
        errores = cuerpo["errors"]
        texto = json.dumps(errores, ensure_ascii=False).lower()
        if any(x in texto for x in ("request limit", "daily limit", "quota", "rate limit")):
            return None, "CUOTA_O_LIMITE", restantes
        raise RuntimeError(f"API-Football rechazó {endpoint}: {errores}")
    return cuerpo.get("response", []), None, restantes


def extraer_estadisticas(respuesta, local_id, visitante_id):
    salida = {
        "local": {c: None for c in CAMPOS_ESTADISTICAS},
        "visitante": {c: None for c in CAMPOS_ESTADISTICAS},
    }
    equivalencias = {
        "Corner Kicks": "corners",
        "Yellow Cards": "amarillas",
        "Red Cards": "rojas",
        "Shots on Goal": "tiros_arco",
        "Total Shots": "tiros_totales",
        "Fouls": "faltas",
        "Expected Goals": "xg",
        "Ball Possession": "posesion",
        "Total passes": "pases_totales",
        "Passes accurate": "pases_precisos",
        "Passes %": "porcentaje_pases",
        "Blocked Shots": "tiros_bloqueados",
        "Shots insidebox": "tiros_dentro_area",
        "Shots outsidebox": "tiros_fuera_area",
        "Shots off Goal": "tiros_fuera",
        "Goalkeeper Saves": "paradas_portero",
        "Offsides": "fuera_juego",
        "goals_prevented": "goles_prevenidos",
    }
    encontrados = set()
    for bloque in respuesta or []:
        team_id = (bloque.get("team") or {}).get("id")
        if str(team_id) == str(local_id):
            lado = "local"
        elif str(team_id) == str(visitante_id):
            lado = "visitante"
        else:
            continue
        encontrados.add(lado)
        for item in bloque.get("statistics", []):
            campo = equivalencias.get(item.get("type"))
            if campo:
                salida[lado][campo] = numero(item.get("value"))
    return salida if encontrados else None


def extraer_ids_equipos(partidos, historial):
    ids = set()
    for registro in historial.values():
        for campo in ("local_id", "visitante_id"):
            valor = registro.get(campo)
            if valor is not None:
                ids.add(str(valor))
    for partido in partidos:
        equipos = partido.get("teams") or {}
        for lado in ("home", "away"):
            valor = (equipos.get(lado) or {}).get("id")
            if valor is not None:
                ids.add(str(valor))
    return sorted(ids, key=lambda x: (0, int(x)) if x.isdigit() else (1, x))


def obtener_partidos_equipo(team_id, clave):
    # NÉBULA necesita hasta seis muestras como local y seis como visitante.
    # 20 partidos amplían la ventana sin añadir llamadas: solo aumenta la
    # cantidad de fixtures devueltos por la misma consulta por equipo.
    return llamada_api(
        "fixtures",
        {"team": team_id, "last": 20, "timezone": "America/Bogota"},
        clave
    )


def ordenar_candidatos_estadisticas(
    candidatos, equipos_prioritarios, ligas_proximas=None, ligas_prioritarias=None
):
    """Prioriza cobertura por mercado y reserva 20% a ligas con mercados incompletos.

    Una liga solo se considera cubierta cuando hay muestras de los cuatro
    mercados principales. Dentro de cada grupo distribuye turnos por competición.
    """
    prioritarios = {str(x) for x in (equipos_prioritarios or set())}
    ligas_proximas = {str(x) for x in (ligas_proximas or set())}
    ligas_prioritarias = {str(x) for x in (ligas_prioritarias or set())}
    campos_objetivo = ("corners", "amarillas", "tiros_arco", "tiros_totales")
    referencias_liga, muestras_equipo = {}, {}

    for registro in candidatos:
        stats = registro.get("estadisticas")
        if not isinstance(stats, dict):
            continue
        liga_id = str(registro.get("liga_id")) if registro.get("liga_id") is not None else None
        if liga_id is None:
            continue
        local = stats.get("local") if isinstance(stats.get("local"), dict) else {}
        visitante = stats.get("visitante") if isinstance(stats.get("visitante"), dict) else {}
        for campo in campos_objetivo:
            if numero(local.get(campo)) is not None and numero(visitante.get(campo)) is not None:
                clave = (liga_id, campo)
                referencias_liga[clave] = referencias_liga.get(clave, 0) + 1
        for equipo_id, rol, bloque in (
            (registro.get("local_id"), "local", local),
            (registro.get("visitante_id"), "visitante", visitante),
        ):
            if equipo_id is None:
                continue
            for campo in campos_objetivo:
                if numero(bloque.get(campo)) is not None:
                    clave = (str(equipo_id), rol, liga_id, campo)
                    muestras_equipo[clave] = muestras_equipo.get(clave, 0) + 1

    def puntuacion(registro):
        liga = str(registro.get("liga_id")) if registro.get("liga_id") is not None else None
        referencias = sum(referencias_liga.get((liga, campo), 0) for campo in campos_objetivo)
        puntos = min(120, referencias * 10)
        if referencias:
            puntos += (25 if liga in ligas_proximas else 0) + (15 if liga in ligas_prioritarias else 0)
        else:
            puntos += (5 if liga in ligas_proximas else 0) + (5 if liga in ligas_prioritarias else 0)
        # Premia explícitamente las muestras que faltan por rol y mercado.
        # Esto ayuda a completar el mínimo de 3 partidos en casa/fuera, no solo
        # a acumular estadísticas de cualquier equipo.
        for equipo_id, rol in ((registro.get("local_id"), "local"),
                               (registro.get("visitante_id"), "visitante")):
            if equipo_id is None:
                continue
            equipo = str(equipo_id)
            es_proximo = equipo in prioritarios
            for campo in campos_objetivo:
                muestras = muestras_equipo.get((equipo, rol, liga, campo), 0)
                faltantes = max(0, 3 - muestras)
                if faltantes:
                    puntos += min(12, faltantes * 2)
                    if es_proximo:
                        puntos += min(12, faltantes * 3)
        # Mantiene la exploración de ligas sin cobertura, pero favorece
        # partidos recientes dentro de la misma prioridad.
        try:
            fecha_partido = str(registro.get("fecha") or "")
        except Exception:
            fecha_partido = ""
        if fecha_partido:
            puntos += 1
        return puntos

    def mercados_con_cobertura(liga):
        return sum(
            1 for campo in campos_objetivo
            if referencias_liga.get((str(liga), campo), 0) > 0
        )

    def round_robin(registros, exploratoria=False):
        grupos = {}
        for registro in registros:
            grupos.setdefault(str(registro.get("liga_id") or "sin_liga"), []).append(registro)
        for liga, elementos in grupos.items():
            if exploratoria:
                # Explora primero ligas con más mercados primarios aún sin cobertura.
                # En igualdad de cobertura y prioridad, conserva el criterio histórico:
                # consultar primero el partido más reciente.
                elementos.sort(
                    key=lambda x: str(x.get("fecha") or ""),
                    reverse=True,
                )
                elementos.sort(
                    key=lambda x: (
                        mercados_con_cobertura(liga),
                        -puntuacion(x),
                    )
                )
            else:
                elementos.sort(
                    key=lambda x: (puntuacion(x), str(x.get("fecha") or "")),
                    reverse=True,
                )
        if exploratoria:
            ligas = sorted(
                grupos,
                key=lambda liga: (
                    mercados_con_cobertura(liga),
                    -puntuacion(grupos[liga][0]),
                    liga,
                ),
            )
        else:
            ligas = sorted(
                grupos,
                key=lambda liga: (-puntuacion(grupos[liga][0]), liga),
            )
        salida = []
        while ligas:
            siguientes = []
            for liga in ligas:
                elementos = grupos[liga]
                if elementos:
                    salida.append(elementos.pop(0))
                if elementos:
                    siguientes.append(liga)
            ligas = siguientes
        return salida

    cubiertas, exploratorias = [], []
    for registro in candidatos:
        liga = str(registro.get("liga_id")) if registro.get("liga_id") is not None else None
        # Una liga solo sale del grupo exploratorio cuando los cuatro mercados
        # principales tienen al menos una muestra completa (ambos equipos).
        (cubiertas if mercados_con_cobertura(liga) == len(campos_objetivo)
         else exploratorias).append(registro)
    cubiertas = round_robin(cubiertas)
    exploratorias = round_robin(exploratorias, exploratoria=True)

    # Cuatro consultas con cobertura por cada consulta exploratoria (20%).
    salida, ic, ie = [], 0, 0
    while ic < len(cubiertas) or ie < len(exploratorias):
        for _ in range(4):
            if ic < len(cubiertas):
                salida.append(cubiertas[ic]); ic += 1
        if ie < len(exploratorias):
            salida.append(exploratorias[ie]); ie += 1
        if ic >= len(cubiertas):
            salida.extend(exploratorias[ie:]); break
        if ie >= len(exploratorias):
            salida.extend(cubiertas[ic:]); break
    return salida

def main():
    if "--solo-local" in sys.argv:
        print("La prueba local no consulta la API ni modifica archivos.")
        return

    clave = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not clave:
        raise SystemExit("ERROR: Falta el secreto API_FOOTBALL_KEY.")

    CARPETA.mkdir(parents=True, exist_ok=True)
    datos_partidos = leer_json(ARCHIVO_PARTIDOS, {"partidos": []})
    datos_historial = leer_json(ARCHIVO_HISTORIAL, {"partidos": []})
    estado = leer_json(ARCHIVO_ESTADO, {"ultimo_equipo_id": None})
    partidos_actuales = datos_partidos.get("partidos", [])
    if not isinstance(partidos_actuales, list):
        raise RuntimeError("datos/partidos.json no contiene una lista de partidos.")

    ahora = ahora_bogota().isoformat()
    historial = construir_historial(datos_historial)
    try:
        config_ligas = json.loads(RUTA_LIGAS_PRIORITARIAS.read_text(encoding="utf-8"))
        ligas_configuradas = {str(x) for x in config_ligas.get("league_ids", [])}
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"No se pudo leer {RUTA_LIGAS_PRIORITARIAS}: {error}")

    # La lista configurada conserva prioridad, pero no excluye otras ligas.
    # Se incorporan todas las competiciones presentes en partidos e historial.
    ligas_disponibles = set(ligas_configuradas)
    ligas_disponibles.update(
        str(((p.get("league") or {}).get("id")))
        for p in partidos_actuales
        if isinstance(p, dict) and (p.get("league") or {}).get("id") is not None
    )
    ligas_disponibles.update(
        str(registro.get("liga_id"))
        for registro in historial.values()
        if isinstance(registro, dict) and registro.get("liga_id") is not None
    )
    partidos_actuales = [
        p for p in partidos_actuales
        if isinstance(p, dict) and (p.get("league") or {}).get("id") is not None
    ]
    historial_prioritario = {
        fid: registro for fid, registro in historial.items()
        if isinstance(registro, dict) and registro.get("liga_id") is not None
    }
    ids_equipos = extraer_ids_equipos(partidos_actuales, historial_prioritario)

    if not ids_equipos:
        raise RuntimeError("No hay IDs de equipos en el historial ni en partidos.json.")

    # Prioriza los equipos de partidos próximos para completar primero sus
    # últimos 10 encuentros y habilitar mercados adicionales con datos reales.
    equipos_proximos = set()
    ligas_proximas = set()
    for partido in partidos_actuales:
        fixture = partido.get("fixture") or {}
        estado_partido = str((fixture.get("status") or {}).get("short") or "").upper()
        if estado_partido not in {"NS", "TBD"}:
            continue
        liga_id = (partido.get("league") or {}).get("id")
        if liga_id is not None:
            ligas_proximas.add(str(liga_id))
        equipos = partido.get("teams") or {}
        for lado in ("home", "away"):
            team_id = (equipos.get(lado) or {}).get("id")
            if team_id is not None:
                equipos_proximos.add(str(team_id))

    ids_ordenados = (
        sorted(equipos_proximos, key=lambda x: (0, int(x)) if x.isdigit() else (1, x))
        + [x for x in ids_equipos if x not in equipos_proximos]
    )

    ultimo = str(estado.get("ultimo_equipo_id")) if estado.get("ultimo_equipo_id") is not None else None
    inicio = (ids_ordenados.index(ultimo) + 1) % len(ids_ordenados) if ultimo in ids_ordenados else 0
    cantidad = min(max(1, MAX_EQUIPOS_POR_EJECUCION), len(ids_ordenados))
    lote = [ids_ordenados[(inicio + i) % len(ids_ordenados)] for i in range(cantidad)]

    print("--------------------------------")
    print("VORTEX AI - RECOLECTOR HISTÓRICO PRO")
    print("--------------------------------")
    print("Competiciones disponibles para recolectar:", len(ligas_disponibles))
    print("Partidos actuales dentro de ligas prioritarias:", len(partidos_actuales))
    print("Equipos identificados:", len(ids_equipos))
    print("Equipos próximos priorizados:", len(equipos_proximos))
    print("Equipos en este lote:", len(lote))
    print("Partidos históricos existentes:", len(historial))

    equipos_consultados = 0
    partidos_recibidos = 0
    nuevos = 0
    actualizados = 0
    errores_equipo = 0
    cuota_alcanzada = False
    restantes = "No disponible"

    # El cursor representa el último equipo realmente recorrido, no el número
    # de respuestas exitosas. Así los errores individuales no desincronizan
    # la rotación. Si se alcanza la cuota, el equipo bloqueado se reintenta.
    ultimo_equipo_completado = ultimo
    for team_id in lote:
        print(f"Consultando últimos 20 partidos del equipo {team_id}...")
        try:
            respuesta, error, restantes_api = obtener_partidos_equipo(team_id, clave)
        except RuntimeError as e:
            mensaje = str(e)
            print("Equipo no consultable:", team_id, mensaje[:250])
            if any(x in mensaje.lower() for x in ("suspended", "unauthorized", "invalid api key", "account is suspended")):
                raise
            errores_equipo += 1
            ultimo_equipo_completado = team_id
            continue
        if restantes_api is not None:
            restantes = restantes_api
        if error == "CUOTA_O_LIMITE":
            cuota_alcanzada = True
            print("API indicó límite/cuota. Se detiene el lote.")
            break
        if respuesta is None:
            errores_equipo += 1
            ultimo_equipo_completado = team_id
            continue

        ultimo_equipo_completado = team_id
        equipos_consultados += 1
        partidos_recibidos += len(respuesta)
        for partido in respuesta:
            if not isinstance(partido, dict):
                continue
            fixture = partido.get("fixture") or {}
            fid = fixture.get("id")
            if fid is None:
                continue
            clave_fid = str(fid)
            existia = clave_fid in historial
            registro = crear_registro(partido, historial.get(clave_fid, {}), ahora)
            if registro is None:
                continue
            historial[clave_fid] = combinar_registros(historial.get(clave_fid, {}), registro)
            if existia:
                actualizados += 1
            else:
                nuevos += 1

    # Completa estadísticas de una cantidad controlada de partidos finalizados.
    consultas_stats = 0
    stats_recibidas = 0
    respuestas_estadisticas_vacias = 0
    respuestas_sin_bloques_equipos = 0
    respuestas_estadisticas_parciales = 0
    consultas_por_liga = {}
    resultados_por_liga = {}
    candidatos_prioritarios = [
        registro for registro in historial.values()
        if isinstance(registro, dict) and registro.get("liga_id") is not None
    ]
    candidatos = ordenar_candidatos_estadisticas(
        candidatos_prioritarios, equipos_proximos, ligas_proximas,
        ligas_configuradas
    )
    candidatos_elegibles = [
        registro for registro in candidatos
        if necesita_consulta_estadisticas(registro, ahora)
    ]
    # Primero se recuperan fixtures nunca consultados y luego los más antiguos
    # que ya cumplen su ventana de reintento. La prioridad por liga/mercado se
    # conserva cuando dos registros tienen la misma fecha de consulta.
    candidatos_elegibles = ordenar_por_antiguedad_reintento(candidatos_elegibles)
    print("Partidos elegibles para recuperar estadísticas:", len(candidatos_elegibles))
    for registro in candidatos_elegibles:
        if consultas_stats >= MAX_ESTADISTICAS_POR_EJECUCION or cuota_alcanzada:
            break
        fid = registro.get("fixture_id")
        consultas_stats += 1
        try:
            respuesta, error, restantes_api = llamada_api(
                "fixtures/statistics", {"fixture": fid}, clave
            )
        except RuntimeError as e:
            print("No se pudieron consultar estadísticas del partido", fid, str(e)[:200])
            if any(x in str(e).lower() for x in ("suspended", "unauthorized", "invalid api key", "account is suspended")):
                raise
            # No marcar como consultado ante un fallo transitorio: debe poder
            # reintentarse en la siguiente ejecución sin esperar siete días.
            continue
        if restantes_api is not None:
            restantes = restantes_api
        if error == "CUOTA_O_LIMITE":
            cuota_alcanzada = True
            print("Límite alcanzado durante estadísticas.")
            break
        liga_clave = str(registro.get("liga_id") or "sin_liga")
        consultas_por_liga[liga_clave] = consultas_por_liga.get(liga_clave, 0) + 1
        if respuesta is not None:
            nuevas_stats = extraer_estadisticas(
                respuesta, registro.get("local_id"), registro.get("visitante_id")
            )
            if not respuesta:
                resultado_consulta = "vacia"
                respuestas_estadisticas_vacias += 1
                resultados_por_liga.setdefault(liga_clave, {"con_datos": 0, "vacias": 0, "parciales": 0})
                resultados_por_liga[liga_clave]["vacias"] += 1
            elif nuevas_stats is None:
                resultado_consulta = "sin_bloques_equipos"
                respuestas_sin_bloques_equipos += 1
            else:
                anteriores_stats = registro.get("estadisticas") or {}
                valores_nuevos = sum(
                    1
                    for lado in ("local", "visitante")
                    for campo in CAMPOS_ESTADISTICAS
                    if numero((anteriores_stats.get(lado) or {}).get(campo)) is None
                    and numero((nuevas_stats.get(lado) or {}).get(campo)) is not None
                )
                registro["estadisticas"] = fusionar_estadisticas(
                    anteriores_stats, nuevas_stats
                )
                registrar_disponibilidad_estadisticas(registro, nuevas_stats, ahora)
                registro["estadisticas_estado"] = estado_estadisticas(
                    registro.get("estadisticas")
                )
                stats_recibidas += 1
                resultados_por_liga.setdefault(liga_clave, {"con_datos": 0, "vacias": 0, "parciales": 0})
                resultados_por_liga[liga_clave]["con_datos"] += 1
                if registro["estadisticas_estado"] == "disponibles":
                    resultado_consulta = "completas"
                else:
                    resultado_consulta = "parciales"
                    respuestas_estadisticas_parciales += 1
                    resultados_por_liga[liga_clave]["parciales"] += 1
                registro["estadisticas_valores_nuevos_ultima_consulta"] = valores_nuevos
            registro["estadisticas_resultado_ultima_consulta"] = resultado_consulta

            # Diagnóstico por fixture: permite identificar si la ausencia
            # corresponde a una liga, temporada o partido sin cobertura API.
            bloques = respuesta if isinstance(respuesta, list) else []
            equipos_api = [
                str((bloque.get("team") or {}).get("id"))
                for bloque in bloques if isinstance(bloque, dict)
            ]
            tiene_local = str(registro.get("local_id")) in equipos_api
            tiene_visitante = str(registro.get("visitante_id")) in equipos_api
            print(
                "DIAG_ESTADISTICAS",
                "fixture=", fid,
                "fecha=", registro.get("fecha"),
                "liga_id=", registro.get("liga_id"),
                "liga=", registro.get("liga"),
                "local=", registro.get("local_id"), registro.get("local"),
                "visitante=", registro.get("visitante_id"), registro.get("visitante"),
                "bloques_api=", len(bloques),
                "local_api=", tiene_local,
                "visitante_api=", tiene_visitante,
                "estado=", registro.get("estadisticas_estado", "sin_datos"),
            )
            registro["estadisticas_consultadas_en"] = ahora
            try:
                intentos_previos = int(registro.get("estadisticas_intentos") or 0)
            except (TypeError, ValueError):
                intentos_previos = 0
            registro["estadisticas_intentos"] = intentos_previos + 1
        time.sleep(SEGUNDOS_ENTRE_ESTADISTICAS)

    resultados = sorted(
        historial.values(),
        key=lambda x: x.get("fecha") or ""
    )
    salida = {
        "fuente": "API-Football",
        "metodo": "Últimos 10 por equipo + acumulación progresiva + fusión protegida",
        "actualizado_en": ahora,
        "total": len(resultados),
        "partidos": resultados,
    }
    guardar_json_seguro(ARCHIVO_HISTORIAL, salida)

    # Cobertura real del recolector: equipos identificados que ya tienen
    # al menos un partido histórico guardado en las ligas prioritarias.
    equipos_con_historial = set()
    # Recalcular sobre el historial YA actualizado en esta ejecución.
    # Usar historial_prioritario (snapshot anterior al lote) dejaba el avance atrasado.
    for registro in historial.values():
        if not isinstance(registro, dict) or registro.get("liga_id") is None:
            continue
        if registro.get("local_id") is not None:
            equipos_con_historial.add(str(registro["local_id"]))
        if registro.get("visitante_id") is not None:
            equipos_con_historial.add(str(registro["visitante_id"]))
    equipos_con_historial_identificados = len(equipos_con_historial.intersection(ids_equipos))
    intentos_estadisticas_acumulados = sum(
        max(0, int(registro.get("estadisticas_intentos") or 0))
        for registro in historial.values()
        if isinstance(registro, dict)
    )
    partidos_pendientes_estadisticas = sum(
        1 for registro in historial.values()
        if isinstance(registro, dict)
        and estado_estadisticas(registro.get("estadisticas")) != "disponibles"
    )
    avance_recoleccion_pct = (
        round(equipos_con_historial_identificados / len(ids_equipos) * 100, 1)
        if ids_equipos else 0.0
    )

    ultimo_procesado = ultimo_equipo_completado
    guardar_json_seguro(
        ARCHIVO_ESTADO,
        {
            "actualizado_en": ahora,
            "total_equipos_identificados": len(ids_equipos),
            "equipos_con_historial": equipos_con_historial_identificados,
            "avance_recoleccion_pct": avance_recoleccion_pct,
            "criterio_avance": "Equipos identificados con al menos un partido histórico en ligas prioritarias",
            "ultimo_equipo_id": ultimo_procesado,
            "equipos_consultados_esta_ejecucion": equipos_consultados,
            "tamano_lote_configurado": cantidad,
            "partidos_historicos_acumulados": len(resultados),
            "partidos_recibidos_esta_ejecucion": partidos_recibidos,
            "resultados_nuevos_esta_ejecucion": nuevos,
            "estadisticas_recibidas_esta_ejecucion": stats_recibidas,
            "respuestas_estadisticas_vacias_esta_ejecucion": respuestas_estadisticas_vacias,
            "respuestas_sin_bloques_equipos_esta_ejecucion": respuestas_sin_bloques_equipos,
            "respuestas_estadisticas_parciales_esta_ejecucion": respuestas_estadisticas_parciales,
            "intentos_estadisticas_acumulados": intentos_estadisticas_acumulados,
            "partidos_pendientes_estadisticas": partidos_pendientes_estadisticas,
            "politica_reintentos_estadisticas_dias": list(DIAS_REINTENTO_ESTADISTICAS),
        },
    )

    print("--------------------------------")
    print("RECOLECTOR HISTÓRICO FINALIZADO")
    print("--------------------------------")
    print("Equipos consultados:", equipos_consultados)
    print("Errores por equipo:", errores_equipo)
    print("Partidos recibidos de API:", partidos_recibidos)
    print("Resultados nuevos:", nuevos)
    print("Registros actualizados:", actualizados)
    print("Historial acumulado:", len(resultados))
    print("Consultas de estadísticas:", consultas_stats)
    print("Partidos con estadísticas recibidas:", stats_recibidas)
    print("Respuestas estadísticas vacías:", respuestas_estadisticas_vacias)
    print("Respuestas sin bloques de los equipos esperados:", respuestas_sin_bloques_equipos)
    print("Respuestas con estadísticas parciales:", respuestas_estadisticas_parciales)
    print("Intentos históricos de estadísticas:", intentos_estadisticas_acumulados)
    print("Partidos pendientes de estadísticas:", partidos_pendientes_estadisticas)
    print("Espera progresiva de reintentos (días):", DIAS_REINTENTO_ESTADISTICAS)
    print("Solicitudes restantes reportadas:", restantes)
    print("RESULTADO DE ESTADÍSTICAS POR COMPETICIÓN:")
    for liga_id, cantidad_liga in sorted(consultas_por_liga.items()):
        detalle = resultados_por_liga.get(liga_id, {})
        print(
            "LIGA", liga_id,
            "consultas=", cantidad_liga,
            "con_datos=", detalle.get("con_datos", 0),
            "vacias=", detalle.get("vacias", 0),
            "parciales=", detalle.get("parciales", 0),
        )
    print("Política de reintento: 1 día, 7 días y luego 30 días; "
          "los fallos de conexión transitorios no consumen intento.")
    print("Límite alcanzado:", "SÍ" if cuota_alcanzada else "NO")
    print("Último equipo procesado:", ultimo_procesado)
    print("Copia de seguridad:", ARCHIVO_HISTORIAL.with_suffix(".json.bak"))
    print("--------------------------------")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"ERROR FATAL DEL RECOLECTOR: {error}")
        sys.exit(1)

