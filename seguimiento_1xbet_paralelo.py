#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seguimiento sombra 1xBet: cuotas y evaluación separadas de producción.

Solo consulta API-Football /odds (GET). No modifica predicciones, cuotas
operativas, auditoría productiva ni Telegram. Conserva primera cuota y
capturas posteriores para medir rendimiento cuando la auditoría cierre.
"""
import json, os, re, sys, time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BASE = "https://v3.football.api-sports.io"
PRED = Path("datos/predicciones.json")
AUDIT = Path("datos/auditoria_predicciones.json")
OUT = Path("datos/seguimiento_1xbet_paralelo.json")
BOOK_ID = "11"
MAX_FIXTURES = 100
MIN_PROB = 50.0
MIN_ODDS = 1.50

def read_json(path, default):
    if not path.exists(): return default
    try: return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc: raise RuntimeError(f"JSON inválido en {path}: {exc}")

def dateval(value):
    try:
        d = datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
    except Exception: return None

def api_odds(fid, key):
    req = Request(BASE + "/odds?" + urlencode({"fixture":fid}),
                  headers={"x-apisports-key":key})
    try:
        with urlopen(req, timeout=35) as res:
            data=json.loads(res.read().decode("utf-8"))
            remaining=res.headers.get("x-ratelimit-requests-remaining")
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8',errors='replace')[:250]}")
    except URLError as exc: raise RuntimeError(f"Conexión: {exc}")
    if data.get("errors"): raise RuntimeError("API-Football: "+json.dumps(data["errors"],ensure_ascii=False))
    return data.get("response",[]), remaining

def canon(market, selection):
    n=str(market or "").strip().casefold()
    v=str(selection or "").strip().casefold()
    m=re.fullmatch(r"(over|under)\s*(\d+(?:\.\d+)?)",v)
    if m:
        side="Más" if m.group(1)=="over" else "Menos"
        line=str(float(m.group(2))).rstrip("0").rstrip(".")
        if n=="goals over/under": return f"{side} de {line} goles"
        if n in {"corners over under","home corners over/under","away corners over/under"}:
            suffix=" del local" if n.startswith("home ") else " del visitante" if n.startswith("away ") else ""
            return f"{side} de {line} córners{suffix}"
        return None
    if n=="match winner":
        return {"home":"Victoria local","draw":"Empate","away":"Victoria visitante"}.get(v)
    if n=="double chance":
        return {"home/draw":"Doble oportunidad 1X","draw/home":"Doble oportunidad 1X",
                "draw/away":"Doble oportunidad X2","away/draw":"Doble oportunidad X2",
                "home/away":"Doble oportunidad 12","away/home":"Doble oportunidad 12"}.get(v)
    if n=="both teams score":
        return {"yes":"Ambos marcan: Sí","no":"Ambos marcan: No"}.get(v)
    return None

def oddval(value):
    try:
        n=float(value)
        return round(n,3) if 1<n<10000 else None
    except (TypeError,ValueError): return None

def main():
    key=os.environ.get("API_FOOTBALL_KEY","").strip()
    if not key: raise RuntimeError("Falta API_FOOTBALL_KEY")
    pred=read_json(PRED,{})
    audit=read_json(AUDIT,{"registros":[]})
    old=read_json(OUT,{"version":1,"registros":[], "ejecuciones":[]})
    now=datetime.now(timezone.utc)
    bykey={str(x.get("clave")):x for x in old.get("registros",[]) if isinstance(x,dict)}
    fixtures={}
    for p in pred.get("oportunidades",[]):
        market=str(p.get("mercado") or "").strip()
        if not (market.endswith(" goles") or market.endswith(" córners")
                or market.endswith(" córners del local") or market.endswith(" córners del visitante")
                or market in {"Victoria local","Empate","Victoria visitante","Doble oportunidad 1X",
                              "Doble oportunidad X2","Doble oportunidad 12","Ambos marcan: Sí","Ambos marcan: No"}):
            continue
        kickoff=dateval(p.get("fecha"))
        if not kickoff or kickoff<=now: continue
        try: prob=float(p.get("probabilidad") or 0)
        except (TypeError,ValueError): continue
        if prob<MIN_PROB: continue
        fid=str(p.get("fixture_id") or "")
        if not fid: continue
        f=fixtures.setdefault(fid,{"fixture_id":fid,"partido":f'{p.get("local")} vs {p.get("visitante")}',
            "liga":p.get("liga"),"fecha":p.get("fecha"),"prob_maxima":prob,"oportunidades":[]})
        f["prob_maxima"]=max(f["prob_maxima"],prob)
        f["oportunidades"].append({"mercado":market,"probabilidad":prob,
            "confianza":p.get("confianza_modelo"),"probabilidad_validada":p.get("probabilidad_validada") is True,
            "generada_en":pred.get("generado_en")})
    # Prioriza fixtures con 1X/X2, pero rota la ventana para no consultar
    # siempre los mismos primeros 100 cuando hay más candidatos que el límite.
    ordered=sorted(fixtures.values(),key=lambda f:(
        0 if any(x["mercado"] in {"Doble oportunidad 1X","Doble oportunidad X2"} for x in f["oportunidades"]) else 1,
        -f["prob_maxima"],f["fecha"]))
    cursor=int(old.get("cursor_rotacion",0) or 0)
    if ordered:
        cursor=cursor % len(ordered)
        rotados=ordered[cursor:]+ordered[:cursor]
        selected=rotados[:MAX_FIXTURES]
        siguiente_cursor=(cursor+len(selected)) % len(ordered)
    else:
        selected=[]
        siguiente_cursor=0
    report={"consultados":0,"con_1xbet":0,"cuotas_encontradas":0,"elegibles_1_50":0,
            "errores":[],"solicitudes_restantes":None}
    for f in selected:
        try:
            response,remaining=api_odds(f["fixture_id"],key)
            report["solicitudes_restantes"]=remaining
            found=[]; books=[]
            for event in response:
                for book in event.get("bookmakers",[]):
                    if str(book.get("id"))==BOOK_ID or str(book.get("name","")).strip().casefold()=="1xbet":
                        books.append(book)
            for book in books:
                for bet in book.get("bets",[]):
                    for val in bet.get("values",[]):
                        market=canon(bet.get("name"),val.get("value")); odd=oddval(val.get("odd"))
                        if market and odd is not None:
                            found.append({"mercado":market,"cuota":odd,"mercado_fuente":bet.get("name"),
                                          "seleccion_fuente":val.get("value")})
            report["consultados"]+=1
            if books: report["con_1xbet"]+=1
            for opp in f["oportunidades"]:
                matches=[x for x in found if x["mercado"].casefold()==opp["mercado"].casefold()]
                if not matches: continue
                best=max(matches,key=lambda x:x["cuota"])
                k=f'{f["fixture_id"]}|{opp["mercado"]}'
                row=bykey.get(k)
                if row is None:
                    row={"clave":k,"fixture_id":f["fixture_id"],"partido":f["partido"],"liga":f["liga"],
                         "fecha":f["fecha"],"mercado":opp["mercado"],"probabilidad":opp["probabilidad"],
                         "confianza":opp["confianza"],"probabilidad_validada":opp["probabilidad_validada"],
                         "primera_cuota":best["cuota"],"primera_captura":now.isoformat(),"capturas":[]}
                    bykey[k]=row
                row["ultima_cuota"]=best["cuota"]; row["ultima_captura"]=now.isoformat()
                row["capturas"].append({"cuota":best["cuota"],"capturada_en":now.isoformat()})
                row["capturas"]=row["capturas"][-30:]
                # Conserva el primer precio realmente utilizable (>=1.50), aunque
                # la primera cotización del mercado haya estado por debajo del mínimo.
                if not row.get("primera_cuota_elegible"):
                    prev=next((c for c in row["capturas"] if
                               isinstance(c.get("cuota"),(int,float)) and c["cuota"]>=MIN_ODDS),None)
                    if prev:
                        row["primera_cuota_elegible"]=prev["cuota"]
                        row["primera_captura_elegible"]=prev["capturada_en"]
                if best["cuota"]>=MIN_ODDS and not row.get("primera_cuota_elegible"):
                    row["primera_cuota_elegible"]=best["cuota"]
                    row["primera_captura_elegible"]=now.isoformat()
                row["mercado_fuente"]=best["mercado_fuente"]
                row["seleccion_fuente"]=best["seleccion_fuente"]
                row["elegible_cuota_minima"]=best["cuota"]>=MIN_ODDS
                report["cuotas_encontradas"]+=1
                if best["cuota"]>=MIN_ODDS: report["elegibles_1_50"]+=1
        except Exception as exc:
            report["errores"].append({"fixture_id":f["fixture_id"],"error":str(exc)[:350]})
        time.sleep(0.25)
    # Cruza resultados solo con cierres confirmados por la auditoría existente.
    audit_rows=audit.get("registros",[]) if isinstance(audit,dict) else []
    audit_map={}
    for a in audit_rows:
        if isinstance(a,dict) and a.get("estado") in {"Acertada","Fallida"}:
            audit_map[(str(a.get("fixture_id")),str(a.get("mercado","")).casefold())]=a
    for row in bykey.values():
        a=audit_map.get((str(row.get("fixture_id")),str(row.get("mercado","")).casefold()))
        if a:
            row["resultado"]=a["estado"]
            row["resultado_real"]=a.get("resultado_real")
            row["evaluado_en"]=a.get("evaluado_en")
    summaries={}
    for market in sorted({x.get("mercado","") for x in bykey.values()}):
        rows=[x for x in bykey.values() if x.get("mercado")==market]
        closed=[x for x in rows if x.get("resultado") in {"Acertada","Fallida"}]
        wins=sum(x["resultado"]=="Acertada" for x in closed)
        # ROI basado en la primera cuota que alcanzó el mínimo de 1.50,
        # no en una cuota inicial inferior que nunca habría sido apostable.
        priced=[x for x in closed if isinstance(x.get("primera_cuota_elegible"),(int,float))
                and x["primera_cuota_elegible"]>=MIN_ODDS]
        profit=sum((x["primera_cuota_elegible"]-1) if x["resultado"]=="Acertada" else -1 for x in priced)
        summaries[market]={"registros_con_cuota":len(rows),"cerrados":len(closed),"acertados":wins,
            "fallidos":len(closed)-wins,"acierto_pct":round(wins/len(closed)*100,1) if closed else None,
            "cerrados_con_cuota_minima":len(priced),
            "beneficio_unidad_fija":round(profit,3) if priced else None,
            "roi_pct":round(profit/len(priced)*100,2) if priced else None}
    old.update({"version":1,"fuente":"API-Football /odds - 1xBet ID 11",
        "actualizado_en":now.isoformat(),"predicciones_generadas_en":pred.get("generado_en"),
        "limite_fixture_por_ejecucion":MAX_FIXTURES,"fixtures_candidatos":len(fixtures),
        "cursor_rotacion_anterior":cursor,"cursor_rotacion":siguiente_cursor,
        "lote_rotacion":(cursor//MAX_FIXTURES)+1 if fixtures else 0,
        "lotes_estimados":(len(fixtures)+MAX_FIXTURES-1)//MAX_FIXTURES,
        "fixtures_consultados":report["consultados"],"fixtures_con_1xbet":report["con_1xbet"],
        "cuotas_encontradas_en_ejecucion":report["cuotas_encontradas"],
        "cuotas_elegibles_1_50_en_ejecucion":report["elegibles_1_50"],
        "solicitudes_restantes":report["solicitudes_restantes"],"errores":report["errores"],
        "resumen_por_mercado":summaries,"registros":list(bykey.values())})
    old.setdefault("ejecuciones",[]).append({"en":now.isoformat(),**report})
    old["ejecuciones"]=old["ejecuciones"][-100:]
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(old,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(OUT)
    print(json.dumps({k:old[k] for k in ("actualizado_en","fixtures_candidatos","fixtures_consultados",
        "fixtures_con_1xbet","cuotas_encontradas_en_ejecucion","cuotas_elegibles_1_50_en_ejecucion",
        "solicitudes_restantes","errores","resumen_por_mercado")},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
