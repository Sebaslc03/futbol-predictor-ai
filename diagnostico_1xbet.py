#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Muestra ampliada de cuotas 1xBet. Solo diagnóstico; no modifica el radar operativo."""
import json, os, sys, time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://v3.football.api-sports.io"
KEY = os.environ.get("API_FOOTBALL_KEY", "").strip()
MAX_PARTIDOS = 100
BOOKMAKER_ID = "11"
OUT = Path("datos/diagnostico_1xbet_ampliado.json")
if not KEY:
    sys.exit("Falta API_FOOTBALL_KEY")

def api(path, params):
    req = Request(BASE + path + "?" + urlencode(params), headers={"x-apisports-key": KEY})
    try:
        with urlopen(req, timeout=35) as res:
            payload = json.loads(res.read().decode("utf-8"))
            remaining = res.headers.get("x-ratelimit-requests-remaining")
    except (HTTPError, URLError) as exc:
        raise RuntimeError(str(exc))
    if payload.get("errors"):
        raise RuntimeError(json.dumps(payload["errors"], ensure_ascii=False))
    return payload.get("response", []), remaining

def choose_fixtures(opportunities, now):
    ranked, seen = [], set()
    for p in sorted(opportunities, key=lambda x: float(x.get("probabilidad") or 0), reverse=True):
        fid = str(p.get("fixture_id") or "")
        if not fid or fid in seen:
            continue
        try:
            start = datetime.fromisoformat(str(p.get("fecha")).replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if start.astimezone(timezone.utc) <= now:
            continue
        seen.add(fid)
        ranked.append({
            "fixture_id": fid,
            "partido": f'{p.get("local")} vs {p.get("visitante")}',
            "liga": p.get("liga") or "Sin liga",
            "fecha": p.get("fecha"),
            "probabilidad_motor": p.get("probabilidad")
        })
    # Diversificar: primero hasta 2 partidos por competición, luego completar por probabilidad.
    selected, league_counts = [], {}
    for item in ranked:
        league = item["liga"]
        if league_counts.get(league, 0) < 2:
            selected.append(item)
            league_counts[league] = league_counts.get(league, 0) + 1
            if len(selected) >= MAX_PARTIDOS:
                return selected
    used = {x["fixture_id"] for x in selected}
    for item in ranked:
        if item["fixture_id"] not in used:
            selected.append(item)
            if len(selected) >= MAX_PARTIDOS:
                break
    return selected

def category(name):
    n = (name or "").casefold()
    if any(k in n for k in ("card", "booking", "yellow", "red card", "tarjeta", "caution")):
        return "tarjetas"
    if any(k in n for k in ("shot", "shots", "on target", "off target", "tiro", "remate")):
        return "tiros"
    if any(k in n for k in ("foul", "fouls", "faltas")):
        return "faltas"
    if any(k in n for k in ("offside", "offsides", "fuera de juego")):
        return "fueras_de_juego"
    if "corner" in n:
        return "corners"
    if any(k in n for k in ("goal", "score", "winner", "handicap", "double chance", "odd/even", "ht/ft")):
        return "goles_y_resultado"
    return "otros"

def main():
    source = json.loads(Path("datos/predicciones.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    candidates = choose_fixtures(source.get("oportunidades", []), now)
    try:
        catalogo_faltas, remaining_catalogo = api("/odds/bets", {"search": "foul"})
        catalogo_faltas = [
            {"id": item.get("id"), "nombre": item.get("name")}
            for item in catalogo_faltas if isinstance(item, dict)
        ]
        error_catalogo_faltas = None
    except Exception as exc:
        catalogo_faltas, remaining_catalogo = [], None
        error_catalogo_faltas = str(exc)[:400]
    report = {
        "fuente": "API-Football",
        "bookmaker_id": int(BOOKMAKER_ID),
        "bookmaker": "1xBet",
        "capturado_en": now.isoformat(),
        "muestra_solicitada": MAX_PARTIDOS,
        "muestra_real": len(candidates),
        "metodo_muestra": "Hasta 2 partidos por competición priorizando probabilidad; después se completa por probabilidad.",
        "catalogo_prepartido_faltas": {
            "endpoint": "/odds/bets?search=foul",
            "encontrado": bool(catalogo_faltas),
            "mercados": catalogo_faltas,
            "error": error_catalogo_faltas
        },
        "solicitudes_restantes_tras_catalogo": remaining_catalogo,
        "partidos": [],
        "estado": "iniciado"
    }
    remaining = None
    for item in candidates:
        try:
            response, remaining = api("/odds", {"fixture": item["fixture_id"]})
            found = []
            for event in response:
                for book in event.get("bookmakers", []):
                    if str(book.get("id")) != BOOKMAKER_ID and str(book.get("name", "")).strip().casefold() != "1xbet":
                        continue
                    for bet in book.get("bets", []):
                        values = [{"seleccion": v.get("value"), "cuota": v.get("odd")} for v in bet.get("values", [])]
                        found.append({
                            "mercado": bet.get("name"),
                            "categoria": category(str(bet.get("name") or "")),
                            "selecciones": values,
                            "cantidad_selecciones": len(values)
                        })
            item.update({"1xbet_en_respuesta": bool(found), "cantidad_mercados": len(found), "mercados": found})
        except Exception as exc:
            item.update({"error": str(exc)[:400], "1xbet_en_respuesta": False, "cantidad_mercados": 0, "mercados": []})
        report["partidos"].append(item)
        print(f'{item["partido"]}: {item.get("cantidad_mercados", 0)} mercados 1xBet')
        time.sleep(0.25)

    names, categories, target = {}, {}, {
        "tarjetas": {"partidos": set(), "mercados": set()},
        "tiros": {"partidos": set(), "mercados": set()},
        "faltas": {"partidos": set(), "mercados": set()},
        "fueras_de_juego": {"partidos": set(), "mercados": set()}
    }
    for match in report["partidos"]:
        for market in match.get("mercados", []):
            name, cat = str(market.get("mercado") or "Sin nombre"), market.get("categoria", "otros")
            names.setdefault(name, set()).add(match["fixture_id"])
            categories.setdefault(cat, set()).add(match["fixture_id"])
            if cat in target:
                target[cat]["partidos"].add(match["fixture_id"])
                target[cat]["mercados"].add(name)
    report["partidos_con_1xbet"] = sum(1 for p in report["partidos"] if p.get("1xbet_en_respuesta"))
    report["total_mercados_observados_distintos"] = len(names)
    report["resumen_mercados"] = [
        {"mercado": name, "partidos_con_mercado": len(ids)}
        for name, ids in sorted(names.items(), key=lambda x: (-len(x[1]), x[0]))
    ]
    report["resumen_por_categoria"] = [
        {"categoria": cat, "partidos_con_categoria": len(ids)}
        for cat, ids in sorted(categories.items())
    ]
    report["mercados_objetivo"] = {
        cat: {"encontrado": bool(info["mercados"]), "partidos_con_mercado": len(info["partidos"]),
              "nombres": sorted(info["mercados"])}
        for cat, info in target.items()
    }
    report["solicitudes_restantes"] = remaining
    report["estado"] = "completado" if report["partidos"] else "sin_partidos_candidatos"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("CATALOGO PREPARTIDO FALTAS:", "ENCONTRADO" if catalogo_faltas else "NO ENCONTRADO", catalogo_faltas)
    print("RESUMEN 1XBET:", report["partidos_con_1xbet"], "/", len(report["partidos"]),
          "partidos;", len(names), "mercados distintos")
    for cat, info in report["mercados_objetivo"].items():
        print(f'{cat}: {"ENCONTRADO" if info["encontrado"] else "NO ENCONTRADO"}; partidos={info["partidos_con_mercado"]}')
    print("Solicitudes restantes:", remaining)

if __name__ == "__main__":
    main()
