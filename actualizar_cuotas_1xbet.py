#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FUENTE DE RESPALDO DE CUOTAS VORTEX: 1xBet.
Consulta cuotas 1xBet y precios de referencia de otras casas en una sola petición por partido.

API-Football es el proveedor de datos. Las casas de apuestas se tratan como
precios de referencia independientes entre sí; no son proveedores de datos
independientes. Nunca se afirma que 1xBet haya cometido un error confirmado.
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
NOMBRE_CASA = "1xBet"
BOOKMAKER_ID_1XBET = "11"  # ID confirmado por el catálogo actual de API-Football.
ENTRADA = Path("datos/predicciones.json")
ENTRADA_TELEGRAM = Path("datos/resultados_telegram_estado.json")
SALIDA = Path("datos/cuotas_1xbet.json")
SALIDA_REFERENCIAS = Path("datos/referencias_cuotas_1xbet.json")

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


def descubrir_1xbet(key):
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
        raise RuntimeError("La API no confirmó un bookmaker cuyo nombre sea exactamente 1xBet.")
    elegido = exactas[0]
    return elegido["id"], elegido.get("name", NOMBRE_CASA), restantes


def numero_cuota(value):
    try:
        odd = float(value)
        return round(odd, 3) if 1 < odd < 10000 else None
    except (TypeError, ValueError):
        return None


def extraer_lineas_diagnostico_1xbet(response, bookmaker_id):
    """Resume líneas ofrecidas por 1xBet en mercados estadísticos relevantes.

    Solo diagnóstico: no guarda cuotas, no valida mercados y no usa otras casas.
    Excluye mercados de jugadores y periodos parciales para evitar confusiones.
    """
    nombres = {
        "total shots", "total shotongoal",
        "corners over under", "home corners over/under",
        "away corners over/under",
        "fouls over/under", "total fouls", "total fouls over/under",
        "match fouls over/under",
        "cards over/under", "home team total cards", "away team total cards",
    }
    salida = {}
    for event in response or []:
        for bookmaker in event.get("bookmakers", []):
            bid = bookmaker.get("id")
            bname = str(bookmaker.get("name") or "").strip()
            if str(bid) != str(bookmaker_id) and bname.casefold() != NOMBRE_CASA.casefold():
                continue
            for bet in bookmaker.get("bets", []):
                nombre = str(bet.get("name") or "").strip()
                normalizado = nombre.casefold()
                if normalizado not in nombres:
                    continue
                valores = salida.setdefault(nombre, [])
                for selection in bet.get("values", []):
                    valor = str(selection.get("value") or "").strip()
                    if valor and valor not in valores and len(valores) < 12:
                        valores.append(valor)
    return salida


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

        # Faltas: solo total del partido; nunca faltas de jugador, equipo o periodo.
        if n in {"fouls over/under", "total fouls", "total fouls over/under", "match fouls over/under"}:
            return f"{lado} de {linea} faltas"

        # Tiros totales y tiros a puerta: únicamente mercados de partido.
        if n in {"total shots", "total shots (over/under)", "shots total"}:
            return f"{lado} de {linea} tiros totales"
        if n in {"total shotongoal", "total shots on target", "total shots on goal"}:
            return f"{lado} de {linea} disparos a puerta"

        # No mapear Cards Over/Under ni Team Total Cards a amarillas:
        # la fuente no distingue necesariamente amarillas de rojas.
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

MAX_EDAD_CUOTA_MINUTOS = 10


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
                dato["estado"] = "caducada"
                dato["caducada_en"] = ahora.isoformat()
                dato["motivo_estado"] = (
                    "La última confirmación supera el límite de vigencia; "
                    "se conserva el precio solo como dato histórico."
                )
            else:
                dato["vigencia"] = "dentro_del_limite_temporal"
    return resultado


def guardar(resultado):
    """Publica solo cuotas 1xBet; las referencias externas van en un archivo auxiliar."""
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
        r"(?:Más|Menos) de \d+(?:\.\d+)? faltas",
        r"(?:Más|Menos) de \d+(?:\.\d+)? (?:tiros totales|disparos a puerta)",
    )
    return any(re.fullmatch(patron, nombre, flags=re.IGNORECASE) for patron in patrones)


def marcar_cuotas_no_reconfirmadas(cuotas, mercados_solicitados, mercados_confirmados, sello, motivo):
    """Retira la vigencia actual de precios ausentes en la última consulta.

    Conserva cuota y confirmada_en como histórico; solo una respuesta fresca
    de 1xBet puede volver a establecer estado='confirmada'.
    """
    salida = dict(cuotas) if isinstance(cuotas, dict) else {}
    confirmados = set(mercados_confirmados or [])
    for mercado in mercados_solicitados or []:
        if mercado in confirmados:
            continue
        dato = salida.get(mercado)
        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            continue
        actualizado = dict(dato)
        actualizado["estado"] = "sin_reconfirmar"
        actualizado["ultima_consulta_en"] = sello
        actualizado["motivo_estado"] = motivo
        salida[mercado] = actualizado
    return salida



MAX_OPORTUNIDADES_PRIORITARIAS = 12  # Máximo de partidos consultados por ejecución.
MAX_CANDIDATOS_PRIORITARIOS = 72  # Reserva ampliada para rotar ligas y evitar bloqueos por cuotas recientes o ausentes.


def construir_fixtures_candidatos(oportunidades, ahora, horizonte_horas=72, probabilidad_minima=65.0, anteriores=None):
    """Prepara un pool diverso priorizando ligas con cobertura real de 1xBet.

    Solo entran oportunidades validadas, cotizables y de las próximas 72 horas.
    Antes de limitar el pool se prioriza Colombia, la cobertura histórica real
    de 1xBet y las cuotas justas más compatibles con el mínimo de 1.50; la
    probabilidad y la fecha desempatan. La consulta real sigue limitada a 12.
    """
    ahora = fecha_utc(ahora)
    if ahora is None or not isinstance(oportunidades, list):
        return {}
    limite = ahora + timedelta(hours=max(1, int(horizonte_horas)))
    elegibles = []
    for item in oportunidades:
        if not isinstance(item, dict):
            continue
        es_nebula_sombra = item.get("origen_modelo") == "NEBULA_SOMBRA" and item.get("solo_investigacion_cuotas") is True
        if not es_nebula_sombra and item.get("probabilidad_validada") is not True:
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
            # Se consultan goles, córners y faltas totales ya validadas.
            # Las faltas solo se confirman si 1xBet devuelve una línea exacta
            # del total del partido; nunca se sustituyen con referencias externas.
            # Tiros y tarjetas siguen excluidos.
            or not (
                mercado.casefold().endswith("goles")
                or "córners" in mercado.casefold()
                or "faltas" in mercado.casefold()
                or (es_nebula_sombra and (
                    "tiros" in mercado.casefold() or "disparos" in mercado.casefold()
                ))
            )
        ):
            continue
        elegibles.append((probabilidad, fecha_partido, str(fixture_id), item, mercado))

    # Agrupa primero por partido: varios mercados del mismo fixture no deben
    # consumir varias plazas del pool de 72 candidatos.
    fixtures = {}
    for probabilidad, fecha_partido, clave, item, mercado in elegibles:
        meta = fixtures.setdefault(clave, {
            "fixture_id": item.get("fixture_id"),
            "fecha": item.get("fecha"),
            "local": item.get("local"),
            "visitante": item.get("visitante"),
            "liga": item.get("liga") or item.get("league") or item.get("competicion") or item.get("competition"),
            "pais_liga": item.get("pais_liga") or item.get("league_country") or item.get("country") or item.get("pais"),
            "liga_id": item.get("liga_id") or item.get("league_id"),
            "mercados_solicitados": [],
            "prioridad_probabilidad": 0.0,
            "prioridad_cuota_justa": 0.0,
            "oportunidades_prioritarias": [],
        })
        meta["prioridad_probabilidad"] = max(meta["prioridad_probabilidad"], probabilidad)
        try:
            cuota_justa = float(item.get("cuota_justa") or 0.0)
            if not 1.0 < cuota_justa < 10000:
                cuota_justa = 0.0
        except (TypeError, ValueError, OverflowError):
            cuota_justa = 0.0
        meta["prioridad_cuota_justa"] = max(meta["prioridad_cuota_justa"], cuota_justa)
        if mercado not in meta["mercados_solicitados"]:
            meta["mercados_solicitados"].append(mercado)
        meta["oportunidades_prioritarias"].append({
            "mercado": mercado,
            "probabilidad": probabilidad,
            "cuota_justa": cuota_justa,
            "fecha": item.get("fecha"),
        })

    # Aplicar prioridades antes de recortar el pool: Colombia conserva su
    # preferencia territorial y las ligas con cobertura histórica real de
    # 1xBet pasan por delante de ligas donde la API no suele ofrecer precios.
    def clave_prioridad(meta):
        pais = str(meta.get("pais_liga") or "").strip().casefold()
        colombia = 0 if pais in {"colombia", "colombia (co)"} else 1
        cobertura_1xbet = puntuacion_historica_liga(meta, anteriores)
        fecha = fecha_utc(meta.get("fecha")) or datetime.max.replace(tzinfo=timezone.utc)
        return (
            colombia,
            -cobertura_1xbet,
            -float(meta.get("prioridad_cuota_justa", 0.0) or 0.0),
            -float(meta.get("prioridad_probabilidad", 0.0) or 0.0),
            fecha,
            str(meta.get("fixture_id") or ""),
        )

    ordenados = sorted(fixtures.items(), key=lambda par: clave_prioridad(par[1]))
    return dict(ordenados[:MAX_CANDIDATOS_PRIORITARIOS])

def construir_fixtures_seguimiento_telegram(archivo, ahora, horizonte_horas=72):
    """Recupera mercados 1xBet de selecciones ya enviadas y aún pendientes."""
    try:
        datos = json.loads(Path(archivo).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    ahora = fecha_utc(ahora)
    if ahora is None:
        return {}
    limite = ahora + timedelta(hours=max(1, int(horizonte_horas)))
    fixtures = {}
    predicciones = datos.get("predicciones", []) if isinstance(datos, dict) else []
    for item in predicciones if isinstance(predicciones, list) else []:
        if not isinstance(item, dict) or str(item.get("estado", "")).upper() != "PENDIENTE":
            continue
        casa = str(item.get("cuota_casa") or item.get("combo_casa") or "").strip()
        bookmaker_id = str(item.get("cuota_bookmaker_id") or "")
        if casa.casefold() != NOMBRE_CASA.casefold() or bookmaker_id != BOOKMAKER_ID_1XBET:
            continue
        fecha = fecha_utc(item.get("fecha"))
        fixture_id = item.get("fixture_id")
        mercado = str(item.get("mercado") or "").strip()
        if fecha is None or not (ahora < fecha <= limite) or fixture_id is None or not mercado_cotizable(mercado):
            continue
        clave = str(fixture_id)
        meta = fixtures.setdefault(clave, {
            "fixture_id": fixture_id,
            "fecha": item.get("fecha"),
            "local": item.get("local"),
            "visitante": item.get("visitante"),
            "liga": item.get("liga"),
            "pais_liga": item.get("pais_liga") or item.get("pais"),
            "liga_id": item.get("liga_id"),
            "mercados_solicitados": [],
            "prioridad_probabilidad": 0.0,
            "prioridad_cuota_justa": 0.0,
            "oportunidades_prioritarias": [],
            "prioridad_seguimiento": True,
            "selecciones_telegram_pendientes": 0,
        })
        if mercado not in meta["mercados_solicitados"]:
            meta["mercados_solicitados"].append(mercado)
        try:
            probabilidad = float(item.get("probabilidad") or 0.0)
        except (TypeError, ValueError, OverflowError):
            probabilidad = 0.0
        meta["prioridad_probabilidad"] = max(meta["prioridad_probabilidad"], probabilidad)
        meta["oportunidades_prioritarias"].append({
            "mercado": mercado,
            "probabilidad": probabilidad,
            "cuota_justa": 0.0,
            "fecha": item.get("fecha"),
            "origen": "seguimiento_telegram",
        })
        meta["selecciones_telegram_pendientes"] += 1
    return fixtures


def integrar_fixtures_seguimiento(fixtures, seguimiento):
    """Añade mercados pendientes de Telegram sin duplicar partidos ni mercados."""
    resultado = dict(fixtures or {})
    for fixture_id, meta in (seguimiento or {}).items():
        existente = dict(resultado.get(str(fixture_id), {}))
        combinado = dict(existente)
        combinado.update(meta)
        mercados = list(existente.get("mercados_solicitados", []))
        for mercado in meta.get("mercados_solicitados", []):
            if mercado not in mercados:
                mercados.append(mercado)
        combinado["mercados_solicitados"] = mercados
        oportunidades = list(existente.get("oportunidades_prioritarias", []))
        oportunidades.extend(meta.get("oportunidades_prioritarias", []))
        combinado["oportunidades_prioritarias"] = oportunidades
        combinado["prioridad_seguimiento"] = True
        combinado["selecciones_telegram_pendientes"] = meta.get("selecciones_telegram_pendientes", 0)
        resultado[str(fixture_id)] = combinado
    return resultado


MAX_EDAD_SIN_CUOTA_MINUTOS = 15


def fixture_necesita_actualizacion(
    meta, anterior, ahora, max_edad_minutos=15,
    max_edad_sin_cuota_minutos=MAX_EDAD_SIN_CUOTA_MINUTOS,
):
    """Refresca precios vencidos y aplica enfriamiento a mercados sin cobertura.

    Una cuota confirmada se vuelve a consultar al superar su vigencia. Si
    1xBet no ofreció un mercado, se espera el cooldown antes de repetir la
    consulta; así los fixtures sin cobertura no consumen API en cada ciclo.
    """
    mercados = meta.get("mercados_solicitados") or []
    if not mercados:
        return False
    cuotas = anterior.get("cuotas", {}) if isinstance(anterior, dict) else {}
    hay_mercado_sin_cuota = False
    for mercado in mercados:
        dato = cuotas.get(mercado) if isinstance(cuotas, dict) else None
        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            hay_mercado_sin_cuota = True
            continue
        captura = fecha_utc(dato.get("confirmada_en") or dato.get("actualizada_en"))
        if captura is None:
            return True
        edad = (fecha_utc(ahora) - captura).total_seconds() / 60
        if edad < -2 or edad >= float(max_edad_minutos):
            return True

    if not hay_mercado_sin_cuota:
        return False

    ultima_consulta = fecha_utc(anterior.get("ultima_consulta_en")) if isinstance(anterior, dict) else None
    if ultima_consulta is None:
        return True
    edad_consulta = (fecha_utc(ahora) - ultima_consulta).total_seconds() / 60
    if edad_consulta < -2:
        return True
    return edad_consulta >= float(max_edad_sin_cuota_minutos)


def antiguedad_snapshot_minima(meta, anterior):
    """Rota también fixtures sin 1xBet usando la hora de su última consulta.

    Evita que los partidos donde 1xBet no ofrece cuotas ocupen siempre el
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
    """Cuenta partidos de esa competición con al menos una cuota 1xBet confirmada."""
    clave = clave_liga(meta)
    if not clave:
        return 0
    exitos = 0
    for previo in (anteriores or {}).values():
        if not isinstance(previo, dict) or clave_liga(previo) != clave:
            continue
        cuotas = previo.get("cuotas", {})
        if any(
            isinstance(dato, dict)
            and dato.get("estado") in {"confirmada", "caducada", "sin_reconfirmar"}
            and (
                (
                    str(dato.get("bookmaker_id") or "") == BOOKMAKER_ID_1XBET
                    and str(dato.get("casa") or NOMBRE_CASA).strip().casefold() == NOMBRE_CASA.casefold()
                )
                or (
                    not dato.get("bookmaker_id")
                    and str(dato.get("casa") or "").strip().casefold() == NOMBRE_CASA.casefold()
                )
            )
            for dato in (cuotas.values() if isinstance(cuotas, dict) else [])
        ):
            exitos += 1
    return exitos


def seleccionar_lote_cuotas(fixtures, anteriores, ahora, limite=20, max_edad_minutos=15):
    """Prioriza ligas con historial real 1xBet y rota por snapshots más antiguos."""
    pendientes = []
    for fixture_id, meta in fixtures.items():
        anterior = anteriores.get(str(fixture_id), {})
        if fixture_necesita_actualizacion(meta, anterior, ahora, max_edad_minutos):
            fecha_partido = fecha_utc(meta.get("fecha")) or datetime.max.replace(tzinfo=timezone.utc)
            snapshot = antiguedad_snapshot_minima(meta, anterior)
            prioridad_liga = puntuacion_historica_liga(meta, anteriores)
            pais = str(meta.get("pais_liga") or "").strip().casefold()
            prioridad_colombia = 0 if pais in {"colombia", "colombia (co)" } else 1
            prioridad_probabilidad = float(meta.get("prioridad_probabilidad", 0.0) or 0.0)
            prioridad_cuota_justa = float(meta.get("prioridad_cuota_justa", 0.0) or 0.0)
            prioridad_cuota_compatible = 0 if prioridad_cuota_justa >= 1.50 else 1
            # Seguimiento de selecciones ya enviadas y Colombia conservan prioridad;
            # dentro de cada grupo se favorece cuota justa compatible con el piso.
            prioridad_seguimiento = 0 if meta.get("prioridad_seguimiento") else 1
            pendientes.append((prioridad_seguimiento, prioridad_colombia, prioridad_cuota_compatible, -prioridad_cuota_justa, -prioridad_liga, -prioridad_probabilidad, snapshot, fecha_partido, str(fixture_id), meta))
    pendientes.sort(key=lambda fila: fila[:8])
    maximo = max(1, min(MAX_OPORTUNIDADES_PRIORITARIAS, int(limite)))

    # Reparte el lote entre tres familias de mercados ya validados:
    # goles, córners y faltas. Las faltas dejan de competir dentro del grupo
    # de goles; no se amplía el límite de consultas ni se alteran los filtros.
    grupos = {}
    for fila in pendientes:
        meta = fila[9]
        mercados = [str(x).casefold() for x in meta.get("mercados_solicitados", [])]
        if any("faltas" in x for x in mercados):
            categoria = "faltas"
        elif any("córners" in x or "corners" in x for x in mercados):
            categoria = "corners"
        else:
            categoria = "goles"
        grupos.setdefault(categoria, []).append(fila)

    seleccion = []
    usados = {categoria: 0 for categoria in grupos}
    while len(seleccion) < maximo and any(grupos.values()):
        disponibles = [
            (usados[categoria], grupo[0][:8], categoria)
            for categoria, grupo in grupos.items() if grupo
        ]
        _, _, elegida = min(disponibles, key=lambda x: (x[0], x[1]))
        seleccion.append(grupos[elegida].pop(0))
        usados[elegida] += 1

    return {fila[8]: fila[9] for fila in seleccion}


def actualizar_estado_cobertura(anterior, diagnosticos):
    """Distingue 1xBet visible de cuotas nuevas y exige dos ejecuciones para recuperación."""
    previo = anterior.get("cobertura_1xbet", {}) if isinstance(anterior, dict) else {}
    previo = previo if isinstance(previo, dict) else {}
    muestreados = len(diagnosticos or [])
    con_1xbet = sum(1 for item in (diagnosticos or []) if item.get("1xbet_en_respuesta"))
    if not muestreados:
        return dict(previo)
    consecutivas = int(previo.get("ejecuciones_con_1xbet_consecutivas", 0) or 0)
    sin_cobertura = int(previo.get("ejecuciones_sin_1xbet_consecutivas", 0) or 0)
    consecutivas = consecutivas + 1 if con_1xbet else 0
    sin_cobertura = sin_cobertura + 1 if not con_1xbet else 0
    if consecutivas >= 2:
        estado = "recuperada_confirmada"
    elif con_1xbet:
        estado = "1xbet_detectado_pendiente_segunda_confirmacion"
    else:
        estado = "sin_cobertura_1xbet_en_muestra"
    return {
        "actualizado_en": datetime.now(timezone.utc).isoformat(),
        "partidos_muestreados": muestreados,
        "partidos_con_1xbet": con_1xbet,
        "ejecuciones_con_1xbet_consecutivas": consecutivas,
        "ejecuciones_sin_1xbet_consecutivas": sin_cobertura,
        "estado": estado,
        "cuotas_nuevas_1xbet_en_ejecucion": sum(
            len(item.get("mercados_1xbet_mapeados", [])) for item in (diagnosticos or [])
        ),
    }




def respuesta_contiene_1xbet(response, bookmaker_id):
    """Comprueba 1xBet por ID o nombre en la respuesta de /odds."""
    for event in response if isinstance(response, list) else []:
        for bookmaker in event.get("bookmakers", []) if isinstance(event, dict) else []:
            nombre = str(bookmaker.get("name") or "").strip()
            if str(bookmaker.get("id")) == str(bookmaker_id) or nombre.casefold() == NOMBRE_CASA.casefold():
                return True
    return False


def consultar_odds_con_fallback_1xbet(fixture_id, bookmaker_id, key):
    """Consulta el tablero completo y, si falta 1xBet, prueba el filtro oficial bookmaker=ID."""
    response, restantes = consultar("/odds", {"fixture": fixture_id}, key)
    diagnostico = {
        "consulta_multi_casa": True,
        "1xbet_en_respuesta_multi": respuesta_contiene_1xbet(response, bookmaker_id),
        "consulta_dirigida_1xbet": False,
        "1xbet_en_respuesta_dirigida": False,
        "error_consulta_dirigida": None,
    }
    if diagnostico["1xbet_en_respuesta_multi"]:
        return response, restantes, diagnostico

    diagnostico["consulta_dirigida_1xbet"] = True
    try:
        dirigida, restantes_dirigida = consultar(
            "/odds", {"fixture": fixture_id, "bookmaker": bookmaker_id}, key
        )
        diagnostico["1xbet_en_respuesta_dirigida"] = respuesta_contiene_1xbet(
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
    """Describe por separado cuotas 1xBet y precios de referencia."""
    if rate_limited:
        return "limite_api_429_cuotas_conservadas"
    if confirmadas:
        return "cuotas_1xbet_y_referencias_actualizadas" if referencias else "cuotas_1xbet_actualizadas"
    if referencias:
        return "solo_referencias_actualizadas_sin_1xbet"
    return "sin_cuotas_1xbet_nuevas_memoria_conservada"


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
    nebula_oportunidades = cargar_oportunidades_nebula(ahora, horizonte_horas=72)
    oportunidades_cuotas.extend(nebula_oportunidades)
    print("Oportunidades NÉBULA añadidas a respaldo 1xBet solo para investigación:", len(nebula_oportunidades))
    fixtures = construir_fixtures_candidatos(
        oportunidades_cuotas,
        ahora,
        horizonte_horas=72,
        probabilidad_minima=65.0,
        anteriores=partidos_anteriores,
    )
    seguimiento_telegram = construir_fixtures_seguimiento_telegram(
        ENTRADA_TELEGRAM, ahora, horizonte_horas=72
    )
    fixtures = integrar_fixtures_seguimiento(fixtures, seguimiento_telegram)
    if seguimiento_telegram:
        print(
            "Seguimiento prioritario de Telegram:",
            len(seguimiento_telegram),
            "partidos |",
            sum(x.get("selecciones_telegram_pendientes", 0) for x in seguimiento_telegram.values()),
            "selecciones pendientes",
        )

    resultado = dict(anterior)
    resultado.update({
        "fuente": "API-Football", "casa": NOMBRE_CASA,
        "actualizado_en": sello, "ultima_ejecucion_en": sello,
        "estado": "sin_oportunidades_futuras", "total_partidos_consultados": 0,
        "total_partidos_con_cuotas": sum(1 for p in partidos_anteriores.values() if isinstance(p, dict) and p.get("cuotas")),
        "partidos": dict(partidos_anteriores),
        "nota": "1xBet y otras casas se consultan en la misma respuesta. Las referencias sirven para comparar precios; no confirman un error ni garantizan disponibilidad.",
    })
    resultado["total_partidos_candidatos"] = len(fixtures)
    resultado["total_oportunidades_prioritarias"] = sum(len(p.get("oportunidades_prioritarias", [])) for p in fixtures.values())
    resultado["limite_oportunidades_prioritarias"] = MAX_OPORTUNIDADES_PRIORITARIAS
    resultado["total_partidos_pendientes"] = len(fixtures)
    resultado["limite_por_ejecucion"] = 0
    if not fixtures:
        resultado["estado"] = "sin_oportunidades_futuras_cuotas_conservadas"
        guardar_referencias({"partidos": referencias_partidos})
        guardar(resultado)
        print("No hay oportunidades futuras validadas y cotizables. Se conservaron cuotas y referencias.")
        return

    try:
        max_lote = max(1, min(MAX_OPORTUNIDADES_PRIORITARIAS, int(os.getenv("VORTEX_CUOTAS_MAX_FIXTURAS_POR_EJECUCION", "12"))))
    except (TypeError, ValueError):
        max_lote = MAX_OPORTUNIDADES_PRIORITARIAS
    # El lote respeta siempre el límite configurado; la falta de cobertura no lo eleva.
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
        guardar(resultado)
        print("Todas las cuotas solicitadas tienen snapshots recientes; no se consume API-Football.")
        return
    fixtures = lote
    print(
        "Fixtures prioritarios:", len(candidatos),
        "| oportunidades visibles prioritarias:", resultado["total_oportunidades_prioritarias"],
        "| partidos consultados en este lote:", len(fixtures),
    )
    for fid, meta in fixtures.items():
        mercados_txt = []
        for mercado in meta.get("mercados_solicitados", []):
            prob = next((o["probabilidad"] for o in meta["oportunidades_prioritarias"] if o["mercado"] == mercado), 0)
            mercados_txt.append(f"{mercado} ({prob:.1f}%)")
        print(f"Mercados prioritarios exactos {meta.get('local')} vs {meta.get('visitante')} [{fid}]: {', '.join(mercados_txt)}")

    # No confiar indefinidamente en el ID guardado: la API puede cambiar
    # el catálogo o el identificador del bookmaker. Redescubrir 1xBet en
    # cada ejecución permite recuperar automáticamente un ID actualizado.
    try:
        bookmaker_id, bookmaker_name, restantes = descubrir_1xbet(key)
    except Exception as exc:
        resultado["estado"] = "1xbet_no_verificado_cuotas_conservadas"
        resultado["detalle_error"] = str(exc)
        guardar(resultado)
        print("RADAR 1xBet: no se pudo verificar la casa en el catálogo; cuotas anteriores conservadas:", str(exc))
        return

    resultado["bookmaker_id"] = bookmaker_id
    resultado["casa_confirmada_por_api"] = bookmaker_name
    errores = confirmados = referencias_nuevas = consultados = 0
    rate_limited = False
    detalle_rate_limit = None

    for fid, meta in fixtures.items():
        consultados += 1
        print(f"Consultando cuotas multi-casa: {meta['local']} vs {meta['visitante']} ({fid})")
        previo = partidos_anteriores.get(fid, {})
        if not isinstance(previo, dict):
            previo = {}
        try:
            # Primero recupera todas las casas. Si 1xBet no aparece, consulta
            # explícitamente bookmaker={bookmaker_id} (ID verificado por el catálogo API) para distinguir
            # ausencia de cobertura de un problema del filtro multi-casa.
            response, restantes, diagnostico_consulta = consultar_odds_con_fallback_1xbet(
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
                "mercados_verificados_en": datetime.now(timezone.utc).isoformat(),
                "estado_mercados": {m: "consulta_fallida_sin_confirmacion" for m in meta.get("mercados_solicitados", [])},
                "mercados_sin_cuota_real": list(meta.get("mercados_solicitados", [])),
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

        nuevas_1xbet = {}
        referencias = {}
        nombres_referencia = set()
        mercados_solicitados = set(meta.get("mercados_solicitados") or [])

        # Diagnóstico explícito de cobertura: distingue si 1xBet no aparece
        # en la respuesta de API-Football o si aparece con mercados no mapeados.
        casas_respuesta = {}
        mercados_1xbet_fuente = set()
        lineas_estadisticas_1xbet = extraer_lineas_diagnostico_1xbet(
            response, bookmaker_id
        )
        for event in response:
            for bookmaker in event.get("bookmakers", []):
                bid = bookmaker.get("id")
                bname = str(bookmaker.get("name") or "").strip()
                if bname:
                    casas_respuesta[str(bid)] = bname
                if str(bid) == str(bookmaker_id) or bname.casefold() == NOMBRE_CASA.casefold():
                    for bet in bookmaker.get("bets", []):
                        mercados_1xbet_fuente.add(str(bet.get("name") or "").strip())

        for event in response:
            for bookmaker in event.get("bookmakers", []):
                bid = bookmaker.get("id")
                bname = str(bookmaker.get("name") or "").strip()
                if not bname:
                    continue
                es_1xbet = str(bid) == str(bookmaker_id) or bname.casefold() == NOMBRE_CASA.casefold()
                for bet in bookmaker.get("bets", []):
                    for selection in bet.get("values", []):
                        odd = numero_cuota(selection.get("odd"))
                        if odd is None:
                            continue
                        market = mapear_mercado(bet.get("name"), selection.get("value"))
                        if not market or market not in mercados_solicitados:
                            continue
                        if es_1xbet:
                            nuevas_1xbet[market] = {
                                "cuota": odd, "elegible_cuota_minima": odd >= 1.50, "mercado_fuente": bet.get("name"),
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

        fusionadas = dict(previo.get("cuotas", {}))
        fusionadas.update(nuevas_1xbet)
        fusionadas = marcar_cuotas_no_reconfirmadas(
            fusionadas,
            meta.get("mercados_solicitados", []),
            set(nuevas_1xbet),
            capturado_en,
            "1xBet no devolvió este mercado en la consulta más reciente; la cuota anterior queda como histórico.",
        )
        if nuevas_1xbet:
            confirmados += len(nuevas_1xbet)
        referencias_nuevas += sum(len(v) for v in referencias.values())
        estado_partido = "cuotas_confirmadas" if nuevas_1xbet else (
            "cuotas_guardadas_sin_reconfirmar" if fusionadas else "sin_cuotas_para_mercados_mapeados"
        )
        mercados_sin_cuota_real = sorted(mercados_solicitados - set(nuevas_1xbet))
        estado_mercados = {
            mercado: ("cuota_real_confirmada" if mercado in nuevas_1xbet else "sin_cuota_real_en_ultima_consulta")
            for mercado in sorted(mercados_solicitados)
        }
        resultado["partidos"][fid] = {
            **previo, **meta, "estado": estado_partido, "ultima_consulta_en": capturado_en,
            "cuotas": fusionadas,
            "mercados_verificados_en": capturado_en,
            "estado_mercados": estado_mercados,
            "mercados_sin_cuota_real": mercados_sin_cuota_real,
        }
        if mercados_sin_cuota_real:
            print("SIN CUOTA REAL 1xBet:", ", ".join(mercados_sin_cuota_real))
        referencias_partidos[fid] = referencias
        diagnostico_partido = {
            "fixture_id": str(fid),
            "partido": f"{meta.get('local')} vs {meta.get('visitante')}",
            "consulta": diagnostico_consulta,
            "casas_dev_alta_api": casas_respuesta,
            "1xbet_en_respuesta": any(
                str(bid) == str(bookmaker_id) or nombre.casefold() == NOMBRE_CASA.casefold()
                for bid, nombre in casas_respuesta.items()
            ),
            "mercados_1xbet_fuente": sorted(x for x in mercados_1xbet_fuente if x),
            "mercados_solicitados": sorted(mercados_solicitados),
            "mercados_1xbet_mapeados": sorted(nuevas_1xbet),
        }
        resultado.setdefault("diagnostico_disponibilidad_1xbet", {})
        resultado["diagnostico_disponibilidad_1xbet"].setdefault("partidos", []).append(diagnostico_partido)

        print("Cuotas 1xBet nuevas:", len(nuevas_1xbet),
              "| referencias de otras casas:", sum(len(v) for v in referencias.values()))
        print("Casas devueltas por API:", ", ".join(
            f"{nombre} (ID {bid})" for bid, nombre in sorted(casas_respuesta.items())
        ) or "ninguna")
        print("1xBet en respuesta:", diagnostico_partido["1xbet_en_respuesta"],
              "| consulta dirigida:", diagnostico_consulta["consulta_dirigida_1xbet"],
              "| 1xBet en consulta dirigida:", diagnostico_consulta["1xbet_en_respuesta_dirigida"],
              "| mercados 1xBet:", len(mercados_1xbet_fuente),
              "| mercados mapeados:", len(nuevas_1xbet))
        if lineas_estadisticas_1xbet:
            print("Líneas estadísticas 1xBet (solo diagnóstico):",
                  json.dumps(lineas_estadisticas_1xbet, ensure_ascii=False))

    diagnostico = resultado.get("diagnostico_disponibilidad_1xbet", {})
    diagnostico["capturado_en"] = sello
    diagnostico["bookmaker_id_verificado"] = bookmaker_id
    diagnostico["partidos_muestreados"] = len(diagnostico.get("partidos", []))
    diagnostico["partidos_con_1xbet"] = sum(
        1 for item in diagnostico.get("partidos", []) if item.get("1xbet_en_respuesta")
    )
    resultado["diagnostico_disponibilidad_1xbet"] = diagnostico
    resultado["cobertura_1xbet"] = actualizar_estado_cobertura(
        anterior, diagnostico.get("partidos", [])
    )

    guardar_referencias({"partidos": referencias_partidos})
    resultado["total_partidos_consultados"] = consultados
    resultado["total_partidos_pendientes"] = max(0, len(candidatos) - consultados)
    resultado["total_partidos_con_cuotas"] = sum(
        1 for p in resultado["partidos"].values() if isinstance(p, dict) and p.get("cuotas")
    )
    resultado["total_cuotas_confirmadas_en_ejecucion"] = confirmados
    resultado["ultima_consulta_1xbet_en"] = sello
    if confirmados:
        resultado["ultima_confirmacion_1xbet_en"] = sello
    resultado["total_precios_referencia_en_ejecucion"] = referencias_nuevas
    resultado["solicitudes_restantes"] = restantes
    if rate_limited:
        resultado["estado"] = "limite_api_429_cuotas_conservadas"
        resultado["detalle_error"] = detalle_rate_limit
    elif confirmados:
        resultado["estado"] = (
            "cuotas_1xbet_y_referencias_actualizadas" if referencias_nuevas
            else "cuotas_1xbet_actualizadas"
        )
        resultado.pop("detalle_error", None)
    elif referencias_nuevas:
        resultado["estado"] = "solo_referencias_actualizadas_sin_1xbet"
        resultado.pop("detalle_error", None)
    else:
        resultado["estado"] = "sin_cuotas_1xbet_nuevas_memoria_conservada"
        resultado.pop("detalle_error", None)
    if errores:
        resultado["errores_consulta"] = errores
    else:
        resultado.pop("errores_consulta", None)
    guardar(resultado)
    print("==============================================")
    print("VORTEX AI - RADAR DE CUOTAS 1xBet")
    print("Bookmaker verificado:", bookmaker_name, "| ID:", bookmaker_id)
    print("Partidos consultados:", len(fixtures))
    print("Cuotas 1xBet nuevas:", confirmados)
    print("Precios de referencia de otras casas:", referencias_nuevas)
    print("Solicitudes restantes:", restantes)
    print("==============================================")


if __name__ == "__main__":
    main()
