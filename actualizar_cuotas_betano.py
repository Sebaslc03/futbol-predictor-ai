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
ENTRADA = Path("datos/partidos.json")
SALIDA = Path("datos/cuotas_betano.json")
SALIDA_REFERENCIAS = Path("datos/referencias_cuotas.json")
F_LIGAS_PRIORITARIAS = Path("datos/ligas_prioritarias.json")


def consultar(endpoint, params, key, diagnostico=None):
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
    if isinstance(diagnostico, dict):
        diagnostico.update({
            "endpoint": endpoint,
            "parametros": {k: v for k, v in params.items() if k != "api_key"},
            "resultados_api": payload.get("results"),
            "paginacion": payload.get("paging"),
            "elementos_respuesta": len(payload.get("response", [])),
        })
    return payload.get("response", []), remaining


def resumir_bookmakers(response):
    """Devuelve únicamente IDs/nombres de casas recibidas; nunca precios ni credenciales."""
    encontrados = {}
    for event in response if isinstance(response, list) else []:
        if not isinstance(event, dict):
            continue
        for bookmaker in event.get("bookmakers", []):
            if not isinstance(bookmaker, dict):
                continue
            bid = bookmaker.get("id")
            name = str(bookmaker.get("name") or "").strip()
            if name:
                encontrados[str(bid or "sin_id")] = name
    return [{"id": bid, "nombre": name} for bid, name in sorted(encontrados.items())]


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


def respuesta_contiene_betano(response, bookmaker_id):
    """Comprueba si la página de cuotas multi-casa incluye el bookmaker Betano."""
    for event in response if isinstance(response, list) else []:
        if not isinstance(event, dict):
            continue
        for bookmaker in event.get("bookmakers", []):
            if not isinstance(bookmaker, dict):
                continue
            bid = bookmaker.get("id")
            name = str(bookmaker.get("name") or "").strip()
            if str(bid) == str(bookmaker_id) or name.casefold() == NOMBRE_CASA.casefold():
                return True
    return False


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

MAX_EDAD_CUOTA_MINUTOS = 90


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


def cargar_referencias(max_edad_minutos=15):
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


def guardar_referencias(datos, max_edad_minutos=15):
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
    )
    return any(re.fullmatch(patron, nombre, flags=re.IGNORECASE) for patron in patrones)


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
        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            continue
        actualizado = dict(dato)
        actualizado["estado"] = "sin_reconfirmar"
        actualizado["ultima_consulta_en"] = sello
        actualizado["motivo_estado"] = motivo
        salida[mercado] = actualizado
    return salida



def mercados_base_cerebro():
    """Mercados que el Cerebro puede modelar sin leer oportunidades de VORTEX."""
    mercados = set()
    for linea in (1.5, 2.5, 3.5):
        for lado in ("Más", "Menos"):
            mercados.add(f"{lado} de {linea:g} goles")
    for linea in (7.5, 8.5, 9.5, 10.5, 11.5):
        for lado in ("Más", "Menos"):
            mercados.add(f"{lado} de {linea:g} córners")
    for equipo in ("local", "visitante"):
        for linea in (3.5, 4.5, 5.5, 6.5, 7.5):
            for lado in ("Más", "Menos"):
                mercados.add(f"{lado} de {linea:g} córners del {equipo}")
    for linea in (19.5, 20.5, 21.5, 22.5, 23.5, 24.5, 25.5, 26.5, 27.5, 28.5, 29.5):
        for lado in ("Más", "Menos"):
            mercados.add(f"{lado} de {linea:g} tiros totales")
    for linea in (5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5):
        for lado in ("Más", "Menos"):
            mercados.add(f"{lado} de {linea:g} disparos a puerta")
    return sorted(mercados)


def construir_fixtures_candidatos(partidos, ahora, horizonte_horas=168, league_ids=None):
    """Construye el universo de cuotas desde fixtures, nunca desde predicciones de VORTEX."""
    ahora = fecha_utc(ahora)
    if ahora is None or not isinstance(partidos, list):
        return {}
    limite = ahora + timedelta(hours=max(1, int(horizonte_horas)))
    mercados = mercados_base_cerebro()
    prioridades = {str(x): indice for indice, x in enumerate(league_ids or [])}
    if not prioridades:
        raise ValueError("Se requiere una lista no vacía de ligas prioritarias para consultar cuotas.")
    fixtures = {}
    for item in partidos:
        if not isinstance(item, dict):
            continue
        fixture = item.get("fixture") or {}
        estado = str((fixture.get("status") or {}).get("short") or "").upper()
        fecha_partido = fecha_utc(fixture.get("date"))
        fixture_id = fixture.get("id")
        if (
            fixture_id is None or fecha_partido is None
            or not (ahora < fecha_partido <= limite)
            or estado not in {"NS", "TBD", ""}
        ):
            continue
        teams = item.get("teams") or {}
        home, away = teams.get("home") or {}, teams.get("away") or {}
        if not home.get("id") or not away.get("id"):
            continue
        league = item.get("league") or {}
        if str(league.get("id") or "") not in prioridades:
            continue
        clave = str(fixture_id)
        fixtures[clave] = {
            "fixture_id": fixture_id,
            "prioridad_liga": prioridades[str(league.get("id") or "")],
            "fecha": fixture.get("date"),
            "local": home.get("name") or "",
            "visitante": away.get("name") or "",
            "liga": league.get("name") or "",
            "mercados_solicitados": mercados,
        }
    return fixtures


def fixture_necesita_actualizacion(meta, anterior, ahora, max_edad_minutos=15):
    """Actualiza si falta al menos una cuota solicitada o su captura ya está vieja."""
    mercados = meta.get("mercados_solicitados") or []
    if not mercados:
        return False
    cuotas = anterior.get("cuotas", {}) if isinstance(anterior, dict) else {}
    necesita = False
    for mercado in mercados:
        dato = cuotas.get(mercado) if isinstance(cuotas, dict) else None
        if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
            necesita = True
            break
        captura = fecha_utc(dato.get("confirmada_en") or dato.get("actualizada_en"))
        if captura is None:
            necesita = True
            break
        edad = (fecha_utc(ahora) - captura).total_seconds() / 60
        if edad < -2 or edad >= float(max_edad_minutos):
            necesita = True
            break
    if not necesita:
        return False
    # Si la última consulta no encontró Betano, esperar el intervalo de rotación
    # antes de volver a consumir API para ese mismo fixture.
    ultima = fecha_utc(anterior.get("ultima_consulta_en")) if isinstance(anterior, dict) else None
    if ultima is not None:
        edad_consulta = (fecha_utc(ahora) - ultima).total_seconds() / 60
        if -2 <= edad_consulta < float(max_edad_minutos):
            return False
    return True


def antiguedad_snapshot_minima(meta, anterior):
    """Clave de rotación: primero fixtures nunca consultados y luego snapshots más antiguos."""
    mercados = meta.get("mercados_solicitados") or []
    cuotas = anterior.get("cuotas", {}) if isinstance(anterior, dict) else {}
    capturas = []
    for mercado in mercados:
        dato = cuotas.get(mercado) if isinstance(cuotas, dict) else None
        captura = fecha_utc(dato.get("confirmada_en") or dato.get("actualizada_en")) if isinstance(dato, dict) else None
        if captura is None or dato.get("estado") != "confirmada":
            return datetime.min.replace(tzinfo=timezone.utc)
        capturas.append(captura)
    return min(capturas) if capturas else datetime.min.replace(tzinfo=timezone.utc)


def seleccionar_lote_cuotas(fixtures, anteriores, ahora, limite=20, max_edad_minutos=15):
    """Selecciona un lote acotado y rota por snapshots más antiguos."""
    pendientes = []
    for fixture_id, meta in fixtures.items():
        anterior = anteriores.get(str(fixture_id), {})
        if fixture_necesita_actualizacion(meta, anterior, ahora, max_edad_minutos):
            fecha_partido = fecha_utc(meta.get("fecha")) or datetime.max.replace(tzinfo=timezone.utc)
            snapshot = antiguedad_snapshot_minima(meta, anterior)
            pendientes.append((snapshot, int(meta.get("prioridad_liga", 9999)), fecha_partido, str(fixture_id), meta))
    pendientes.sort(key=lambda fila: (fila[0], fila[1], fila[2], fila[3]))
    maximo = max(1, int(limite))
    return {fila[3]: fila[4] for fila in pendientes[:maximo]}



def main():
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not key:
        sys.exit("ERROR: Falta el secreto API_FOOTBALL_KEY.")
    if not ENTRADA.exists():
        sys.exit("ERROR: No existe datos/partidos.json.")
    try:
        datos_partidos = json.loads(ENTRADA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit("ERROR leyendo partidos: " + str(exc))
    if not isinstance(datos_partidos, dict) or not isinstance(datos_partidos.get("partidos"), list):
        sys.exit("ERROR: datos/partidos.json no contiene una lista válida de partidos.")

    try:
        config_ligas = json.loads(F_LIGAS_PRIORITARIAS.read_text(encoding="utf-8"))
        league_ids = config_ligas.get("league_ids", [])
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit("ERROR leyendo ligas prioritarias: " + str(exc))
    if not isinstance(league_ids, list) or not league_ids:
        sys.exit("ERROR: la lista de ligas prioritarias está vacía; no se consultarán cuotas indiscriminadamente.")

    anterior = cargar_anterior()
    partidos_anteriores = limpiar_partidos_anteriores(anterior.get("partidos", {}))
    referencias_partidos = cargar_referencias().get("partidos", {})
    ahora = datetime.now(timezone.utc)
    sello = ahora.isoformat()
    fixtures = construir_fixtures_candidatos(
        datos_partidos.get("partidos", []),
        ahora,
        horizonte_horas=168,
        league_ids=league_ids,
    )

    resultado = dict(anterior)
    resultado.update({
        "fuente": "API-Football", "casa": NOMBRE_CASA,
        "actualizado_en": sello, "ultima_ejecucion_en": sello,
        "estado": "sin_fixtures_futuros", "total_partidos_consultados": 0,
        "total_partidos_con_cuotas": sum(1 for p in partidos_anteriores.values() if isinstance(p, dict) and p.get("cuotas")),
        "partidos": dict(partidos_anteriores),
        "nota": "El universo de fixtures y mercados se construye desde partidos.json para mantener independiente al Cerebro. Betano y otras casas se consultan en la misma respuesta; las referencias no confirman disponibilidad.",
    })
    resultado["total_partidos_candidatos"] = len(fixtures)
    resultado["total_partidos_pendientes"] = len(fixtures)
    resultado["limite_por_ejecucion"] = 0
    if not fixtures:
        resultado["estado"] = "sin_oportunidades_futuras_cuotas_conservadas"
        guardar_referencias({"partidos": referencias_partidos})
        guardar(resultado)
        print("No hay fixtures futuros en el horizonte. Se conservaron cuotas y referencias.")
        return

    try:
        max_lote = max(1, min(50, int(os.getenv("VORTEX_CUOTAS_MAX_FIXTURAS_POR_EJECUCION", "20"))))
    except (TypeError, ValueError):
        max_lote = 20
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
        "Candidatos validados:", len(candidatos),
        "| lote de esta ejecución:", len(fixtures),
        "| pendientes para rotación:", len(candidatos) - len(fixtures),
    )

    bookmaker_id = anterior.get("bookmaker_id")
    bookmaker_name = anterior.get("casa_confirmada_por_api")
    if bookmaker_id is None or str(bookmaker_name or "").strip().casefold() != NOMBRE_CASA.casefold():
        try:
            bookmaker_id, bookmaker_name, restantes = descubrir_betano(key)
        except Exception as exc:
            resultado["estado"] = "betano_no_verificado_cuotas_conservadas"
            resultado["detalle_error"] = str(exc)
            guardar(resultado)
            print("RADAR BETANO: consulta fallida; cuotas anteriores conservadas:", str(exc))
            return
    else:
        restantes = "No consultado (Betano verificado en caché)"

    resultado["bookmaker_id"] = bookmaker_id
    resultado["casa_confirmada_por_api"] = bookmaker_name
    errores = confirmados = referencias_nuevas = consultados = 0
    rate_limited = False
    detalle_rate_limit = None
    consultas_betano_dirigidas = 0
    errores_consulta_betano_dirigida = 0
    diagnosticos_cobertura = []

    for fid, meta in fixtures.items():
        consultados += 1
        print(f"Consultando cuotas multi-casa: {meta['local']} vs {meta['visitante']} ({fid})")
        previo = partidos_anteriores.get(fid, {})
        if not isinstance(previo, dict):
            previo = {}
        try:
            # Sin parámetro bookmaker: una llamada recupera todas las casas disponibles
            # para el partido y evita multiplicar el consumo por número de casas.
            diagnostico_multi = {}
            response, restantes = consultar("/odds", {"fixture": fid}, key, diagnostico_multi)
            casas_multi = resumir_bookmakers(response)
            diagnostico_directo = None
            # La respuesta multi-casa puede no incluir Betano para ese fixture.
            # Consultamos el ID verificado y registramos qué casas devuelve realmente
            # el filtro, para distinguir falta de cobertura de un filtro ignorado.
            if not respuesta_contiene_betano(response, bookmaker_id):
                consultas_betano_dirigidas += 1
                diagnostico_directo = {}
                try:
                    respuesta_betano, restantes_betano = consultar(
                        "/odds", {"fixture": fid, "bookmaker": bookmaker_id}, key, diagnostico_directo
                    )
                    casas_directas = resumir_bookmakers(respuesta_betano)
                    diagnostico_directo["casas_devueltas"] = casas_directas
                    diagnostico_directo["betano_id_en_respuesta"] = respuesta_contiene_betano(
                        respuesta_betano, bookmaker_id
                    )
                    if respuesta_betano:
                        response = list(response) + list(respuesta_betano)
                    restantes = restantes_betano
                except Exception as exc:
                    errores_consulta_betano_dirigida += 1
                    diagnostico_directo["error"] = str(exc)[:300]
                    print("ADVERTENCIA: consulta dirigida a Betano falló; se conservan referencias multi-casa:",
                          str(exc))
            else:
                casas_directas = []
            diagnostico_cobertura = {
                "fixture_id": str(fid),
                "partido": f"{meta.get('local', '')} vs {meta.get('visitante', '')}",
                "consulta_multi": diagnostico_multi,
                "casas_multi": casas_multi,
                "consulta_betano_dirigida": diagnostico_directo,
                "betano_en_respuesta_final": respuesta_contiene_betano(response, bookmaker_id),
            }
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
                        if not market or market not in mercados_solicitados:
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

        fusionadas = dict(previo.get("cuotas", {}))
        fusionadas.update(nuevas_betano)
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
        diagnosticos_cobertura.append(diagnostico_cobertura)
        print("Cuotas Betano nuevas:", len(nuevas_betano),
              "| referencias de otras casas:", sum(len(v) for v in referencias.values()),
              "| casas multi:", len(casas_multi),
              "| casas consulta dirigida:", len(diagnostico_directo.get("casas_devueltas", [])) if diagnostico_directo else 0,
              "| Betano en respuesta:", diagnostico_cobertura["betano_en_respuesta_final"])

    guardar_referencias({"partidos": referencias_partidos})
    resultado["total_partidos_consultados"] = consultados
    resultado["total_partidos_pendientes"] = max(0, len(candidatos) - consultados)
    resultado["total_partidos_con_cuotas"] = sum(
        1 for p in resultado["partidos"].values() if isinstance(p, dict) and p.get("cuotas")
    )
    resultado["total_cuotas_confirmadas_en_ejecucion"] = confirmados
    resultado["total_precios_referencia_en_ejecucion"] = referencias_nuevas
    resultado["consultas_betano_dirigidas_en_ejecucion"] = consultas_betano_dirigidas
    resultado["errores_consulta_betano_dirigida_en_ejecucion"] = errores_consulta_betano_dirigida
    resultado["diagnostico_cobertura_betano"] = {
        "total_fixtures_con_diagnostico": len(diagnosticos_cobertura),
        "fixtures_con_betano_en_respuesta": sum(1 for x in diagnosticos_cobertura if x.get("betano_en_respuesta_final")),
        "fixtures_sin_betano_en_respuesta": sum(1 for x in diagnosticos_cobertura if not x.get("betano_en_respuesta_final")),
        "muestras": diagnosticos_cobertura[:20],
    }
    resultado["solicitudes_restantes"] = restantes
    if rate_limited:
        resultado["estado"] = "limite_api_429_cuotas_conservadas"
        resultado["detalle_error"] = detalle_rate_limit
    else:
        resultado["estado"] = (
            "cuotas_y_referencias_actualizadas" if confirmados or referencias_nuevas
            else "sin_nuevas_cuotas_memoria_conservada"
        )
        resultado.pop("detalle_error", None)
    if errores:
        resultado["errores_consulta"] = errores
    else:
        resultado.pop("errores_consulta", None)
    guardar(resultado)
    print("==============================================")
    print("VORTEX AI - RADAR BETANO MULTI-CASA")
    print("Bookmaker verificado:", bookmaker_name, "| ID:", bookmaker_id)
    print("Partidos consultados:", len(fixtures))
    print("Cuotas Betano nuevas:", confirmados)
    print("Consultas dirigidas a Betano:", consultas_betano_dirigidas)
    print("Errores en consultas dirigidas:", errores_consulta_betano_dirigida)
    print("Precios de referencia de otras casas:", referencias_nuevas)
    print("Solicitudes restantes:", restantes)
    print("==============================================")


if __name__ == "__main__":
    main()
