#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prueba aislada de cuotas actuales 1xBet para oportunidades pendientes VORTEX.
Solo GET a API-Football y escritura de un informe diagnóstico independiente.
No toca archivos operativos ni envía alertas.
"""
import json, os, re, sys, time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://v3.football.api-sports.io"
SOURCE = Path("datos/predicciones.json")
OUTPUT = Path("datos/prueba_cuotas_actuales_1xbet.json")
BOOKMAKER_ID = "11"
MAX_FIXTURES = 100
MIN_PROB = 65.0
MIN_ODDS = 1.50

def api(path, params, key):
    req = Request(BASE + path + "?" + urlencode(params), headers={"x-apisports-key": key})
    try:
        with urlopen(req, timeout=35) as res:
            payload = json.loads(res.read().decode("utf-8"))
            remaining = res.headers.get("x-ratelimit-requests-remaining")
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:300]}")
    except URLError as exc:
        raise RuntimeError(f"Conexión: {exc}")
    if payload.get("errors"):
        raise RuntimeError("API-Football: " + json.dumps(payload["errors"], ensure_ascii=False))
    return payload.get("response", []), remaining

def canon(market, selection):
    n = str(market or "").strip().casefold()
    v = str(selection or "").strip().casefold()
    m = re.fullmatch(r"(over|under)\s*(\d+(?:\.\d+)?)", v)
    if m:
        side = "Más" if m.group(1) == "over" else "Menos"
        line = str(float(m.group(2))).rstrip("0").rstrip(".")
        if n == "goals over/under":
            return f"{side} de {line} goles"
        if n in {"corners over under", "home corners over/under", "away corners over/under"}:
            suffix = " del local" if n.startswith("home ") else " del visitante" if n.startswith("away ") else ""
            return f"{side} de {line} córners{suffix}"
        return None
    if n == "match winner":
        return {"home":"Victoria local", "draw":"Empate", "away":"Victoria visitante"}.get(v)
    if n == "double chance":
        return {"home/draw":"Doble oportunidad 1X","draw/home":"Doble oportunidad 1X",
                "draw/away":"Doble oportunidad X2","away/draw":"Doble oportunidad X2",
                "home/away":"Doble oportunidad 12","away/home":"Doble oportunidad 12"}.get(v)
    if n == "both teams score":
        return {"yes":"Ambos marcan: Sí","no":"Ambos marcan: No"}.get(v)
    return None

def parse_odd(value):
    try:
        x = float(value)
        return round(x, 3) if 1.0 < x < 10000 else None
    except (TypeError, ValueError):
        return None

def parse_date(value):
    try:
        d = datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
    except Exception:
        return None

def main():
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not key:
        sys.exit("Falta API_FOOTBALL_KEY")
    motor = json.loads(SOURCE.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    grouped = {}
    total_pending = 0
    for p in motor.get("oportunidades", []):
        total_pending += 1
        try:
            prob = float(p.get("probabilidad") or 0)
        except (TypeError, ValueError):
            continue
        start = parse_date(p.get("fecha"))
        if not start or start.astimezone(timezone.utc) <= now or prob < MIN_PROB:
            continue
        market = str(p.get("mercado") or "").strip()
        # Solo categorías cubiertas por el parser 1xBet ya auditado.
        supported = (
            market.endswith(" goles") or market.endswith(" córners")
            or market.endswith(" córners del local") or market.endswith(" córners del visitante")
            or market in {"Victoria local","Empate","Victoria visitante",
                          "Doble oportunidad 1X","Doble oportunidad X2","Doble oportunidad 12",
                          "Ambos marcan: Sí","Ambos marcan: No"}
        )
        if not supported:
            continue
        fid = str(p.get("fixture_id") or "")
        if not fid:
            continue
        g = grouped.setdefault(fid, {
            "fixture_id":fid, "partido":f'{p.get("local")} vs {p.get("visitante")}',
            "liga":p.get("liga"), "fecha":p.get("fecha"), "prob_maxima":prob,
            "oportunidades": []
        })
        g["prob_maxima"] = max(g["prob_maxima"], prob)
        g["oportunidades"].append({
            "mercado_vortex":market, "probabilidad":prob,
            "modelo_origen":p.get("modelo_origen"), "cuota_justa":p.get("cuota_justa")
        })
    fixtures = sorted(grouped.values(), key=lambda x:(-x["prob_maxima"], x["fecha"]))[:MAX_FIXTURES]
    report = {
        "fuente":"API-Football /odds", "bookmaker":"1xBet", "bookmaker_id":11,
        "generado_en":now.isoformat(), "predicciones_generadas_en":motor.get("generado_en"),
        "oportunidades_pendientes_en_motor":total_pending,
        "partidos_futuros_con_mercados_compatibles":len(grouped),
        "limite_partidos_consulta":MAX_FIXTURES, "partidos_consultados":0,
        "partidos_con_1xbet":0, "oportunidades_consultadas":0,
        "oportunidades_con_cuota_actual":0, "oportunidades_con_cuota_minima":0,
        "solicitudes_restantes":None, "errores":[], "partidos":[],
        "seguridad":{"solo_lectura_api":True,"modifica_predicciones":False,
                     "modifica_cuotas_operativas":False,"envia_telegram":False,
                     "publica_cuotas":False}
    }
    for fixture in fixtures:
        try:
            response, remaining = api("/odds", {"fixture":fixture["fixture_id"]}, key)
            report["solicitudes_restantes"] = remaining
            books = []
            for event in response:
                for book in event.get("bookmakers", []):
                    if str(book.get("id")) == BOOKMAKER_ID or str(book.get("name","")).strip().casefold() == "1xbet":
                        books.append(book)
            found = []
            for book in books:
                for bet in book.get("bets", []):
                    for val in bet.get("values", []):
                        mapped = canon(bet.get("name"), val.get("value"))
                        odd = parse_odd(val.get("odd"))
                        if mapped and odd is not None:
                            found.append({"mercado_fuente":bet.get("name"),
                                          "seleccion_fuente":val.get("value"),
                                          "mercado_vortex":mapped,"cuota":odd})
            report["partidos_consultados"] += 1
            if books:
                report["partidos_con_1xbet"] += 1
            matches = []
            for opp in fixture["oportunidades"]:
                report["oportunidades_consultadas"] += 1
                candidates = [x for x in found if x["mercado_vortex"].casefold() == opp["mercado_vortex"].casefold()]
                # Si la API entrega más de una línea/resultado idéntico, conservar todas las coincidencias visibles.
                if candidates:
                    best = max(candidates, key=lambda x:x["cuota"])
                    row = {**opp, "estado":"cuota_actual_encontrada", "cuota_1xbet":best["cuota"],
                           "capturada_en":datetime.now(timezone.utc).isoformat(),
                           "detalle_cuotas_coincidentes":candidates}
                    report["oportunidades_con_cuota_actual"] += 1
                    if best["cuota"] >= MIN_ODDS:
                        row["elegible_por_cuota_minima"] = True
                        report["oportunidades_con_cuota_minima"] += 1
                    else:
                        row["elegible_por_cuota_minima"] = False
                        row["motivo_no_elegible"] = f"Cuota inferior a {MIN_ODDS:.2f}"
                    matches.append(row)
                else:
                    matches.append({**opp,"estado":"sin_coincidencia_exacta_en_1xbet",
                                    "elegible_por_cuota_minima":False})
            report["partidos"].append({**fixture,"1xbet_en_respuesta":bool(books),
                                       "mercados_compatibles_observados":len(found),
                                       "oportunidades":matches})
        except Exception as exc:
            report["errores"].append({"fixture_id":fixture["fixture_id"],"error":str(exc)[:400]})
            report["partidos"].append({**fixture,"1xbet_en_respuesta":False,"error":str(exc)[:400]})
        time.sleep(0.25)
    report["estado"] = "completado" if report["partidos_consultados"] else "sin_consultas_completadas"
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    OUTPUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:report[k] for k in (
        "generado_en","oportunidades_pendientes_en_motor","partidos_futuros_con_mercados_compatibles",
        "partidos_consultados","partidos_con_1xbet","oportunidades_consultadas",
        "oportunidades_con_cuota_actual","oportunidades_con_cuota_minima",
        "solicitudes_restantes","errores","estado")},ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
