#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cerebro independiente v2: modelo propio, modo sombra y sin dependencia de VORTEX.

Entradas: fixtures, histórico de resultados/estadísticas y cuotas 1xBet confirmadas.
Salida exclusiva: datos/cerebro_sombra.json. Nunca lee predicciones.json ni escribe
archivos oficiales, auditoría oficial o Telegram.
"""
import json
import math
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import seguimiento_predicciones as seguimiento
import contexto_jugadores

DATA = Path("datos")
F_PARTIDOS = DATA / "partidos.json"
F_HISTORICO = DATA / "historico_resultados.json"
F_CUOTAS_1XBET = DATA / "cuotas_1xbet.json"
F_SALIDA = DATA / "cerebro_sombra.json"
VERSION = "independiente_v3_sin_cuotas"
MIN_MUESTRA_EQUIPO = 6
MIN_MUESTRA_LIGA = 12
PROB_MIN = 65.0
MERCADOS_SIN_CUOTAS = ("Más de 1.5 goles", "Más de 2.5 goles", "Menos de 3.5 goles")
MAX_DIA = 12
MAX_FIXTURE = 2
LINEAS_GOLES = (1.5, 2.5, 3.5, 4.5)
CAMPOS = {
    "goles": "goles",
    "córner": "corners", "corner": "corners",
    "tarjeta amarilla": "amarillas", "amarilla": "amarillas",
    "tarjeta roja": "rojas", "roja": "rojas",
    "disparo a puerta": "tiros_arco", "disparos a puerta": "tiros_arco", "tiros a puerta": "tiros_arco",
    "tiros totales": "tiros_totales", "tiro total": "tiros_totales",
    "falta": "faltas", "faltas": "faltas",
}


def load(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"JSON inválido en {path}; se detiene sin sobrescribir datos: {exc}")


def dt(value):
    if not value:
        return None
    try:
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) and value >= 0 else None
    except (TypeError, ValueError):
        return None


def key(value):
    return " ".join(str(value or "").strip().casefold().split())


def poisson_over(lam, line):
    if lam is None or lam <= 0:
        return None
    # Para línea x.5, over significa X >= floor(x)+1.
    threshold = math.floor(float(line)) + 1
    cdf = sum(math.exp(-lam) * lam**k / math.factorial(k) for k in range(threshold))
    return max(0.0, min(1.0, 1.0 - cdf))


def extract_stats(record):
    raw = record.get("estadisticas")
    if isinstance(raw, dict) and isinstance(raw.get("por_equipo"), dict):
        sides = raw["por_equipo"]
        return {
            side: {field: number((sides.get(side) or {}).get(field))
                   for field in ("corners", "amarillas", "rojas", "tiros_arco", "tiros_totales", "faltas")}
            for side in ("local", "visitante")
        }
    normalized = seguimiento.estadisticas_api(record)
    return normalized.get("por_equipo", {})


def historical_rows():
    hist = load(F_HISTORICO, {})
    rows = hist if isinstance(hist, list) else hist.get("partidos", [])
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or str(row.get("estado", "FT")).upper() not in {"FT", "AET", "PEN", "AWD", "WO"}:
            continue
        kickoff = dt(row.get("fecha"))
        home_goals, away_goals = number(row.get("goles_local")), number(row.get("goles_visitante"))
        if not kickoff or home_goals is None or away_goals is None:
            continue
        result.append({
            "fixture_id": str(row.get("fixture_id") or ""),
            "fecha": kickoff,
            "liga_id": str(row.get("liga_id") or ""),
            "home_id": str(row.get("local_id") or ""),
            "away_id": str(row.get("visitante_id") or ""),
            "home": key(row.get("local")),
            "away": key(row.get("visitante")),
            "goals_home": home_goals,
            "goals_away": away_goals,
            "stats": extract_stats(row),
        })
    return result


def fixture_rows():
    source = load(F_PARTIDOS, {})
    rows = source.get("partidos", []) if isinstance(source, dict) else []
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        fixture = row.get("fixture") or {}
        status = str((fixture.get("status") or {}).get("short") or "").upper()
        kickoff = dt(fixture.get("date"))
        if not kickoff or kickoff <= datetime.now(timezone.utc) or status not in {"NS", "TBD", ""}:
            continue
        teams, league = row.get("teams") or {}, row.get("league") or {}
        home, away = teams.get("home") or {}, teams.get("away") or {}
        if not home.get("id") or not away.get("id"):
            continue
        result.append({
            "fixture_id": str(fixture.get("id")),
            "fecha": fixture.get("date"),
            "kickoff": kickoff,
            "liga_id": str(league.get("id") or ""),
            "temporada": str(league.get("season") or ""),
            "liga": league.get("name") or "",
            "pais": league.get("country") or "",
            "local": home.get("name") or "",
            "visitante": away.get("name") or "",
            "local_id": str(home.get("id")),
            "visitante_id": str(away.get("id")),
            "estado": status or "NS",
        })
    return result


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def team_sample(rows, team_id, side, metric, league_id=None):
    found = []
    for row in rows:
        if row["fecha"] >= datetime.now(timezone.utc):
            continue
        if side == "local" and row["home_id"] == team_id:
            value = row["goals_home"] if metric == "goles" else (row["stats"].get("local") or {}).get(metric)
        elif side == "visitante" and row["away_id"] == team_id:
            value = row["goals_away"] if metric == "goles" else (row["stats"].get("visitante") or {}).get(metric)
        elif side == "contra_local" and row["away_id"] == team_id:
            value = row["goals_away"] if metric == "goles" else (row["stats"].get("visitante") or {}).get(metric)
        elif side == "contra_visitante" and row["home_id"] == team_id:
            value = row["goals_home"] if metric == "goles" else (row["stats"].get("local") or {}).get(metric)
        else:
            continue
        if value is not None and (not league_id or row["liga_id"] == league_id):
            found.append((row["fecha"], float(value)))
    return [v for _, v in sorted(found, reverse=True)[:20]]


def estimate(rows, fixture, metric, side):
    home_id, away_id, league_id = fixture["local_id"], fixture["visitante_id"], fixture["liga_id"]
    if metric == "goles":
        if side == "partido":
            h_for = team_sample(rows, home_id, "local", metric)
            a_for = team_sample(rows, away_id, "visitante", metric)
            h_against = team_sample(rows, home_id, "contra_local", metric)
            a_against = team_sample(rows, away_id, "contra_visitante", metric)
            league_home = mean([r["goals_home"] for r in rows if r["liga_id"] == league_id])
            league_away = mean([r["goals_away"] for r in rows if r["liga_id"] == league_id])
            if min(map(len, (h_for, a_for, h_against, a_against))) < MIN_MUESTRA_EQUIPO:
                return None
            home_rate = (mean(h_for) + mean(a_against)) / 2
            away_rate = (mean(a_for) + mean(h_against)) / 2
            return home_rate + away_rate if league_home is not None and league_away is not None else None
        return None
    if side == "local":
        samples = team_sample(rows, home_id, "local", metric)
        against = team_sample(rows, away_id, "contra_visitante", metric)
        if len(samples) < MIN_MUESTRA_EQUIPO or len(against) < MIN_MUESTRA_EQUIPO:
            return None
        return max(0.05, (mean(samples) + mean(against)) / 2)
    if side == "visitante":
        samples = team_sample(rows, away_id, "visitante", metric)
        against = team_sample(rows, home_id, "contra_local", metric)
        if len(samples) < MIN_MUESTRA_EQUIPO or len(against) < MIN_MUESTRA_EQUIPO:
            return None
        return max(0.05, (mean(samples) + mean(against)) / 2)
    home_for = team_sample(rows, home_id, "local", metric)
    away_against = team_sample(rows, away_id, "contra_visitante", metric)
    away_for = team_sample(rows, away_id, "visitante", metric)
    home_against = team_sample(rows, home_id, "contra_local", metric)
    if min(len(home_for), len(away_against), len(away_for), len(home_against)) < MIN_MUESTRA_EQUIPO:
        return None
    expected_home = (mean(home_for) + mean(away_against)) / 2
    expected_away = (mean(away_for) + mean(home_against)) / 2
    return max(0.05, expected_home + expected_away)


def learn_from_errors(base_probability, market, kickoff, previous):
    """Calibración residual propia: solo predicciones v2 resueltas antes del kickoff."""
    prior = []
    market_key = key(market)
    for item in previous:
        if item.get("modelo_version") != VERSION or item.get("resultado") not in (0, 1):
            continue
        if key(item.get("mercado")) != market_key:
            continue
        old_date = dt(item.get("fecha"))
        old_probability = number(item.get("probabilidad_base_cerebro"))
        if old_date and old_date < kickoff and old_probability is not None:
            prior.append((old_probability / 100.0, int(item["resultado"])))
    if len(prior) < 20:
        return round(base_probability, 1), 0.0, len(prior)
    residual = sum(result - probability for probability, result in prior) / len(prior)
    adjustment = max(-0.05, min(0.05, residual * len(prior) / (len(prior) + 60)))
    calibrated = max(0.01, min(0.99, base_probability / 100.0 + adjustment))
    return round(calibrated * 100, 1), round(adjustment * 100, 2), len(prior)


def learning_coverage(predictions, now=None):
    """Cuenta solo resultados cerrados del propio modelo; excluye legado y fechas futuras."""
    now = now or datetime.now(timezone.utc)
    counts = defaultdict(int)
    for item in predictions:
        if item.get("modelo_version") != VERSION or item.get("resultado") not in (0, 1):
            continue
        kickoff = dt(item.get("fecha"))
        market = key(item.get("mercado"))
        if kickoff and kickoff < now and market:
            counts[market] += 1
    return dict(counts)


def parse_market(market):
    name = str(market or "").strip().lower()
    match = re.search(r"(más de|menos de)\s*(\d+(?:\.\d+)?)", name)
    if not match:
        return None
    side = "over" if match.group(1) == "más de" else "under"
    line = float(match.group(2))
    team_side = "local" if re.search(r"\b(local|home)\b", name) else (
        "visitante" if re.search(r"\b(visitante|away)\b", name) else "partido"
    )
    metric = next((v for k, v in CAMPOS.items() if k in name), None)
    if metric is None:
        return None
    if metric == "goles" and team_side != "partido":
        return None
    return side, line, metric, team_side


def normalizar_cuotas_1xbet(snapshot, now):
    """Lee exclusivamente el snapshot oficial de cuotas 1xBet (bookmaker 11)."""
    resultado = {
        "fuente": "cuotas_1xbet.json", "casa": "1xBet", "bookmaker_id": 11,
        "actualizado_en": (snapshot or {}).get("ultima_ejecucion_en") or (snapshot or {}).get("actualizado_en"),
        "partidos": {},
    }
    partidos = (snapshot or {}).get("partidos", {})
    if not isinstance(partidos, dict):
        return resultado
    for fixture_id, fixture in partidos.items():
        if not isinstance(fixture, dict):
            continue
        cuotas = {}
        for market, dato in (fixture.get("cuotas") or {}).items():
            if not isinstance(dato, dict) or str(dato.get("bookmaker_id")) != "11":
                continue
            stamp = dt(dato.get("confirmada_en") or dato.get("actualizada_en"))
            price = number(dato.get("cuota"))
            source_status = str(dato.get("estado") or "").strip().casefold()
            if source_status in {"caducada", "expired"} or dato.get("caducada_en"):
                status = "caducada"
            elif price is None or stamp is None:
                status = "invalida"
            else:
                age = (now - stamp).total_seconds() / 60
                status = "confirmada" if source_status == "confirmada" and -2 <= age <= CUOTA_MAX_EDAD_MIN else "caducada"
            cuotas[str(market)] = {
                "cuota": price, "estado": status,
                "confirmada_en": stamp.isoformat() if stamp else None,
                "actualizada_en": stamp.isoformat() if stamp else None,
                "casa": "1xBet", "bookmaker_id": 11,
                "mercado_fuente": dato.get("mercado_fuente"),
                "seleccion": dato.get("seleccion"),
            }
        if cuotas:
            resultado["partidos"][str(fixture_id)] = {"cuotas": cuotas}
    return resultado


def construir_contexto_jugadores(fixture, indice_temporada, datos_fixtures):
    """Adjunta contexto verificable; nunca altera la probabilidad."""
    contexto = contexto_jugadores.contexto_para_partido(
        fixture.get("fixture_id"), fixture.get("local_id"),
        fixture.get("visitante_id"), fixture.get("liga_id"),
        fixture.get("temporada"), indice_temporada, datos_fixtures,
    )
    return {**contexto, "impacto_en_probabilidad": "no_aplicado",
            "motivo": "Sin calibración histórica del impacto individual."}

def valor_esperado(probabilidad_pct, cuota):
    """EV unitario expresado como decimal; 0.03 equivale a +3%."""
    if probabilidad_pct is None or cuota is None:
        return None
    return (float(probabilidad_pct) / 100.0) * float(cuota) - 1.0

def diagnosticar_cuota(quotes, fixture_id, market, now):
    """Clasifica la cuota sin reutilizar precios históricos como actuales."""
    match = (quotes.get("partidos") or {}).get(str(fixture_id), {})
    data = (match.get("cuotas") or {}).get(market)
    if not isinstance(data, dict):
        return "pendiente", None
    status = str(data.get("estado") or "").strip().casefold()
    if status in {"caducada", "expired"} or data.get("caducada_en"):
        return "caducada", None
    if status != "confirmada":
        return "pendiente", None
    price = number(data.get("cuota"))
    stamp = dt(data.get("confirmada_en"))
    if price is None or not stamp:
        return "invalida", None
    age = (now - stamp).total_seconds() / 60
    if age < -2 or age > CUOTA_MAX_EDAD_MIN:
        return "caducada", None
    if price < CUOTA_MIN:
        return "cuota_inferior", price
    return "confirmada", round(price, 3)


def get_quote(quotes, fixture_id, market, now):
    status, price = diagnosticar_cuota(quotes, fixture_id, market, now)
    return price if status == "confirmada" else None


def filtrar_cuotas_operativas(quotes, now):
    """Vista aislada: solo cuotas confirmadas, frescas y con precio operable.

    Conserva intacto el archivo histórico; solo esta vista alimenta pronósticos.
    """
    source = quotes if isinstance(quotes, dict) else {}
    clean = {**source, "partidos": {}}
    for fixture_id, fixture_data in (source.get("partidos") or {}).items():
        if not isinstance(fixture_data, dict):
            continue
        accepted = {}
        for market, quote_data in (fixture_data.get("cuotas") or {}).items():
            status, price = diagnosticar_cuota(source, fixture_id, market, now)
            if status == "confirmada" and price is not None:
                accepted[market] = {**quote_data, "cuota": price}
        if accepted:
            clean["partidos"][str(fixture_id)] = {**fixture_data, "cuotas": accepted}
    return clean


def actualizar_estado_cuotas_predicciones(predictions, quotes, now):
    """Marca si la cuota de cada pronóstico propio pendiente sigue confirmada hoy.
    El precio histórico se conserva, pero nunca se presenta como cuota actual si 1xBet
    no lo devuelve en la consulta vigente o si supera la ventana de 10 minutos.
    """
    for item in predictions:
        if item.get("modelo_version") != VERSION or item.get("resultado") in (0, 1):
            continue
        status, price = diagnosticar_cuota(
            quotes, item.get("fixture_id"), item.get("mercado"), now
        )
        item["cuota_estado_actual"] = status
        item["cuota_casa_vigente"] = status == "confirmada"
        item["cuota_casa_actual"] = price if status == "confirmada" else None
        item["casa_cuotas"] = "1xBet"
        item["cuota_estado_actualizado_en"] = now.isoformat()


def resolve_old(records, results):
    for p in records:
        if p.get("resultado") in (0, 1):
            continue
        result = results.get(str(p.get("fixture_id")))
        if not result or result.get("estado") not in {"FT", "AET", "PEN", "AWD", "WO"}:
            continue
        hit = seguimiento.evaluar(p.get("mercado"), result)
        if isinstance(hit, bool):
            p["resultado"] = int(hit)
            p["evaluado_en"] = datetime.now(timezone.utc).isoformat()
            p["estado_partido"] = result.get("estado")
            p["fuente_resultado"] = "resultado_real"


def run():
    now = datetime.now(timezone.utc)
    history = historical_rows()
    fixtures = fixture_rows()
    snapshot_cuotas = load(F_CUOTAS_1XBET, {})
    # Contexto de jugadores en modo lectura: nunca modifica las probabilidades.
    datos_temporada_jugadores = contexto_jugadores.cargar_json_opcional(
        contexto_jugadores.ARCHIVO_ESTADISTICAS
    )
    datos_fixture_jugadores = contexto_jugadores.cargar_json_opcional(
        contexto_jugadores.ARCHIVO_DATOS_FIXTURE
    )
    indice_jugadores = contexto_jugadores.construir_indice_temporada(
        datos_temporada_jugadores
    )
    # El motor consume únicamente cuotas vigentes de 1xBet (ID 11).
    quotes = normalizar_cuotas_1xbet(snapshot_cuotas, now)
    quotes_operativas = filtrar_cuotas_operativas(quotes, now)
    state = load(F_SALIDA, {}) or {}
    all_predictions = state.get("pronosticos", []) if isinstance(state.get("pronosticos"), list) else []
    for item in all_predictions:
        if item.get("modelo_version") != VERSION:
            item.setdefault("tipo_registro", "LEGADO_NO_INDEPENDIENTE")
    current = {p.get("id"): p for p in all_predictions if p.get("id")}
    counters = {
        "fixtures_futuros": len(fixtures), "mercados_revisados": 0,
        "mercado_no_soportado": 0, "cuotas_confirmadas_vigentes_1xbet": 0,
        "cuotas_pendientes_1xbet": 0, "cuotas_caducadas_1xbet": 0,
        "cuotas_invalidas_1xbet": 0, "cuotas_inferiores_1_50_1xbet": 0, "valor_esperado_inferior_3_pct": 0,
        "estadisticas_insuficientes": 0, "probabilidad_inferior_65": 0,
        "duplicados": 0, "limite_por_partido": 0,
        "limite_diario": 0, "candidatos_elegibles": 0,
        "pronosticos_nuevos_generados": 0,
        "candidatos_con_contexto_jugadores": 0,
        "candidatos_con_bajas_verificadas": 0,
        "candidatos_con_alineacion_verificada": 0,
        "candidatos_con_estadisticas_individuales": 0,
    }
    new_candidates = []
    for fixture in fixtures:
        odds_originales = (quotes.get("partidos") or {}).get(fixture["fixture_id"], {}).get("cuotas", {})
        odds_operativas = (quotes_operativas.get("partidos") or {}).get(fixture["fixture_id"], {}).get("cuotas", {})
        for market, quote_data_original in odds_originales.items():
            counters["mercados_revisados"] += 1
            parsed = parse_market(market)
            if not parsed:
                counters["mercado_no_soportado"] += 1
                continue
            direction, line, metric, team_side = parsed
            quote_status, price = diagnosticar_cuota(quotes, fixture["fixture_id"], market, now)
            if quote_status == "pendiente":
                counters["cuotas_pendientes_1xbet"] += 1
                continue
            if quote_status == "caducada":
                counters["cuotas_caducadas_1xbet"] += 1
                continue
            if quote_status == "invalida":
                counters["cuotas_invalidas_1xbet"] += 1
                continue
            if quote_status == "cuota_inferior":
                counters["cuotas_inferiores_1_50_1xbet"] += 1
                continue
            # Segunda barrera: una cuota no llega al modelo si no sobrevivió al filtro.
            quote_data = odds_operativas.get(market)
            if not isinstance(quote_data, dict):
                counters["cuotas_invalidas_1xbet"] += 1
                continue
            counters["cuotas_confirmadas_vigentes_1xbet"] += 1
            lam = estimate(history, fixture, metric, "partido" if metric == "goles" else team_side)
            prob_over = poisson_over(lam, line) if lam is not None else None
            if prob_over is None:
                counters["estadisticas_insuficientes"] += 1
                continue
            probability = prob_over if direction == "over" else 1.0 - prob_over
            base_probability_pct = round(probability * 100, 1)
            probability_pct, learning_adjustment, learning_sample = learn_from_errors(
                base_probability_pct, market, fixture["kickoff"],
                [p for p in current.values() if p.get("modelo_version") == VERSION]
            )
            if probability_pct < PROB_MIN:
                counters["probabilidad_inferior_65"] += 1
                continue
            ev = valor_esperado(probability_pct, price)
            if ev is None or ev < MIN_EV:
                counters["valor_esperado_inferior_3_pct"] += 1
                continue
            pid = f"{VERSION}:{fixture['fixture_id']}:{market.casefold()}"
            if pid in current:
                counters["duplicados"] += 1
                continue
            contexto = construir_contexto_jugadores(
                fixture, indice_jugadores, datos_fixture_jugadores
            )
            counters["candidatos_con_contexto_jugadores"] += int(contexto["disponible"])
            counters["candidatos_con_bajas_verificadas"] += int(contexto["bajas_verificadas"])
            counters["candidatos_con_alineacion_verificada"] += int(contexto["alineacion_verificada"])
            counters["candidatos_con_estadisticas_individuales"] += int(contexto["estadisticas_individuales_disponibles"])
            new_candidates.append({
                "id": pid, "fixture_id": fixture["fixture_id"], "fecha": fixture["fecha"],
                "liga": fixture["liga"], "pais": fixture["pais"],
                "local": fixture["local"], "visitante": fixture["visitante"],
                "mercado": market, "probabilidad_cerebro": probability_pct,
                "probabilidad_base_cerebro": base_probability_pct,
                "ajuste_aprendizaje_pp": learning_adjustment,
                "muestra_aprendizaje": learning_sample,
                "cuota_casa": price, "valor_esperado_pct": round(ev * 100, 2), "casa_cuotas": "1xBet", "cuota_confirmada_en": quote_data.get("confirmada_en"),
                "capturado_en": now.isoformat(), "resultado": None, "evaluado_en": None,
                "estado_partido": "NS", "modo": "SOMBRA", "modelo_version": VERSION,
                "modelo_fuente": "historico_resultados + partidos + cuotas_1xbet",
                "metodo": "Poisson independiente + calibración residual aprendida de errores propios",
                "independiente": True, "probabilidad_vortex": None,
                "muestra_minima_equipo": MIN_MUESTRA_EQUIPO,
                "contexto_jugadores": contexto,
            })
    today = now.astimezone(ZoneInfo("America/Bogota")).date().isoformat()
    already_today = [p for p in current.values()
                     if p.get("modelo_version") == VERSION
                     and dt(p.get("capturado_en")) is not None
                     and dt(p.get("capturado_en")).astimezone(ZoneInfo("America/Bogota")).date().isoformat() == today]
    used_fixtures = defaultdict(int)
    for p in already_today:
        used_fixtures[str(p.get("fixture_id"))] += 1
    remaining = max(0, MAX_DIA - len(already_today))
    new_candidates.sort(key=lambda p: (p["probabilidad_cerebro"], p["cuota_casa"]), reverse=True)
    for p in new_candidates:
        if remaining <= 0:
            counters["limite_diario"] += 1
            continue
        if used_fixtures[p["fixture_id"]] >= MAX_FIXTURE:
            counters["limite_por_partido"] += 1
            continue
        current[p["id"]] = p
        used_fixtures[p["fixture_id"]] += 1
        remaining -= 1
        counters["pronosticos_nuevos_generados"] += 1
    counters["candidatos_elegibles"] = len(new_candidates)
    predictions = list(current.values())
    results = seguimiento.construir_resultados()
    resolve_old(predictions, results)
    actualizar_estado_cuotas_predicciones(predictions, quotes, now)
    predictions.sort(key=lambda p: (str(p.get("fecha") or ""), str(p.get("id") or "")))
    independent = [p for p in predictions if p.get("modelo_version") == VERSION]
    closed = [p for p in independent if p.get("resultado") in (0, 1)]
    wins = sum(p["resultado"] == 1 for p in closed)
    legacy = [p for p in predictions if p.get("modelo_version") != VERSION]
    learning_samples = learning_coverage(independent, now)
    learning_ready = sorted(market for market, count in learning_samples.items() if count >= 20)
    if counters["pronosticos_nuevos_generados"] > 0:
        functional_status = "operativo_sombra_con_pronosticos_nuevos"
    elif counters["cuotas_confirmadas_vigentes_1xbet"] == 0:
        functional_status = "bloqueado_sin_cuotas_1xbet_confirmadas"
    else:
        functional_status = "sin_pronosticos_que_superen_filtros"
    summary = {
        "estado": "NÉBULA AI INDEPENDIENTE V2 · MODO PRUEBA",
        "estado_funcional": functional_status,
        "independiente": True, "capturadas": len(independent),
        "registros_heredados": len(legacy), "pendientes": len(independent) - len(closed),
        "evaluadas": len(closed), "aciertos": wins, "fallos": len(closed) - wins,
        "acierto_pct": round(wins / len(closed) * 100, 2) if closed else None,
        "objetivo_diario": MAX_DIA, "aprendizaje_activo": bool(learning_ready),
        "aprendizaje_muestras_por_mercado": learning_samples,
        "mercados_con_aprendizaje_disponible": learning_ready,
        "ajuste_maximo_aprendizaje_pp": 5, "maximo_por_partido": MAX_FIXTURE,
        "candidatos_nuevos_detectados": len(new_candidates),
        "nuevos_generados_ejecucion": counters["pronosticos_nuevos_generados"],
        "pronosticos_pendientes_con_cuota_confirmada_actual": sum(
            p.get("modelo_version") == VERSION and p.get("resultado") is None
            and p.get("cuota_casa_vigente") is True for p in predictions
        ),
        "diagnostico_filtros": counters,
        "diagnostico_cuotas": {
            "confirmadas_vigentes": counters["cuotas_confirmadas_vigentes_1xbet"],
            "pendientes": counters["cuotas_pendientes_1xbet"],
            "caducadas": counters["cuotas_caducadas_1xbet"],
            "invalidas": counters["cuotas_invalidas_1xbet"],
            "inferiores_1_50": counters["cuotas_inferiores_1_50_1xbet"],
        },
    }
    output = {
        "version": 2, "modo": "sombra", "generado_en": now.isoformat(),
        "interviene_en_predicciones_oficiales": False, "envia_telegram": False,
        "usa_predicciones_vortex_como_entrada": False,
        "fuentes": {"historico_partidos": len(history), "fixtures_futuros": len(fixtures),
                    "archivo_cuotas_1xbet_actualizado_en": snapshot_cuotas.get("ultima_ejecucion_en") or snapshot_cuotas.get("actualizado_en"),
                    "archivo_estadisticas_jugadores_actualizado_en": datos_temporada_jugadores.get("actualizado_en"),
                    "archivo_datos_jugadores_actualizado_en": datos_fixture_jugadores.get("actualizado_en"),
                    "equipos_con_estadisticas_individuales": len(indice_jugadores),
                    "casa_cuotas": "1xBet", "bookmaker_id": 11,
                    "vortex_main_commit": os.environ.get("VORTEX_MAIN_COMMIT")},
        "resumen": summary, "pronosticos": predictions,
    }
    temp = F_SALIDA.with_suffix(".tmp")
    temp.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, F_SALIDA)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    run()
