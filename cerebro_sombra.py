#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cerebro VORTEX en modo sombra: aprende y compara sin tocar el motor oficial.

Lee archivos oficiales en modo solo lectura. Solo escribe datos/cerebro_sombra.json.
No modifica predicciones.json, auditoria_predicciones.json, Telegram ni cuotas.
"""
import hashlib
import json
import math
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import seguimiento_predicciones as seguimiento

DATA = Path("datos")
ARCHIVO_PREDICCIONES = DATA / "predicciones.json"
ARCHIVO_AUDITORIA = DATA / "auditoria_predicciones.json"
ARCHIVO_HISTORICO = DATA / "historico_resultados.json"
ARCHIVO_PARTIDOS = DATA / "partidos.json"
ARCHIVO_BACKTEST_HISTORICO = DATA / "backtest_historico.json"
ARCHIVO_BACKTEST_ESTADISTICAS = DATA / "backtest_estadisticas.json"
ARCHIVO_CUOTAS_BETANO = DATA / "cuotas_betano.json"
ARCHIVO_REFERENCIAS_CUOTAS = DATA / "referencias_cuotas.json"
ARCHIVO_CALIBRACION = DATA / "calibracion_probabilidades.json"
ARCHIVO_LIGAS = DATA / "ligas_prioritarias.json"
ARCHIVO_CEREBRO = DATA / "cerebro_sombra.json"

ESTADOS_CERRADOS = {"acertada", "fallida"}
MIN_MUESTRA_MERCADO = 30
MIN_MUESTRA_LIGA = 30
FUERZA_AJUSTE_MERCADO = 80.0
FUERZA_AJUSTE_LIGA = 60.0
MAX_AJUSTE_PP = 8.0
MAX_PRONOSTICOS_NUEVOS = 12000
UMBRAL_PROBABILIDAD_MINIMA = 65.0
CUOTA_BETANO_MINIMA = 1.50
EDAD_MAXIMA_CUOTA_MINUTOS = 90


def leer_json(ruta, defecto=None):
    if not ruta.exists():
        return defecto
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"JSON inválido en {ruta}; se detiene para proteger datos: {exc}") from exc


def fecha(valor):
    if not valor:
        return None
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def numero(valor):
    if valor is None or isinstance(valor, bool):
        return None
    try:
        n = float(valor)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def clave(valor):
    return " ".join(str(valor or "").strip().casefold().split())


def id_pronostico(fixture_id, mercado):
    raw = f"{fixture_id}|{clave(mercado)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def registros_cerrados(auditoria):
    salida = []
    vistos = set()
    for r in (auditoria or {}).get("registros", []):
        if not isinstance(r, dict):
            continue
        estado = str(r.get("estado") or "").strip().casefold()
        p = numero(r.get("probabilidad"))
        f = fecha(r.get("fecha"))
        acierto = r.get("acierto")
        if estado not in ESTADOS_CERRADOS or p is None or not 0 <= p <= 100:
            continue
        if f is None or not isinstance(acierto, bool):
            continue
        if not r.get("mercado"):
            continue
        clave_unica = (str(r.get("fixture_id") or ""), clave(r.get("mercado")))
        if clave_unica in vistos:
            continue
        vistos.add(clave_unica)
        salida.append({
            "fixture_id": str(r.get("fixture_id") or ""),
            "fecha": f,
            "mercado": clave(r.get("mercado")),
            "liga": clave(r.get("liga")),
            "probabilidad": p / 100.0,
            "acierto": int(acierto),
            "fuente": "auditoria_real",
        })
    return salida


def registros_backtest(fuentes, ya_vistos):
    """Añade observaciones walk-forward sin duplicar fixture/mercado de la auditoría."""
    salida = []
    for fuente in fuentes:
        if not isinstance(fuente, dict) or "walk-forward" not in str(fuente.get("metodo", "")).casefold():
            continue
        for partido in fuente.get("registros", []):
            if not isinstance(partido, dict):
                continue
            fid = str(partido.get("fixture_id") or "")
            fecha_partido = fecha(partido.get("fecha"))
            probs, resultados = partido.get("probabilidades"), partido.get("resultados")
            if not fid or fecha_partido is None or not isinstance(probs, dict) or not isinstance(resultados, dict):
                continue
            for mercado, prob in probs.items():
                acierto = resultados.get(mercado)
                p = numero(prob)
                k = (fid, clave(mercado))
                if k in ya_vistos or not isinstance(acierto, bool) or p is None or not 0 < p < 100:
                    continue
                ya_vistos.add(k)
                salida.append({
                    "fixture_id": fid, "fecha": fecha_partido, "mercado": clave(mercado),
                    "liga": "", "probabilidad": p / 100.0, "acierto": int(acierto),
                    "fuente": str(fuente.get("fuente") or "backtest_walk_forward"),
                })
    return salida


def cuota_betano_elegible(cuotas_betano, fixture_id, mercado, ahora):
    """Exige cuota Betano confirmada, vigente y >= 1.50 para la misma selección."""
    partidos = (cuotas_betano or {}).get("partidos", {})
    partido = partidos.get(str(fixture_id), {}) if isinstance(partidos, dict) else {}
    cuotas = partido.get("cuotas", {}) if isinstance(partido, dict) else {}
    dato = cuotas.get(str(mercado)) if isinstance(cuotas, dict) else None
    if not isinstance(dato, dict) or dato.get("estado") != "confirmada":
        return None
    cuota = numero(dato.get("cuota"))
    sello = fecha(dato.get("confirmada_en") or dato.get("actualizada_en"))
    ahora_utc = fecha(ahora)
    if cuota is None or cuota < CUOTA_BETANO_MINIMA or sello is None or ahora_utc is None:
        return None
    edad = (ahora_utc - sello).total_seconds() / 60
    if edad < -2 or edad > EDAD_MAXIMA_CUOTA_MINUTOS:
        return None
    return round(cuota, 3)


def ajustar_probabilidad(probabilidad_pct, mercado, liga, fecha_partido, fixture_id, cerrados):
    """Corrección residual pequeña y contraída; solo usa resultados anteriores."""
    base = max(0.0, min(100.0, float(probabilidad_pct)))
    corte = fecha(fecha_partido)
    if corte is None:
        return round(base, 1), {"muestra_mercado": 0, "muestra_liga": 0, "ajuste_pp": 0.0}
    mk, lg = clave(mercado), clave(liga)
    previos = [
        r for r in cerrados
        if r["mercado"] == mk and fecha(r["fecha"]) is not None and fecha(r["fecha"]) < corte
        and (not fixture_id or r["fixture_id"] != str(fixture_id))
    ]
    ajuste = 0.0
    muestra_liga = 0
    if len(previos) >= MIN_MUESTRA_MERCADO:
        sesgo_mercado = (
            sum(r["acierto"] - r["probabilidad"] for r in previos) / len(previos)
        )
        ajuste += sesgo_mercado * len(previos) / (len(previos) + FUERZA_AJUSTE_MERCADO)
        del_liga = [r for r in previos if r["liga"] == lg]
        muestra_liga = len(del_liga)
        if muestra_liga >= MIN_MUESTRA_LIGA:
            sesgo_liga = (
                sum(r["acierto"] - r["probabilidad"] for r in del_liga) / muestra_liga
            )
            # El efecto de liga es un residual adicional, fuertemente contraído.
            ajuste += sesgo_liga * muestra_liga / (muestra_liga + FUERZA_AJUSTE_LIGA) * 0.5
    ajuste_pp = max(-MAX_AJUSTE_PP, min(MAX_AJUSTE_PP, ajuste * 100.0))
    final = max(1.0, min(99.0, base + ajuste_pp))
    return round(final, 1), {
        "muestra_mercado": len(previos),
        "muestra_liga": muestra_liga,
        "ajuste_pp": round(final - base, 2),
    }


def metricas(pronosticos):
    cerrados = [p for p in pronosticos if p.get("resultado") in (0, 1)]
    if not cerrados:
        return {"evaluados": 0, "acierto_vortex_pct": None, "acierto_cerebro_pct": None,
                "brier_vortex": None, "brier_cerebro": None, "mejora_brier_pct": None}
    n = len(cerrados)
    hit_v = sum(int(p["probabilidad_vortex"] >= 50) == p["resultado"] for p in cerrados)
    hit_c = sum(int(p["probabilidad_cerebro"] >= 50) == p["resultado"] for p in cerrados)
    b_v = sum((p["probabilidad_vortex"] / 100 - p["resultado"]) ** 2 for p in cerrados) / n
    b_c = sum((p["probabilidad_cerebro"] / 100 - p["resultado"]) ** 2 for p in cerrados) / n
    mejora = ((b_v - b_c) / b_v * 100) if b_v > 0 else 0.0
    return {
        "evaluados": n,
        "acierto_vortex_pct": round(hit_v / n * 100, 2),
        "acierto_cerebro_pct": round(hit_c / n * 100, 2),
        "brier_vortex": round(b_v, 6),
        "brier_cerebro": round(b_c, 6),
        "mejora_brier_pct": round(mejora, 2),
    }


def incorporar_aprendizaje_sombra(cerrados, pronosticos):
    """Sustituye la observación base por la predicción propia ya resuelta del cerebro."""
    salida = list(cerrados)
    incorporados = 0
    for p in pronosticos:
        resultado = p.get("resultado")
        if resultado not in (0, 1):
            continue
        fid = str(p.get("fixture_id") or "")
        mercado = clave(p.get("mercado"))
        kickoff = fecha(p.get("fecha"))
        prob = numero(p.get("probabilidad_cerebro"))
        if not fid or not mercado or kickoff is None or prob is None:
            continue
        # Un mismo partido/mercado cuenta una sola vez: cuando ya existe
        # predicción sombra, esta sustituye la observación de VORTEX/backtest.
        salida = [r for r in salida if not (
            r["fixture_id"] == fid and r["mercado"] == mercado
        )]
        salida.append({
            "fixture_id": fid, "fecha": kickoff, "mercado": mercado,
            "liga": clave(p.get("liga")), "probabilidad": prob / 100.0,
            "acierto": int(resultado), "fuente": "cerebro_sombra_resuelto",
        })
        incorporados += 1
    return salida, incorporados



ESTADOS_PARTIDO_FINALIZADO = {"FT", "AET", "PEN", "AWD", "WO"}


def resolver_resultados_historicos(pronosticos, resultados_partidos, evaluado_en=None):
    """Resuelve pronósticos sombra con el marcador real, sin depender de Telegram."""
    sello = evaluado_en or datetime.now(timezone.utc).isoformat()
    actualizados = 0
    for p in pronosticos:
        if not isinstance(p, dict) or p.get("resultado") in (0, 1):
            continue
        resultado_real = resultados_partidos.get(str(p.get("fixture_id") or ""))
        if not isinstance(resultado_real, dict):
            continue
        estado = str(resultado_real.get("estado") or "FT").upper()
        if estado not in ESTADOS_PARTIDO_FINALIZADO:
            continue
        acierto = seguimiento.evaluar(p.get("mercado"), resultado_real)
        # Si faltan estadísticas de un mercado, no se inventa el resultado.
        if not isinstance(acierto, bool):
            continue
        p["resultado"] = int(acierto)
        p["evaluado_en"] = sello
        p["estado_partido"] = estado
        p["resultado_real"] = {
            "goles_local": resultado_real.get("goles_local"),
            "goles_visitante": resultado_real.get("goles_visitante"),
        }
        p["fuente_resultado"] = "historico_resultados/partidos"
        actualizados += 1
    return actualizados


def actualizar():
    predicciones = leer_json(ARCHIVO_PREDICCIONES, {}) or {}
    auditoria = leer_json(ARCHIVO_AUDITORIA, {}) or {}
    historico = leer_json(ARCHIVO_HISTORICO, {}) or {}
    partidos = leer_json(ARCHIVO_PARTIDOS, {}) or {}
    backtest_historico = leer_json(ARCHIVO_BACKTEST_HISTORICO, {}) or {}
    backtest_estadisticas = leer_json(ARCHIVO_BACKTEST_ESTADISTICAS, {}) or {}
    cuotas_betano = leer_json(ARCHIVO_CUOTAS_BETANO, {}) or {}
    referencias_cuotas = leer_json(ARCHIVO_REFERENCIAS_CUOTAS, {}) or {}
    calibracion = leer_json(ARCHIVO_CALIBRACION, {}) or {}
    ligas = leer_json(ARCHIVO_LIGAS, {}) or {}
    estado = leer_json(ARCHIVO_CEREBRO, {}) or {}

    cerrados_auditoria = registros_cerrados(auditoria)
    cerrados = list(cerrados_auditoria)
    vistos_entrenamiento = {(r["fixture_id"], r["mercado"]) for r in cerrados}
    cerrados.extend(registros_backtest(
        [backtest_historico, backtest_estadisticas], vistos_entrenamiento
    ))
    existentes = estado.get("pronosticos", []) if isinstance(estado.get("pronosticos"), list) else []
    por_id = {p.get("id"): p for p in existentes if isinstance(p, dict) and p.get("id")}

    # Resolver por fixture y mercado usando el histórico real y los partidos finalizados.
    # No depende de que la selección haya sido enviada a Telegram ni de la auditoría oficial.
    resultados_partidos = seguimiento.construir_resultados()
    actualizados = resolver_resultados_historicos(list(por_id.values()), resultados_partidos)

    # La auditoría oficial y los backtests quedan como fuente secundaria de respaldo.
    resultados = {}
    for r in cerrados:
        if r["fixture_id"] and r["mercado"]:
            resultados[(r["fixture_id"], r["mercado"])] = r
    for p in por_id.values():
        if p.get("resultado") in (0, 1):
            continue
        resultado = resultados.get((str(p.get("fixture_id")), clave(p.get("mercado"))))
        if resultado and resultado["fecha"] >= (fecha(p.get("fecha")) or resultado["fecha"]):
            p["resultado"] = resultado["acierto"]
            p["evaluado_en"] = datetime.now(timezone.utc).isoformat()
            actualizados += 1

    # El cerebro aprende también de sus propios aciertos y errores ya cerrados.
    cerrados, sombra_usados = incorporar_aprendizaje_sombra(cerrados, list(por_id.values()))

    # Cada oportunidad se captura una sola vez, antes del inicio, y queda inmutable.
    oportunidades = predicciones.get("oportunidades", [])
    ahora = datetime.now(timezone.utc)
    nuevos = 0
    for op in oportunidades:
        if not isinstance(op, dict):
            continue
        fid = op.get("fixture_id")
        mercado = op.get("mercado")
        kickoff = fecha(op.get("fecha"))
        p_vortex = numero(op.get("probabilidad"))
        if fid is None or not mercado or kickoff is None or kickoff <= ahora:
            continue
        if p_vortex is None or not UMBRAL_PROBABILIDAD_MINIMA <= p_vortex <= 100:
            continue
        # Replica el filtro oficial: probabilidad validada y confianza Media/Alta.
        if op.get("probabilidad_validada") is not True:
            continue
        if op.get("confianza_modelo") not in ("Media", "Alta"):
            continue
        cuota_confirmada = cuota_betano_elegible(
            cuotas_betano, fid, mercado, ahora.isoformat()
        )
        if cuota_confirmada is None:
            continue
        pid = id_pronostico(fid, mercado)
        if pid in por_id:
            continue
        p_cerebro, evidencia = ajustar_probabilidad(
            p_vortex, mercado, op.get("liga"), op.get("fecha"), fid, cerrados
        )
        # La salida experimental también debe conservar el umbral del 65%.
        if p_cerebro < UMBRAL_PROBABILIDAD_MINIMA:
            continue
        por_id[pid] = {
            "id": pid,
            "fixture_id": str(fid),
            "fecha": op.get("fecha"),
            "liga": op.get("liga"),
            "pais": op.get("pais"),
            "local": op.get("local"),
            "visitante": op.get("visitante"),
            "mercado": mercado,
            "probabilidad_vortex": round(p_vortex, 1),
            "probabilidad_cerebro": p_cerebro,
            "cuota_betano": cuota_confirmada,
            "confianza_vortex": op.get("confianza_modelo"),
            "evidencia_aprendizaje": evidencia,
            "capturado_en": ahora.isoformat(),
            "resultado": None,
            "evaluado_en": None,
            "modo": "SOMBRA",
        }
        nuevos += 1
        if len(por_id) >= MAX_PRONOSTICOS_NUEVOS:
            break

    todos = sorted(por_id.values(), key=lambda x: (str(x.get("fecha")), x.get("id", "")))
    cerrados_sombra = [p for p in todos if p.get("resultado") in (0, 1)]
    por_mercado = defaultdict(list)
    for p in cerrados_sombra:
        por_mercado[p.get("mercado") or "Sin mercado"].append(p)

    resumen = {
        "estado": "MODO PRUEBA · SIN CONEXIÓN AL MOTOR OFICIAL",
        "predicciones_capturadas": len(todos),
        "pendientes": len(todos) - len(cerrados_sombra),
        "evaluadas": len(cerrados_sombra),
        "metricas_globales": metricas(todos),
        "por_mercado": {k: metricas(v) for k, v in sorted(por_mercado.items())},
    }
    salida = {
        "version": 1,
        "modo": "sombra",
        "solo_lectura_fuentes": True,
        "interviene_en_predicciones_oficiales": False,
        "envia_telegram": False,
        "usa_consultas_api": False,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "fuentes": {
            "auditoria_registros_total": len((auditoria or {}).get("registros", [])),
            "auditoria_cerrados_utilizados": len(cerrados_auditoria),
            "historico_partidos_disponibles": len((historico or {}).get("partidos", [])),
            "partidos_api_guardados": len((partidos or {}).get("partidos", [])),
            "resultados_reales_disponibles": len(resultados_partidos),
            "resultados_sombra_resueltos_en_esta_ejecucion": actualizados,
            "backtest_historico_registros": len((backtest_historico or {}).get("registros", [])),
            "backtest_estadisticas_registros": len((backtest_estadisticas or {}).get("registros", [])),
            "observaciones_entrenamiento_unicas": len(cerrados),
            "pronosticos_sombra_resueltos_aprendidos": sombra_usados,
            "partidos_con_registro_de_cuotas_betano": len((cuotas_betano or {}).get("partidos", {})),
            "partidos_con_cuotas_de_referencia": len((referencias_cuotas or {}).get("partidos", {})),
            "estado_calibracion_vortex": (calibracion or {}).get("estado"),
            "ligas_prioritarias_configuradas": len((ligas or {}).get("league_ids", [])),
            "oportunidades_vortex_leidas": len(oportunidades),
        },
        "politica_aprendizaje": {
            "minimo_muestra_mercado": MIN_MUESTRA_MERCADO,
            "minimo_muestra_liga": MIN_MUESTRA_LIGA,
            "ajuste_maximo_pp": MAX_AJUSTE_PP,
            "probabilidad_minima_pct": UMBRAL_PROBABILIDAD_MINIMA,
            "cuota_betano_minima": CUOTA_BETANO_MINIMA,
            "requiere_probabilidad_vortex_validada": True,
            "confianza_minima": "Media",
            "requiere_cuota_betano_confirmada_y_vigente": True,
            "entrenamiento_temporal": "Solo resultados anteriores a la fecha del partido evaluado.",
            "captura": "Primera predicción de sombra por fixture y mercado; después queda inmutable.",
            "activacion": "Deshabilitada; requiere evaluación fuera de muestra y autorización expresa.",
        },
        "resumen": resumen,
        "pronosticos": todos,
    }
    # No cambia el archivo si el contenido funcional es idéntico.
    anterior = leer_json(ARCHIVO_CEREBRO, {})
    comparable = dict(salida)
    anterior_comparable = dict(anterior or {})
    comparable.pop("generado_en", None)
    anterior_comparable.pop("generado_en", None)
    if comparable != anterior_comparable:
        ARCHIVO_CEREBRO.parent.mkdir(parents=True, exist_ok=True)
        temporal = ARCHIVO_CEREBRO.with_suffix(".tmp")
        temporal.write_text(json.dumps(salida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporal, ARCHIVO_CEREBRO)
    print("CEREBRO VORTEX - MODO SOMBRA")
    print("Fuentes: auditoría total", len((auditoria or {}).get("registros", [])),
          "| cierres auditados", len(cerrados_auditoria),
          "| observaciones únicas (auditoría + walk-forward)", len(cerrados),
          "| histórico", len((historico or {}).get("partidos", [])),
          "| partidos guardados", len((partidos or {}).get("partidos", [])),
          "| backtests", len((backtest_historico or {}).get("registros", [])) + len((backtest_estadisticas or {}).get("registros", [])))
    print("Pronósticos de sombra:", len(todos), "| nuevos:", nuevos, "| resultados incorporados:", actualizados,
          "| resultados propios usados para aprender:", sombra_usados)
    print("Evaluación compartida:", json.dumps(resumen["metricas_globales"], ensure_ascii=False))
    print("VORTEX oficial y Telegram: SIN CAMBIOS")


if __name__ == "__main__":
    actualizar()
