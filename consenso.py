#!/usr/bin/env python3
"""Consenso experimental sin modificar fuentes, cuotas ni Telegram."""
import argparse
from collections import defaultdict
from aprendizaje_nebula_v5 import (MERCADOS, normalizar, numero, probabilidad, cargar_json, escribir_atomico, cerrar_registros, resultado_binario, preferir_registro, VERSION)

def leer_vortex(data):
    if not isinstance(data, dict):
        raise ValueError("VORTEX inválido")
    salida = []
    # Esquema actual de datos/predicciones.json: oportunidades planas.
    oportunidades_directas = data.get("oportunidades")
    if isinstance(oportunidades_directas, list):
        for r in oportunidades_directas:
            if not isinstance(r, dict):
                continue
            fixture_id = r.get("fixture_id")
            p = numero(r.get("probabilidad"))
            if fixture_id not in (None, "") and p is not None and 0 <= p <= 100:
                salida.append({**r, "fixture_id": str(fixture_id), "probabilidad": p})
        return salida
    # Compatibilidad con formato previo: predicciones + selector_oportunidades.
    partidos = data.get("predicciones")
    if not isinstance(partidos, list):
        raise ValueError("VORTEX inválido: falta oportunidades o predicciones")
    for partido in partidos:
        if not isinstance(partido, dict):
            continue
        fixture_id = partido.get("fixture_id")
        oportunidades = partido.get("selector_oportunidades", [])
        if fixture_id in (None, "") or not isinstance(oportunidades, list):
            continue
        for r in oportunidades:
            if not isinstance(r, dict):
                continue
            p = numero(r.get("probabilidad"))
            if p is not None and 0 <= p <= 100:
                salida.append({**partido, **r, "fixture_id": str(fixture_id), "probabilidad": p})
    return salida

def combinar(vortex, nebula, aprendizaje, historico=None):
    if not isinstance(aprendizaje,dict) or not isinstance(aprendizaje.get("resumen"),dict): raise ValueError("Aprendizaje inválido")
    metricas = aprendizaje["resumen"].get("mercados", {})
    if not isinstance(metricas, dict):
        metricas = {}
    v, n = {}, {}
    # Cerrar primero y construir después los índices: cerrar_registros devuelve copias.
    vortex = cerrar_registros(vortex, historico or {})
    for r in vortex:
        m = normalizar(r.get("mercado"))
        if m in MERCADOS and r.get("fixture_id") not in (None, ""):
            k = (str(r["fixture_id"]), m)
            v[k] = preferir_registro(v[k], r) if k in v else r
    nebula = cerrar_registros([r for r in nebula if isinstance(r,dict) and r.get("modelo_version")==VERSION and r.get("tipo_registro") not in ("LEGADO_NO_INDEPENDIENTE","VERSION_ANTERIOR_NO_ENTRENABLE")], historico or {})
    for r in nebula:
        m = normalizar(r.get("mercado"))
        p = probabilidad(r)
        if m in MERCADOS and r.get("fixture_id") not in (None, "") and p is not None and 0 <= p <= 100:
            k = (str(r["fixture_id"]), m)
            n[k] = preferir_registro(n[k], r) if k in n else r
    # Comparación emparejada sobre los mismos fixtures cerrados, nunca muestras independientes.
    pares = defaultdict(list)
    for k in v.keys() & n.keys():
        a,b = v[k],n[k]
        if resultado_binario(a.get("resultado")) and resultado_binario(b.get("resultado")) and a.get("resultado")==b.get("resultado"):
            pares[k[1]].append(((a["probabilidad"]/100-a["resultado"])**2,(probabilidad(b)/100-b["resultado"])**2))
    registros = []
    for k in sorted(v.keys() | n.keys()):
        a,b = v.get(k),n.get(k)
        pv = a["probabilidad"] if a else None
        pn = probabilidad(b) if b else None
        pn_ajustada = numero(b.get("probabilidad_aprendizaje_v5")) if b else None
        if pn_ajustada is None or not 0 <= pn_ajustada <= 100: pn_ajustada = pn
        muestra = pares[k[1]]
        w = 0
        if len(muestra)>=30 and isinstance(metricas.get(k[1]), dict) and metricas[k[1]].get("listo_para_consenso"):
            bv = sum(x[0] for x in muestra)/len(muestra)
            bn = sum(x[1] for x in muestra)/len(muestra)
            if bn <= bv + .01: w = min(.25,.25*(len(muestra)-30)/70)
        if pv is not None and pn is not None: pc = (1-w)*pv+w*pn_ajustada
        else: pc = pv if pv is not None else pn_ajustada
        if pv is not None and pn is not None and abs(pv-pn)>=8: estado="DESACUERDO"
        elif pv is not None and pn is not None and pv>=70 and pn>=70: estado="CONSENSO_ALTO"
        elif pv is not None and pv>=65: estado="VORTEX_SOLO"
        elif pn is not None and pn>=65: estado="NEBULA_SOLO"
        else: estado="DEBAJO_UMBRAL"
        registros.append({"fixture_id":k[0],"mercado":k[1],"probabilidad_vortex":pv,"probabilidad_nebula":pn,"probabilidad_nebula_ajustada":pn_ajustada,"probabilidad_consenso":round(pc,2),"peso_nebula":w,"muestra_pareada":len(muestra),"estado":estado})
    return {"modo":"sombra","interviene_en_predicciones_oficiales":False,"envia_telegram":False,"registros":registros}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--vortex",default="datos/predicciones.json")
    p.add_argument("--nebula",default="datos/cerebro_sombra.json")
    p.add_argument("--ajustadas",default="datos/cerebro_aprendizaje_v5_predicciones.json")
    p.add_argument("--aprendizaje",default="datos/cerebro_aprendizaje_v5.json")
    p.add_argument("--historico",default="datos/historico_resultados.json")
    p.add_argument("--salida",default="datos/consenso.json")
    a=p.parse_args()
    nd=cargar_json(a.nebula)
    adj=cargar_json(a.ajustadas)
    if not isinstance(nd,dict) or not isinstance(nd.get("pronosticos"),list) or not isinstance(adj,dict) or not isinstance(adj.get("pendientes"),list): raise ValueError("NÉBULA inválida")
    ajustes={(str(r.get("fixture_id")),normalizar(r.get("mercado"))):r.get("probabilidad_aprendizaje_v5") for r in adj["pendientes"] if isinstance(r,dict)}
    registros=[{**r,"probabilidad_aprendizaje_v5":ajustes.get((str(r.get("fixture_id")),normalizar(r.get("mercado"))))} for r in nd["pronosticos"] if isinstance(r,dict)]
    hist=cargar_json(a.historico)
    if not isinstance(hist,dict) or not isinstance(hist.get("partidos"),list): raise ValueError("Histórico inválido")
    resultados={str(r["fixture_id"]):r for r in hist["partidos"] if isinstance(r,dict) and "fixture_id" in r}
    escribir_atomico(a.salida,combinar(leer_vortex(cargar_json(a.vortex)),registros,cargar_json(a.aprendizaje),resultados))

if __name__=="__main__": main()
