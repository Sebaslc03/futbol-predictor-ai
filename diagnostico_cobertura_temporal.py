"""Diagnostico offline de cobertura historica estrictamente prepartido.

No consulta APIs, no modifica datos de origen y no valida rendimiento predictivo.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
import math
from pathlib import Path
from typing import Any

FAMILIAS = {
    "corners": "corners",
    "amarillas": "amarillas",
    "tiros_arco": "tiros_arco",
    "tiros_totales": "tiros_totales",
    "faltas": "faltas",
}
MIN_EQUIPO = 3
MIN_REFERENCIA = 8


def fecha_utc(valor: Any) -> datetime | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        dt = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt.astimezone(timezone.utc)


def _numero_finito_no_negativo(valor: Any) -> bool:
    try:
        convertido = float(valor)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(convertido) and convertido >= 0


def numero_valido(valor: Any) -> bool:
    return (
        isinstance(valor, (int, float))
        and not isinstance(valor, bool)
        and _numero_finito_no_negativo(valor)
    )


def registro_valido(partido: dict[str, Any], campo: str) -> bool:
    stats = partido.get("estadisticas")
    if not isinstance(stats, dict):
        return False
    local, visitante = stats.get("local"), stats.get("visitante")
    return (
        isinstance(local, dict) and isinstance(visitante, dict)
        and numero_valido(local.get(campo)) and numero_valido(visitante.get(campo))
    )


def fecha_disponibilidad_campo(partido: dict[str, Any], campo: str) -> datetime | None:
    """Momento en que ambos lados del campo concreto estuvieron disponibles."""
    mapa = partido.get("estadisticas_disponibilidad")
    if isinstance(mapa, dict):
        local_map = mapa.get("local")
        visitante_map = mapa.get("visitante")
        if not isinstance(local_map, dict) or not isinstance(visitante_map, dict):
            return None
        local = fecha_utc(local_map.get(campo))
        visitante = fecha_utc(visitante_map.get(campo))
        if local is not None and visitante is not None:
            return max(local, visitante)
        # Mapa parcial: falta evidencia para uno de los lados, se excluye.
        return None
    # Los registros heredados sin mapa no prueban disponibilidad por campo.
    return None


def primera_disponibilidad_registro(partido: dict[str, Any]) -> datetime | None:
    """Primera disponibilidad demostrada de al menos un campo en ambos lados."""
    mapa = partido.get("estadisticas_disponibilidad")
    if not isinstance(mapa, dict):
        return None
    local_map = mapa.get("local")
    visitante_map = mapa.get("visitante")
    if not isinstance(local_map, dict) or not isinstance(visitante_map, dict):
        return None
    pares = []
    for campo in FAMILIAS:
        if not registro_valido(partido, campo):
            continue
        local = fecha_utc(local_map.get(campo))
        visitante = fecha_utc(visitante_map.get(campo))
        if local is not None and visitante is not None:
            pares.append(max(local, visitante))
    return min(pares) if pares else None


def diagnosticar(datos: dict[str, Any], ligas_prioritarias: dict[str, Any]) -> dict[str, Any]:
    partidos = datos.get("partidos")
    if not isinstance(partidos, list):
        raise ValueError("historico_resultados.partidos debe ser una lista")

    prioridad = {int(x) for x in ligas_prioritarias.get("league_ids", [])}
    nombres_liga = {
        int(x["id"]): x.get("nombre", str(x["id"]))
        for x in ligas_prioritarias.get("ligas", [])
        if isinstance(x, dict) and str(x.get("id", "")).isdigit()
    }

    # Un solo registro por fixture, igual que el criterio conservador del backtest.
    unicos: dict[str, dict[str, Any]] = {}
    for p in partidos:
        if (
            not isinstance(p, dict)
            or p.get("fixture_id") is None
            or not isinstance(p.get("estadisticas"), dict)
        ):
            continue
        kickoff = fecha_utc(p.get("fecha"))
        # El timestamp de referencia se usa solo para resumen; cada familia
        # filtra antecedentes con su disponibilidad por lado y campo.
        captured = primera_disponibilidad_registro(p)
        if kickoff is None:
            continue
        key = str(p["fixture_id"])
        if key not in unicos:
            unicos[key] = {
                **p,
                "_kickoff": kickoff,
                "_captured": captured,
                "_disponibilidad_campo": {
                    campo: fecha_disponibilidad_campo(p, campo)
                    for campo in FAMILIAS
                },
            }

    registros = list(unicos.values())
    registros_con_timestamp = [p for p in registros if p["_captured"] is not None]
    capturas = [p["_captured"] for p in registros_con_timestamp]
    # Un histórico sin capturas válidas también debe producir un diagnóstico:
    # significa cero antecedentes temporalmente demostrables, no un fallo del script.
    primera_captura = min(capturas) if capturas else None

    # Los objetivos son etiquetas/resultados a evaluar: su captura puede ser
    # posterior al kickoff. Solo los ANTECEDENTES necesitan captura prepartido.
    # Deduplicamos también este universo por fixture, incluso si falta captura.
    objetivos_unicos: dict[str, dict[str, Any]] = {}
    for p in partidos:
        if not isinstance(p, dict) or p.get("fixture_id") is None:
            continue
        kickoff = fecha_utc(p.get("fecha"))
        if kickoff is None or p.get("liga_id") not in prioridad:
            continue
        key = str(p["fixture_id"])
        if key not in objetivos_unicos and isinstance(p.get("estadisticas"), dict):
            objetivos_unicos[key] = {
                **p,
                "_kickoff": kickoff,
                "_captured_objetivo": primera_disponibilidad_registro(p),
            }
    fixtures_prioritarios: set[str] = set()
    fixtures_prioritarios_con_estadisticas: set[str] = set()
    for p in partidos:
        if (
            not isinstance(p, dict) or p.get("fixture_id") is None
            or p.get("liga_id") not in prioridad or fecha_utc(p.get("fecha")) is None
        ):
            continue
        key = str(p["fixture_id"])
        fixtures_prioritarios.add(key)
        if isinstance(p.get("estadisticas"), dict):
            fixtures_prioritarios_con_estadisticas.add(key)
    objetivos = list(objetivos_unicos.values())
    objetivos.sort(key=lambda p: (p["_kickoff"], str(p.get("fixture_id"))))

    salida_familias: dict[str, Any] = {}
    for nombre, campo in FAMILIAS.items():
        antecedentes: list[dict[str, Any]] = []
        league_rows: dict[int, list[dict[str, Any]]] = defaultdict(list)
        home_rows: dict[int, list[dict[str, Any]]] = defaultdict(list)
        away_rows: dict[int, list[dict[str, Any]]] = defaultdict(list)

        resumen = Counter()
        por_liga: dict[int, Counter] = defaultdict(Counter)
        por_equipo: dict[int, Counter] = defaultdict(Counter)
        nombres_equipo: dict[int, str] = {}

        for target in objetivos:
            kickoff = target["_kickoff"]
            # Solo observaciones capturadas estrictamente antes del kickoff objetivo.
            prev = [
                p for p in registros
                if p["_disponibilidad_campo"].get(campo) is not None
                and p["_disponibilidad_campo"][campo] < kickoff
                and p["_kickoff"] < kickoff
                and p.get("fixture_id") != target.get("fixture_id")
                and registro_valido(p, campo)
            ]
            # Contar muestras de local en rol local y visitante en rol visitante.
            # La referencia de liga usa partidos completos y válidos de esa familia.
            league_id = target.get("liga_id")
            league_n = sum(1 for p in prev if p.get("liga_id") == league_id)
            home_id, away_id = target.get("local_id"), target.get("visitante_id")
            home_prev = [p for p in prev if p.get("local_id") == home_id]
            away_prev = [p for p in prev if p.get("visitante_id") == away_id]
            home_n, away_n = len(home_prev), len(away_prev)
            home_same_league = sum(1 for p in home_prev if p.get("liga_id") == league_id)
            away_same_league = sum(1 for p in away_prev if p.get("liga_id") == league_id)
            home_other_league = home_n - home_same_league
            away_other_league = away_n - away_same_league
            pass_home = home_n >= MIN_EQUIPO
            pass_away = away_n >= MIN_EQUIPO
            pass_ref = league_n >= MIN_REFERENCIA
            passed = pass_home and pass_away and pass_ref

            resumen["objetivos"] += 1
            resumen["dato_completo_objetivo"] += int(registro_valido(target, campo))
            resumen["dato_incompleto_objetivo"] += int(not registro_valido(target, campo))
            resumen["local_minimo"] += int(pass_home)
            resumen["visitante_minimo"] += int(pass_away)
            resumen["referencia_minimo"] += int(pass_ref)
            resumen["ambos_equipos_minimo"] += int(pass_home and pass_away)
            resumen["cumplen_todos_los_minimos"] += int(passed)
            resumen["falla_local"] += int(not pass_home)
            resumen["falla_visitante"] += int(not pass_away)
            resumen["falla_referencia"] += int(not pass_ref)
            resumen["fallan_local_y_visitante"] += int(not pass_home and not pass_away)
            resumen["fallan_equipos_y_referencia"] += int(not pass_home and not pass_away and not pass_ref)
            resumen["sin_historial_local"] += int(home_n == 0)
            resumen["sin_historial_visitante"] += int(away_n == 0)
            resumen["sin_referencia"] += int(league_n == 0)
            resumen["local_muestras_misma_competicion"] += home_same_league
            resumen["local_muestras_otra_competicion_mismo_rol"] += home_other_league
            resumen["visitante_muestras_misma_competicion"] += away_same_league
            resumen["visitante_muestras_otra_competicion_mismo_rol"] += away_other_league
            resumen["objetivos_local_con_apoyo_otra_competicion"] += int(home_other_league > 0)
            resumen["objetivos_visitante_con_apoyo_otra_competicion"] += int(away_other_league > 0)
            resumen["objetivos_local_que_solo_alcanzan_minimo_con_otra_competicion"] += int(
                home_n >= MIN_EQUIPO and home_same_league < MIN_EQUIPO
            )
            resumen["objetivos_visitante_que_solo_alcanzan_minimo_con_otra_competicion"] += int(
                away_n >= MIN_EQUIPO and away_same_league < MIN_EQUIPO
            )

            lc = por_liga[league_id]
            lc["objetivos"] += 1
            lc["cumplen_todos_los_minimos"] += int(passed)
            lc["sin_historial_suficiente"] += int(not passed)
            lc["objetivos_local_con_apoyo_otra_competicion"] += int(home_other_league > 0)
            lc["objetivos_visitante_con_apoyo_otra_competicion"] += int(away_other_league > 0)
            lc["local_solo_cumple_con_otra_competicion"] += int(
                home_n >= MIN_EQUIPO and home_same_league < MIN_EQUIPO
            )
            lc["visitante_solo_cumple_con_otra_competicion"] += int(
                away_n >= MIN_EQUIPO and away_same_league < MIN_EQUIPO
            )

            for team_id, team_name, count, role in (
                (home_id, target.get("local"), home_n, "local"),
                (away_id, target.get("visitante"), away_n, "visitante"),
            ):
                if team_id is None:
                    continue
                if team_name:
                    nombres_equipo.setdefault(team_id, str(team_name))
                tc = por_equipo[team_id]
                tc["apariciones_objetivo"] += 1
                tc[f"objetivos_{role}_bajo_minimo"] += int(count < MIN_EQUIPO)
                tc[f"objetivos_{role}_sin_historial"] += int(count == 0)
                tc[f"max_muestras_{role}"] = max(tc[f"max_muestras_{role}"], count)

        total = resumen["objetivos"]
        salida_familias[nombre] = {
            "campo": campo,
            "minimos": {"muestras_por_equipo": MIN_EQUIPO, "referencia_competicion": MIN_REFERENCIA},
            "resumen": dict(resumen),
            "por_competicion": [
                {
                    "liga_id": lid,
                    "liga": nombres_liga.get(lid, str(lid)),
                    **dict(counts),
                    "pct_objetivos_que_cumplen": round(100 * counts["cumplen_todos_los_minimos"] / counts["objetivos"], 2)
                    if counts["objetivos"] else 0.0,
                }
                for lid, counts in sorted(por_liga.items(), key=lambda item: (-item[1]["objetivos"], item[0]))
            ],
            "equipos_con_mas_objetivos_bajo_minimo": [
                {"equipo_id": team_id, "equipo": nombres_equipo.get(team_id, str(team_id)), **dict(counts)}
                for team_id, counts in sorted(
                    por_equipo.items(),
                    key=lambda item: (
                        -(item[1]["objetivos_local_bajo_minimo"] + item[1]["objetivos_visitante_bajo_minimo"]),
                        -item[1]["apariciones_objetivo"],
                        item[0],
                    ),
                )[:30]
            ],
            "nota": "Mide disponibilidad temporal de muestras; no mide acierto, calibracion, EV ni valida mercados.",
        }

    return {
        "version": 1,
        "fuente": "datos/historico_resultados.json",
        "criterio_temporal": "disponibilidad de ambos lados por familia/campo y kickoff con zona horaria; antecedente solo si disponibilidad_campo < kickoff_objetivo y kickoff_antecedente < kickoff_objetivo",
        "primera_captura_estadistica_utc": primera_captura.isoformat() if primera_captura else None,
        "partidos_unicos_con_estadisticas_y_timestamps_validos": len(registros_con_timestamp),
        "partidos_unicos_con_estadisticas_sin_timestamp_verificable": len(registros) - len(registros_con_timestamp),
        "fixtures_prioritarios_unicos_con_kickoff_valido": len(fixtures_prioritarios),
        "fixtures_prioritarios_con_estadisticas_objetivo": len(objetivos),
        "fixtures_prioritarios_sin_estadisticas_objetivo": len(
            fixtures_prioritarios - fixtures_prioritarios_con_estadisticas
        ),
        "objetivos_con_captura_propia_valida": sum(1 for p in objetivos if p["_captured_objetivo"] is not None),
        "objetivos_con_captura_propia_ausente_o_invalida": sum(1 for p in objetivos if p["_captured_objetivo"] is None),
        "objetivos_con_captura_propia_posterior_al_kickoff": sum(
            1 for p in objetivos
            if p["_captured_objetivo"] is not None and p["_captured_objetivo"] >= p["_kickoff"]
        ),
        "objetivos_prioritarios_con_estadisticas_y_kickoff_valido": len(objetivos),
        "nota_temporal": "La disponibilidad de cada familia se evalúa por campo y por ambos lados; se exige que ambos timestamps sean válidos y anteriores al kickoff objetivo. La captura propia del objetivo puede ser posterior al kickoff, pero no acredita la disponibilidad prepartido de sus estadísticas. Los registros sin evidencia por campo se excluyen.",
        "ligas_prioritarias": sorted(prioridad),
        "familias": salida_familias,
        "decision_automatica_habilitada": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--historico", default="datos/historico_resultados.json")
    parser.add_argument("--ligas", default="datos/ligas_prioritarias.json")
    parser.add_argument("--salida", default="diagnostico_cobertura_temporal.json")
    args = parser.parse_args()
    datos = json.loads(Path(args.historico).read_text(encoding="utf-8"))
    ligas = json.loads(Path(args.ligas).read_text(encoding="utf-8"))
    resultado = diagnosticar(datos, ligas)
    Path(args.salida).write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "objetivos": resultado["objetivos_prioritarios_con_estadisticas_y_kickoff_valido"],
        "familias": {
            k: {
                "cumplen": v["resumen"].get("cumplen_todos_los_minimos", 0),
                "objetivos": v["resumen"].get("objetivos", 0),
            } for k, v in resultado["familias"].items()
        },
        "salida": args.salida,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
