#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Consulta cuotas de Betano verificando primero su identidad en API-Football.

No presupone un ID de bookmaker: busca Betano por nombre y solo usa el
identificador devuelto por la API. Si el plan no permite consultar cuotas,
lo deja registrado sin inventar precios.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://v3.football.api-sports.io"
NOMBRE_CASA = "Betano"
ENTRADA = Path("datos/predicciones.json")
SALIDA = Path("datos/cuotas_betano.json")


def consultar(endpoint, params, key):
    url = BASE + endpoint + "?" + urlencode(params)
    req = Request(url, headers={"x-apisports-key": key})
    try:
        with urlopen(req, timeout=35) as response:
            payload = json.loads(response.read().decode("utf-8"))
            remaining = response.headers.get(
                "x-ratelimit-requests-remaining", "No disponible"
            )
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {body[:500]}")
    except URLError as exc:
        raise RuntimeError(f"Error de conexión: {exc}")
    if payload.get("errors"):
        raise RuntimeError(
            "API-Football: " + json.dumps(payload["errors"], ensure_ascii=False)
        )
    return payload.get("response", []), remaining


def descubrir_betano(key):
    """Devuelve el ID solo si la API confirma el nombre de Betano."""
    bookmakers, restantes = consultar(
        "/odds/bookmakers", {"search": NOMBRE_CASA}, key
    )
    coincidencias = [
        item for item in bookmakers
        if isinstance(item, dict)
        and NOMBRE_CASA.casefold() in str(item.get("name", "")).casefold()
        and item.get("id") is not None
    ]
    if not coincidencias:
        raise RuntimeError(
            "La API no devolvió un bookmaker identificado como Betano. "
            "No se consultarán cuotas de otra casa."
        )
    exactas = [
        item for item in coincidencias
        if str(item.get("name", "")).strip().casefold() == NOMBRE_CASA.casefold()
    ]
    elegido = exactas[0] if exactas else coincidencias[0]
    return elegido["id"], elegido.get("name", NOMBRE_CASA), restantes


def numero_cuota(value):
    try:
        odd = float(value)
        return round(odd, 3) if 1 < odd < 10000 else None
    except (TypeError, ValueError):
        return None


def mapear_mercado(nombre, valor):
    n = str(nombre or "").strip().lower()
    v = str(valor or "").strip()
    vl = v.lower()

    if n in {"match winner", "fulltime result", "1x2"}:
        return {
            "home": "Victoria local",
            "draw": "Empate",
            "away": "Victoria visitante",
        }.get(vl)
    if n == "double chance":
        return {
            "home/draw": "Doble oportunidad 1X",
            "draw/home": "Doble oportunidad 1X",
            "draw/away": "Doble oportunidad X2",
            "away/draw": "Doble oportunidad X2",
            "home/away": "Doble oportunidad 12",
            "away/home": "Doble oportunidad 12",
        }.get(vl)
    if n in {"goals over/under", "over/under", "total goals"}:
        match = re.search(r"(over|under)\s*(\d+(?:\.\d+)?)", vl)
        if match:
            lado = "Más" if match.group(1) == "over" else "Menos"
            return f"{lado} de {match.group(2)} goles"
    if n in {"both teams score", "both teams to score"}:
        return {"yes": "Ambos marcan: Sí", "no": "Ambos marcan: No"}.get(vl)
    if "corner" in n and not any(
        x in n for x in ("1st half", "first half", "half time", "1st period")
    ):
        match = re.search(r"(over|under)\s*(\d+(?:\.\d+)?)", vl)
        if match:
            lado = "Más" if match.group(1) == "over" else "Menos"
            return f"{lado} de {match.group(2)} córners"
    return None


def guardar(resultado):
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporal.replace(SALIDA)


def cargar_anterior():
    """Carga el último estado publicado sin perder cuotas históricas."""
    if not SALIDA.exists():
        return {}
    try:
        data = json.loads(SALIDA.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        print("ADVERTENCIA: el archivo previo no se pudo leer; se inicia estructura nueva.")
        return {}


def copiar_cuotas_previas(anterior, fid):
    partido = (anterior.get("partidos") or {}).get(str(fid), {})
    cuotas = partido.get("cuotas", {}) if isinstance(partido, dict) else {}
    return dict(cuotas) if isinstance(cuotas, dict) else {}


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
    partidos_anteriores = anterior.get("partidos", {})
    if not isinstance(partidos_anteriores, dict):
        partidos_anteriores = {}

    ahora = datetime.now(timezone.utc)
    sello = ahora.isoformat()
    oportunidades = motor.get("oportunidades", [])
    fixtures = {}
    for item in oportunidades:
        try:
            fecha = datetime.fromisoformat(
                str(item.get("fecha", "")).replace("Z", "+00:00")
            )
            fid = item.get("fixture_id")
            if fid is not None and fecha > ahora:
                clave = str(fid)
                meta = fixtures.setdefault(clave, {
                    "fixture_id": fid,
                    "fecha": item.get("fecha"),
                    "local": item.get("local"),
                    "visitante": item.get("visitante"),
                    "mercados_solicitados": [],
                })
                mercado = item.get("mercado")
                if mercado and mercado not in meta["mercados_solicitados"]:
                    meta["mercados_solicitados"].append(mercado)
        except (TypeError, ValueError, AttributeError):
            continue

    # Partimos SIEMPRE de la memoria anterior. Una ejecución vacía nunca borra cuotas.
    resultado = dict(anterior)
    resultado.update({
        "fuente": "API-Football",
        "casa": NOMBRE_CASA,
        "actualizado_en": sello,
        "ultima_ejecucion_en": sello,
        "estado": "sin_oportunidades_futuras",
        "total_partidos_consultados": 0,
        "total_partidos_con_cuotas": sum(
            1 for p in partidos_anteriores.values()
            if isinstance(p, dict) and p.get("cuotas")
        ),
        "partidos": dict(partidos_anteriores),
        "nota": "Las cuotas confirmadas se conservan. Una cuota guardada no se considera vigente hasta recibir una nueva confirmación de la fuente.",
    })

    if not fixtures:
        resultado["estado"] = "sin_oportunidades_futuras_cuotas_conservadas"
        guardar(resultado)
        print("No hay oportunidades futuras. Se conservaron las cuotas guardadas.")
        return

    try:
        bookmaker_id, bookmaker_name, restantes = descubrir_betano(key)
    except Exception as exc:
        resultado["estado"] = "betano_no_verificado_cuotas_conservadas"
        resultado["detalle_error"] = str(exc)
        guardar(resultado)
        print("RADAR BETANO: consulta fallida; cuotas anteriores conservadas:", str(exc))
        return

    resultado["bookmaker_id"] = bookmaker_id
    resultado["casa_confirmada_por_api"] = bookmaker_name
    errores = 0
    confirmados = 0

    for fid, meta in fixtures.items():
        print(f"Consultando {bookmaker_name}: {meta['local']} vs {meta['visitante']} ({fid})")
        cuotas_previas = copiar_cuotas_previas(anterior, fid)
        partido_previo = partidos_anteriores.get(str(fid), {})
        try:
            response, restantes = consultar(
                "/odds", {"fixture": fid, "bookmaker": bookmaker_id}, key
            )
        except Exception as exc:
            errores += 1
            resultado["partidos"][fid] = {
                **(partido_previo if isinstance(partido_previo, dict) else {}),
                **meta,
                "estado": "cuotas_guardadas_sin_reconfirmar" if cuotas_previas else "error_consulta",
                "ultima_consulta_en": sello,
                "cuotas": cuotas_previas,
                "detalle": (partido_previo.get("detalle", []) if isinstance(partido_previo, dict) else []),
                "error_ultima_consulta": str(exc),
            }
            print("ADVERTENCIA; se conservan cuotas previas:", str(exc))
            continue

        nuevas = {}
        detalle = []
        for event in response:
            for bookmaker in event.get("bookmakers", []):
                if str(bookmaker.get("id")) != str(bookmaker_id):
                    continue
                for bet in bookmaker.get("bets", []):
                    for selection in bet.get("values", []):
                        odd = numero_cuota(selection.get("odd"))
                        if odd is None:
                            continue
                        market = mapear_mercado(bet.get("name"), selection.get("value"))
                        detalle.append({
                            "mercado_fuente": bet.get("name"),
                            "seleccion": selection.get("value"),
                            "cuota": odd,
                            "mercado_vortex": market,
                        })
                        if market:
                            nuevas[market] = {
                                "cuota": odd,
                                "mercado_fuente": bet.get("name"),
                                "seleccion": selection.get("value"),
                                "estado": "confirmada",
                                "confirmada_en": sello,
                                "actualizada_en": sello,
                                "bookmaker_id": bookmaker_id,
                                "fixture_id": fid,
                            }

        if nuevas:
            # Fusión por mercado: solo reemplaza los precios que llegaron confirmados.
            fusionadas = dict(cuotas_previas)
            fusionadas.update(nuevas)
            confirmados += len(nuevas)
            estado_partido = "cuotas_confirmadas"
        else:
            # Respuesta vacía no es una orden para borrar los precios confirmados anteriormente.
            fusionadas = dict(cuotas_previas)
            estado_partido = (
                "cuotas_guardadas_sin_reconfirmar" if fusionadas
                else "sin_cuotas_para_mercados_mapeados"
            )

        resultado["partidos"][fid] = {
            **(partido_previo if isinstance(partido_previo, dict) else {}),
            **meta,
            "estado": estado_partido,
            "ultima_consulta_en": sello,
            "cuotas": fusionadas,
            "detalle": detalle if detalle else (
                partido_previo.get("detalle", []) if isinstance(partido_previo, dict) else []
            ),
        }
        print("Cuotas nuevas confirmadas:", len(nuevas),
              "| cuotas conservadas:", len(fusionadas))

    resultado["total_partidos_consultados"] = len(fixtures)
    resultado["total_partidos_con_cuotas"] = sum(
        1 for partido in resultado["partidos"].values()
        if isinstance(partido, dict) and partido.get("cuotas")
    )
    resultado["total_cuotas_confirmadas_en_ejecucion"] = confirmados
    resultado["solicitudes_restantes"] = restantes
    resultado["estado"] = (
        "cuotas_actualizadas_y_memoria_conservada" if confirmados
        else "sin_nuevas_cuotas_memoria_conservada"
    )
    if errores:
        resultado["errores_consulta"] = errores
    else:
        resultado.pop("detalle_error", None)
        resultado.pop("errores_consulta", None)
    guardar(resultado)
    print("==============================================")
    print("VORTEX AI - RADAR BETANO")
    print("Bookmaker verificado:", bookmaker_name, "| ID:", bookmaker_id)
    print("Partidos futuros consultados:", len(fixtures))
    print("Cuotas nuevas confirmadas:", confirmados)
    print("Partidos que conservan cuotas:", resultado["total_partidos_con_cuotas"])
    print("Solicitudes restantes:", restantes)
    print("Archivo:", SALIDA)
    print("==============================================")


if __name__ == "__main__":
    main()
