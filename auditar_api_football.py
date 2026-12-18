#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auditoría de cobertura real de API-Football para las ligas prioritarias de VORTEX.
Solo consulta y genera un informe; no modifica datos de producción.
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://v3.football.api-sports.io"
KEY = os.environ.get("API_FOOTBALL_KEY", "").strip()
SEASON = int(os.environ.get("VORTEX_AUDIT_SEASON", str(datetime.now(timezone.utc).year)))
MAX_LEAGUES = max(1, min(23, int(os.environ.get("VORTEX_AUDIT_MAX_LEAGUES", "23"))))
PRIORITIES = Path("datos/ligas_prioritarias.json")
OUTPUT = Path("auditoria_api_football.json")

def call(endpoint, params=None):
    url = BASE + "/" + endpoint
    if params:
        url += "?" + urlencode(params)
    req = Request(url, headers={"x-apisports-key": KEY, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=35) as response:
            body = json.loads(response.read().decode("utf-8"))
            remaining = response.headers.get("x-ratelimit-requests-remaining")
            used = response.headers.get("x-ratelimit-requests-used")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        if exc.code == 429 or "request limit for the day" in detail.lower():
            raise RuntimeError("CUOTA_API_AGOTADA: " + detail[:250])
        raise RuntimeError(f"HTTP {exc.code} en {endpoint}: {detail[:300]}")
    except URLError as exc:
        raise RuntimeError(f"Error de conexión en {endpoint}: {exc.reason}")
    if body.get("errors"):
        detail = json.dumps(body["errors"], ensure_ascii=False)
        if any(word in detail.lower() for word in ("request limit", "daily limit", "quota", "rate limit")):
            raise RuntimeError("CUOTA_API_AGOTADA: " + detail[:250])
        raise RuntimeError(f"Error API en {endpoint}: {detail[:300]}")
    return body.get("response", []), remaining, used

def fixture_status(item):
    return str(((item.get("fixture") or {}).get("status") or {}).get("short") or "").upper()

def fixture_id(item):
    return (item.get("fixture") or {}).get("id")

def main():
    if not KEY:
        sys.exit("ERROR: Falta el secreto API_FOOTBALL_KEY.")
    priority = json.loads(PRIORITIES.read_text(encoding="utf-8"))
    requested = priority.get("ligas", [])[:MAX_LEAGUES]
    ids = {str(x.get("id")) for x in requested}
    print(f"Auditando {len(requested)} ligas prioritarias | temporada {SEASON}")
    league_rows, remaining, used = call("leagues", {"season": SEASON})
    catalog = {}
    for row in league_rows:
        league = row.get("league") or {}
        if str(league.get("id")) in ids:
            catalog[str(league.get("id"))] = row
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": "API-Football",
        "season_requested": SEASON,
        "leagues_requested": len(requested),
        "leagues_returned_by_api": len(catalog),
        "request_remaining_last": remaining,
        "request_used_last": used,
        "leagues": [],
        "notes": [
            "Cobertura declarada por liga no garantiza datos en cada partido.",
            "Las pruebas por fixture verifican disponibilidad real en una muestra; no equivalen a cobertura total de la competición.",
            "Este diagnóstico es de solo lectura y no modifica datos, predicciones, combos ni Telegram."
        ],
    }
    for index, wanted in enumerate(requested, 1):
        lid = str(wanted["id"])
        row = catalog.get(lid)
        league = (row or {}).get("league") or {}
        season_rows = (row or {}).get("seasons") or []
        season_data = next((s for s in season_rows if int(s.get("year", 0)) == SEASON), {})
        coverage = season_data.get("coverage") or (row or {}).get("coverage") or {}
        fixtures_coverage = coverage.get("fixtures") or {}
        result = {
            "league_id": wanted["id"],
            "name_expected": wanted.get("nombre"),
            "name_api": league.get("name"),
            "country": (row or {}).get("country", {}).get("name") if isinstance((row or {}).get("country"), dict) else (row or {}).get("country"),
            "season": season_data.get("year", SEASON),
            "in_season_catalog": bool(row),
            "coverage": {
                "fixtures_events": fixtures_coverage.get("events"),
                "lineups": fixtures_coverage.get("lineups"),
                "statistics_fixtures": fixtures_coverage.get("statistics_fixtures"),
                "statistics_players": fixtures_coverage.get("statistics_players"),
                "standings": coverage.get("standings"),
                "players": coverage.get("players"),
                "top_scorers": coverage.get("top_scorers"),
                "top_assists": coverage.get("top_assists"),
                "top_cards": coverage.get("top_cards"),
                "injuries": coverage.get("injuries"),
                "predictions": coverage.get("predictions"),
                "odds": coverage.get("odds"),
            },
            "sample": {},
            "errors": [],
        }
        print(f"[{index}/{len(requested)}] {result['name_api'] or result['name_expected']} ({lid})")
        if not row:
            result["errors"].append("La competición no apareció en /leagues para la temporada solicitada.")
            report["leagues"].append(result)
            continue
        try:
            finished, remaining, used = call("fixtures", {"league": lid, "season": SEASON, "last": 1, "timezone": "America/Bogota"})
            if finished:
                sample = finished[-1]
                fid = fixture_id(sample)
                result["sample"]["last_fixture"] = {
                    "fixture_id": fid,
                    "date": (sample.get("fixture") or {}).get("date"),
                    "status": fixture_status(sample),
                    "home": ((sample.get("teams") or {}).get("home") or {}).get("name"),
                    "away": ((sample.get("teams") or {}).get("away") or {}).get("name"),
                    "goals": sample.get("goals"),
                }
                if fid and fixture_status(sample) in {"FT", "AET", "PEN", "AWD", "WO"}:
                    stats, remaining, used = call("fixtures/statistics", {"fixture": fid})
                    parsed = []
                    for team in stats if isinstance(stats, list) else []:
                        parsed.append({
                            "team": (team.get("team") or {}).get("name"),
                            "fields_returned": [x.get("type") for x in team.get("statistics", []) if isinstance(x, dict)],
                            "non_null_fields": sum(1 for x in team.get("statistics", []) if isinstance(x, dict) and x.get("value") is not None),
                        })
                    result["sample"]["statistics_fixture"] = {
                        "teams_returned": len(parsed),
                        "teams": parsed,
                        "has_any_statistics": any(x["non_null_fields"] for x in parsed),
                    }
            else:
                result["sample"]["last_fixture"] = None
            upcoming, remaining, used = call("fixtures", {"league": lid, "season": SEASON, "next": 1, "timezone": "America/Bogota"})
            if upcoming:
                sample = upcoming[0]
                fid = fixture_id(sample)
                result["sample"]["next_fixture"] = {
                    "fixture_id": fid,
                    "date": (sample.get("fixture") or {}).get("date"),
                    "status": fixture_status(sample),
                    "home": ((sample.get("teams") or {}).get("home") or {}).get("name"),
                    "away": ((sample.get("teams") or {}).get("away") or {}).get("name"),
                }
                if fid:
                    if coverage.get("predictions"):
                        pred, remaining, used = call("predictions", {"fixture": fid})
                        result["sample"]["predictions"] = {
                            "records": len(pred) if isinstance(pred, list) else 0,
                            "has_data": bool(pred),
                        }
                    if coverage.get("odds"):
                        odds, remaining, used = call("odds", {"fixture": fid})
                        books = []
                        for event in odds if isinstance(odds, list) else []:
                            for book in event.get("bookmakers", []):
                                books.append({
                                    "id": book.get("id"),
                                    "name": book.get("name"),
                                    "markets": [b.get("name") for b in book.get("bets", [])],
                                })
                        result["sample"]["odds"] = {
                            "records": len(odds) if isinstance(odds, list) else 0,
                            "bookmakers": books,
                            "has_data": bool(books),
                        }
                    if coverage.get("fixtures", {}).get("lineups"):
                        lineups, remaining, used = call("fixtures/lineups", {"fixture": fid})
                        result["sample"]["lineups"] = {
                            "teams_returned": len(lineups) if isinstance(lineups, list) else 0,
                            "has_data": bool(lineups),
                        }
                    if coverage.get("injuries"):
                        injuries, remaining, used = call("injuries", {"fixture": fid})
                        result["sample"]["injuries"] = {
                            "records": len(injuries) if isinstance(injuries, list) else 0,
                            "has_data": bool(injuries),
                        }
            else:
                result["sample"]["next_fixture"] = None
        except Exception as exc:
            result["errors"].append(str(exc))
            if "CUOTA_API_AGOTADA" in str(exc):
                report["quota_exhausted"] = True
                report["quota_error"] = str(exc)
                report["leagues"].append(result)
                break
        report["request_remaining_last"] = remaining
        report["request_used_last"] = used
        report["leagues"].append(result)
        time.sleep(0.25)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Informe:", OUTPUT)
    print("Ligas revisadas:", len(report["leagues"]), "| ligas con catálogo:", report["leagues_returned_by_api"])
    print("Solicitudes restantes:", report.get("request_remaining_last"))
    print("Diagnóstico terminado. No se modificó ningún dato de producción.")

if __name__ == "__main__":
    main()
