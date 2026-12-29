#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backtest walk-forward independiente para mercados estadísticos VORTEX AI."""
import json, math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import motor_predicciones as motor

ENTRADA=Path("datos/historico_resultados.json")
SALIDA=Path("datos/backtest_estadisticas.json")
MUESTRA_MINIMA_MERCADO=100
BRIER_MAXIMO_MERCADO=0.20
ECE_MAXIMO_MERCADO=0.08
CAMPOS={
 "tarjetas_amarillas":("amarillas","Tarjetas amarillas",(3.5,4.5,5.5,6.5,7.5)),
 "tiros_a_puerta":("tiros_arco","disparos a puerta",(7.5,8.5,9.5,10.5,11.5,12.5)),
 "tiros_totales":("tiros_totales","tiros totales",(18.5,20.5,22.5,24.5,26.5,28.5)),
 "faltas":("faltas","faltas",(18.5,20.5,22.5,24.5,26.5,28.5,30.5)),
}

def fecha_utc(valor):
 if isinstance(valor, datetime):
  dato=valor
 else:
  try:dato=datetime.fromisoformat(str(valor).replace("Z","+00:00"))
  except (TypeError,ValueError,OverflowError):return None
 if dato.tzinfo is None or dato.utcoffset() is None:return None
 return dato.astimezone(timezone.utc)

def timestamp_disponibilidad_estadisticas(fila, campo=None):
 """Devuelve cuándo estuvieron disponibles los dos valores de un mercado.

 La disponibilidad se registra por lado y campo. Si falta un lado, el campo
 o el mapa completo, la muestra se excluye: una fecha genérica no demuestra
 cuándo estuvieron disponibles ambos valores.
 """
 if not isinstance(fila, dict):
  return None
 mapa = fila.get("estadisticas_disponibilidad")
 if campo and isinstance(mapa, dict):
  local_map = mapa.get("local")
  visitante_map = mapa.get("visitante")
  if not isinstance(local_map, dict) or not isinstance(visitante_map, dict):
   return None
  local = fecha_utc(local_map.get(campo))
  visitante = fecha_utc(visitante_map.get(campo))
  if local is not None and visitante is not None:
   return max(local, visitante)
  # Un mapa presente pero incompleto no se puede completar con una fecha genérica.
  return None
 # Los registros heredados sin mapa tampoco prueban disponibilidad por campo.
 return None


def historial_prepartido(historial,kickoff,campo=None):
 """Solo incorpora muestras disponibles por ambos lados antes del kickoff."""
 salida=[]
 for fila in historial:
  if not isinstance(fila,dict):continue
  disponible=timestamp_disponibilidad_estadisticas(fila,campo)
  if disponible is not None and disponible < kickoff:
   salida.append(fila)
 return salida


def valores(partido,campo):
 est=partido.get("estadisticas") or {}
 a=motor.numero((est.get("local") or {}).get(campo))
 b=motor.numero((est.get("visitante") or {}).get(campo))
 return (a,b) if a is not None and b is not None else None

def agregar(equipos,ligas,partido,campo):
 v=valores(partido,campo)
 if v is None:return
 a,b=v;fecha=partido["fecha"]
 lid=str(partido.get("liga_id")) if partido.get("liga_id") is not None else None
 mapa_disponibilidad = partido.get("estadisticas_disponibilidad")
 evidencia = {"estadisticas_disponibilidad": mapa_disponibilidad}
 equipos[str(partido["local_id"])].append({"fecha":fecha,"rol":"local","favor":a,"contra":b,"liga_id":lid,**evidencia})
 equipos[str(partido["visitante_id"])].append({"fecha":fecha,"rol":"visitante","favor":b,"contra":a,"liga_id":lid,**evidencia})
 fila={"fecha":fecha,"local":a,"visitante":b,"total":a+b,**evidencia}
 if lid is not None:ligas[lid].append(fila)
 ligas["__global__"].append(fila)

def metadata_publicacion(muestras, probabilidad):
    """Replica elegibilidad estadística de V17 para evaluación, sin modificarlo."""
    muestras = muestras if isinstance(muestras, dict) else {}
    local = int(muestras.get("local") or 0)
    visitante = int(muestras.get("visitante") or 0)
    referencia = int(muestras.get("referencia") or 0)
    fallback = (
        muestras.get("origen_equipo") == "otras_competiciones_mismo_rol"
        or muestras.get("origen_referencia") == "global"
    )
    if fallback or local < 3 or visitante < 3 or referencia < 8:
        confianza = "Baja"
    elif local >= 8 and visitante >= 8 and referencia >= 30:
        confianza = "Alta"
    else:
        confianza = "Media"
    factor = 0.85 if confianza == "Alta" else 0.75
    ajustada = round(50.0 + (float(probabilidad) - 50.0) * factor, 1)
    elegible = confianza in ("Media", "Alta") and ajustada >= 65.0
    return {
        "origen_muestras": "fallback" if fallback else "misma_competicion_y_rol",
        "confianza_modelo": confianza,
        "probabilidad_original": round(float(probabilidad), 1),
        "probabilidad_conservadora": ajustada,
        "cumple_umbral_individual": bool(elegible),
        "motivo_umbral_individual": "Cumple confianza y probabilidad conservadora mínima de 65%." if elegible
            else "No cumple confianza Media/Alta y probabilidad conservadora mínima de 65%.",
    }


def validar_mercado(resultado):
    """Valida el mercado completo; un umbral individual nunca sustituye esta puerta."""
    resultado = resultado if isinstance(resultado, dict) else {}
    muestra = int(resultado.get("muestra") or 0)
    brier = resultado.get("brier")
    ece = resultado.get("error_calibracion_ece")
    muestra_ok = muestra >= MUESTRA_MINIMA_MERCADO
    brier_ok = isinstance(brier, (int, float)) and math.isfinite(float(brier)) and brier <= BRIER_MAXIMO_MERCADO
    ece_ok = isinstance(ece, (int, float)) and math.isfinite(float(ece)) and ece <= ECE_MAXIMO_MERCADO
    validado = muestra_ok and brier_ok and ece_ok
    motivos = []
    if not muestra_ok: motivos.append("muestra " + str(muestra) + " < " + str(MUESTRA_MINIMA_MERCADO))
    if not brier_ok: motivos.append("Brier ausente o > " + str(BRIER_MAXIMO_MERCADO))
    if not ece_ok: motivos.append("ECE ausente o > " + str(ECE_MAXIMO_MERCADO))
    return {"validado": bool(validado), "muestra_minima_requerida": MUESTRA_MINIMA_MERCADO,
            "brier_maximo": BRIER_MAXIMO_MERCADO, "ece_maximo": ECE_MAXIMO_MERCADO,
            "motivo": "Cumple todas las puertas estadísticas del mercado." if validado else "; ".join(motivos)}

def metricas(obs):
 if not obs:return {"muestra":0,"aciertos":0,"fallos":0,"acierto_pct":None,"brier":None,"log_loss":None,"error_calibracion_ece":None,"bandas_fiabilidad":[],"muestra_suficiente_para_estudio":False}
 n=len(obs);aciertos=sum(y for p,y in obs)
 brier=sum((p-y)**2 for p,y in obs)/n;eps=1e-15
 ll=-sum(y*math.log(max(eps,p))+(1-y)*math.log(max(eps,1-p)) for p,y in obs)/n
 bandas=[];ece=0
 for i in range(10):
  g=[(p,y) for p,y in obs if i/10<=p<(i+1)/10 or (i==9 and p==1)]
  if not g:continue
  mp=sum(p for p,y in g)/len(g);fr=sum(y for p,y in g)/len(g);err=abs(mp-fr)
  ece+=len(g)/n*err
  bandas.append({"rango":f"{i*10}-{(i+1)*10}%","muestra":len(g),"probabilidad_media_pct":round(mp*100,2),"frecuencia_real_pct":round(fr*100,2),"error_absoluto_pct":round(err*100,2)})
 return {"muestra":n,"aciertos":aciertos,"fallos":n-aciertos,"acierto_pct":round(aciertos/n*100,1),"brier":round(brier,6),"log_loss":round(ll,6),"error_calibracion_ece":round(ece,6),"bandas_fiabilidad":bandas,"muestra_suficiente_para_estudio":n>=100,"nota":"Métricas retrospectivas; no prueban rentabilidad ni autorizan por sí solas la calibración."}

def ejecutar_backtest(datos):
 brutos=datos if isinstance(datos,list) else datos.get("partidos",[])
 partidos=[];vistos=set()
 for bruto in brutos:
  p=motor.normalizar_historico(bruto)
  if p is None or not p.get("estadisticas"):continue
  p["capturado_en"]=fecha_utc(bruto.get("capturado_en")) if isinstance(bruto,dict) else None
  p["estadisticas_consultadas_en"]=fecha_utc(bruto.get("estadisticas_consultadas_en")) if isinstance(bruto,dict) else None
  p["estadisticas_disponibilidad"]=bruto.get("estadisticas_disponibilidad") if isinstance(bruto,dict) else None
  fid=p.get("fixture_id")
  if fid is not None and str(fid) in vistos:continue
  if fid is not None:vistos.add(str(fid))
  partidos.append(p)
 partidos.sort(key=lambda p:(p["fecha"],str(p.get("fixture_id") or "")))
 equipos={k:defaultdict(list) for k in CAMPOS};ligas={k:defaultdict(list) for k in CAMPOS}
 corners_equipos=defaultdict(list);corners_ligas=defaultdict(list)
 registros=[];omitidos=0;i=0
 while i<len(partidos):
  fecha=partidos[i]["fecha"];j=i
  while j<len(partidos) and partidos[j]["fecha"]==fecha:j+=1
  bloque=partidos[i:j]
  # Se evalúa todo el bloque antes de añadir resultados de esa fecha.
  for p in bloque:
   probs={};reales={};muestras={}
   corners_equipos_pre={k:historial_prepartido(v,fecha,"corners") for k,v in corners_equipos.items()}
   corners_ligas_pre={k:historial_prepartido(v,fecha,"corners") for k,v in corners_ligas.items()}
   ac=motor.analizar_corners(str(p["local_id"]),str(p["visitante_id"]),fecha,p.get("liga_id"),corners_equipos_pre,corners_ligas_pre)
   est_corners=p.get("estadisticas") or {}
   corners_local=motor.numero((est_corners.get("local") or {}).get("corners"))
   corners_visitante=motor.numero((est_corners.get("visitante") or {}).get("corners"))
   if ac.get("disponible"):
    muestras["corners"]=ac.get("muestras",{})
    # Los mercados de partido necesitan ambos valores reales; los mercados
    # por equipo se evalúan independientemente cuando ese lado sí está disponible.
    if corners_local is not None and corners_visitante is not None:
     total=corners_local+corners_visitante
     for fila in ac.get("mercados",[]):
      linea=float(fila["linea"])
      for lado,clave,ok in (("Más de","prob_over",total>linea),("Menos de","prob_under",total<linea)):
       nombre=f"{lado} {linea:g} córners";probs[nombre]=float(fila[clave]);reales[nombre]=bool(ok)
    for fila in ac.get("mercados_por_equipo",[]):
     linea=float(fila["linea"]); lado_equipo=fila.get("lado")
     valor_real=corners_local if lado_equipo=="local" else corners_visitante
     if valor_real is None:
      continue
     equipo=fila.get("equipo") or ("Local" if lado_equipo=="local" else "Visitante")
     for lado,clave,ok in (("Más de","prob_over",valor_real>linea),("Menos de","prob_under",valor_real<linea)):
      nombre=f"{lado} {linea:g} córners del {equipo.lower()}"
      probs[nombre]=float(fila[clave]);reales[nombre]=bool(ok)
   for key,(campo,nombre_base,lineas) in CAMPOS.items():
    equipos_pre={k:historial_prepartido(v,fecha,campo) for k,v in equipos[key].items()}
    ligas_pre={k:historial_prepartido(v,fecha,campo) for k,v in ligas[key].items()}
    analisis=motor.analizar_conteo(str(p["local_id"]),str(p["visitante_id"]),fecha,p.get("liga_id"),campo,nombre_base,equipos_pre,ligas_pre,lineas)
    v=valores(p,campo)
    if not analisis.get("disponible") or not v:continue
    total=sum(v);muestras[key]=analisis.get("muestras",{})
    for fila in analisis.get("mercados",[]):
     linea=float(fila["linea"])
     for lado,clave,ok in (("Más de","prob_over",total>linea),("Menos de","prob_under",total<linea)):
      nombre=f"{lado} {linea:g} {nombre_base}";probs[nombre]=float(fila[clave]);reales[nombre]=bool(ok)
   if probs:
    elegibilidad={}
    for mercado,prob in probs.items():
     clave_muestra="corners" if "córners" in mercado else next((k for k,(_,base,_) in CAMPOS.items() if base.lower() in mercado.lower()),None)
     elegibilidad[mercado]=metadata_publicacion(muestras.get(clave_muestra,{}),prob)
    registros.append({"fixture_id":p.get("fixture_id"),"fecha":fecha.isoformat(),"liga_id":p.get("liga_id"),"local_id":p["local_id"],"visitante_id":p["visitante_id"],"local":p.get("local"),"visitante":p.get("visitante"),"probabilidades":probs,"resultados":reales,"muestras_previas":muestras,"elegibilidad_publicacion":elegibilidad,"fuente":"backtest_estadisticas_walk_forward"})
   else:omitidos+=1
  for p in bloque:
   agregar(corners_equipos,corners_ligas,p,"corners")
   for key,(campo,_,_) in CAMPOS.items():agregar(equipos[key],ligas[key],p,campo)
  i=j
 nombres=sorted({m for r in registros for m in r["probabilidades"]});resumen={}
 for nombre in nombres:
  obs=[]
  for r in registros:
   prob=r["probabilidades"].get(nombre);ok=r["resultados"].get(nombre)
   if isinstance(prob,(int,float)) and not isinstance(prob,bool) and isinstance(ok,bool):
    x=float(prob)/100
    if math.isfinite(x) and 0<=x<=1:obs.append((x,int(ok)))
  resumen[nombre]=metricas(obs)
  resumen[nombre]["validacion_mercado"]=validar_mercado(resumen[nombre])
 # La elegibilidad final exige simultáneamente umbral individual y mercado validado.
 for registro in registros:
  for mercado, dato in registro["elegibilidad_publicacion"].items():
   validacion=resumen.get(mercado,{}).get("validacion_mercado",validar_mercado({}))
   dato["mercado_validado"]=bool(validacion["validado"])
   dato["elegible_publicacion"]=bool(dato.get("cumple_umbral_individual") and validacion["validado"])
   dato["motivo_elegibilidad"]=("Umbral individual y validación estadística del mercado cumplidos." if dato["elegible_publicacion"] else ("Mercado no validado: " + validacion["motivo"] if not validacion["validado"] else "No cumple el umbral individual del motor."))
 sin_captura=sum(1 for p in partidos if p.get("capturado_en") is None)
 return {"version":3,"generado_en":datetime.now(timezone.utc).isoformat(),"metodo":"walk-forward cronológico; cada antecedente se incorpora solo cuando los timestamps de disponibilidad del campo para ambos equipos son válidos y estrictamente anteriores al kickoff objetivo","fuente":"datos/historico_resultados.json","partidos_historicos_con_estadisticas":len(partidos),"partidos_con_captura_verificable":len(partidos)-sin_captura,"partidos_sin_captura_verificable":sin_captura,"partidos_con_pronosticos_generados":len(registros),"partidos_sin_muestra_suficiente":omitidos,"mercados":resumen,"registros":registros,"limitaciones":["Backtest estadístico independiente; no se mezcla con el backtest de goles.","No modifica auditoría real, Telegram ni calibracion_probabilidades.json.","No calcula ROI: no hay cuotas históricas prepartido verificadas.","Solo evalúa mercados con estadísticas válidas de ambos equipos.","Una estadística previa solo entra si existe evidencia de disponibilidad por campo para ambos equipos, con timestamps válidos y estrictamente anteriores al kickoff objetivo; capturado_en y estadisticas_consultadas_en no sustituyen esa evidencia.","Los partidos del mismo bloque temporal no alimentan predicciones entre sí.","Una muestra suficiente para estudio no implica calibración validada ni rentabilidad.", "elegible_publicacion solo es verdadero cuando coinciden el umbral individual y la validación completa del mercado (muestra >=100, Brier <=0.20 y ECE <=0.08)."]}

def main():
 if not ENTRADA.exists():raise SystemExit(f"Falta {ENTRADA}")
 datos=json.loads(ENTRADA.read_text(encoding="utf-8"));resultado=ejecutar_backtest(datos)
 SALIDA.parent.mkdir(parents=True,exist_ok=True);tmp=SALIDA.with_suffix(".tmp")
 tmp.write_text(json.dumps(resultado,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(SALIDA)
 print("Partidos con estadísticas:",resultado["partidos_historicos_con_estadisticas"])
 print("Partidos con pronósticos:",resultado["partidos_con_pronosticos_generados"])
 print("Sin muestra suficiente:",resultado["partidos_sin_muestra_suficiente"])
 for m,x in resultado["mercados"].items():print(f"{m}: {x['muestra']} muestras | acierto {x['acierto_pct']}% | Brier {x['brier']}")
 print("Salida independiente:",SALIDA)
if __name__=="__main__":main()
