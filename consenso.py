#!/usr/bin/env python3
"""Consenso experimental sin modificar fuentes, cuotas ni Telegram."""
import argparse
import math
from collections import defaultdict
from aprendizaje_nebula_v5 import (MERCADOS, normalizar, numero, probabilidad, cargar_json, escribir_atomico, cerrar_registros, resultado_binario, preferir_registro, deduplicar_registros, construir_mapa_resultados, VERSION)
from evaluacion_walk_forward import fecha as fecha_oos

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

def leer_vortex_auditoria(data):
    """Normaliza la auditoría productiva de VORTEX como evidencia histórica OOS."""
    if not isinstance(data, dict) or not isinstance(data.get("registros"), list):
        raise ValueError("Auditoría VORTEX inválida: falta registros")
    salida = []
    for r in data["registros"]:
        if not isinstance(r, dict):
            continue
        fixture_id = r.get("fixture_id")
        mercado = normalizar(r.get("mercado"))
        p = numero(r.get("probabilidad"))
        generada = r.get("generada_en")
        evaluada = r.get("evaluado_en")
        acierto = r.get("acierto")
        if fixture_id in (None, "") or mercado not in MERCADOS:
            continue
        if p is None or not 0 <= p <= 100 or not isinstance(acierto, bool):
            continue
        # Solo pronósticos con generación y evaluación observadas, ambas con zona horaria.
        if fecha_oos(generada) is None or fecha_oos(evaluada) is None:
            continue
        if fecha_oos(evaluada) <= fecha_oos(generada):
            continue
        salida.append({
            "fixture_id": str(fixture_id),
            "mercado": mercado,
            "probabilidad": p,
            "resultado": int(acierto),
            "fecha": generada,
            "fecha_resultado": evaluada,
        })
    salida, conflictos = deduplicar_registros(
        salida, lambda r: (str(r.get("fixture_id")), normalizar(r.get("mercado")))
    )
    return salida, conflictos


def combinar(vortex, nebula, aprendizaje, historico=None, fixtures_conflictivos=None, vortex_historico=None):
    if not isinstance(aprendizaje,dict) or not isinstance(aprendizaje.get("resumen"),dict): raise ValueError("Aprendizaje inválido")
    metricas = aprendizaje["resumen"].get("mercados", {})
    if not isinstance(metricas, dict):
        metricas = {}
    v, n = {}, {}
    conflictos_vortex = conflictos_nebula = []
    # Cerrar primero y excluir claves cuyos duplicados tienen resultados incompatibles.
    vortex = cerrar_registros(vortex, historico or {}, fixtures_conflictivos)
    vortex_validado = []
    for r in vortex:
        if not isinstance(r, dict) or normalizar(r.get("mercado")) not in MERCADOS or r.get("fixture_id") in (None, ""):
            continue
        p = numero(r.get("probabilidad"))
        if p is None or not 0 <= p <= 100:
            continue
        vortex_validado.append({**r, "fixture_id": str(r["fixture_id"]), "probabilidad": p})
    vortex = vortex_validado
    vortex, conflictos_vortex = deduplicar_registros(
        vortex, lambda r: (str(r.get("fixture_id")), normalizar(r.get("mercado")))
    )
    for r in vortex:
        m = normalizar(r.get("mercado"))
        v[(str(r["fixture_id"]), m)] = r
    nebula = cerrar_registros([r for r in nebula if isinstance(r,dict) and r.get("modelo_version")==VERSION and r.get("tipo_registro") not in ("LEGADO_NO_INDEPENDIENTE","VERSION_ANTERIOR_NO_ENTRENABLE")], historico or {}, fixtures_conflictivos)
    nebula = [r for r in nebula if normalizar(r.get("mercado")) in MERCADOS and r.get("fixture_id") not in (None, "") and probabilidad(r) is not None]
    nebula, conflictos_nebula = deduplicar_registros(
        nebula, lambda r: (str(r.get("fixture_id")), normalizar(r.get("mercado")))
    )
    for r in nebula:
        m = normalizar(r.get("mercado"))
        p = probabilidad(r)
        if p is not None and 0 <= p <= 100:
            n[(str(r.get("fixture_id")), m)] = r
    # La comparación OOS usa la auditoría de VORTEX, no el feed activo
    # datos/predicciones.json, que contiene oportunidades actuales y no historial completo.
    historico_vortex = []
    if isinstance(vortex_historico, list):
        historico_vortex = [
            r for r in vortex_historico
            if isinstance(r, dict)
            and str(r.get("fixture_id") or "") != ""
            and normalizar(r.get("mercado")) in MERCADOS
            and resultado_binario(r.get("resultado"))
            and numero(r.get("probabilidad")) is not None
            and fecha_oos(r.get("fecha")) is not None
            and fecha_oos(r.get("fecha_resultado")) is not None
        ]
    historico_vortex, conflictos_historico_vortex = deduplicar_registros(
        historico_vortex,
        lambda r: (str(r.get("fixture_id")), normalizar(r.get("mercado")))
    )
    vh = {
        (str(r["fixture_id"]), normalizar(r["mercado"])): r
        for r in historico_vortex
    }
    # Comparación emparejada sobre los mismos fixtures cerrados, nunca muestras independientes.
    pares = defaultdict(list)
    for k in v.keys() & n.keys():
        a,b = v[k],n[k]
        if resultado_binario(a.get("resultado")) and resultado_binario(b.get("resultado")) and a.get("resultado")==b.get("resultado"):
            pares[k[1]].append(((a["probabilidad"]/100-a["resultado"])**2,(probabilidad(b)/100-b["resultado"])**2))
    diagnostico_pareado = {}
    for mercado, muestra in pares.items():
        diagnostico_pareado[mercado] = {"muestra":len(muestra),"brier_vortex":sum(x[0] for x in muestra)/len(muestra),"brier_nebula_original":sum(x[1] for x in muestra)/len(muestra)}
    oos = aprendizaje["resumen"].get("walk_forward", {})
    oos = oos.get("registros_oos", []) if isinstance(oos, dict) else []
    comparaciones = defaultdict(list)
    if isinstance(oos, list):
        for fila in oos:
            if not isinstance(fila, dict):
                continue
            clave = (str(fila.get("fixture_id")), normalizar(fila.get("mercado")))
            a = vh.get(clave)
            t_nebula = fecha_oos(fila.get("fecha_prediccion"))
            t_vortex = fecha_oos(a.get("fecha")) if a else None
            if (
                not a or t_nebula is None or t_vortex is None
                or t_vortex > t_nebula
                or not resultado_binario(fila.get("resultado"))
                or a.get("resultado") != fila["resultado"]
            ):
                continue
            ps = [numero(a.get("probabilidad")), numero(fila.get("probabilidad_original"))*100 if numero(fila.get("probabilidad_original")) is not None else None, numero(fila.get("probabilidad_calibrada_oos"))*100 if numero(fila.get("probabilidad_calibrada_oos")) is not None else None]
            if any(p is None or not 0 <= p <= 100 for p in ps):
                continue
            comparaciones[clave[1]].append((ps, fila["resultado"]))
    def evaluar_pareado(filas):
        salida = {"muestra":len(filas)}
        for i, nombre in enumerate(("vortex","nebula_original","nebula_calibrada_oos")):
            if not filas:
                salida[nombre] = {"brier":None,"log_loss":None}
                continue
            probabilidades = [ps[i]/100 for ps,y in filas]
            resultados = [y for ps,y in filas]
            salida[nombre] = {
                "brier":sum((p-y)**2 for p,y in zip(probabilidades,resultados))/len(filas),
                "log_loss":sum(-y*math.log(max(1e-6,p))-(1-y)*math.log(max(1e-6,1-p)) for p,y in zip(probabilidades,resultados))/len(filas)}
        return salida
    diagnostico_oos = {m:evaluar_pareado(filas) for m,filas in comparaciones.items()}
    registros = []
    for k in sorted(v.keys() | n.keys()):
        a,b = v.get(k),n.get(k)
        pv = a["probabilidad"] if a else None
        pn = probabilidad(b) if b else None
        pn_ajustada = numero(b.get("probabilidad_aprendizaje_v5")) if b else None
        if pn_ajustada is None or not 0 <= pn_ajustada <= 100: pn_ajustada = pn
        muestra = pares[k[1]]
        muestra_oos = comparaciones[k[1]]
        w = 0
        if len(muestra_oos) >= 30 and isinstance(metricas.get(k[1]), dict) and metricas[k[1]].get("listo_para_consenso"):
            bv = sum((ps[0]/100)**2 if y == 0 else (1-ps[0]/100)**2 for ps, y in muestra_oos) / len(muestra_oos)
            bn = sum((ps[2]/100)**2 if y == 0 else (1-ps[2]/100)**2 for ps, y in muestra_oos) / len(muestra_oos)
            if bn <= bv + .01:
                w = min(.25, .25*(len(muestra_oos)-30)/70)
        if pv is not None and pn is not None: pc = (1-w)*pv+w*pn_ajustada
        else: pc = pv if pv is not None else pn_ajustada
        if pv is not None and pn is not None:
            if abs(pv-pn) >= 8:
                estado = "DESACUERDO"
            elif pv >= 70 and pn >= 70:
                estado = "CONSENSO_ALTO"
            elif pv >= 65 and pn >= 65:
                estado = "CONSENSO_MEDIO"
            else:
                estado = "CONSENSO_BAJO"
        elif pv is not None:
            estado = "VORTEX_SOLO" if pv >= 65 else "DEBAJO_UMBRAL"
        elif pn is not None:
            estado = "NEBULA_SOLO" if pn >= 65 else "DEBAJO_UMBRAL"
        else:
            estado = "DEBAJO_UMBRAL"
        registros.append({"fixture_id":k[0],"mercado":k[1],"probabilidad_vortex":pv,"probabilidad_nebula":pn,"probabilidad_nebula_ajustada":pn_ajustada,"probabilidad_consenso":round(pc,2),"peso_nebula":w,"muestra_pareada":len(muestra),"muestra_pareada_oos":len(muestra_oos),"estado":estado})
    return {"modo":"sombra","interviene_en_predicciones_oficiales":False,"envia_telegram":False,"diagnostico_pareado_oos":diagnostico_oos,"diagnostico_pareado_original":diagnostico_pareado,"duplicados_conflictivos_vortex":len(conflictos_vortex),"duplicados_conflictivos_nebula":len(conflictos_nebula),"duplicados_conflictivos_historico_vortex":len(conflictos_historico_vortex),"registros":registros}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--vortex",default="datos/predicciones.json")
    p.add_argument("--nebula",default="datos/cerebro_sombra.json")
    p.add_argument("--ajustadas",default="datos/cerebro_aprendizaje_v5_predicciones.json")
    p.add_argument("--aprendizaje",default="datos/cerebro_aprendizaje_v5.json")
    p.add_argument("--historico",default="datos/historico_resultados.json")
    p.add_argument("--vortex-historico",default="datos/auditoria_predicciones.json")
    p.add_argument("--salida",default="datos/consenso.json")
    a=p.parse_args()
    nd=cargar_json(a.nebula)
    adj=cargar_json(a.ajustadas)
    if not isinstance(nd,dict) or not isinstance(nd.get("pronosticos"),list) or not isinstance(adj,dict) or not isinstance(adj.get("pendientes"),list): raise ValueError("NÉBULA inválida")
    ajustes={(str(r.get("fixture_id")),normalizar(r.get("mercado"))):r.get("probabilidad_aprendizaje_v5") for r in adj["pendientes"] if isinstance(r,dict)}
    registros=[{**r,"probabilidad_aprendizaje_v5":ajustes.get((str(r.get("fixture_id")),normalizar(r.get("mercado"))))} for r in nd["pronosticos"] if isinstance(r,dict)]
    hist=cargar_json(a.historico)
    if not isinstance(hist,dict) or not isinstance(hist.get("partidos"),list): raise ValueError("Histórico inválido")
    resultados, conflictos=construir_mapa_resultados(hist["partidos"])
    registros=cerrar_registros(registros,resultados,conflictos)
    vortex=cerrar_registros(leer_vortex(cargar_json(a.vortex)),resultados,conflictos)
    vortex_historico, _ = leer_vortex_auditoria(cargar_json(a.vortex_historico))
    escribir_atomico(
        a.salida,
        combinar(
            vortex, registros, cargar_json(a.aprendizaje), resultados, conflictos,
            vortex_historico=vortex_historico,
        ),
    )

if __name__=="__main__": main()
