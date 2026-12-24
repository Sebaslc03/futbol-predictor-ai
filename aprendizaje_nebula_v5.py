#!/usr/bin/env python3
"""Aprendizaje NÉBULA v5: sombra, solo datos locales."""
import argparse
import json
import math
import os
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from evaluacion_walk_forward import evaluar

VERSION = "independiente_v4_sin_cuotas"
MERCADOS = {"mas de 1.5 goles": ("over", 1.5), "mas de 2.5 goles": ("over", 2.5), "menos de 3.5 goles": ("under", 3.5)}
CONFIG = {"max_ajuste_pp": 5, "suavizado_banda": 80, "muestra_listo_consenso": 30, "brier_max_listo": .20, "half_life_dias": 150, "banda_pp": 5}

def normalizar(s):
    s = str(s or "").casefold()
    for a, b in zip("áéíóú", "aeiou"): s = s.replace(a, b)
    return " ".join(s.split())

def numero(v):
    try:
        if isinstance(v, bool): return None
        n = float(v)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError): return None

def resultado_binario(v):
    return not isinstance(v, bool) and v in (0, 1)

def probabilidad(r):
    for k in ("probabilidad_cerebro", "probabilidad"):
        p = numero(r.get(k))
        if p is not None and 0 <= p <= 100: return p
    return None

def cargar_json(path):
    with open(path, encoding="utf-8") as f: return json.load(f)

def escribir_atomico(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            name = f.name
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        os.replace(name, path)
    finally:
        if name and os.path.exists(name): os.unlink(name)

def fecha(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError): return None

def peso_temporal(s, ahora=None, half_life=150):
    d = fecha(s)
    if d is None: return .25
    return 0.5 ** (max(0, ((ahora or datetime.now(timezone.utc)) - d).total_seconds()) / 86400 / half_life)

def banda_de_probabilidad(p, paso=5):
    p = min(100, max(0, float(p)))
    lo = min(100-paso, int(p // paso)*paso)
    return f"{lo}-{lo+paso}"

def beta_shrink(aciertos, fallos, prior_a=1, prior_b=1):
    return (aciertos+prior_a)/(aciertos+fallos+prior_a+prior_b)

def evaluar_goles(mercado, total):
    regla = MERCADOS.get(normalizar(mercado))
    n = numero(total)
    if not regla or n is None or n < 0 or not n.is_integer(): return None
    return int(n > regla[1] if regla[0] == "over" else n < regla[1])

def preferir_registro(actual, nuevo):
    """Prefiere un registro con resultado binario válido; en empate conserva el primero."""
    if not resultado_binario(actual.get("resultado")) and resultado_binario(nuevo.get("resultado")):
        return nuevo
    return actual

def deduplicar_registros(registros, clave):
    """Excluye claves con resultados cerrados contradictorios; conserva el primero en los demás casos."""
    grupos = defaultdict(list)
    for r in registros:
        grupos[clave(r)].append(r)
    salida, conflictos = [], []
    for k, grupo in grupos.items():
        resultados = {r.get("resultado") for r in grupo if resultado_binario(r.get("resultado"))}
        if len(resultados) > 1:
            conflictos.append(k)
            continue
        elegido = grupo[0]
        for r in grupo[1:]:
            elegido = preferir_registro(elegido, r)
        salida.append(elegido)
    return salida, conflictos

def construir_mapa_resultados(partidos):
    """Devuelve resultados finales inequívocos y los fixtures con marcadores contradictorios."""
    grupos = defaultdict(list)
    for partido in partidos if isinstance(partidos, list) else []:
        if not isinstance(partido, dict) or partido.get("estado") not in ("FT", "AET", "PEN"):
            continue
        fixture_id = partido.get("fixture_id")
        local, visitante = numero(partido.get("goles_local")), numero(partido.get("goles_visitante"))
        if fixture_id in (None, "") or local is None or visitante is None:
            continue
        if local < 0 or visitante < 0 or not local.is_integer() or not visitante.is_integer():
            continue
        grupos[str(fixture_id)].append((int(local), int(visitante), partido))
    salida, conflictos = {}, set()
    for fixture_id, filas in grupos.items():
        marcadores = {(local, visitante) for local, visitante, _ in filas}
        if len(marcadores) == 1:
            salida[fixture_id] = filas[-1][2]
        else:
            conflictos.add(fixture_id)
    return salida, conflictos

def cerrar_registros(pronosticos, resultados, fixtures_conflictivos=None):
    """Revalida resultados guardados contra el histórico final confiable."""
    if not isinstance(resultados, dict):
        resultados = {}
    conflictos = {str(x) for x in (fixtures_conflictivos or set())}
    salida = []
    for r in pronosticos:
        if not isinstance(r, dict):
            continue
        c = dict(r)
        # No inferir disponibilidad del resultado a partir de la fecha del partido.
        c.pop("fecha_resultado", None)
        fixture_id = str(c.get("fixture_id"))
        if fixture_id in conflictos:
            c.pop("resultado", None)
        partido = resultados.get(fixture_id, {})
        if isinstance(partido, dict) and partido.get("estado") in ("FT", "AET", "PEN"):
            a, b = numero(partido.get("goles_local")), numero(partido.get("goles_visitante"))
            if a is not None and b is not None and a >= 0 and b >= 0 and a.is_integer() and b.is_integer():
                y = evaluar_goles(c.get("mercado"), a+b)
                if y is not None:
                    c["resultado"] = y
                    # El histórico actual guarda "capturado_en" al incorporar por primera
                    # vez un fixture ya finalizado. Es disponibilidad observada del resultado;
                    # "fecha" es la fecha del partido y nunca debe usarse como sustituto.
                    disponible = (
                        partido.get("fecha_resultado")
                        or c.get("evaluado_en")
                        or partido.get("capturado_en")
                    )
                    if fecha(disponible) is not None:
                        c["fecha_resultado"] = disponible
        salida.append(c)
    return salida

def construir(pronosticos, resultados=None, ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    propios = [r for r in pronosticos if isinstance(r, dict) and r.get("fixture_id") not in (None, "") and r.get("modelo_version") == VERSION and r.get("tipo_registro") not in ("LEGADO_NO_INDEPENDIENTE", "VERSION_ANTERIOR_NO_ENTRENABLE") and normalizar(r.get("mercado")) in MERCADOS and probabilidad(r) is not None]
    # Cerrar antes de deduplicar para no perder un resultado disponible en otro duplicado.
    propios = cerrar_registros(propios, resultados or {})
    propios, conflictos_duplicados = deduplicar_registros(
        propios, lambda r: (str(r.get("fixture_id")), normalizar(r.get("mercado")))
    )
    grupos = defaultdict(list)
    for r in propios: grupos[normalizar(r["mercado"])].append(r)
    resumen, pendientes = {}, []
    filas_oos = []
    for r in propios:
        if resultado_binario(r.get("resultado")):
            # "fecha" es el kickoff. El instante de predicción es capturado_en
            # (o generada_en en fuentes compatibles), nunca el inicio del partido.
            instante_prediccion = r.get("capturado_en") or r.get("generada_en")
            if fecha(instante_prediccion) is None:
                continue
            filas_oos.append({
                **r,
                "fecha": instante_prediccion,
                "mercado": normalizar(r.get("mercado")),
                "probabilidad": probabilidad(r),
            })
    walk_forward = evaluar(filas_oos)
    for mercado, regs in grupos.items():
        cerrados = [r for r in regs if resultado_binario(r.get("resultado"))]
        n = len(cerrados)
        brier = sum((probabilidad(r)/100-r["resultado"])**2 for r in cerrados)/n if n else None
        bandas = defaultdict(list)
        for r in cerrados: bandas[banda_de_probabilidad(probabilidad(r), CONFIG["banda_pp"])].append(r)
        resumen[mercado] = {"cerrados": n, "brier": brier, "listo_para_consenso": False, "calibracion_por_banda": {}}
        for banda, rs in bandas.items():
            pesos = [peso_temporal(r.get("fecha"), ahora, CONFIG["half_life_dias"]) for r in rs]
            efectivos = sum(pesos)
            aciertos = sum(w*r["resultado"] for w,r in zip(pesos,rs))
            fallos = efectivos-aciertos
            resumen[mercado]["calibracion_por_banda"][banda] = {"muestra": len(rs), "muestra_efectiva": efectivos, "frecuencia_beta": beta_shrink(aciertos, fallos)}
        for r in regs:
            if resultado_binario(r.get("resultado")): continue
            base = probabilidad(r)
            banda = banda_de_probabilidad(base, CONFIG["banda_pp"])
            info = resumen[mercado]["calibracion_por_banda"].get(banda)
            ajuste = 0
            if info:
                e = info["muestra_efectiva"]
                ajuste = (100*info["frecuencia_beta"]-base)*e/(e+CONFIG["suavizado_banda"])
                ajuste = max(-CONFIG["max_ajuste_pp"], min(CONFIG["max_ajuste_pp"], ajuste))
            pendientes.append({**r, "probabilidad_aprendizaje_v5": round(max(0,min(100,base+ajuste)),2), "ajuste_v5_pp": round(ajuste,2)})
    # La preparación para consenso requiere evidencia OOS suficiente y calibración
    # fuera de muestra aceptable; el Brier histórico in-sample no habilita el peso.
    metricas_oos = walk_forward.get("mercados", {})
    for mercado, info in resumen.items():
        oos = metricas_oos.get(mercado, {})
        evaluados = oos.get("evaluados", 0) if isinstance(oos, dict) else 0
        brier_oos = (oos.get("calibrado", {}).get("brier")
                     if isinstance(oos, dict) and isinstance(oos.get("calibrado"), dict)
                     else None)
        info["registros_oos"] = evaluados
        info["brier_calibrado_oos"] = brier_oos
        info["listo_para_consenso"] = (
            evaluados >= CONFIG["muestra_listo_consenso"]
            and brier_oos is not None
            and brier_oos <= CONFIG["brier_max_listo"]
        )
    return {"version": 5, "modo": "sombra", "interviene_en_predicciones_oficiales": False, "envia_telegram": False, "generado_en": ahora.isoformat(), "resumen": {"walk_forward": walk_forward, "mercados": resumen, "propios_unicos": len(propios), "duplicados_con_resultados_conflictivos": len(conflictos_duplicados)}, "pendientes": pendientes}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--entrada", default="datos/cerebro_sombra.json")
    p.add_argument("--historico", default="datos/historico_resultados.json")
    p.add_argument("--salida-resumen", default="datos/cerebro_aprendizaje_v5.json")
    p.add_argument("--salida-pendientes", default="datos/cerebro_aprendizaje_v5_predicciones.json")
    a = p.parse_args()
    datos, hist = cargar_json(a.entrada), cargar_json(a.historico)
    if not isinstance(datos,dict) or not isinstance(datos.get("pronosticos"),list) or not isinstance(hist,dict) or not isinstance(hist.get("partidos"),list): raise ValueError("Estructura de entrada inválida")
    resultados, conflictos = construir_mapa_resultados(hist["partidos"])
    pronosticos = cerrar_registros(datos["pronosticos"], resultados, conflictos)
    s = construir(pronosticos, resultados)
    escribir_atomico(a.salida_resumen, {k:v for k,v in s.items() if k!="pendientes"})
    escribir_atomico(a.salida_pendientes, {"version":5,"pendientes":s["pendientes"]})

if __name__ == "__main__": main()
