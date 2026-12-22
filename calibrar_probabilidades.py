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
MIN_PREDICTIVE_TEST=100
MIN_PREDICTIVE_SKILL=0.02
MIN_PREDICTIVE_ECE=0.08
MIN_HIGH_PROB_SAMPLE=30
MIN_HIGH_PROB_HIT=65.0
MAX_HIGH_PROB_GAP_PP=10.0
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

def registros_backtest(datos):
    """Convierte uno o varios backtests walk-forward en observaciones por mercado.

    Los mercados se agrupan después por su nombre canónico y cada fixture/mercado
    se cuenta una sola vez, aunque aparezca en más de un archivo de backtest.
    """
    fuentes = datos if isinstance(datos, (list, tuple)) else [datos]
    salida = []
    vistos = set()
    for indice, fuente in enumerate(fuentes):
        if not isinstance(fuente, dict) or "walk-forward" not in str(fuente.get("metodo", "")).lower():
            continue
        registros = fuente.get("registros", [])
        if not isinstance(registros, list):
            continue
        nombre_fuente = str(fuente.get("fuente") or (
            "backtest_historico" if indice == 0 else "backtest_estadisticas"
        ))
        for partido in registros:
            if not isinstance(partido, dict):
                continue
            fixture = str(partido.get("fixture_id") or "").strip()
            fecha_partido = partido.get("fecha")
            probabilidades = partido.get("probabilidades")
            resultados = partido.get("resultados")
            if not fixture or not fecha_partido or not isinstance(probabilidades, dict) or not isinstance(resultados, dict):
                continue
            elegibilidad = partido.get("elegibilidad_publicacion")
            elegibilidad = elegibilidad if isinstance(elegibilidad, dict) else {}
            for mercado, probabilidad in probabilidades.items():
                acierto = resultados.get(mercado)
                if not isinstance(acierto, bool) or not isinstance(probabilidad, (int, float)) or isinstance(probabilidad, bool):
                    continue
                if not 0 < float(probabilidad) < 100:
                    continue
                clave = (fixture, str(mercado))
                if clave in vistos:
                    continue
                vistos.add(clave)
                salida.append({
                    "fixture_id": fixture,
                    "mercado": str(mercado),
                    "probabilidad": float(probabilidad),
                    "acierto": acierto,
                    "estado": "Acertada" if acierto else "Fallida",
                    "fecha": fecha_partido,
                    "evaluado_en": fecha_partido,
                    "generada_en": fecha_partido,
                    "fuente": "backtest_walk_forward",
                    "fuente_backtest": nombre_fuente,
                    "elegibilidad_publicacion": elegibilidad.get(str(mercado)),
                    "elegible_publicacion": (
                        elegibilidad.get(str(mercado), {}).get("elegible_publicacion")
                        if isinstance(elegibilidad.get(str(mercado)), dict) else None
                    ),
                    "confianza_modelo": (
                        elegibilidad.get(str(mercado), {}).get("confianza_modelo")
                        if isinstance(elegibilidad.get(str(mercado)), dict) else None
                    ),
                    "probabilidad_conservadora": (
                        elegibilidad.get(str(mercado), {}).get("probabilidad_conservadora")
                        if isinstance(elegibilidad.get(str(mercado)), dict) else None
                    ),
                })
    return salida


def analizar(datos, backtest=None):
    rs_backtest=registros_backtest(backtest) if backtest is not None else []
    if rs_backtest:
        rs=validos({"registros":rs_backtest})
        fuente_calibracion="backtest_walk_forward"
    else:
        rs=validos(datos)
        fuente_calibracion="auditoria_real"
    grupos={}
    for r in rs:grupos.setdefault(str(r.get("mercado") or "Sin mercado"),[]).append(r)
    mercados={};activos=0;evaluados_suficientes=0
    for nombre,g in grupos.items():
        corte=int(len(g)*.8)
        fecha_corte = None
        if 0 < corte < len(g):
            fecha_corte=fecha(g[corte].get("evaluado_en") or g[corte].get("fecha"))
            train=[r for r in g if fecha(r.get("evaluado_en") or r.get("fecha")) < fecha_corte]
            test=[r for r in g if fecha(r.get("evaluado_en") or r.get("fecha")) >= fecha_corte]
        else:
            train,test=[],g
        info={"muestra_total":len(g),"muestra_entrenamiento":len(train),"muestra_prueba_temporal":len(test),
              "brier_prueba_original":brier(test),"log_loss":logloss(test),"ece":ece(test),
              "fiabilidad":fiabilidad(test),"calibracion_activa":False,
              "motivo":"Muestra insuficiente: se mantienen las probabilidades originales.",
              "evaluacion":"Bloque temporal reservado; métricas calculadas solo sobre la prueba."}
        if len(train)>=MIN_TRAIN and len(test)>=MIN_TEST:
            evaluados_suficientes+=1
            nodes=fit_isotonic(train)
            scored=[{**r,"probabilidad":apply_nodes(r["probabilidad"],nodes)} for r in test]
            new=brier(scored);old=brier(test)
            improvement=(old-new)/old if old and old>0 else 0
            info.update({"brier_prueba_calibrado":new,"mejora_brier_relativa":round(improvement,4),
                         "calibracion_activa":improvement>=MIN_IMPROVEMENT,
                         "motivo":"Validada en bloque temporal separado." if improvement>=MIN_IMPROVEMENT else "No mejora Brier al menos 2%; se conserva modelo original."})
            if info["calibracion_activa"]:info["nodos"]=nodes;activos+=1
        # Mantener todo el holdout para diagnóstico/calibración. La validación
        # de rendimiento de publicación se calcula solo sobre picks elegibles.
        tiene_metadata_publicacion = any(r.get("elegible_publicacion") is not None for r in g)
        test_publicables = (
            [r for r in test if r.get("elegible_publicacion") is True]
            if tiene_metadata_publicacion else test
        )
        train_publicables = (
            [r for r in train if r.get("elegible_publicacion") is True]
            if tiene_metadata_publicacion else train
        )

        # La validación predictiva conserva el holdout estándar del 20%.
        # Solo si no alcanza 100 observaciones elegibles se amplía al 25%,
        # manteniendo el orden cronológico y un bloque de entrenamiento previo.
        # No se cambian los umbrales de habilidad, ECE ni fiabilidad.
        train_predictivo = train
        test_predictivo = test
        train_predictivo_publicables = train_publicables
        test_predictivo_publicables = test_publicables
        fecha_corte_predictiva = fecha_corte
        prueba_predictiva_ampliada = False
        if len(test_publicables) < MIN_PREDICTIVE_TEST and len(g) > 1:
            corte_ampliado = int(len(g) * 0.75)
            if 0 < corte_ampliado < len(g):
                fecha_corte_ampliada = fecha(
                    g[corte_ampliado].get("evaluado_en") or g[corte_ampliado].get("fecha")
                )
                train_ampliado = [
                    r for r in g
                    if fecha(r.get("evaluado_en") or r.get("fecha")) < fecha_corte_ampliada
                ]
                test_ampliado = [
                    r for r in g
                    if fecha(r.get("evaluado_en") or r.get("fecha")) >= fecha_corte_ampliada
                ]
                train_ampliado_publicables = (
                    [r for r in train_ampliado if r.get("elegible_publicacion") is True]
                    if tiene_metadata_publicacion else train_ampliado
                )
                test_ampliado_publicables = (
                    [r for r in test_ampliado if r.get("elegible_publicacion") is True]
                    if tiene_metadata_publicacion else test_ampliado
                )
                if (
                    len(train_ampliado) >= MIN_TRAIN
                    and len(test_ampliado_publicables) >= MIN_PREDICTIVE_TEST
                ):
                    train_predictivo = train_ampliado
                    test_predictivo = test_ampliado
                    train_predictivo_publicables = train_ampliado_publicables
                    test_predictivo_publicables = test_ampliado_publicables
                    fecha_corte_predictiva = fecha_corte_ampliada
                    prueba_predictiva_ampliada = True

        test_publicados_ajustados = [
            {**r, "probabilidad": float(
                r.get("probabilidad_conservadora")
                if r.get("probabilidad_conservadora") is not None else r["probabilidad"]
            )}
            for r in test_predictivo_publicables
        ]
        # La tasa base se estima SOLO con entrenamiento. Usar los resultados
        # del bloque de prueba para construir la referencia introduciría fuga.
        base_rate = (
            sum(int(r["acierto"]) for r in train_predictivo_publicables)
            / len(train_predictivo_publicables)
            if train_predictivo_publicables else None
        )
        brier_base = (
            sum((base_rate - int(r["acierto"])) ** 2 for r in test_predictivo_publicables)
            / len(test_predictivo_publicables)
            if test_predictivo_publicables and base_rate is not None else None
        )
        brier_original_publicable = brier(test_predictivo_publicables)
        brier_publicado = brier(test_publicados_ajustados)
        skill_brier = (
            1 - brier_publicado / brier_base
            if brier_base is not None and brier_base > 0 and brier_publicado is not None
            else None
        )
        alta = [r for r in test_publicados_ajustados if float(r["probabilidad"]) >= 65]
        alta_n = len(alta)
        alta_acierto = (
            sum(int(r["acierto"]) for r in alta) / alta_n * 100
            if alta_n else None
        )
        alta_prob_media = (
            sum(float(r["probabilidad"]) for r in alta) / alta_n
            if alta_n else None
        )
        brecha_alta = (
            alta_acierto - alta_prob_media
            if alta_acierto is not None and alta_prob_media is not None else None
        )
        ece_test = ece(test_publicados_ajustados)
        validacion_predictiva = bool(
            len(test_predictivo_publicables) >= MIN_PREDICTIVE_TEST
            and skill_brier is not None and skill_brier >= MIN_PREDICTIVE_SKILL
            and ece_test is not None and ece_test <= MIN_PREDICTIVE_ECE
            and alta_n >= MIN_HIGH_PROB_SAMPLE
            and alta_acierto is not None and alta_acierto >= MIN_HIGH_PROB_HIT
            and brecha_alta is not None and abs(brecha_alta) <= MAX_HIGH_PROB_GAP_PP
        )
        info.update({
            "muestra_prueba_elegible_publicacion": len(test_predictivo_publicables),
            "muestra_entrenamiento_elegible_publicacion": len(train_predictivo_publicables),
            "prueba_predictiva_ampliada": prueba_predictiva_ampliada,
            "fraccion_prueba_predictiva": 0.25 if prueba_predictiva_ampliada else 0.20,
            "fecha_corte_prueba_predictiva": (
                fecha_corte_predictiva.isoformat() if fecha_corte_predictiva else None
            ),
            "tasa_base_entrenamiento_pct": round(base_rate * 100, 2) if base_rate is not None else None,
            "usa_filtro_elegibilidad_publicacion": tiene_metadata_publicacion,
            "brier_original_prueba_publicable": brier_original_publicable,
            "brier_probabilidad_conservadora_publicada": brier_publicado,
            "brier_referencia_tasa_base": round(brier_base, 6) if brier_base is not None else None,
            "skill_brier_vs_tasa_base": round(skill_brier, 4) if skill_brier is not None else None,
            "ece_prueba_original": ece_test,
            "muestra_probabilidad_65_o_mas": alta_n,
            "acierto_probabilidad_65_o_mas_pct": round(alta_acierto, 1) if alta_acierto is not None else None,
            "probabilidad_media_65_o_mas_pct": round(alta_prob_media, 1) if alta_prob_media is not None else None,
            "brecha_acierto_vs_probabilidad_65_o_mas_pp": round(brecha_alta, 1) if brecha_alta is not None else None,
            "validacion_predictiva_activa": validacion_predictiva,
            "motivo_validacion_predictiva": (
                "Modelo original supera referencia temporal y controles de fiabilidad."
                if validacion_predictiva else
                "No supera todos los controles de habilidad predictiva, ECE y muestra en el bloque temporal."
            ),
        })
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
    if active:
        estado_global="calibracion_validada"
        motivo_global="Al menos un mercado superó la prueba temporal y la mejora mínima del Brier."
    elif evaluados_suficientes:
        estado_global="calibracion_no_validada"
        motivo_global="La muestra es suficiente, pero ningún mercado mejoró el Brier al menos 2% fuera de muestra."
    else:
        estado_global="recopilando_muestra"
        motivo_global="Aún faltan observaciones válidas para completar entrenamiento y prueba temporal por mercado."
    return {"version":1,"generado_en":datetime.now(timezone.utc).isoformat(),
        "fuente_calibracion":fuente_calibracion,
        "fuentes_backtest":sorted({r.get("fuente_backtest") for r in rs_backtest if r.get("fuente_backtest")}),
        "estado":estado_global,
        "motivo_global":motivo_global,
        "mercados_evaluados_con_muestra_suficiente":evaluados_suficientes,
        "calibracion_global_activa":active,
        "calibracion_por_mercado_activa":active,
        "validacion_predictiva_global_activa":any(x.get("validacion_predictiva_activa") for x in mercados.values()),
        "mercados_validados_predictivamente":[n for n,x in mercados.items() if x.get("validacion_predictiva_activa")],
        "total_pronosticos_cerrados_validos":len(rs),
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
    auditoria=json.loads(AUDITORIA.read_text(encoding="utf-8"))
    rutas_backtest = (
        Path("datos/backtest_historico.json"),
        Path("datos/backtest_estadisticas.json"),
    )
    backtests = []
    for ruta in rutas_backtest:
        if not ruta.exists():
            continue
        datos_backtest = json.loads(ruta.read_text(encoding="utf-8"))
        if isinstance(datos_backtest, dict):
            datos_backtest.setdefault("fuente", ruta.stem)
        backtests.append(datos_backtest)
    result=analizar(auditoria,backtests if backtests else None)
    SALIDA.parent.mkdir(parents=True,exist_ok=True)
    tmp=SALIDA.with_suffix(".tmp");tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(SALIDA)
    print("Fuente de calibración:",result["fuente_calibracion"], "| Backtests:", ", ".join(result.get("fuentes_backtest", [])) or "ninguno")
    print("Pronósticos cerrados:",result["total_pronosticos_cerrados_validos"])
    print("Mercados calibrados:",result["mercados_calibrados"],"| Estado:",result["estado"])
    print("Probabilidades históricas intactas.")
if __name__=="__main__":main()
