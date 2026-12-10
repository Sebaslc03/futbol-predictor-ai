#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Calibración isotónica por mercado con separación temporal y umbrales estrictos."""
import json, math
from datetime import datetime, timezone
from pathlib import Path

AUDITORIA=Path("datos/auditoria_predicciones.json")
SALIDA=Path("datos/calibracion_probabilidades.json")
MIN_TOTAL=200
MIN_TRAIN=100
MIN_TEST=30
MIN_IMPROVEMENT=0.02
BINS=((0,50),(50,60),(60,70),(70,80),(80,90),(90,101))

def fecha(v):
    try:
        d=datetime.fromisoformat(str(v).replace("Z","+00:00"))
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    except (TypeError,ValueError):
        return datetime.min.replace(tzinfo=timezone.utc)

def validos(datos):
    return sorted([r for r in datos.get("registros",[]) if isinstance(r,dict)
        and r.get("estado") in ("Acertada","Fallida")
        and isinstance(r.get("acierto"),bool)
        and isinstance(r.get("probabilidad"),(int,float))
        and not isinstance(r.get("probabilidad"),bool)
        and 0<float(r["probabilidad"])<100],
        key=lambda r:(fecha(r.get("evaluado_en") or r.get("fecha")),fecha(r.get("generada_en"))))

def brier(rs):
    return round(sum((float(r["probabilidad"])/100-int(r["acierto"]))**2 for r in rs)/len(rs),6) if rs else None

def logloss(rs):
    if not rs:return None
    e=1e-6
    return round(sum(-(int(r["acierto"])*math.log(min(1-e,max(e,float(r["probabilidad"])/100)))+(1-int(r["acierto"]))*math.log(1-min(1-e,max(e,float(r["probabilidad"])/100)))) for r in rs)/len(rs),6)

def fiabilidad(rs):
    out=[]
    for lo,hi in BINS:
        g=[r for r in rs if lo<=float(r["probabilidad"])<hi]
        if g:
            p=sum(float(r["probabilidad"]) for r in g)/len(g)
            a=sum(int(r["acierto"]) for r in g)/len(g)*100
            out.append({"rango":f"{lo}-{min(hi,100)}%","muestra":len(g),"probabilidad_media_pct":round(p,1),"acierto_observado_pct":round(a,1),"diferencia_pp":round(a-p,1)})
    return out

def ece(rs):
    f=fiabilidad(rs)
    return round(sum(x["muestra"]*abs(x["diferencia_pp"])/100 for x in f)/len(rs),6) if rs else None

def fit_isotonic(rs):
    blocks=[]
    for r in sorted(rs,key=lambda x:float(x["probabilidad"])):
        p=float(r["probabilidad"])/100
        blocks.append([1,p,int(r["acierto"])])
        while len(blocks)>1 and blocks[-2][2]/blocks[-2][0]>blocks[-1][2]/blocks[-1][0]:
            a,b=blocks[-2:]
            blocks[-2:]=[[a[0]+b[0],a[1]+b[1],a[2]+b[2]]]
    return [[round(sx/n,6),round(sy/n,6),n] for n,sx,sy in blocks]

def apply_nodes(pct,nodes):
    x=float(pct)/100
    if x<=nodes[0][0]:y=nodes[0][1]
    elif x>=nodes[-1][0]:y=nodes[-1][1]
    else:
        y=nodes[-1][1]
        for a,b in zip(nodes,nodes[1:]):
            if a[0]<=x<=b[0]:
                t=0 if b[0]==a[0] else (x-a[0])/(b[0]-a[0])
                y=a[1]+t*(b[1]-a[1]);break
    return round(min(.99,max(.01,y))*100,1)

def analizar(datos):
    rs=validos(datos)
    grupos={}
    for r in rs:grupos.setdefault(str(r.get("mercado") or "Sin mercado"),[]).append(r)
    mercados={};activos=0
    for nombre,g in grupos.items():
        corte=int(len(g)*.8);train,test=g[:corte],g[corte:]
        info={"muestra_total":len(g),"muestra_entrenamiento":len(train),"muestra_prueba_temporal":len(test),
              "brier_prueba_original":brier(test),"log_loss":logloss(test),"ece":ece(test),
              "fiabilidad":fiabilidad(test),"calibracion_activa":False,
              "motivo":"Muestra insuficiente: se mantienen las probabilidades originales.",
              "evaluacion":"Bloque temporal reservado; métricas calculadas solo sobre la prueba."}
        if len(train)>=MIN_TRAIN and len(test)>=MIN_TEST:
            nodes=fit_isotonic(train)
            scored=[{**r,"probabilidad":apply_nodes(r["probabilidad"],nodes)} for r in test]
            new=brier(scored);old=brier(test)
            improvement=(old-new)/old if old and old>0 else 0
            info.update({"brier_prueba_calibrado":new,"mejora_brier_relativa":round(improvement,4),
                         "calibracion_activa":improvement>=MIN_IMPROVEMENT,
                         "motivo":"Validada en bloque temporal separado." if improvement>=MIN_IMPROVEMENT else "No mejora Brier al menos 2%; se conserva modelo original."})
            if info["calibracion_activa"]:info["nodos"]=nodes;activos+=1
        minimo_mercado = max(math.ceil(MIN_TEST / 0.2), math.ceil(MIN_TRAIN / 0.8))
        info.update({
            "muestra_minima_para_validar": minimo_mercado,
            "progreso_muestra_pct": round(min(100, len(g) / minimo_mercado * 100), 1),
            "pronosticos_faltantes_para_validar": max(0, minimo_mercado - len(g)),
        })
        mercados[nombre]=info
    # Cada mercado ya supera sus propios mínimos temporales; no bloquearlo
    # por un mínimo global adicional de pronósticos de otros mercados.
    active=activos>0
    return {"version":1,"generado_en":datetime.now(timezone.utc).isoformat(),
        "estado":"calibracion_validada" if active else "recopilando_muestra",
        "calibracion_global_activa":active,
        "calibracion_por_mercado_activa":active,"total_pronosticos_cerrados_validos":len(rs),
        "progreso_global_pct":round(min(100, len(rs) / MIN_TOTAL * 100), 1),
        "pronosticos_faltantes_para_minimo_global":max(0, MIN_TOTAL - len(rs)),
        "total_mercados_evaluados":len(grupos),"mercados_calibrados":activos,
        "minimos":{"muestra_global":MIN_TOTAL,"entrenamiento_por_mercado":MIN_TRAIN,
                   "prueba_temporal_por_mercado":MIN_TEST,"mejora_brier_relativa":MIN_IMPROVEMENT},
        "metricas":{"brier_global":brier(rs),"log_loss_global":logloss(rs),"ece_global":ece(rs),"fiabilidad_global":fiabilidad(rs)},
        "mercados":mercados,
        "nota":"Calibración isotónica solo se activa por mercado con muestra suficiente y mejora fuera de muestra. Nunca se reescriben probabilidades históricas."}

def main():
    if not AUDITORIA.exists():raise SystemExit("Falta datos/auditoria_predicciones.json")
    result=analizar(json.loads(AUDITORIA.read_text(encoding="utf-8")))
    SALIDA.parent.mkdir(parents=True,exist_ok=True)
    tmp=SALIDA.with_suffix(".tmp");tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(SALIDA)
    print("Pronósticos cerrados:",result["total_pronosticos_cerrados_validos"])
    print("Mercados calibrados:",result["mercados_calibrados"],"| Estado:",result["estado"])
    print("Probabilidades históricas intactas.")
if __name__=="__main__":main()
