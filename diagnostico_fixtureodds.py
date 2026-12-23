#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnóstico aislado de cuotas estadísticas 1xBet vía FixtureOdds demo.

Solo lectura: no toca predicciones, radar productivo, historial ni Telegram.
La demo pública tiene cuota limitada; máximo 9 peticiones por ejecución.
"""
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://fixtureodds.com/api/v1/1xbet"
FAMILIAS = ("fouls", "shots", "shots_on_target", "corners", "yellow_cards", "offsides")
MAX_FIXTURES_STATS = 3


def consultar(path, api_key="demo", opener=urlopen):
    request = Request(
        BASE + path,
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
    )
    try:
        with opener(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
            demo = response.headers.get("X-FixtureOdds-Demo", "").lower() == "true"
            remaining = response.headers.get("X-RateLimit-Remaining")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"FixtureOdds HTTP {exc.code}: {body[:300]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Conexión FixtureOdds: {exc}") from exc
    if isinstance(payload, dict) and payload.get("error"):
        raise RuntimeError("FixtureOdds: " + json.dumps(payload["error"], ensure_ascii=False))
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise RuntimeError("Respuesta FixtureOdds inesperada: falta data[]")
    return payload, {"demo": demo, "remaining": remaining}


def seleccionar_muestra(fixtures_by_family, limit=MAX_FIXTURES_STATS):
    merged = {}
    for family, fixtures in fixtures_by_family.items():
        for fixture in fixtures:
            if not isinstance(fixture, dict) or not fixture.get("id"):
                continue
            item = merged.setdefault(str(fixture["id"]), dict(fixture))
            item.setdefault("familias_detectadas", [])
            if family not in item["familias_detectadas"]:
                item["familias_detectadas"].append(family)
    ranked = sorted(
        merged.values(),
        key=lambda item: (-len(item.get("familias_detectadas", [])), str(item.get("startsAt", ""))),
    )
    return ranked[:limit]


def resumir_stats(data):
    resumen = []
    for family_group in data or []:
        family = family_group.get("family", "desconocida")
        for period_group in family_group.get("periods", []):
            for market in period_group.get("markets", []):
                selections = market.get("selections", [])
                valid_prices = [
                    selection for selection in selections
                    if isinstance(selection.get("price"), (int, float))
                    and selection.get("price") > 1
                    and not selection.get("blocked", False)
                ]
                resumen.append({
                    "familia": family,
                    "periodo": period_group.get("period"),
                    "mercado": market.get("name"),
                    "selecciones": len(selections),
                    "precios_abiertos": len(valid_prices),
                    "precios": [
                        {
                            "seleccion": selection.get("name"),
                            "linea": selection.get("line"),
                            "cuota": selection.get("price"),
                            "actualizada_en": selection.get("updatedAt"),
                        }
                        for selection in valid_prices
                    ],
                })
    return resumen


def ejecutar(api_key=None):
    key = (api_key or os.environ.get("FIXTUREODDS_API_KEY") or "demo").strip()
    fixtures_by_family = {}
    quota = []
    for family in FAMILIAS:
        params = urlencode({"family": family, "limit": 20})
        payload, meta = consultar("/fixtures?" + params, key)
        fixtures_by_family[family] = payload["data"]
        quota.append(meta)

    sample = seleccionar_muestra(fixtures_by_family)
    reports = []
    for fixture in sample:
        payload, meta = consultar(f"/fixtures/{fixture['id']}/stats", key)
        reports.append({
            "fixture": {
                "id": fixture.get("id"),
                "local": fixture.get("home"),
                "visitante": fixture.get("away"),
                "liga": (fixture.get("league") or {}).get("name"),
                "inicio": fixture.get("startsAt"),
                "familias_anunciadas": fixture.get("families", []),
                "familias_detectadas_en_listados": fixture.get("familias_detectadas", []),
                "cuotas_actualizadas_en": fixture.get("pricedAt"),
            },
            "mercados": resumir_stats(payload["data"]),
            "demo": meta["demo"],
            "solicitudes_restantes": meta["remaining"],
        })

    return {
        "proveedor": "FixtureOdds (independiente; precios publicados por 1xBet)",
        "modo": "demo" if any(item["demo"] for item in quota) else "clave configurada",
        "limite_peticiones_estimado": len(FAMILIAS) + len(sample),
        "fixtures_por_familia": {family: len(items) for family, items in fixtures_by_family.items()},
        "fixtures_unicos_muestreados": len(sample),
        "resultados": reports,
        "nota": "Diagnóstico de solo lectura. No confirma rentabilidad ni habilita selecciones.",
    }


if __name__ == "__main__":
    try:
        print(json.dumps(ejecutar(), ensure_ascii=False, indent=2))
    except Exception as exc:
        print(f"DIAGNOSTICO FIXTUREODDS NO COMPLETADO: {exc}", file=sys.stderr)
        sys.exit(1)
