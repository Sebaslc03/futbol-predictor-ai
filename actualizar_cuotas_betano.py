#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Descarga cuotas reales de Betano para oportunidades futuras de VORTEX AI."""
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
BOOKMAKER_ID = 32
ENTRADA = Path("datos/predicciones.json")
SALIDA = Path("datos/cuotas_betano.json")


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


def numero_cuota(value):
    try:
        odd = float(value)
        return round(odd, 3) if odd > 1 and odd < 10000 else None
    except (TypeError, ValueError):
        return None


def mapear_mercado(nombre, valor):
    n = str(nombre or "").strip().lower()
    v = str(valor or "").strip()
    vl = v.lower()

    if n in {"match winner", "fulltime result", "1x2"}:
        return {"home": "Victoria local", "draw": "Empate", "away": "Victoria visitante"}.get(vl)
    if n in {"double chance"}:
        return {
            "home/draw": "Doble oportunidad 1X",
            "draw/home": "Doble oportunidad 1X",
            "draw/away": "Doble oportunidad X2",
            "away/draw": "Doble oportunidad X2",
            "home/away": "Doble oportunidad 12",
            "away/home": "Doble oportunidad 12",
        }.get(vl)
    if n in {"goals over/under", "over/under", "total goals"}:
        m = re.search(r"(over|under)\s*(\d+(?:\.\d+)?)", vl)
        if m:
            lado = "Más" if m.group(1) == "over" else "Menos"
            return f"{lado} de {m.group(2)} goles"
    if n in {"both teams score", "both teams to score"}:
        return {"yes": "Ambos marcan: Sí", "no": "Ambos marcan: No"}.get(vl)
    if "corner" in n and not any(x in n for x in ("1st half", "first half", "half time", "1st period")):
        m = re.search(r"(over|under)\s*(\d+(?:\.\d+)?)", vl)
        if m:
            lado = "Más" if m.group(1) == "over" else "Menos"
            return f"{lado} de {m.group(2)} córners"
    return None


def main():
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not key:
        sys.exit("ERROR: Falta el secreto API_FOOTBALL_KEY.")
    if not ENTRADA.exists():
        sys.exit("ERROR: No existe datos/predicciones.json.")

    motor = json.loads(ENTRADA.read_text(encoding="utf-8"))
    ahora = datetime.now(timezone.utc)
    oportunidades = motor.get("oportunidades", [])
    fixtures = {}
    for item in oportunidades:
        try:
            fecha = datetime.fromisoformat(str(item.get("fecha", "")).replace("Z", "+00:00"))
            fid = item.get("fixture_id")
            if fid is not None and fecha > ahora:
                fixtures[str(fid)] = {
                    "fixture_id": fid,
                    "fecha": item.get("fecha"),
                    "local": item.get("local"),
                    "visitante": item.get("visitante"),
                    "mercados_solicitados": sorted({
                        str(x.get("mercado")) for x in oportunidades
                        if str(x.get("fixture_id")) == str(fid) and x.get("mercado")
                    }),
                }
        except (TypeError, ValueError):
            continue

    resultado = {
        "fuente": "API-Football",
        "casa": "Betano",
        "bookmaker_id": BOOKMAKER_ID,
        "actualizado_en": datetime.now(timezone.utc).isoformat(),
        "estado": "sin_oportunidades_futuras",
        "total_partidos_consultados": 0,
        "total_partidos_con_cuotas": 0,
        "partidos": {},
    }
    if not fixtures:
        SALIDA.parent.mkdir(parents=True, exist_ok=True)
        SALIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
        print("No hay oportunidades futuras que consultar.")
        return

    restantes = "No disponible"
    for fid, meta in fixtures.items():
        print(f"Consultando Betano: {meta['local']} vs {meta['visitante']} ({fid})")
        try:
            response, restantes = consultar("/odds", {"fixture": fid, "bookmaker": BOOKMAKER_ID}, key)
        except Exception as exc:
            print("ADVERTENCIA:", str(exc))
            resultado["partidos"][fid] = {**meta, "estado": "error_consulta", "cuotas": {}, "detalle": []}
            continue

        cuotas = {}
        detalle = []
        for event in response:
            for bookmaker in event.get("bookmakers", []):
                if str(bookmaker.get("id")) != str(BOOKMAKER_ID):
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
                            cuotas[market] = {
                                "cuota": odd,
                                "mercado_fuente": bet.get("name"),
                                "seleccion": selection.get("value"),
                            }
        resultado["partidos"][fid] = {
            **meta,
            "estado": "cuotas_recibidas" if cuotas else "sin_cuotas_para_mercados_mapeados",
            "cuotas": cuotas,
            "detalle": detalle,
        }
        print("Mercados Betano recibidos:", len(detalle), "| mercados VORTEX enlazados:", len(cuotas))

    resultado["total_partidos_consultados"] = len(fixtures)
    resultado["total_partidos_con_cuotas"] = sum(
        1 for p in resultado["partidos"].values() if p.get("cuotas")
    )
    resultado["estado"] = (
        "cuotas_disponibles" if resultado["total_partidos_con_cuotas"]
        else "sin_cuotas_disponibles"
    )
    resultado["solicitudes_restantes"] = restantes
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    temporal = SALIDA.with_suffix(".tmp")
    temporal.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(SALIDA)
    print("==============================================")
    print("VORTEX AI - RADAR BETANO")
    print("Partidos futuros:", len(fixtures))
    print("Partidos con cuotas:", resultado["total_partidos_con_cuotas"])
    print("Solicitudes restantes:", restantes)
    print("Archivo:", SALIDA)
    print("==============================================")


if __name__ == "__main__":
    main()
