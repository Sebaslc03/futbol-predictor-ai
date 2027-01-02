#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cerebro independiente v4: modelo propio en modo sombra y sin cuotas.

Entradas: fixtures e histórico de resultados/estadísticas verificadas.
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
F_LIGAS_PRIORITARIAS = DATA / "ligas_prioritarias.json"
F_CUOTAS_BETANO = DATA / "cuotas_betano.json"
F_CUOTAS_1XBET = DATA / "cuotas_1xbet.json"
F_SALIDA = DATA / "cerebro_sombra.json"
VERSION = "independiente_v4_sin_cuotas"
MIN_MUESTRA_EQUIPO = 6
MIN_MUESTRA_LIGA = 12
CUOTA_MIN = 1.50
PROB_MIN = 65.0
CUOTA_MAX_EDAD_MIN = 10
MIN_EV = 0.03
MERCADOS_SIN_CUOTAS = ("Más de 1.5 goles", "Más de 2.5 goles", "Menos de 3.5 goles")
# Mercados estadísticos: solo se generan cuando hay muestra suficiente de ambos
# equipos y del historial de la competición. Cada línea aprende por separado.
MERCADOS_ESTADISTICOS_SIN_CUOTAS = (
    "Más de 7.5 córners", "Más de 8.5 córners", "Más de 9.5 córners",
    "Más de 2.5 tarjetas amarillas", "Más de 3.5 tarjetas amarillas",
    "Más de 0.5 tarjetas rojas",
    "Más de 6.5 tiros a puerta", "Más de 7.5 tiros a puerta",
    "Más de 18.5 tiros totales", "Más de 20.5 tiros totales",
    "Más de 22.5 faltas",
)
F_EN_DIRECTO = DATA / "en_directo.json"
MAX_OBSERVACIONES_TEMPORALES = 15000
MAX_DIA = 30
MAX_FIXTURE = 2
LINEAS_GOLES = (1.5, 2.5, 3.5, 4.5)
CAMPOS = {
    "goles": "goles",
    "córner": "corners", "corner": "corners",
    "tarjetas amarillas": "amarillas", "tarjeta amarilla": "amarillas", "amarilla": "amarillas",
    "tarjetas rojas": "rojas", "tarjeta roja": "rojas", "roja": "rojas",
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
    """Combina el histórico persistido con finales recientes de partidos.json.

    El motor VORTEX ya utiliza ambas fuentes. NÉBULA debe disponer de la misma
    muestra de resultados verificados sin esperar al siguiente ciclo histórico.
    Se deduplica por fixture y se fusionan estadísticas por equipo sin reemplazar
    valores existentes por nulos.
    """
    hist = load(F_HISTORICO, {})
    rows = hist if isinstance(hist, list) else hist.get("partidos", [])
    por_fixture = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("fixture_id") is None:
            continue
        por_fixture[str(row["fixture_id"])] = dict(row)

    partidos = load(F_PARTIDOS, {})
    actuales = partidos.get("partidos", []) if isinstance(partidos, dict) else []
    finales = {"FT", "AET", "PEN", "AWD", "WO"}
    campos_stats = ("corners", "amarillas", "rojas", "tiros_arco", "tiros_totales", "faltas")

    for raw in actuales if isinstance(actuales, list) else []:
        if not isinstance(raw, dict):
            continue
        fixture = raw.get("fixture") or {}
        estado = str((fixture.get("status") or {}).get("short") or "").upper()
        fid = fixture.get("id")
        teams = raw.get("teams") or {}
        home, away = teams.get("home") or {}, teams.get("away") or {}
        league = raw.get("league") or {}
        goals = raw.get("goals") or {}
        gh, ga = number(goals.get("home")), number(goals.get("away"))
        if (estado not in finales or fid is None or gh is None or ga is None
                or home.get("id") is None or away.get("id") is None):
            continue

        key_fixture = str(fid)
        incoming_stats = extract_stats(raw)
        incoming = {
            "fixture_id": key_fixture,
            "fecha": fixture.get("date"),
            "liga_id": league.get("id"),
            "local_id": home.get("id"),
            "visitante_id": away.get("id"),
            "local": home.get("name"),
            "visitante": away.get("name"),
            "goles_local": gh,
            "goles_visitante": ga,
            "estado": estado,
            "estadisticas": {"por_equipo": incoming_stats},
        }
        previous = por_fixture.get(key_fixture)
        if previous is None:
            por_fixture[key_fixture] = incoming
            continue

        combined = dict(previous)
        for field, value in incoming.items():
            if combined.get(field) in (None, "") and value not in (None, ""):
                combined[field] = value
        old_stats = extract_stats(previous)
        merged_sides = {}
        for side in ("local", "visitante"):
            old_side = old_stats.get(side) or {}
            new_side = incoming_stats.get(side) or {}
            merged_sides[side] = {
                field: new_side.get(field) if new_side.get(field) is not None else old_side.get(field)
                for field in campos_stats
            }
        combined["estadisticas"] = {"por_equipo": merged_sides}
        por_fixture[key_fixture] = combined

    result = []
    for row in por_fixture.values():
        if not isinstance(row, dict) or str(row.get("estado", "FT")).upper() not in finales:
            continue
        kickoff = dt(row.get("fecha"))
        home_goals, away_goals = number(row.get("goles_local")), number(row.get("goles_visitante"))
        if (not kickoff or home_goals is None or away_goals is None
                or row.get("local_id") is None or row.get("visitante_id") is None):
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


# Índices en memoria: evita recorrer todo el histórico una y otra vez por
# cada fixture y cada mercado. La versión anterior hacía búsquedas O(histórico)
# dentro de un bucle de miles de partidos futuros.
_TEAM_SAMPLE_INDEX = None
_LEAGUE_HISTORY_INDEX = None
_HISTORY_INDEX_ROWS_ID = None


def preparar_indices_historial(rows):
    global _TEAM_SAMPLE_INDEX, _LEAGUE_HISTORY_INDEX, _HISTORY_INDEX_ROWS_ID
    por_equipo = defaultdict(list)
    por_liga = defaultdict(list)
    ahora = datetime.now(timezone.utc)
    metricas = ("corners", "amarillas", "rojas", "tiros_arco", "tiros_totales", "faltas")

    for row in rows:
        fecha = row.get("fecha")
        if not fecha or fecha >= ahora:
            continue
        home_id, away_id = str(row.get("home_id") or ""), str(row.get("away_id") or "")
        league_id = str(row.get("liga_id") or "")
        if league_id:
            por_liga[league_id].append(row)

        def add(team_id, side, metric, value):
            if team_id and value is not None:
                por_equipo[(team_id, side, metric)].append((fecha, float(value)))

        add(home_id, "local", "goles", row.get("goals_home"))
        add(home_id, "contra_local", "goles", row.get("goals_away"))
        add(away_id, "visitante", "goles", row.get("goals_away"))
        add(away_id, "contra_visitante", "goles", row.get("goals_home"))
        stats = row.get("stats") or {}
        local_stats = stats.get("local") or {}
        away_stats = stats.get("visitante") or {}
        for metric in metricas:
            add(home_id, "local", metric, local_stats.get(metric))
            add(home_id, "contra_local", metric, away_stats.get(metric))
            add(away_id, "visitante", metric, away_stats.get(metric))
            add(away_id, "contra_visitante", metric, local_stats.get(metric))

    _TEAM_SAMPLE_INDEX = {
        key: [value for _, value in sorted(values, reverse=True)[:20]]
        for key, values in por_equipo.items()
    }
    _LEAGUE_HISTORY_INDEX = dict(por_liga)
    _HISTORY_INDEX_ROWS_ID = id(rows)
    return {"equipos_metricas": len(_TEAM_SAMPLE_INDEX), "ligas": len(_LEAGUE_HISTORY_INDEX)}


def team_sample(rows, team_id, side, metric, league_id=None):
    if (_HISTORY_INDEX_ROWS_ID == id(rows) and _TEAM_SAMPLE_INDEX is not None
            and not league_id):
        return list(_TEAM_SAMPLE_INDEX.get((str(team_id), side, metric), []))
    found = []
    for row in rows:
        if row["fecha"] >= datetime.now(timezone.utc):
            continue
        if side == "local" and row["home_id"] == team_id:
            value = row["goals_home"] if metric == "goles" else (row["stats"].get("local") or {}).get(metric)
        elif side == "visitante" and row["away_id"] == team_id:
            value = row["goals_away"] if metric == "goles" else (row["stats"].get("visitante") or {}).get(metric)
        elif side == "contra_local" and row["home_id"] == team_id:
            # Rival que enfrentó al equipo cuando jugó como local.
            value = row["goals_away"] if metric == "goles" else (row["stats"].get("visitante") or {}).get(metric)
        elif side == "contra_visitante" and row["away_id"] == team_id:
            # Rival que enfrentó al equipo cuando jugó como visitante.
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
            league_rows = (
                _LEAGUE_HISTORY_INDEX.get(str(league_id), [])
                if _HISTORY_INDEX_ROWS_ID == id(rows) and _LEAGUE_HISTORY_INDEX is not None
                else [r for r in rows if r["liga_id"] == league_id and r["fecha"] < datetime.now(timezone.utc)]
            )
            if min(map(len, (h_for, a_for, h_against, a_against))) < MIN_MUESTRA_EQUIPO:
                return None
            # La referencia de la competición requiere al menos 12 resultados
            # finalizados; un único partido no debe servir como media de liga.
            if len(league_rows) < MIN_MUESTRA_LIGA:
                return None
            league_home = mean([r["goals_home"] for r in league_rows])
            league_away = mean([r["goals_away"] for r in league_rows])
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


# Umbral conservador para activar aprendizaje independiente con datos reales.
MIN_APRENDIZAJE = 15


def estado_respaldo_probabilidad(muestra, calibracion_validada=False):
    """Distingue estimación matemática de probabilidad calibrada con evidencia propia."""
    sample = number(muestra)
    if sample is None or sample < MIN_APRENDIZAJE:
        return "muestra_propia_insuficiente"
    return "validada" if calibracion_validada is True else "calibracion_pendiente"


def learn_from_errors(base_probability, market, kickoff, previous, observed_at=None):
    """Calibración residual propia: solo predicciones V4 resueltas antes del kickoff."""
    prior = []
    cutoff = observed_at or kickoff
    market_key = key(market)
    for item in previous:
        if item.get("modelo_version") != VERSION or item.get("resultado") not in (0, 1):
            continue
        if key(item.get("mercado")) != market_key:
            continue
        old_date = dt(item.get("fecha"))
        old_probability = number(item.get("probabilidad_base_cerebro"))
        resolved_at = dt(item.get("evaluado_en"))
        if old_date and old_date < cutoff and resolved_at and resolved_at <= cutoff and old_probability is not None:
            prior.append((old_probability / 100.0, int(item["resultado"])))
    if len(prior) < MIN_APRENDIZAJE:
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


def normalizar_cuotas_betano(snapshot, now):
    """Normaliza cuotas Betano recientes (bookmaker 32)."""
    resultado = {"fuente": "cuotas_betano.json", "casa": "Betano", "bookmaker_id": 32, "actualizado_en": (snapshot or {}).get("actualizado_en"), "partidos": {}}
    partidos = (snapshot or {}).get("partidos", {})
    if not isinstance(partidos, dict): return resultado
    for fixture_id, fixture in partidos.items():
        if not isinstance(fixture, dict): continue
        cuotas = {}
        for market, dato in (fixture.get("cuotas") or {}).items():
            if not isinstance(dato, dict) or str(dato.get("bookmaker_id")) != "32": continue
            stamp = dt(dato.get("confirmada_en") or dato.get("actualizada_en"))
            price = number(dato.get("cuota"))
            source_status = str(dato.get("estado") or "").strip().casefold()
            if source_status in {"caducada", "expired"} or dato.get("caducada_en"): status = "caducada"
            elif price is None or stamp is None: status = "invalida"
            else:
                age = (now - stamp).total_seconds() / 60
                status = "confirmada" if source_status == "confirmada" and -2 <= age <= CUOTA_MAX_EDAD_MIN else "caducada"
            cuotas[str(market)] = {"cuota": price, "estado": status, "confirmada_en": stamp.isoformat() if stamp else None, "actualizada_en": stamp.isoformat() if stamp else None, "casa": "Betano", "bookmaker_id": 32, "mercado_fuente": dato.get("mercado_fuente"), "seleccion": dato.get("seleccion")}
        if cuotas: resultado["partidos"][str(fixture_id)] = {"cuotas": cuotas}
    return resultado

def combinar_cuotas_prioridad_betano(betano, one_x_bet):
    """Betano prevalece; 1xBet completa mercados sin confirmación Betano."""
    combined = {"fuente": "Betano_preferente_1xBet_respaldo", "casa": "Betano/1xBet", "partidos": {}}
    ids = set(betano.get("partidos", {})) | set(one_x_bet.get("partidos", {}))
    for fixture_id in ids:
        selected = {}
        fallback = ((one_x_bet.get("partidos") or {}).get(str(fixture_id), {}).get("cuotas") or {})
        primary = ((betano.get("partidos") or {}).get(str(fixture_id), {}).get("cuotas") or {})
        selected.update(fallback)
        for market, quote in primary.items():
            if quote.get("estado") == "confirmada" or market not in selected:
                selected[market] = quote
        if selected: combined["partidos"][str(fixture_id)] = {"cuotas": selected}
    return combined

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


def capturar_observaciones_temporales(previous, now, fixtures=None, context_by_fixture=None):
    """Guarda cambios reales pre/durante/post partido sin inventar estadísticas.

    La clave de deduplicación usa estado, minuto, marcador y estadísticas; solo
    se agrega una observación cuando hay un cambio verificable.
    """
    source = load(F_EN_DIRECTO, {}) or {}
    rows = source.get("partidos", []) if isinstance(source, dict) else []
    history = list(previous) if isinstance(previous, list) else []
    seen = {
        str(item.get("firma")) for item in history
        if isinstance(item, dict) and item.get("firma")
    }
    added = 0
    for match in rows if isinstance(rows, list) else []:
        if not isinstance(match, dict):
            continue
        fixture = match.get("fixture") or {}
        fixture_id = fixture.get("id")
        if fixture_id is None:
            continue
        status = fixture.get("status") or {}
        teams = match.get("teams") or {}
        goals = match.get("goals") or {}
        stats = extract_stats(match)
        events = match.get("events") if isinstance(match.get("events"), list) else []
        lineups = match.get("lineups") if isinstance(match.get("lineups"), list) else []
        signature_data = {
            "fixture_id": str(fixture_id),
            "estado": str(status.get("short") or ""),
            "minuto": status.get("elapsed"),
            "goles_local": goals.get("home"),
            "goles_visitante": goals.get("away"),
            "estadisticas": stats,
            "eventos": len(events),
            "alineaciones": len(lineups),
        }
        signature = json.dumps(signature_data, sort_keys=True, ensure_ascii=False)
        if signature in seen:
            continue
        seen.add(signature)
        history.append({
            "firma": signature,
            "fixture_id": str(fixture_id),
            "observado_en": now.isoformat(),
            "fecha_partido": fixture.get("date"),
            "estado": signature_data["estado"],
            "minuto": signature_data["minuto"],
            "marcador": {"local": goals.get("home"), "visitante": goals.get("away")},
            "equipos": {
                "local": (teams.get("home") or {}).get("name"),
                "visitante": (teams.get("away") or {}).get("name"),
            },
            "estadisticas": stats,
            "eventos_registrados": len(events),
            "alineaciones_registradas": len(lineups),
            "tipo_observacion": "en_directo" if signature_data["estado"] not in {"NS", "TBD", ""} else "previa",
            "fuente": "datos/en_directo.json",
        })
        added += 1
    # Captura también el contexto previo disponible por fixture: alineaciones,
    # suplentes, bajas y estadísticas individuales. Los estados no consultados
    # permanecen explícitos; nunca se convierten en ausencias confirmadas.
    for fixture in fixtures or []:
        if not isinstance(fixture, dict):
            continue
        fixture_id = str(fixture.get("fixture_id") or "")
        if not fixture_id:
            continue
        context = (context_by_fixture or {}).get(fixture_id) or {}
        signature_data = {
            "fixture_id": fixture_id,
            "tipo": "previa",
            "fecha": fixture.get("fecha"),
            "contexto_jugadores": context,
        }
        signature = json.dumps(signature_data, sort_keys=True, ensure_ascii=False)
        if signature in seen:
            continue
        seen.add(signature)
        history.append({
            "firma": signature,
            "fixture_id": fixture_id,
            "observado_en": now.isoformat(),
            "fecha_partido": fixture.get("fecha"),
            "estado": fixture.get("estado") or "NS",
            "minuto": None,
            "marcador": None,
            "equipos": {"local": fixture.get("local"), "visitante": fixture.get("visitante")},
            "contexto_jugadores": context,
            "tipo_observacion": "previa",
            "fuente": "datos_jugadores.json + estadisticas_jugadores_temporada.json",
        })
        added += 1
    history.sort(key=lambda item: item.get("observado_en") or "")
    return history[-MAX_OBSERVACIONES_TEMPORALES:], added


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
    probability = number(probabilidad_pct)
    price = number(cuota)
    if probability is None or price is None:
        return None
    return (probability / 100.0) * price - 1.0


def rango_cuota_estudio(cuota):
    """Clasifica cuotas frescas para análisis; no elimina rangos del aprendizaje."""
    price = number(cuota)
    if price is None:
        return None
    if price < 1.30:
        return "menor_1_30"
    if price < 1.50:
        return "1_30_a_1_49"
    if price < 2.00:
        return "1_50_a_1_99"
    return "2_00_o_mas"


def evaluar_elegibilidad_combo(probabilidad_pct, cuota, estado_cuota,
                                calibracion_validada=False):
    """Puerta de publicación; no filtra ni descarta registros de aprendizaje."""
    probability = number(probabilidad_pct)
    price = number(cuota)
    ev = valor_esperado(probability, price)
    return bool(
        probability is not None and probability >= PROB_MIN
        and bool(calibracion_validada)
        and str(estado_cuota or "").strip().casefold() == "confirmada"
        and price is not None and price >= CUOTA_MIN
        and ev is not None and ev >= MIN_EV
    )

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
        # Mostrar toda cuota confirmada y fresca como referencia de estudio,
        # incluso si está por debajo de 1.50. Ese umbral solo bloquea combos.
        quote_is_current = status in {"confirmada", "cuota_inferior"}
        item["cuota_casa_vigente"] = quote_is_current
        item["cuota_casa_actual"] = price if quote_is_current else None
        raw_quote = (((quotes.get("partidos") or {}).get(str(item.get("fixture_id")), {}).get("cuotas") or {}).get(item.get("mercado")) or {})
        item["casa_cuotas"] = raw_quote.get("casa") or ("Betano" if raw_quote.get("bookmaker_id") == 32 else "1xBet" if raw_quote.get("bookmaker_id") == 11 else None)
        item["cuota_proveedor"] = item["casa_cuotas"]
        item["cuota_estado_actualizado_en"] = now.isoformat()
        # Las cuotas frescas se conservan para estudio incluso si son bajas.
        study_price = price if status in {"confirmada", "cuota_inferior"} else None
        item["cuota_estudio_actual"] = study_price
        item["rango_cuota_estudio"] = rango_cuota_estudio(study_price)
        item["ev_estimado"] = valor_esperado(
            item.get("probabilidad_cerebro"), study_price
        )
        # La calibración nunca se presume: solo otro proceso de validación puede
        # marcarla como verdadera tras evidencia cerrada suficiente.
        item.setdefault("calibracion_validada", False)
        eligible = evaluar_elegibilidad_combo(
            item.get("probabilidad_cerebro"), price, status,
            item.get("calibracion_validada", False),
        )
        item["elegible_combo"] = eligible
        if eligible:
            item["motivo_no_elegible_combo"] = None
        elif number(item.get("probabilidad_cerebro")) is None or number(item.get("probabilidad_cerebro")) < PROB_MIN:
            item["motivo_no_elegible_combo"] = "probabilidad_inferior_65"
        elif status == "cuota_inferior":
            item["motivo_no_elegible_combo"] = "cuota_inferior_1_50"
        elif status != "confirmada":
            item["motivo_no_elegible_combo"] = "cuota_no_confirmada"
        elif not item.get("calibracion_validada", False):
            item["motivo_no_elegible_combo"] = "calibracion_no_validada"
        elif item.get("ev_estimado") is None or item["ev_estimado"] < MIN_EV:
            item["motivo_no_elegible_combo"] = "valor_esperado_inferior_3"
        else:
            item["motivo_no_elegible_combo"] = "no_elegible"


def resolve_old(records, results):
    for p in records:
        result = results.get(str(p.get("fixture_id")))
        if not result or result.get("estado") not in {"FT", "AET", "PEN", "AWD", "WO"}:
            continue
        ya_cerrado = p.get("resultado") in (0, 1)
        # Los resultados antiguos también necesitan conservar las estadísticas
        # reales para que el historial de tarjetas pueda mostrar el conteo final.
        if ya_cerrado and p.get("resultado_real"):
            continue
        hit = seguimiento.evaluar(p.get("mercado"), result)
        if not isinstance(hit, bool):
            continue
        if ya_cerrado:
            # Nunca reescribir un resultado histórico distinto: solo completar
            # sus datos reales cuando la evaluación coincide con lo ya guardado.
            if int(hit) != p.get("resultado"):
                continue
        else:
            p["resultado"] = int(hit)
            p["evaluado_en"] = datetime.now(timezone.utc).isoformat()
        p["estado_partido"] = result.get("estado")
        p["fuente_resultado"] = "resultado_real"
        p["resultado_real"] = {
            "goles_local": result.get("goles_local"),
            "goles_visitante": result.get("goles_visitante"),
            "estadisticas": result.get("estadisticas"),
            "estado": result.get("estado"),
        }


def independent_captures_today(rows, today):
    """Cuenta el cupo diario entre versiones independientes, sin mezclar su aprendizaje."""
    zone = ZoneInfo("America/Bogota")
    return [
        p for p in rows
        if str(p.get("modelo_version") or "").startswith("independiente_v")
        and dt(p.get("capturado_en")) is not None
        and dt(p.get("capturado_en")).astimezone(zone).date().isoformat() == today
    ]


def ordenar_candidatos_por_liga(candidates, league_ids):
    """Prioriza ligas configuradas; dentro de cada liga conserva mayor probabilidad."""
    rank = {str(league_id): i for i, league_id in enumerate(league_ids)}
    return sorted(
        candidates,
        key=lambda p: (
            rank.get(str(p.get("liga_id") or ""), len(rank)),
            -float(p.get("probabilidad_cerebro") or 0),
        ),
    )


def estado_funcional(counters):
    """Distingue falta de datos de un cupo diario ya consumido."""
    if counters.get("pronosticos_nuevos_generados", 0) > 0:
        return "operativo_sombra_con_pronosticos_nuevos"
    if counters.get("candidatos_elegibles", 0) > 0 and counters.get("limite_diario", 0) > 0:
        return "cupo_diario_completo"
    if counters.get("estadisticas_insuficientes", 0) > 0:
        return "sin_pronosticos_suficientemente_respaldados"
    return "sin_pronosticos_que_superen_filtros"


def run():
    now = datetime.now(timezone.utc)
    history = historical_rows()
    indices = preparar_indices_historial(history)
    print(json.dumps({"indice_historico": indices}, ensure_ascii=False), flush=True)
    fixtures = fixture_rows()
    snapshot_betano = normalizar_cuotas_betano(load(F_CUOTAS_BETANO, {}) or {}, now)
    snapshot_1xbet = normalizar_cuotas_1xbet(load(F_CUOTAS_1XBET, {}) or {}, now)
    snapshot_cuotas = combinar_cuotas_prioridad_betano(snapshot_betano, snapshot_1xbet)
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
    state = load(F_SALIDA, {}) or {}
    all_predictions = state.get("pronosticos", []) if isinstance(state.get("pronosticos"), list) else []
    for item in all_predictions:
        version_anterior = str(item.get("modelo_version") or "")
        if version_anterior.startswith("independiente_v") and version_anterior != VERSION:
            item.setdefault("tipo_registro", "VERSION_ANTERIOR_NO_ENTRENABLE")
        elif version_anterior != VERSION:
            item.setdefault("tipo_registro", "LEGADO_NO_INDEPENDIENTE")
    current = {p.get("id"): p for p in all_predictions if p.get("id")}
    # Cerrar primero: los resultados ya disponibles pueden entrenar candidatos nuevos
    # en esta misma ejecución, sin usar resultados posteriores al instante de captura.
    resolve_old(list(current.values()), seguimiento.construir_resultados())
    counters = {
        "fixtures_futuros": len(fixtures), "mercados_revisados": 0,
        "mercado_no_soportado": 0, "estadisticas_insuficientes": 0,
        "probabilidad_inferior_65": 0,
        "duplicados": 0, "limite_por_partido": 0,
        "limite_diario": 0, "candidatos_elegibles": 0,
        "pronosticos_nuevos_generados": 0,
        "pronosticos_nuevos_generados_con_aprendizaje": 0,
        "candidatos_con_contexto_jugadores": 0,
        "candidatos_con_bajas_verificadas": 0,
        "candidatos_con_alineacion_verificada": 0,
        "candidatos_con_estadisticas_individuales": 0,
        "candidatos_ligas_prioritarias": 0,
        "candidatos_otras_ligas": 0,
        "pronosticos_nuevos_ligas_prioritarias": 0,
        "pronosticos_nuevos_otras_ligas": 0,
        "fixtures_con_contexto_jugadores": 0,
        "fixtures_con_bajas_verificadas": 0,
        "fixtures_con_alineacion_verificada": 0,
        "fixtures_con_estadisticas_individuales": 0,
        "fixtures_con_estadisticas_ambos_equipos": 0,
    }
    new_candidates = []
    contexto_por_fixture = {}
    config_ligas = load(F_LIGAS_PRIORITARIAS, {"league_ids": []})
    ligas_prioritarias = [
        str(x) for x in config_ligas.get("league_ids", [])
    ] if isinstance(config_ligas, dict) else []
    prioridad_liga = {league_id: i for i, league_id in enumerate(ligas_prioritarias)}
    for fixture in fixtures:
        contexto = construir_contexto_jugadores(
            fixture, indice_jugadores, datos_fixture_jugadores
        )
        contexto_por_fixture[fixture["fixture_id"]] = contexto
        counters["fixtures_con_contexto_jugadores"] += int(contexto["disponible"])
        counters["fixtures_con_bajas_verificadas"] += int(contexto["bajas_verificadas"])
        counters["fixtures_con_alineacion_verificada"] += int(contexto["alineacion_verificada"])
        counters["fixtures_con_estadisticas_individuales"] += int(contexto["estadisticas_individuales_disponibles"])
        ambos_con_stats = all(
            (contexto.get(lado, {}).get("estadisticas_temporada") or {}).get("detalle_jugadores")
            for lado in ("local", "visitante")
        )
        counters["fixtures_con_estadisticas_ambos_equipos"] += int(bool(ambos_con_stats))
        for market in (*MERCADOS_SIN_CUOTAS, *MERCADOS_ESTADISTICOS_SIN_CUOTAS):
            counters["mercados_revisados"] += 1
            parsed = parse_market(market)
            if not parsed:
                counters["mercado_no_soportado"] += 1
                continue
            direction, line, metric, team_side = parsed
            lam = estimate(history, fixture, metric, "partido" if metric == "goles" else team_side)
            prob_over = poisson_over(lam, line) if lam is not None else None
            if prob_over is None:
                counters["estadisticas_insuficientes"] += 1
                continue
            probability = prob_over if direction == "over" else 1.0 - prob_over
            base_probability_pct = round(probability * 100, 1)
            probability_pct, learning_adjustment, learning_sample = learn_from_errors(
                base_probability_pct, market, fixture["kickoff"],
                [p for p in current.values() if p.get("modelo_version") == VERSION], observed_at=now
            )
            cumple_probabilidad_combo = probability_pct >= PROB_MIN
            if not cumple_probabilidad_combo:
                # Se conserva en el registro experimental para aprender también de
                # probabilidades inferiores al umbral; nunca será elegible para combo.
                counters["probabilidad_inferior_65"] += 1
            pid = f"{VERSION}:{fixture['fixture_id']}:{market.casefold()}"
            if pid in current:
                counters["duplicados"] += 1
                continue
            contexto = contexto_por_fixture[fixture["fixture_id"]]
            es_liga_prioritaria = fixture["liga_id"] in prioridad_liga
            counters["candidatos_ligas_prioritarias" if es_liga_prioritaria else "candidatos_otras_ligas"] += 1
            counters["candidatos_con_contexto_jugadores"] += int(contexto["disponible"])
            counters["candidatos_con_bajas_verificadas"] += int(contexto["bajas_verificadas"])
            counters["candidatos_con_alineacion_verificada"] += int(contexto["alineacion_verificada"])
            counters["candidatos_con_estadisticas_individuales"] += int(contexto["estadisticas_individuales_disponibles"])
            new_candidates.append({
                "id": pid, "fixture_id": fixture["fixture_id"], "fecha": fixture["fecha"],
                "liga": fixture["liga"], "liga_id": fixture["liga_id"], "pais": fixture["pais"],
                "local": fixture["local"], "visitante": fixture["visitante"],
                "mercado": market, "probabilidad_cerebro": probability_pct,
                "probabilidad_base_cerebro": base_probability_pct,
                "ajuste_aprendizaje_pp": learning_adjustment,
                "muestra_aprendizaje": learning_sample,
                "estado_respaldo_probabilidad": estado_respaldo_probabilidad(learning_sample),
                "cumple_probabilidad_minima_combo": cumple_probabilidad_combo,
                "cuota_minima_combo": CUOTA_MIN,
                "cuota_casa": None, "valor_esperado_pct": None, "casa_cuotas": None, "cuota_confirmada_en": None,
                "elegible_combo": False,
                "motivo_no_elegible_combo": (
                    "cuota_no_confirmada" if cumple_probabilidad_combo
                    else "probabilidad_inferior_65"
                ),
                "capturado_en": now.isoformat(), "resultado": None, "evaluado_en": None,
                "estado_partido": "NS", "modo": "PREDICCION_SIN_CUOTAS", "modelo_version": VERSION,
                "modelo_fuente": "historico_resultados + partidos + estadisticas verificadas",
                "metodo": "Poisson independiente + calibración residual aprendida de errores propios",
                "independiente": True, "probabilidad_vortex": None,
                "muestra_minima_equipo": MIN_MUESTRA_EQUIPO,
                "contexto_jugadores": contexto,
            })
    today = now.astimezone(ZoneInfo("America/Bogota")).date().isoformat()
    # El cupo diario se comparte entre versiones para no superar 30 capturas
    # al corregir o actualizar el modelo durante el mismo día local.
    already_today = independent_captures_today(list(current.values()), today)
    used_fixtures = defaultdict(int)
    for p in already_today:
        used_fixtures[str(p.get("fixture_id"))] += 1
    remaining = max(0, MAX_DIA - len(already_today))
    new_candidates = ordenar_candidatos_por_liga(new_candidates, ligas_prioritarias)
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
        if p.get("muestra_aprendizaje", 0) >= MIN_APRENDIZAJE:
            counters["pronosticos_nuevos_generados_con_aprendizaje"] += 1
        es_liga_prioritaria = str(p.get("liga_id") or "") in prioridad_liga
        counters["pronosticos_nuevos_ligas_prioritarias" if es_liga_prioritaria else "pronosticos_nuevos_otras_ligas"] += 1
    counters["candidatos_elegibles"] = len(new_candidates)
    predictions = list(current.values())
    actualizar_estado_cuotas_predicciones(predictions, snapshot_cuotas, now)
    results = seguimiento.construir_resultados()
    resolve_old(predictions, results)
    predictions.sort(key=lambda p: (str(p.get("fecha") or ""), str(p.get("id") or "")))
    independent_all = [
        p for p in predictions
        if str(p.get("modelo_version") or "").startswith("independiente_v")
    ]
    independent = [p for p in independent_all if p.get("modelo_version") == VERSION]
    previous_versions = [p for p in independent_all if p.get("modelo_version") != VERSION]
    closed = [p for p in independent if p.get("resultado") in (0, 1)]
    wins = sum(p["resultado"] == 1 for p in closed)
    legacy = [p for p in predictions if not str(p.get("modelo_version") or "").startswith("independiente_v")]
    learning_samples = learning_coverage(independent, now)
    learning_ready = sorted(market for market, count in learning_samples.items() if count >= MIN_APRENDIZAJE)
    functional_status = estado_funcional(counters)
    observaciones, observaciones_nuevas = capturar_observaciones_temporales(
        state.get("observaciones_temporales", []), now, fixtures, contexto_por_fixture
    )
    summary = {
        "estado": "NÉBULA AI INDEPENDIENTE V4 · APRENDIZAJE MULTIMERCADO Y TEMPORAL",
        "modelo_version_actual": VERSION,
        "estado_funcional": functional_status,
        "independiente": True, "capturadas": len(independent_all),
        "capturadas_modelo_actual": len(independent),
        "versiones_anteriores": len(previous_versions),
        "registros_heredados": len(legacy),
        "pendientes": sum(p.get("resultado") not in (0, 1) for p in independent_all),
        "pendientes_modelo_actual": len(independent) - len(closed),
        "evaluadas": len(closed), "aciertos": wins, "fallos": len(closed) - wins,
        "acierto_pct": round(wins / len(closed) * 100, 2) if closed else None,
        "objetivo_diario": MAX_DIA, "aprendizaje_activo": bool(learning_ready),
        "aprendizaje_muestras_por_mercado": learning_samples,
        "mercados_con_aprendizaje_disponible": learning_ready,
        "candidatos_con_muestra_aprendizaje": sum(p.get("muestra_aprendizaje", 0) >= MIN_APRENDIZAJE for p in new_candidates),
        "aprendizaje_aplicado_ejecucion": any(p.get("muestra_aprendizaje", 0) >= MIN_APRENDIZAJE for p in new_candidates),
        "ajustes_no_cero_ejecucion": sum(p.get("ajuste_aprendizaje_pp", 0) != 0 for p in new_candidates),
        "nuevos_generados_con_aprendizaje": counters["pronosticos_nuevos_generados_con_aprendizaje"],
        "ajuste_maximo_aprendizaje_pp": 5, "maximo_por_partido": MAX_FIXTURE,
        "candidatos_nuevos_detectados": len(new_candidates),
        "nuevos_generados_ejecucion": counters["pronosticos_nuevos_generados"],
        "pronosticos_pendientes_sin_cuotas": sum(
            p.get("resultado") is None for p in independent_all
        ),
        "modo_sin_cuotas": False,
        "cuotas_betano_partidos": len(snapshot_betano.get("partidos", {})),
        "cuotas_1xbet_partidos_respaldo": len(snapshot_1xbet.get("partidos", {})),
        "pronosticos_con_cuota_vigente": sum(p.get("cuota_casa_vigente") is True for p in independent if p.get("resultado") not in (0, 1)),
        "pronosticos_sin_cuota_vigente": sum(p.get("cuota_casa_vigente") is not True for p in independent if p.get("resultado") not in (0, 1)),
        "proveedor_principal_cuotas": "Betano", "proveedor_respaldo_cuotas": "1xBet",
        "mercados_evaluados": list((*MERCADOS_SIN_CUOTAS, *MERCADOS_ESTADISTICOS_SIN_CUOTAS)),
        "mercados_goles": list(MERCADOS_SIN_CUOTAS),
        "mercados_estadisticos": list(MERCADOS_ESTADISTICOS_SIN_CUOTAS),
        "observaciones_temporales_totales": len(observaciones),
        "observaciones_temporales_nuevas_ejecucion": observaciones_nuevas,
        "observaciones_por_fixture": len({x.get("fixture_id") for x in observaciones}),
        "aprendizaje_por_mercado_independiente": True,
        "aprendizaje_contexto_jugadores_aplicado": False,
        "motivo_contexto_no_aplicado": "Se registra alineación, bajas y rendimiento individual; el impacto en probabilidad requiere calibración histórica específica.",
        "diagnostico_filtros": counters,
    }
    output = {
        "version": 4, "modo": "prediccion_independiente_con_y_sin_cuotas_sombra", "generado_en": now.isoformat(),
        "interviene_en_predicciones_oficiales": False, "envia_telegram": False,
        "usa_predicciones_vortex_como_entrada": False,
        "fuentes": {"historico_partidos": len(history), "fixtures_futuros": len(fixtures),
                    "archivo_estadisticas_jugadores_actualizado_en": datos_temporada_jugadores.get("actualizado_en"),
                    "archivo_datos_jugadores_actualizado_en": datos_fixture_jugadores.get("actualizado_en"),
                    "equipos_con_estadisticas_individuales": len(indice_jugadores),
                    "cuotas_utilizadas": True, "proveedor_principal": "Betano", "proveedor_respaldo": "1xBet",
                    "cuotas_betano_actualizado_en": snapshot_betano.get("actualizado_en"),
                    "cuotas_1xbet_actualizado_en": snapshot_1xbet.get("actualizado_en"),
                    "vortex_main_commit": os.environ.get("VORTEX_MAIN_COMMIT")},
        "resumen": summary, "pronosticos": predictions,
        "observaciones_temporales": observaciones,
    }
    temp = F_SALIDA.with_suffix(".tmp")
    temp.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, F_SALIDA)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    run()
