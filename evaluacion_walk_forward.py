"""Evaluación cronológica aislada: nunca usa resultados no disponibles."""
import math
from collections import defaultdict
from datetime import datetime, timezone

def fecha(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else None
    except (TypeError, ValueError):
        return None

def evaluar(registros, minimo=30, banda_minima=5):
    grupos = defaultdict(list)
    excluidos = 0
    for r in registros:
        try:
            t, fin = fecha(r["fecha"]), fecha(r["fecha_resultado"])
            p, y = float(r["probabilidad"]), r["resultado"]
            if t is None or fin is None or fin <= t or not math.isfinite(p) or not 0 <= p <= 100 or isinstance(y, bool) or y not in (0, 1):
                raise ValueError()
            grupos[r["mercado"]].append((t, fin, str(r["fixture_id"]), p/100, y))
        except (KeyError, TypeError, ValueError):
            excluidos += 1
    salida = {}
    registros = []
    for mercado, filas in grupos.items():
        filas.sort()
        evaluados = []
        for t, fin, fixture, p, y in filas:
            anteriores = [a for a in filas if a[1] < t and a[2] != fixture]
            if len(anteriores) < minimo:
                continue
            banda = min(19, int(p*20))
            misma = [a for a in anteriores if min(19, int(a[3]*20)) == banda]
            ajuste = 0.0
            if len(misma) >= banda_minima:
                frecuencia = (sum(a[4] for a in misma)+1)/(len(misma)+2)
                ajuste = max(-.05, min(.05, (frecuencia-p)*len(misma)/(len(misma)+80)))
            q = max(0, min(1, p+ajuste))
            evaluados.append((fixture,p,q,y))
            registros.append({
                "fixture_id": fixture,
                "mercado": mercado,
                "resultado": y,
                "probabilidad_original": p,
                "probabilidad_calibrada_oos": q,
                "fecha_prediccion": t.isoformat(),
                "fecha_resultado": fin.isoformat(),
            })
        def metricas(i):
            if not evaluados:
                return {"brier":None,"log_loss":None}
            ps = [a[i] for a in evaluados]
            ys = [a[3] for a in evaluados]
            return {"brier":sum((p-y)**2 for p,y in zip(ps,ys))/len(ps),
                    "log_loss":sum(-y*math.log(max(1e-6,p))-(1-y)*math.log(max(1e-6,1-p)) for p,y in zip(ps,ys))/len(ps)}
        salida[mercado] = {"evaluados":len(evaluados),"original":metricas(1),"calibrado":metricas(2)}
    return {"mercados":salida,"registros_oos":registros,"excluidos_sin_tiempos_validos":excluidos,"metodo":"walk_forward_resultado_disponible","autoriza_peso_nebula":False}
