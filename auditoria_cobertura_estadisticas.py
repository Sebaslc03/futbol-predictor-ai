#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auditoría estadística de solo lectura: cobertura por mercado, liga y equipo/rol.

No consulta API, no modifica el histórico y no interviene en las predicciones.
"""
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("datos")
INPUT = ROOT / "historico_resultados.json"
OUTPUT = ROOT / "auditoria_cobertura_estadisticas.json"
MARKETS = (
    "corners", "amarillas", "rojas", "tiros_arco", "tiros_totales", "faltas",
    "xg", "posesion", "tiros_bloqueados", "tiros_dentro_area",
    "tiros_fuera_area", "tiros_fuera", "paradas_portero", "fuera_juego",
)


def as_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.replace("%", "").strip()
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def read_matches(path=INPUT):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        matches = data
    elif isinstance(data, dict) and isinstance(data.get("partidos"), list):
        matches = data["partidos"]
    else:
        raise ValueError("El histórico debe ser una lista o un objeto con 'partidos'.")
    return [item for item in matches if isinstance(item, dict)]


def unique_matches(matches):
    """Deduplica por fixture_id, conservando el registro con captura más reciente."""
    chosen = {}
    without_id = []
    for match in matches:
        fixture_id = match.get("fixture_id")
        if fixture_id is None:
            without_id.append(match)
            continue
        key = str(fixture_id)
        previous = chosen.get(key)
        stamp = str(match.get("capturado_en") or "")
        old_stamp = str((previous or {}).get("capturado_en") or "")
        if previous is None or stamp >= old_stamp:
            chosen[key] = match
    return list(chosen.values()) + without_id


def audit(matches):
    matches = unique_matches(matches)
    market_slots = {m: {"local": 0, "visitante": 0, "ambos_lados": 0} for m in MARKETS}
    league = defaultdict(lambda: {"partidos": 0, "mercados": defaultdict(lambda: {"local": 0, "visitante": 0, "ambos_lados": 0})})
    teams = defaultdict(lambda: {"liga_id": None, "equipo": None, "rol": None, "partidos_historicos": 0, "mercados": defaultdict(list)})

    for match in matches:
        stats = match.get("estadisticas")
        stats = stats if isinstance(stats, dict) else {}
        sides = {side: stats.get(side) if isinstance(stats.get(side), dict) else {} for side in ("local", "visitante")}
        league_id = str(match.get("liga_id") or "sin_liga")
        league[league_id]["partidos"] += 1

        for market in MARKETS:
            values = {side: as_number(sides[side].get(market)) for side in sides}
            for side, value in values.items():
                if value is not None:
                    market_slots[market][side] += 1
                    league[league_id]["mercados"][market][side] += 1
            if values["local"] is not None and values["visitante"] is not None:
                market_slots[market]["ambos_lados"] += 1
                league[league_id]["mercados"][market]["ambos_lados"] += 1

        for side, id_field, name_field in (
            ("local", "local_id", "local"),
            ("visitante", "visitante_id", "visitante"),
        ):
            team_id = match.get(id_field)
            if team_id is None:
                continue
            key = f"{team_id}:{side}"
            row = teams[key]
            row["liga_id"] = league_id
            row["equipo"] = match.get(name_field) or str(team_id)
            row["rol"] = side
            row["partidos_historicos"] += 1
            for market in MARKETS:
                value = as_number(sides[side].get(market))
                if value is not None:
                    row["mercados"][market].append(value)

    total = len(matches)
    market_summary = {}
    for market, counts in market_slots.items():
        market_summary[market] = {
            **counts,
            "slots_posibles_por_lado": total,
            "cobertura_local_pct": round(100 * counts["local"] / total, 2) if total else 0,
            "cobertura_visitante_pct": round(100 * counts["visitante"] / total, 2) if total else 0,
            "cobertura_ambos_lados_pct": round(100 * counts["ambos_lados"] / total, 2) if total else 0,
        }

    league_summary = []
    for league_id, row in league.items():
        league_summary.append({
            "liga_id": league_id,
            "partidos": row["partidos"],
            "mercados": {
                market: {
                    **counts,
                    "cobertura_ambos_lados_pct": round(100 * counts["ambos_lados"] / row["partidos"], 2) if row["partidos"] else 0,
                }
                for market, counts in row["mercados"].items()
            },
        })
    league_summary.sort(key=lambda item: (-item["partidos"], item["liga_id"]))

    team_summary = []
    for key, row in teams.items():
        markets = {}
        for market, values in row["mercados"].items():
            markets[market] = {
                "muestras": len(values),
                "promedio": round(sum(values) / len(values), 3) if values else None,
            }
        team_summary.append({
            "equipo_id_rol": key,
            "liga_id": row["liga_id"],
            "equipo": row["equipo"],
            "rol": row["rol"],
            "partidos_historicos": row["partidos_historicos"],
            "mercados": markets,
        })
    team_summary.sort(key=lambda item: (item["equipo"].casefold(), item["rol"]))

    return {
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "modo": "solo_lectura_sin_api",
        "partidos_analizados": total,
        "mercados": market_summary,
        "ligas": league_summary,
        "equipos_por_rol": team_summary,
        "advertencias": [
            "Los promedios describen únicamente muestras existentes; no son pronósticos.",
            "La ausencia de un valor no se interpreta como cero.",
            "Los conteos por equipo separan local y visitante para evitar mezclar roles.",
        ],
    }


def main():
    report = audit(read_matches())
    ROOT.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(OUTPUT)
    print("Auditoría estadística de solo lectura")
    print("Partidos:", report["partidos_analizados"])
    for market, row in report["mercados"].items():
        print(f"{market}: ambos lados {row['ambos_lados']} ({row['cobertura_ambos_lados_pct']}%)")
    print("Ligas:", len(report["ligas"]), "| equipos/rol:", len(report["equipos_por_rol"]))
    print("Informe:", OUTPUT)


if __name__ == "__main__":
    main()
