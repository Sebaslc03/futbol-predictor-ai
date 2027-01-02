#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Consulta cuotas Betano y precios de referencia de otras casas en una sola petición por partido.

API-Football es el proveedor de datos. Las casas de apuestas se tratan como
precios de referencia independientes entre sí; no son proveedores de datos
independientes. Nunca se afirma que Betano haya cometido un error confirmado.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://v3.football.api-sports.io"
NOMBRE_CASA = "Betano"
ENTRADA = Path("datos/predicciones.json")
SALIDA = Path("datos/cuotas_betano.json")
SALIDA_REFERENCIAS = Path("datos/referencias_cuotas.json")

ENTRADA_NEBULA = Path("datos/cerebro_sombra.json")


def cargar_oportunidades_nebula(ahora=None, horizonte_horas=168):
    """Expone picks sombra a los recolectores solo para investigar cuotas."""
    ahora = fecha_utc(ahora or datetime.now(timezone.utc))
    if ahora is None or not ENTRADA_NEBULA.exists():
        return []
    try:
        data = json.loads(ENTRADA_NEBULA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    limite = ahora + timedelta(hours=max(1, int(horizonte_horas)))
    salida = []
    for item in data.get("pronosticos", []) if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        if not str(item.get("modelo_version") or "").startswith("independiente_v"):
            continue
        if item.get("resultado") in (0, 1):
            continue
        fecha = fecha_utc(item.get("fecha"))
        try:
            probabilidad = float(item.get("probabilidad_cerebro"))
        except (TypeError, ValueError, OverflowError):
            continue
        mercado = str(item.get("mercado") or "").strip()
        if (fecha is None or not ahora < fecha <= limite
                or not 0 < probabilidad <= 100 or probabilidad < 65
                or item.get("fixture_id") is None or not mercado_cotizable(mercado)):
            continue
        salida.append({
            **item,
            "probabilidad": probabilidad,
            "origen_modelo": "NEBULA_SOMBRA",
            "probabilidad_validada": False,
            "validacion_predictiva_activa": False,
            "solo_investigacion_cuotas": True,
        })
    return salida



def consultar(endpoint, params, key):
    url = BASE + endpoint + "?" + urlencode(params)
    req = Request(url, headers={"x-apisports-key": key})
    try:
        with urlopen(req, timeout=35) as response:
            payload = json.loads(response.read().decode("utf-8"))
            remaining = response.headers.get("x-ratelimit-requests-remaining", "No disponible")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {body[:500]}")
    except URLError as exc:
        raise RuntimeError(f"Error de conexión: {exc}")
    if payload.get("errors"):
        raise RuntimeError("API-Football: " + json.dumps(payload["errors"], ensure_ascii=False))
    return payload.get("response", []), remaining


def descubrir_betano(key):
    bookmakers, restantes = consultar("/odds/bookmakers", {"search": NOMBRE_CASA}, key)
    coincidencias = [
        item for item in bookmakers
        if isinstance(item, dict)
        and NOMBRE_CASA.casefold() in str(item.get("name", "")).casefold()
        and item.get("id") is not None
    ]
    exactas = [
        item for item in coincidencias
        if str(item.get("name", "")).strip().casefold() == NOMBRE_CASA.casefold()
    ]
    if not exactas:
        raise RuntimeError("La API no confirmó un bookmaker cuyo nombre sea exactamente Betano.")
    elegido = exactas[0]
    return elegido["id"], elegido.get("name", NOMBRE_CASA), restantes


def numero_cuota(value):
    try:
        odd = float(value)
        return round(odd, 3) if 1 < odd < 10000 else None
    except (TypeError, ValueError):
        return None


def mapear_mercado(nombre, valor):
    """Traduce solo mercados inequívocos al nombre canónico de VORTEX.

    No convierte mercados de jugador en estadísticas de equipo ni mezcla
    tarjetas genéricas con tarjetas amarillas.
    """
    n = str(nombre or "").strip().lower()
    v = str(valor or "").strip()
    vl = v.lower()

    match = re.search(r"\b(over|under)\s*(\d+(?:\.\d+)?)\b", vl)
    if match:
        lado = "Más" if match.group(1) == "over" else "Menos"
        linea = match.group(2)

        # Resultado y goles
        if n in {"match winner", "fulltime result", "1x2"}:
            return None
        if n in {"goals over/under", "over/under", "total goals"}:
            return f"{lado} de {linea} goles"

        # Córners: distinguir total, local y visitante.
        if "corner" in n and not any(
            x in n for x in ("1st half", "first half", "half time", "1st period", "between 0 and 10")
        ):
            if "home corners" in n:
                sufijo = " del local"
            elif "away corners" in n:
                sufijo = " del visitante"
            else:
                sufijo = ""
            return f"{lado} de {linea} córners{sufijo}"

        # Tiros totales y tiros a puerta: únicamente mercados de partido.
        if n in {
            "total shots", "total shots (over/under)", "shots total",
            "total shots over/under",
        }:
            return f"{lado} de {linea} tiros totales"
        if n in {"total shotongoal", "total shots on target", "total shots on goal"}:
            return f"{lado} de {linea} disparos a puerta"

        # Tarjetas: separar el total genérico del total de amarillas.
        # No convertir mercados de equipo ni de tarjetas rojas en totales del partido.
        if n in {"total cards", "cards over/under", "total cards over/under"}:
            return f"{lado} de {linea} tarjetas totales"
        if n in {
            "total yellow cards", "yellow cards over/under",
            "total yellow cards over/under",
        }:
            return f"{lado} de {linea} tarjetas amarillas"

        # Faltas: aceptar solo mercados explícitos del total del partido.
        if n in {"total fouls", "fouls over/under", "total fouls over/under"}:
            return f"{lado} de {linea} faltas totales"

        # Estadísticas adicionales de partido completo; excluir mercados por equipo/jugador.
        if n in {"total offsides", "offsides over/under", "total offsides over/under"}:
            return f"{lado} de {linea} fueras de juego"
        if n in {"goalkeeper saves", "total goalkeeper saves", "total saves", "saves over/under"}:
            return f"{lado} de {linea} paradas de portero"

        # No mapear mercados de equipo, jugador, intervalos o periodos.
        return None

    if n in {"match winner", "fulltime result", "1x2"}:
        return {"home": "Victoria local", "draw": "Empate", "away": "Victoria visitante"}.get(vl)
    if n == "double chance":
        return {
            "home/draw": "Doble oportunidad 1X", "draw/home": "Doble oportunidad 1X",
            "draw/away": "Doble oportunidad X2", "away/draw": "Doble oportunidad X2",
            "home/away": "Doble oportunidad 12", "away/home": "Doble oportunidad 12",
        }.get(vl)
    if n in {"both teams score", "both teams to score"}:
        return {"yes": "Ambos marcan: Sí", "no": "Ambos marcan: No"}.get(vl)
    return None

MAX_EDAD_CUOTA_MINUTOS = 60


def marcar_cuotas_caducadas(resultado, ahora=None):
    """Marca precios antiguos sin borrar el snapshot histórico original."""
    ahora = ahora or datetime.now(timezone.utc)
    partidos = resultado.get("partidos", {}) if isinstance(resultado, dict) else {}
    if not isinstance(partidos, dict):
        return resultado
    for partido in partidos.values():
        if not isinstance(partido, dict):
            continue
        cuotas = partido.get("cuotas", {})
        if not isinstance(cuotas, dict):
            continue
        for dato in cuotas.values():
            if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
                continue
            sello = dato.get("confirmada_en") or dato.get("actualizada_en")
            try:
                fecha = datetime.fromisoformat(str(sello).replace("Z", "+00:00"))
                if fecha.tzinfo is None:
                    fecha = fecha.replace(tzinfo=timezone.utc)
                edad = (ahora - fecha.astimezone(timezone.utc)).total_seconds() / 60
            except (TypeError, ValueError, OverflowError):
                edad = float("inf")
            dato["edad_minutos_al_guardar"] = (
                round(max(0, edad), 1) if edad != float("inf") else None
            )
            if edad < -2 or edad > MAX_EDAD_CUOTA_MINUTOS:
                dato["estado"] = "en_cuarentena"
                dato.setdefault("cuarentena_desde", ahora.isoformat())
                dato["vigencia"] = "requiere_reconfirmacion"
                dato["motivo_estado"] = (
                    "La cuota se conserva como oportunidad histórica, pero no es "
                    "publicable hasta que Betano la confirme nuevamente."
                )
            else:
                dato["estado"] = "confirmada"
                dato["vigencia"] = "dentro_del_limite_temporal"
                dato.pop("cuarentena_desde", None)
    return resultado


def guardar(resultado):
    """Publica solo cuotas Betano; las referencias externas van en un archivo auxiliar."""
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    compacto = dict(resultado)
    partidos = {}
    for fixture_id, partido in (resultado.get("partidos") or {}).items():
        if not isinstance(partido, dict):
            continue
        registro = dict(partido)
        registro.pop("referencias_mercado", None)
        registro.pop("casas_referencia_consultadas", None)
        partidos[str(fixture_id)] = registro
    compacto["partidos"] = partidos
    marcar_cuotas_caducadas(compacto)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_text(
        json.dumps(compacto, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temporal.replace(SALIDA)


def limpiar_partidos_anteriores(partidos):
    """Elimina el detalle bruto de mercados que no usa ningún módulo.

    La API devuelve cientos de selecciones auxiliares por partido (incluidos
    mercados de jugadores). VORTEX solo necesita cuotas mapeadas y referencias
    por mercado; conservar el detalle completo inflaba el JSON a más de 50 MB.
    """
    if not isinstance(partidos, dict):
        return {}
    limpios = {}
    for fixture_id, partido in partidos.items():
        if not isinstance(partido, dict):
            continue
        registro = dict(partido)
        registro.pop("detalle", None)
        # Las referencias de otras casas se guardan aparte y solo durante su vigencia.
        registro.pop("referencias_mercado", None)
        registro.pop("casas_referencia_consultadas", None)
        limpios[str(fixture_id)] = registro
    return limpios


def cargar_anterior():
    if not SALIDA.exists():
        return {}
    try:
        data = json.loads(SALIDA.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        print("ADVERTENCIA: el archivo previo no se pudo leer; se inicia estructura nueva.")
        return {}



def fecha_utc(valor):
    """Normaliza fechas ISO a UTC; devuelve None si no se pueden verificar."""
    if not valor:
        return None
    try:
        fecha = valor if isinstance(valor, datetime) else datetime.fromisoformat(
            str(valor).replace("Z", "+00:00")
        )
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        return fecha.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def cargar_referencias(max_edad_minutos=10):
    """Carga referencias recientes de otras casas, separadas del JSON que descarga la web."""
    if not SALIDA_REFERENCIAS.exists():
        return {"partidos": {}}
    try:
        data = json.loads(SALIDA_REFERENCIAS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print("ADVERTENCIA: referencias auxiliares ilegibles; se inicia archivo de referencias vacío.")
        return {"partidos": {}}
    ahora = datetime.now(timezone.utc)
    salida = {}
    partidos = data.get("partidos", {}) if isinstance(data, dict) else {}
    for fixture_id, mercados in partidos.items():
        if not isinstance(mercados, dict):
            continue
        mercados_limpios = {}
        for mercado, lista in mercados.items():
            por_casa = {}
            for item in lista if isinstance(lista, list) else []:
                if not isinstance(item, dict):
                    continue
                casa = str(item.get("casa") or "").strip()
                sello = fecha_utc(item.get("actualizada_en"))
                try:
                    cuota = float(item.get("cuota"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if not casa or casa.casefold() == NOMBRE_CASA.casefold() or cuota <= 1 or sello is None:
                    continue
                edad = (ahora - sello).total_seconds() / 60
                if edad < -2 or edad > max_edad_minutos:
                    continue
                anterior = por_casa.get(casa.casefold())
                if anterior is None or sello > fecha_utc(anterior.get("actualizada_en")):
                    por_casa[casa.casefold()] = item
            if por_casa:
                mercados_limpios[mercado] = list(por_casa.values())
        if mercados_limpios:
            salida[str(fixture_id)] = mercados_limpios
    return {"actualizado_en": data.get("actualizado_en") if isinstance(data, dict) else None, "partidos": salida}


def guardar_referencias(datos, max_edad_minutos=10):
    """Guarda solo referencias recientes; no conserva snapshots externos caducados."""
    SALIDA_REFERENCIAS.parent.mkdir(parents=True, exist_ok=True)
    ahora = datetime.now(timezone.utc)
    salida = {}
    for fixture_id, mercados in (datos.get("partidos") or {}).items():
        mercados_limpios = {}
        for mercado, lista in (mercados or {}).items():
            por_casa = {}
            for item in lista if isinstance(lista, list) else []:
                if not isinstance(item, dict):
                    continue
                casa = str(item.get("casa") or "").strip()
                sello = fecha_utc(item.get("actualizada_en"))
                try:
                    cuota = float(item.get("cuota"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if not casa or casa.casefold() == NOMBRE_CASA.casefold() or cuota <= 1 or sello is None:
                    continue
                edad = (ahora - sello).total_seconds() / 60
                if edad < -2 or edad > max_edad_minutos:
                    continue
                anterior = por_casa.get(casa.casefold())
                if anterior is None or sello > fecha_utc(anterior.get("actualizada_en")):
                    por_casa[casa.casefold()] = item
            if por_casa:
                mercados_limpios[mercado] = list(por_casa.values())
        if mercados_limpios:
            salida[str(fixture_id)] = mercados_limpios
    payload = {"actualizado_en": ahora.isoformat(), "partidos": salida}
    temporal = SALIDA_REFERENCIAS.with_suffix(".tmp")
    temporal.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temporal.replace(SALIDA_REFERENCIAS)


def mercado_cotizable(mercado):
    """Solo mercados que el mapeador de API-Football puede traducir sin ambigüedad."""
    nombre = str(mercado or "").strip()
    exactos = {
        "Victoria local", "Empate", "Victoria visitante",
        "Doble oportunidad 1X", "Doble oportunidad X2", "Doble oportunidad 12",
        "Ambos marcan: Sí", "Ambos marcan: No",
    }
    if nombre in exactos:
        return True
    patrones = (
        r"(?:Más|Menos) de \d+(?:\.\d+)? goles",
        r"(?:Más|Menos) de \d+(?:\.\d+)? córners(?: del (?:local|visitante))?",
        r"(?:Más|Menos) de \d+(?:\.\d+)? (?:tiros totales|disparos a puerta)",
        r"(?:Más|Menos) de \d+(?:\.\d+)? tarjetas (?:totales|amarillas)",
        r"(?:Más|Menos) de \d+(?:\.\d+)? faltas totales",
        r"(?:Más|Menos) de \d+(?:\.\d+)? fueras de juego",
        r"(?:Más|Menos) de \d+(?:\.\d+)? paradas de portero",
    )
    return any(re.fullmatch(patron, nombre, flags=re.IGNORECASE) for patron in patrones)


def mercado_debe_guardarse_en_radar(mercado, mercados_solicitados=None):
    """Guarda cualquier cuota Betano reconocida, aunque el modelo no la haya pedido."""
    return mercado_cotizable(mercado)


def marcar_cuotas_no_reconfirmadas(cuotas, mercados_solicitados, mercados_confirmados, sello, motivo):
    """Retira la vigencia actual de precios ausentes en la última consulta.

    Conserva cuota y confirmada_en como histórico; solo una respuesta fresca
    de Betano puede volver a establecer estado='confirmada'.
    """
    salida = dict(cuotas) if isinstance(cuotas, dict) else {}
    confirmados = set(mercados_confirmados or [])
    for mercado in mercados_solicitados or []:
        if mercado in confirmados:
            continue
        dato = salida.get(mercado)
        if not isinstance(dato, dict) or dato.get("estado") not in {"confirmada", "en_cuarentena"}:
            continue
        actualizado = dict(dato)
        actualizado["estado"] = "sin_reconfirmar"
        actualizado["ultima_consulta_en"] = sello
        actualizado["motivo_estado"] = motivo
        salida[mercado] = actualizado
    return salida



def fusionar_cuotas_con_historial(cuotas_anteriores, cuotas_nuevas, max_historial=30):
    """Conserva snapshots previos cuando cambia una cuota confirmada."""
    fusionadas = dict(cuotas_anteriores) if isinstance(cuotas_anteriores, dict) else {}
    for mercado, nueva in (cuotas_nuevas or {}).items():
        anterior = fusionadas.get(mercado)
        registro = dict(nueva) if isinstance(nueva, dict) else nueva
        historial = list(anterior.get("historial_cuotas", [])) if isinstance(anterior, dict) else []
        if isinstance(anterior, dict):
            vieja = anterior.get("cuota")
            nueva_cuota = registro.get("cuota") if isinstance(registro, dict) else None
            if vieja is not None and vieja != nueva_cuota:
                historial.append({k: v for k, v in anterior.items() if k != "historial_cuotas"})
        if isinstance(registro, dict) and historial:
            registro["historial_cuotas"] = historial[-max_historial:]
        fusionadas[mercado] = registro
    return fusionadas


def familia_mercado(mercado):
    """Agrupa mercados sin mezclar sus selecciones ni su validación."""
    nombre = str(mercado or "").casefold()
    if "córner" in nombre or "corner" in nombre:
        return "corners"
    if "tiro" in nombre or "disparo" in nombre:
        return "disparos"
    if "tarjeta" in nombre:
        return "tarjetas"
    if "falta" in nombre:
        return "faltas"
    if "fuera de juego" in nombre:
        return "fuera_juego"
    if "parada" in nombre:
        return "paradas_portero"
    if "ambos marcan" in nombre:
        return "ambos_marcan"
    if "doble oportunidad" in nombre or nombre in {"victoria local", "victoria visitante", "empate"}:
        return "resultado"
    if "gol" in nombre:
        return "goles"
    return "otros"


def construir_fixtures_candidatos(oportunidades, ahora, horizonte_horas=168, probabilidad_minima=65.0):
    """Reduce consultas a pronósticos validados, cotizables y próximos a comenzar."""
    ahora = fecha_utc(ahora)
    if ahora is None or not isinstance(oportunidades, list):
        return {}
    limite = ahora + timedelta(hours=max(1, int(horizonte_horas)))
    fixtures = {}
    for item in oportunidades:
        # El radar investiga todos los mercados con probabilidad suficiente.
        # La validación predictiva sigue siendo obligatoria en la capa de
        # publicación; no se convierte una oportunidad de análisis en pick oficial.
        if not isinstance(item, dict):
            continue
        try:
            probabilidad = float(item.get("probabilidad"))
        except (TypeError, ValueError, OverflowError):
            continue
        if not 0 < probabilidad <= 100 or probabilidad < float(probabilidad_minima):
            continue
        fecha_partido = fecha_utc(item.get("fecha"))
        fixture_id = item.get("fixture_id")
        mercado = str(item.get("mercado") or "").strip()
        if (
            fecha_partido is None or not (ahora < fecha_partido <= limite)
            or fixture_id is None or not mercado_cotizable(mercado)
        ):
            continue
        clave = str(fixture_id)
        meta = fixtures.setdefault(clave, {
            "fixture_id": fixture_id,
            "fecha": item.get("fecha"),
            "local": item.get("local"),
            "visitante": item.get("visitante"),
            "liga": item.get("liga") or item.get("league") or item.get("competicion") or item.get("competition"),
            "pais_liga": item.get("pais_liga") or item.get("league_country") or item.get("country"),
            "liga_id": item.get("liga_id") or item.get("league_id"),
            "mercados_solicitados": [],
            "mercados_validados_para_publicacion": [],
            "familias_mercado": [],
            "prioridad_cuota_justa": 0.0,
            "prioridad_cuota_compatible": False,
            "prioridad_ventana_telegram": 3,
            "prioridad_horizonte_cuota": 3,
            "elegible_telegram": False,
            "modo_captura": "solo_referencia_72_168h",
        })
        try:
            cuota_justa = float(item.get("cuota_justa") or 0.0)
            if not 1.0 < cuota_justa < 10000:
                cuota_justa = 0.0
        except (TypeError, ValueError, OverflowError):
            cuota_justa = 0.0
        meta["prioridad_cuota_justa"] = max(meta["prioridad_cuota_justa"], cuota_justa)
        meta["prioridad_cuota_compatible"] = meta["prioridad_cuota_compatible"] or cuota_justa >= 1.50
        origen = str(item.get("origen_modelo") or "VORTEX")
        meta.setdefault("origenes_modelo", [])
        if origen not in meta["origenes_modelo"]:
            meta["origenes_modelo"].append(origen)
        horas_hasta_partido = (fecha_partido - ahora).total_seconds() / 3600
        # Escalonar la urgencia sin perder la rotación: primero la ventana
        # más cercana; dentro de ella se atienden los snapshots más antiguos.
        if horas_hasta_partido <= 24:
            meta["prioridad_horizonte_cuota"] = 0
        elif horas_hasta_partido <= 48:
            meta["prioridad_horizonte_cuota"] = 1
        elif horas_hasta_partido <= 72:
            meta["prioridad_horizonte_cuota"] = 2
        if horas_hasta_partido <= 72:
            meta["prioridad_ventana_telegram"] = 0
            if item.get("origen_modelo") != "NEBULA_SOMBRA":
                meta["elegible_telegram"] = True
                meta["modo_captura"] = "telegram_0_72h"
            elif not meta.get("elegible_telegram"):
                meta["modo_captura"] = "nebula_sombra_solo_cuotas"
        if mercado not in meta["mercados_solicitados"]:
            meta["mercados_solicitados"].append(mercado)
        if item.get("probabilidad_validada") is True and item.get("validacion_predictiva_activa") is True:
            if mercado not in meta["mercados_validados_para_publicacion"]:
                meta["mercados_validados_para_publicacion"].append(mercado)
        familia = familia_mercado(mercado)
        if familia not in meta["familias_mercado"]:
            meta["familias_mercado"].append(familia)
    return fixtures


def fixture_necesita_actualizacion(meta, anterior, ahora, max_edad_minutos=15):
    """Actualiza si falta al menos una cuota solicitada o su captura ya está vieja."""
    mercados = meta.get("mercados_solicitados") or []
    if not mercados:
        return False
    cuotas = anterior.get("cuotas", {}) if isinstance(anterior, dict) else {}
    for mercado in mercados:
        dato = cuotas.get(mercado) if isinstance(cuotas, dict) else None
        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            return True
        captura = fecha_utc(dato.get("confirmada_en") or dato.get("actualizada_en"))
        if captura is None:
            return True
        edad = (fecha_utc(ahora) - captura).total_seconds() / 60
        if edad < -2 or edad >= float(max_edad_minutos):
            return True
    return False


def antiguedad_snapshot_minima(meta, anterior):
    """Rota también fixtures sin Betano usando la hora de su última consulta.

    Evita que los partidos donde Betano no ofrece cuotas ocupen siempre el
    primer lote y bloqueen la consulta del resto de encuentros.
    """
    mercados = meta.get("mercados_solicitados") or []
    cuotas = anterior.get("cuotas", {}) if isinstance(anterior, dict) else {}
    capturas = []
    incompleto = False
    for mercado in mercados:
        dato = cuotas.get(mercado) if isinstance(cuotas, dict) else None
        captura = fecha_utc(dato.get("confirmada_en") or dato.get("actualizada_en")) if isinstance(dato, dict) else None
        if captura is None or dato.get("estado") != "confirmada":
            incompleto = True
            continue
        capturas.append(captura)
    if incompleto or not capturas:
        ultima_consulta = fecha_utc(anterior.get("ultima_consulta_en")) if isinstance(anterior, dict) else None
        return ultima_consulta or datetime.min.replace(tzinfo=timezone.utc)
    return min(capturas)


def clave_liga(meta):
    """Identidad estable de liga: ID si existe; si no, país + nombre."""
    meta = meta if isinstance(meta, dict) else {}
    liga_id = str(meta.get("liga_id") or "").strip()
    if liga_id:
        return "id:" + liga_id
    nombre = str(meta.get("liga") or "").strip().casefold()
    pais = str(meta.get("pais_liga") or "").strip().casefold()
    return (pais + "|" + nombre) if nombre else ""


def puntuacion_historica_liga(meta, anteriores):
    """Cuenta partidos de esa competición con al menos una cuota Betano confirmada."""
    clave = clave_liga(meta)
    if not clave:
        return 0
    exitos = 0
    for previo in (anteriores or {}).values():
        if not isinstance(previo, dict) or clave_liga(previo) != clave:
            continue
        cuotas = previo.get("cuotas", {})
        if any(
            isinstance(dato, dict) and dato.get("bookmaker_id") is not None
            and dato.get("estado") in {"confirmada", "caducada", "sin_reconfirmar"}
            for dato in (cuotas.values() if isinstance(cuotas, dict) else [])
        ):
            exitos += 1
    return exitos


def seleccionar_lote_cuotas(fixtures, anteriores, ahora, limite=20, max_edad_minutos=15):
    """Prioriza ligas con historial real Betano y rota por snapshots más antiguos."""
    pendientes = []
    for fixture_id, meta in fixtures.items():
        anterior = anteriores.get(str(fixture_id), {})
        if fixture_necesita_actualizacion(meta, anterior, ahora, max_edad_minutos):
            fecha_partido = fecha_utc(meta.get("fecha")) or datetime.max.replace(tzinfo=timezone.utc)
            snapshot = antiguedad_snapshot_minima(meta, anterior)
            prioridad_liga = puntuacion_historica_liga(meta, anteriores)
            # Primero se respeta la ventana temporal; dentro de ella se
            # reconfirman cuotas ya guardadas antes de consultar partidos nuevos.
            cuotas_guardadas = anterior.get("cuotas", {}) if isinstance(anterior, dict) else {}
            tiene_cuota_registrada = any(
                isinstance(dato, dict) and dato.get("cuota") is not None
                and dato.get("bookmaker_id") is not None
                for dato in (cuotas_guardadas.values() if isinstance(cuotas_guardadas, dict) else [])
            )
            pendientes.append((
                int(meta.get("prioridad_horizonte_cuota", 3)),
                0 if tiene_cuota_registrada else 1,
                # Equidad de rotación: entre partidos de la misma ventana y
                # con igual prioridad de cuota guardada, atiende primero el
                # snapshot más antiguo. La cuota justa y el historial de liga
                # solo desempatan cuando la antigüedad es equivalente.
                snapshot,
                0 if meta.get("prioridad_cuota_compatible") else 1,
                -float(meta.get("prioridad_cuota_justa", 0.0) or 0.0),
                -prioridad_liga, fecha_partido, str(fixture_id), meta
            ))
    pendientes.sort(key=lambda fila: fila[:7])
    maximo = max(1, min(10, int(limite)))
    return {fila[7]: fila[8] for fila in pendientes[:maximo]}


def construir_diagnostico_ejecucion(partidos, sello, bookmaker_id):
    """Construye una muestra exclusiva de la ejecución actual, sin arrastrar históricos."""
    muestra = list(partidos or [])
    return {
        "capturado_en": sello,
        "bookmaker_id_verificado": bookmaker_id,
        "partidos_muestreados": len(muestra),
        "partidos_con_betano": sum(
            1 for item in muestra if item.get("betano_en_respuesta")
        ),
        "partidos": muestra,
    }


def actualizar_estado_cobertura(anterior, diagnosticos):
    """Distingue Betano visible de cuotas nuevas y exige dos ejecuciones para recuperación."""
    previo = anterior.get("cobertura_betano", {}) if isinstance(anterior, dict) else {}
    previo = previo if isinstance(previo, dict) else {}
    muestreados = len(diagnosticos or [])
    con_betano = sum(1 for item in (diagnosticos or []) if item.get("betano_en_respuesta"))
    if not muestreados:
        return dict(previo)
    consecutivas = int(previo.get("ejecuciones_con_betano_consecutivas", 0) or 0)
    sin_cobertura = int(previo.get("ejecuciones_sin_betano_consecutivas", 0) or 0)
    consecutivas = consecutivas + 1 if con_betano else 0
    sin_cobertura = sin_cobertura + 1 if not con_betano else 0
    if consecutivas >= 2:
        estado = "recuperada_confirmada"
    elif con_betano:
        estado = "betano_detectado_pendiente_segunda_confirmacion"
    else:
        estado = "sin_cobertura_betano_en_muestra"
    return {
        "actualizado_en": datetime.now(timezone.utc).isoformat(),
        "partidos_muestreados": muestreados,
        "partidos_con_betano": con_betano,
        "ejecuciones_con_betano_consecutivas": consecutivas,
        "ejecuciones_sin_betano_consecutivas": sin_cobertura,
        "estado": estado,
        "cuotas_nuevas_betano_en_ejecucion": sum(
            len(item.get("mercados_betano_mapeados", [])) for item in (diagnosticos or [])
        ),
    }




def respuesta_contiene_betano(response, bookmaker_id):
    """Comprueba Betano por ID o nombre en la respuesta de /odds."""
    for event in response if isinstance(response, list) else []:
        for bookmaker in event.get("bookmakers", []) if isinstance(event, dict) else []:
            nombre = str(bookmaker.get("name") or "").strip()
            if str(bookmaker.get("id")) == str(bookmaker_id) or nombre.casefold() == NOMBRE_CASA.casefold():
                return True
    return False


def consultar_odds_con_fallback_betano(fixture_id, bookmaker_id, key):
    """Consulta el tablero completo y, si falta Betano, prueba el filtro oficial bookmaker=ID."""
    response, restantes = consultar("/odds", {"fixture": fixture_id}, key)
    diagnostico = {
        "consulta_multi_casa": True,
        "betano_en_respuesta_multi": respuesta_contiene_betano(response, bookmaker_id),
        "consulta_dirigida_betano": False,
        "betano_en_respuesta_dirigida": False,
        "error_consulta_dirigida": None,
    }
    if diagnostico["betano_en_respuesta_multi"]:
        return response, restantes, diagnostico

    diagnostico["consulta_dirigida_betano"] = True
    try:
        dirigida, restantes_dirigida = consultar(
            "/odds", {"fixture": fixture_id, "bookmaker": bookmaker_id}, key
        )
        diagnostico["betano_en_respuesta_dirigida"] = respuesta_contiene_betano(
            dirigida, bookmaker_id
        )
        diagnostico["casas_devueltas_consulta_dirigida"] = [
            {"id": b.get("id"), "nombre": b.get("name")}
            for event in dirigida if isinstance(event, dict)
            for b in event.get("bookmakers", [])
        ]
        if dirigida:
            response = list(response) + list(dirigida)
        restantes = restantes_dirigida
    except Exception as exc:
        mensaje = str(exc)
        # Un límite de API debe detener el lote; no ocultarlo como una simple falta de cobertura.
        if "429" in mensaje or "ratelimit" in mensaje.casefold() or "request limit for the day" in mensaje.casefold():
            raise
        diagnostico["error_consulta_dirigida"] = mensaje[:300]
    return response, restantes, diagnostico

def estado_actualizacion_cuotas(confirmadas, referencias, rate_limited=False):
    """Describe por separado cuotas Betano y precios de referencia."""
    if rate_limited:
        return "limite_api_429_cuotas_conservadas"
    if confirmadas:
        return "cuotas_betano_y_referencias_actualizadas" if referencias else "cuotas_betano_actualizadas"
    if referencias:
        return "solo_referencias_actualizadas_sin_betano"
    return "sin_cuotas_betano_nuevas_memoria_conservada"



SALIDA_OPORTUNIDADES_BETANO = Path("datos/oportunidades_confirmadas_betano.json")
RETENCION_OPORTUNIDADES_DIAS = 30
HORIZONTE_OPORTUNIDADES_HORAS = 72


def construir_archivo_oportunidades_confirmadas(
    oportunidades, mercados_validados, cuotas_resultado, archivo_anterior=None,
    ahora=None, max_edad_minutos=MAX_EDAD_CUOTA_MINUTOS,
):
    """Genera un archivo central persistente; conserva históricos sin habilitar cuotas vencidas."""
    ahora = fecha_utc(ahora or datetime.now(timezone.utc))
    mercados_validados = {str(x).strip().casefold() for x in (mercados_validados or [])}
    anteriores = archivo_anterior if isinstance(archivo_anterior, dict) else {}
    registros = {}
    partidos_cuotas = (cuotas_resultado or {}).get("partidos", {})
    limite = ahora + timedelta(hours=HORIZONTE_OPORTUNIDADES_HORAS)

    for oportunidad in oportunidades if isinstance(oportunidades, list) else []:
        if not isinstance(oportunidad, dict):
            continue
        if oportunidad.get("validacion_predictiva_activa") is not True:
            continue
        if oportunidad.get("probabilidad_validada") is not True:
            continue
        mercado = str(oportunidad.get("mercado") or "").strip()
        if not mercado or mercado.casefold() not in mercados_validados:
            continue
        try:
            prob = float(oportunidad.get("probabilidad"))
        except (TypeError, ValueError, OverflowError):
            continue
        if not 65 <= prob <= 100:
            continue
        fecha_partido = fecha_utc(oportunidad.get("fecha"))
        if fecha_partido is None or not ahora < fecha_partido <= limite:
            continue
        fixture_id = str(oportunidad.get("fixture_id") or "")
        partido_cuotas = partidos_cuotas.get(fixture_id, {})
        dato = (partido_cuotas.get("cuotas") or {}).get(mercado)
        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            continue
        confirmada = fecha_utc(dato.get("confirmada_en") or dato.get("actualizada_en"))
        if confirmada is None:
            continue
        edad = (ahora - confirmada).total_seconds() / 60
        try:
            precio = float(dato.get("cuota"))
        except (TypeError, ValueError, OverflowError):
            continue
        ev = (prob / 100 * precio - 1) * 100
        # La marca de confirmación se crea después de iniciar la ejecución;
        # toleramos hasta 2 minutos de desfase futuro del reloj entre ambos sellos.
        # Un sello más adelantado sigue siendo inválido.
        if edad < -2 or edad > max_edad_minutos or precio < 1.50 or ev < 3:
            continue
        clave = fixture_id + "|" + mercado.casefold()
        previo = anteriores.get(clave, {}) if isinstance(anteriores, dict) else {}
        registros[clave] = {
            **(previo if isinstance(previo, dict) else {}),
            **{k: oportunidad.get(k) for k in (
                "fixture_id", "fecha", "liga", "pais", "local", "visitante", "mercado",
                "probabilidad", "validacion_predictiva_activa", "probabilidad_validada",
            )},
            "dato": dato,
            "precio": precio,
            "prob": prob,
            "ev": round(ev, 4),
            "vigente": True,
            "requiere_reconfirmacion": False,
            "capturada_en": (previo.get("capturada_en") if isinstance(previo, dict) else None) or ahora.isoformat(),
            "actualizado_en": ahora.isoformat(),
            "clave": clave,
        }

    # No borrar una oportunidad guardada si deja de aparecer en el feed actual.
    # Se conserva durante 30 días / hasta 7 días después del inicio, siempre como histórico.
    for clave, previo in (anteriores.items() if isinstance(anteriores, dict) else []):
        if clave in registros or not isinstance(previo, dict):
            continue
        capturada = fecha_utc(previo.get("capturada_en") or previo.get("actualizado_en"))
        fecha_partido = fecha_utc(previo.get("fecha"))
        if capturada is None or fecha_partido is None:
            continue
        if (ahora - capturada).total_seconds() > RETENCION_OPORTUNIDADES_DIAS * 86400:
            continue
        if fecha_partido < ahora - timedelta(days=7):
            continue
        registros[clave] = {
            **previo,
            "vigente": False,
            "requiere_reconfirmacion": True,
            "actualizado_en": ahora.isoformat(),
            "clave": clave,
        }

    return {
        "version": 1,
        "fuente": "VORTEX · Betano / API-Football",
        "actualizado_en": ahora.isoformat(),
        "retencion_dias": RETENCION_OPORTUNIDADES_DIAS,
        "total": len(registros),
        "oportunidades": list(registros.values()),
    }


def guardar_archivo_oportunidades_confirmadas(motor, cuotas_resultado, ahora=None):
    """Publica el archivo central que consume el panel; no realiza llamadas API."""
    anterior = {}
    if SALIDA_OPORTUNIDADES_BETANO.exists():
        try:
            anterior = json.loads(SALIDA_OPORTUNIDADES_BETANO.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            anterior = {}
    calibracion_path = Path("datos/calibracion_probabilidades.json")
    mercados_validados = []
    if calibracion_path.exists():
        try:
            calibracion = json.loads(calibracion_path.read_text(encoding="utf-8"))
            mercados_validados = calibracion.get("mercados_validados_predictivamente", [])
        except (OSError, json.JSONDecodeError):
            mercados_validados = []
    archivo = construir_archivo_oportunidades_confirmadas(
        (motor or {}).get("oportunidades", []),
        mercados_validados,
        cuotas_resultado,
        anterior.get("oportunidades_por_clave", {}) if isinstance(anterior, dict) else {},
        ahora,
    )
    # El archivo público usa una lista; se reconstruye el índice internamente para fusionar.
    archivo["oportunidades_por_clave"] = {
        str(item.get("clave")): item for item in archivo["oportunidades"]
        if isinstance(item, dict) and item.get("clave")
    }
    temporal = SALIDA_OPORTUNIDADES_BETANO.with_suffix(".tmp")
    temporal.write_text(json.dumps(archivo, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporal.replace(SALIDA_OPORTUNIDADES_BETANO)


def main():
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not key:
        sys.exit("ERROR: Falta el secreto API_FOOTBALL_KEY.")
    if not ENTRADA.exists():
        sys.exit("ERROR: No existe datos/predicciones.json.")
    try:
        motor = json.loads(ENTRADA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit("ERROR leyendo predicciones: " + str(exc))

    anterior = cargar_anterior()
    partidos_anteriores = limpiar_partidos_anteriores(anterior.get("partidos", {}))
    referencias_partidos = cargar_referencias().get("partidos", {})
    ahora = datetime.now(timezone.utc)
    sello = ahora.isoformat()
    oportunidades_cuotas = list(motor.get("oportunidades", []))
    nebula_oportunidades = cargar_oportunidades_nebula(ahora, horizonte_horas=168)
    oportunidades_cuotas.extend(nebula_oportunidades)
    print("Oportunidades NÉBULA añadidas solo a investigación de cuotas:", len(nebula_oportunidades))
    fixtures = construir_fixtures_candidatos(
        oportunidades_cuotas,
        ahora,
        horizonte_horas=168,
        probabilidad_minima=65.0,
    )

    resultado = dict(anterior)
    resultado.update({
        "fuente": "API-Football", "casa": NOMBRE_CASA,
        "actualizado_en": sello, "ultima_ejecucion_en": sello,
        "estado": "sin_oportunidades_futuras", "total_partidos_consultados": 0,
        "total_partidos_con_cuotas": sum(1 for p in partidos_anteriores.values() if isinstance(p, dict) and p.get("cuotas")),
        "partidos": dict(partidos_anteriores),
        "nota": "Betano y otras casas se consultan en la misma respuesta. Las referencias sirven para comparar precios; no confirman un error ni garantizan disponibilidad.",
    })
    resultado["total_partidos_candidatos"] = len(fixtures)
    resultado["familias_mercado_candidatas"] = {
        familia: sum(1 for meta in fixtures.values() if familia in meta.get("familias_mercado", []))
        for familia in sorted({f for meta in fixtures.values() for f in meta.get("familias_mercado", [])})
    }
    resultado["nota_radar"] = (
        "El radar consulta oportunidades cotizables de todas las familias con probabilidad suficiente; "
        "esto no habilita su publicación oficial ni sustituye la validación predictiva."
    )
    resultado["total_partidos_pendientes"] = len(fixtures)
    resultado["limite_por_ejecucion"] = 0
    if not fixtures:
        resultado["estado"] = "sin_oportunidades_futuras_cuotas_conservadas"
        guardar_referencias({"partidos": referencias_partidos})
        guardar_archivo_oportunidades_confirmadas(motor, resultado, ahora)
        guardar(resultado)
        print("No hay oportunidades futuras validadas y cotizables. Se conservaron cuotas y referencias.")
        return

    try:
        max_lote = max(1, min(10, int(os.getenv("VORTEX_CUOTAS_MAX_FIXTURAS_POR_EJECUCION", "5"))))
    except (TypeError, ValueError):
        max_lote = 5
    # Solo ampliar a diez tras tres ejecuciones consecutivas sin cobertura Betano.
    cobertura_previa = anterior.get("cobertura_betano", {}) if isinstance(anterior, dict) else {}
    sin_betano = int((cobertura_previa or {}).get("ejecuciones_sin_betano_consecutivas", 0) or 0)
    if sin_betano >= 3:
        max_lote = 10
    try:
        max_edad_reconsulta = max(5.0, min(60.0, float(os.getenv("VORTEX_CUOTAS_MAX_ANTIGUEDAD_RECONSULTA_MINUTOS", "15"))))
    except (TypeError, ValueError):
        max_edad_reconsulta = 15.0

    candidatos = fixtures
    lote = seleccionar_lote_cuotas(
        candidatos, partidos_anteriores, ahora,
        limite=max_lote, max_edad_minutos=max_edad_reconsulta,
    )
    resultado["limite_por_ejecucion"] = max_lote
    resultado["total_partidos_pendientes"] = len(candidatos) - len(lote)
    if not lote:
        resultado["estado"] = "cuotas_recientes_sin_consultas"
        resultado["total_partidos_consultados"] = 0
        guardar_referencias({"partidos": referencias_partidos})
        guardar_archivo_oportunidades_confirmadas(motor, resultado, ahora)
        guardar(resultado)
        print("Todas las cuotas solicitadas tienen snapshots recientes; no se consume API-Football.")
        return
    fixtures = lote
    print(
        "Candidatos validados:", len(candidatos),
        "| lote de esta ejecución:", len(fixtures),
        "| pendientes para rotación:", len(candidatos) - len(fixtures),
    )

    # No confiar indefinidamente en el ID guardado: la API puede cambiar
    # el catálogo o el identificador del bookmaker. Redescubrir Betano en
    # cada ejecución permite recuperar automáticamente un ID actualizado.
    try:
        bookmaker_id, bookmaker_name, restantes = descubrir_betano(key)
    except Exception as exc:
        resultado["estado"] = "betano_no_verificado_cuotas_conservadas"
        resultado["detalle_error"] = str(exc)
        guardar_archivo_oportunidades_confirmadas(motor, resultado, ahora)
        guardar(resultado)
        print("RADAR BETANO: no se pudo verificar Betano en el catálogo; cuotas anteriores conservadas:", str(exc))
        return

    resultado["bookmaker_id"] = bookmaker_id
    resultado["casa_confirmada_por_api"] = bookmaker_name
    errores = confirmados = referencias_nuevas = consultados = 0
    rate_limited = False
    detalle_rate_limit = None
    diagnosticos_ejecucion = []

    for fid, meta in fixtures.items():
        consultados += 1
        print(f"Consultando cuotas multi-casa: {meta['local']} vs {meta['visitante']} ({fid})")
        previo = partidos_anteriores.get(fid, {})
        if not isinstance(previo, dict):
            previo = {}
        try:
            # Primero recupera todas las casas. Si Betano no aparece, consulta
            # explícitamente bookmaker=32 (ID verificado por la API) para distinguir
            # ausencia de cobertura de un problema del filtro multi-casa.
            response, restantes, diagnostico_consulta = consultar_odds_con_fallback_betano(
                fid, bookmaker_id, key
            )
            # El sello se toma al recibir la última respuesta, no al inicio del lote.
            capturado_en = datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            errores += 1
            cuotas_previas = marcar_cuotas_no_reconfirmadas(
                previo.get("cuotas", {}),
                meta.get("mercados_solicitados", []),
                set(),
                datetime.now(timezone.utc).isoformat(),
                "La consulta falló; el precio anterior se conserva solo como histórico hasta reconfirmarlo.",
            )
            resultado["partidos"][fid] = {
                **previo, **meta,
                "estado": "cuotas_guardadas_sin_reconfirmar" if previo.get("cuotas") else "error_consulta",
                "ultima_consulta_en": datetime.now(timezone.utc).isoformat(),
                "cuotas": cuotas_previas,
                "referencias_mercado": dict(previo.get("referencias_mercado", {})),
                "error_ultima_consulta": str(exc),
            }
            mensaje_error = str(exc)
            print("ADVERTENCIA; se conservan datos anteriores:", mensaje_error)
            if (
                "429" in mensaje_error
                or "ratelimit" in mensaje_error.casefold()
                or "request limit for the day" in mensaje_error.casefold()
            ):
                rate_limited = True
                detalle_rate_limit = mensaje_error
                print("Límite de API detectado; se detiene el lote para no gastar más solicitudes.")
                break
            continue

        nuevas_betano = {}
        referencias = {}
        nombres_referencia = set()
        mercados_solicitados = set(meta.get("mercados_solicitados") or [])

        # Diagnóstico explícito de cobertura: distingue si Betano no aparece
        # en la respuesta de API-Football o si aparece con mercados no mapeados.
        casas_respuesta = {}
        mercados_betano_fuente = set()
        for event in response:
            for bookmaker in event.get("bookmakers", []):
                bid = bookmaker.get("id")
                bname = str(bookmaker.get("name") or "").strip()
                if bname:
                    casas_respuesta[str(bid)] = bname
                if str(bid) == str(bookmaker_id) or bname.casefold() == NOMBRE_CASA.casefold():
                    for bet in bookmaker.get("bets", []):
                        mercados_betano_fuente.add(str(bet.get("name") or "").strip())

        for event in response:
            for bookmaker in event.get("bookmakers", []):
                bid = bookmaker.get("id")
                bname = str(bookmaker.get("name") or "").strip()
                if not bname:
                    continue
                es_betano = str(bid) == str(bookmaker_id) or bname.casefold() == NOMBRE_CASA.casefold()
                for bet in bookmaker.get("bets", []):
                    for selection in bet.get("values", []):
                        odd = numero_cuota(selection.get("odd"))
                        if odd is None:
                            continue
                        market = mapear_mercado(bet.get("name"), selection.get("value"))
                        # Captura todo mercado reconocido que Betano devuelva para
                        # el fixture; la lista del modelo no debe ocultar otras familias.
                        if not mercado_debe_guardarse_en_radar(market, mercados_solicitados):
                            continue
                        if es_betano:
                            nuevas_betano[market] = {
                                "cuota": odd, "mercado_fuente": bet.get("name"),
                                "seleccion": selection.get("value"), "estado": "confirmada",
                                "confirmada_en": capturado_en, "actualizada_en": capturado_en,
                                "bookmaker_id": bookmaker_id, "fixture_id": fid,
                            }
                        else:
                            referencias.setdefault(market, []).append({
                                "casa": bname, "bookmaker_id": bid, "cuota": odd,
                                "actualizada_en": capturado_en, "mercado_fuente": bet.get("name"),
                                "seleccion": selection.get("value"),
                            })
                            nombres_referencia.add(bname)

        fusionadas = fusionar_cuotas_con_historial(
            previo.get("cuotas", {}), nuevas_betano
        )
        fusionadas = marcar_cuotas_no_reconfirmadas(
            fusionadas,
            meta.get("mercados_solicitados", []),
            set(nuevas_betano),
            capturado_en,
            "Betano no devolvió este mercado en la consulta más reciente; la cuota anterior queda como histórico.",
        )
        if nuevas_betano:
            confirmados += len(nuevas_betano)
        referencias_nuevas += sum(len(v) for v in referencias.values())
        estado_partido = "cuotas_confirmadas" if nuevas_betano else (
            "cuotas_guardadas_sin_reconfirmar" if fusionadas else "sin_cuotas_para_mercados_mapeados"
        )
        resultado["partidos"][fid] = {
            **previo, **meta, "estado": estado_partido, "ultima_consulta_en": capturado_en,
            "cuotas": fusionadas,
        }
        referencias_partidos[fid] = referencias
        diagnostico_partido = {
            "fixture_id": str(fid),
            "partido": f"{meta.get('local')} vs {meta.get('visitante')}",
            "consulta": diagnostico_consulta,
            "casas_dev_alta_api": casas_respuesta,
            "betano_en_respuesta": any(
                str(bid) == str(bookmaker_id) or nombre.casefold() == NOMBRE_CASA.casefold()
                for bid, nombre in casas_respuesta.items()
            ),
            "mercados_betano_fuente": sorted(x for x in mercados_betano_fuente if x),
            "mercados_solicitados": sorted(mercados_solicitados),
            "familias_mercado_solicitadas": sorted(meta.get("familias_mercado", [])),
            "mercados_validados_para_publicacion": sorted(meta.get("mercados_validados_para_publicacion", [])),
            "mercados_betano_mapeados": sorted(nuevas_betano),
        }
        diagnosticos_ejecucion.append(diagnostico_partido)

        print("Cuotas Betano nuevas:", len(nuevas_betano),
              "| referencias de otras casas:", sum(len(v) for v in referencias.values()))
        print("Casas devueltas por API:", ", ".join(
            f"{nombre} (ID {bid})" for bid, nombre in sorted(casas_respuesta.items())
        ) or "ninguna")
        print("Betano en respuesta:", diagnostico_partido["betano_en_respuesta"],
              "| consulta dirigida:", diagnostico_consulta["consulta_dirigida_betano"],
              "| Betano en consulta dirigida:", diagnostico_consulta["betano_en_respuesta_dirigida"],
              "| mercados Betano:", len(mercados_betano_fuente),
              "| mercados mapeados:", len(nuevas_betano))

    diagnostico = construir_diagnostico_ejecucion(
        diagnosticos_ejecucion, sello, bookmaker_id
    )
    resultado["diagnostico_disponibilidad_betano"] = diagnostico
    resultado["cobertura_betano"] = actualizar_estado_cobertura(
        anterior, diagnostico["partidos"]
    )

    guardar_referencias({"partidos": referencias_partidos})
    resultado["total_partidos_consultados"] = consultados
    resultado["total_partidos_pendientes"] = max(0, len(candidatos) - consultados)
    resultado["total_partidos_con_cuotas"] = sum(
        1 for p in resultado["partidos"].values() if isinstance(p, dict) and p.get("cuotas")
    )
    resultado["total_cuotas_confirmadas_en_ejecucion"] = confirmados
    resultado["ultima_consulta_betano_en"] = sello
    if confirmados:
        resultado["ultima_confirmacion_betano_en"] = sello
    resultado["total_precios_referencia_en_ejecucion"] = referencias_nuevas
    resultado["solicitudes_restantes"] = restantes
    if rate_limited:
        resultado["estado"] = "limite_api_429_cuotas_conservadas"
        resultado["detalle_error"] = detalle_rate_limit
    elif confirmados:
        resultado["estado"] = (
            "cuotas_betano_y_referencias_actualizadas" if referencias_nuevas
            else "cuotas_betano_actualizadas"
        )
        resultado.pop("detalle_error", None)
    elif referencias_nuevas:
        resultado["estado"] = "solo_referencias_actualizadas_sin_betano"
        resultado.pop("detalle_error", None)
    else:
        resultado["estado"] = "sin_cuotas_betano_nuevas_memoria_conservada"
        resultado.pop("detalle_error", None)
    if errores:
        resultado["errores_consulta"] = errores
    else:
        resultado.pop("errores_consulta", None)
    guardar_archivo_oportunidades_confirmadas(motor, resultado, ahora)
    guardar(resultado)
    print("==============================================")
    print("VORTEX AI - RADAR BETANO MULTI-CASA")
    print("Bookmaker verificado:", bookmaker_name, "| ID:", bookmaker_id)
    print("Partidos consultados:", len(fixtures))
    print("Cuotas Betano nuevas:", confirmados)
    print("Precios de referencia de otras casas:", referencias_nuevas)
    print("Solicitudes restantes:", restantes)
    print("==============================================")


if __name__ == "__main__":
    main()
