#!/usr/bin/env python3
"""Auditoría offline de compatibilidad 1xBet; no consulta APIs ni modifica el motor."""
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SOURCE = Path("datos/diagnostico_1xbet_ampliado.json")
OUTPUT = Path("datos/compatibilidad_1xbet.json")
MIN_ODDS = 1.50

def map_market(name, selection):
    market = str(name or "").strip().casefold()
    value = str(selection or "").strip()
    low = value.casefold()
    match = re.fullmatch(r"(over|under)\s+(\d+(?:\.\d+)?)", low)
    if match:
        side = "Más" if match.group(1) == "over" else "Menos"
        line = match.group(2)
        if market == "goals over/under":
            return f"{side} de {line} goles"
        if market in {"corners over under", "home corners over/under", "away corners over/under"}:
            suffix = " del local" if market.startswith("home ") else " del visitante" if market.startswith("away ") else ""
            return f"{side} de {line} córners{suffix}"
        return None
    if market == "match winner":
        return {"home": "Victoria local", "draw": "Empate", "away": "Victoria visitante"}.get(low)
    if market == "double chance":
        return {
            "home/draw": "Doble oportunidad 1X", "draw/home": "Doble oportunidad 1X",
            "draw/away": "Doble oportunidad X2", "away/draw": "Doble oportunidad X2",
            "home/away": "Doble oportunidad 12", "away/home": "Doble oportunidad 12",
        }.get(low)
    if market == "both teams score":
        return {"yes": "Ambos marcan: Sí", "no": "Ambos marcan: No"}.get(low)
    return None

def main():
    if not SOURCE.exists():
        raise SystemExit(f"No existe el diagnóstico de origen: {SOURCE}")
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    mapped = []
    market_counts = Counter()
    eligible_counts = Counter()
    unknown_counts = Counter()
    fixtures_with_mapped = set()
    fixtures_with_eligible = set()
    for fixture in data.get("partidos", []):
        if not fixture.get("1xbet_en_respuesta"):
            continue
        fid = str(fixture.get("fixture_id", ""))
        for market in fixture.get("mercados", []):
            name = market.get("mercado", "")
            for selection in market.get("selecciones", []):
                canonical = map_market(name, selection.get("seleccion"))
                if not canonical:
                    unknown_counts[name] += 1
                    continue
                try:
                    odd = float(selection.get("cuota"))
                except (TypeError, ValueError):
                    continue
                market_counts[name] += 1
                fixtures_with_mapped.add(fid)
                if odd >= MIN_ODDS:
                    eligible_counts[name] += 1
                    fixtures_with_eligible.add(fid)
                    mapped.append({
                        "fixture_id": fid,
                        "partido": fixture.get("partido"),
                        "liga": fixture.get("liga"),
                        "fecha_partido": fixture.get("fecha"),
                        "mercado_fuente": name,
                        "mercado_vortex": canonical,
                        "seleccion_fuente": selection.get("seleccion"),
                        "cuota": round(odd, 3),
                        "casa": "1xBet",
                        "bookmaker_id": 11,
                        "captura_origen_en": data.get("capturado_en"),
                        "estado": "solo_diagnostico_no_publicable",
                    })
    report = {
        "fuente": "diagnostico_1xbet_ampliado.json",
        "bookmaker": "1xBet",
        "bookmaker_id": 11,
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "captura_origen_en": data.get("capturado_en"),
        "tipo": "auditoria_offline_sin_consultas_api",
        "limite_minimo_cuota": MIN_ODDS,
        "partidos_muestra": len(data.get("partidos", [])),
        "partidos_con_1xbet": data.get("partidos_con_1xbet", 0),
        "mercados_distintos_fuente": data.get("total_mercados_observados_distintos", 0),
        "partidos_con_mercados_compatibles": len(fixtures_with_mapped),
        "partidos_con_selecciones_cuota_minima": len(fixtures_with_eligible),
        "selecciones_mapeadas": sum(market_counts.values()),
        "selecciones_con_cuota_minima": len(mapped),
        "conteo_por_mercado_fuente": dict(market_counts),
        "conteo_elegible_por_mercado": dict(eligible_counts),
        "mercados_no_mapeados_mas_frecuentes": dict(unknown_counts.most_common(20)),
        "muestras_elegibles": mapped[:250],
        "seguridad": {
            "modifica_motor": False,
            "modifica_archivos_cuotas": False,
            "envia_telegram": False,
            "publica_cuotas": False,
            "usa_api_key": False,
        },
        "nota": "La hora de captura corresponde al diagnóstico original, no a una cotización en vivo. Este informe no autoriza integrar ni publicar precios."
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in (
        "partidos_muestra", "partidos_con_1xbet", "mercados_distintos_fuente",
        "partidos_con_mercados_compatibles", "partidos_con_selecciones_cuota_minima",
        "selecciones_mapeadas", "selecciones_con_cuota_minima", "conteo_por_mercado_fuente",
        "conteo_elegible_por_mercado"
    )}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
