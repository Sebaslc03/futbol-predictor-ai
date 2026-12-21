#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnóstico de cobertura de mercados 1xBet en API-Football. No modifica el radar operativo."""
import json, os, sys, time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://v3.football.api-sports.io"
KEY = os.environ.get("API_FOOTBALL_KEY", "").strip()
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

def main():
    data = json.loads(Path("datos/predicciones.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    candidates = []
    seen = set()
    for p in sorted(data.get("oportunidades", []), key=lambda x: float(x.get("probabilidad") or 0), reverse=True):
        fid = str(p.get("fixture_id") or "")
        try:
            start = datetime.fromisoformat(str(p.get("fecha")).replace("Z","+00:00"))
        except Exception:
            continue
        if not fid or fid in seen or start.astimezone(timezone.utc) <= now:
            continue
        seen.add(fid)
        candidates.append({"fixture_id": fid, "partido": f'{p.get("local")} vs {p.get("visitante")}', "liga": p.get("liga"), "fecha": p.get("fecha")})
        if len(candidates) >= 12:
            break
    report = {"fuente":"API-Football", "bookmaker_id":11, "bookmaker":"1xBet", "capturado_en":now.isoformat(),
              "muestra_solicitada":len(candidates), "partidos":[], "estado":"sin_muestra"}
    remaining = None
    for item in candidates:
        try:
            response, remaining = api("/odds", {"fixture":item["fixture_id"]})
            found = []
            for event in response:
                for book in event.get("bookmakers", []):
                    if str(book.get("id")) != "11" and str(book.get("name","")).strip().casefold() != "1xbet":
                        continue
                    for bet in book.get("bets", []):
                        values = [{"seleccion":v.get("value"), "cuota":v.get("odd")} for v in bet.get("values", [])]
                        found.append({"mercado":bet.get("name"), "selecciones":values, "cantidad_selecciones":len(values)})
            item.update({"1xbet_en_respuesta":bool(found), "cantidad_mercados":len(found), "mercados":found})
        except Exception as exc:
            item.update({"error":str(exc)[:400], "1xbet_en_respuesta":False, "cantidad_mercados":0, "mercados":[]})
        report["partidos"].append(item)
        print(f'{item["partido"]}: {item.get("cantidad_mercados",0)} mercados 1xBet')
        time.sleep(0.25)
    names = {}
    for match in report["partidos"]:
        for market in match.get("mercados",[]):
            name = str(market.get("mercado") or "Sin nombre")
            names[name] = names.get(name,0) + 1
    report["resumen_mercados"] = [{"mercado":k,"partidos_con_mercado":v} for k,v in sorted(names.items(), key=lambda x:(-x[1],x[0]))]
    report["partidos_con_1xbet"] = sum(1 for p in report["partidos"] if p.get("1xbet_en_respuesta"))
    report["total_mercados_observados_distintos"] = len(names)
    report["solicitudes_restantes"] = remaining
    report["estado"] = "completado" if report["partidos"] else "sin_partidos_candidatos"
    Path("datos/diagnostico_1xbet.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("RESUMEN 1XBET:", report["partidos_con_1xbet"], "/", len(report["partidos"]), "partidos;", len(names), "mercados distintos")
    print("Solicitudes restantes:", remaining)

if __name__ == "__main__":
    main()
