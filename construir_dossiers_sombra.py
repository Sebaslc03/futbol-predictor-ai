"""Adaptador P1 de solo lectura para dossiers de inteligencia en sombra.

No consulta proveedores, no ejecuta colectores, no escribe archivos y no
alimenta motores de predicción. Solo transforma datos locales ya existentes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from centro_inteligencia_partido import construir_expediente


def _parse_fecha(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _estado_fuente(entry: Any, timestamp_key: str, data_key: str,
                   kickoff: datetime, corte: datetime) -> dict[str, Any]:
    if not isinstance(entry, Mapping):
        return {"estado": "no_consultado", "motivo": "No existe registro para este fixture."}
    raw_state = entry.get("estado")
    data = entry.get(data_key)
    captured = _parse_fecha(entry.get(timestamp_key))
    if raw_state == "disponible" and data and captured and captured <= kickoff and captured <= corte:
        return {
            "estado": "disponible",
            "fuente": "datos/datos_jugadores.json",
            "capturado_en": _iso(captured),
            "dato": data,
        }
    if raw_state == "sin_datos" and captured and (captured > kickoff or captured > corte):
        return {
            "estado": "invalido",
            "motivo": "La consulta ocurrió después del inicio; se excluye del dossier prepartido.",
        }
    if raw_state == "sin_datos":
        return {
            "estado": "sin_datos",
            "fuente": "datos/datos_jugadores.json" if captured else None,
            "capturado_en": _iso(captured) if captured else None,
            "motivo": "La fuente consultó el bloque y no devolvió datos.",
        }
    if raw_state == "disponible" and captured and (captured > kickoff or captured > corte):
        return {
            "estado": "invalido",
            "motivo": "La captura es posterior al inicio; se excluye para evitar fuga temporal.",
        }
    return {"estado": "no_consultado", "motivo": "No hay evidencia prepartido utilizable."}


def _historial_equipo(team_id: Any, kickoff: datetime, corte: datetime,
                      partidos: list[Any], limit: int) -> list[dict[str, Any]]:
    if team_id is None:
        return []
    rows = []
    for match in partidos:
        if not isinstance(match, Mapping) or match.get("estado") != "FT":
            continue
        played = _parse_fecha(match.get("fecha"))
        captured = _parse_fecha(match.get("capturado_en"))
        if (not played or played >= kickoff or not captured
                or captured > kickoff or captured > corte):
            continue
        side = "local" if str(match.get("local_id")) == str(team_id) else (
            "visitante" if str(match.get("visitante_id")) == str(team_id) else None
        )
        if side is None:
            continue
        stats = match.get("estadisticas")
        if not isinstance(stats, Mapping) or not isinstance(stats.get(side), Mapping):
            continue
        rows.append({
            "fixture_id": match.get("fixture_id"),
            "fecha_partido": match.get("fecha"),
            "capturado_en": match.get("capturado_en"),
            "rival": match.get("visitante") if side == "local" else match.get("local"),
            "condicion": side,
            "estadisticas": stats.get(side),
        })
    rows.sort(key=lambda row: _parse_fecha(row["fecha_partido"]) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return rows[:limit]


def construir_dossier_sombra(
    fixture: Mapping[str, Any],
    historico: Mapping[str, Any],
    datos_jugadores: Mapping[str, Any],
    ahora: datetime | None = None,
    partidos_por_equipo: int = 5,
) -> dict[str, Any]:
    """Adapta fuentes locales a contrato v1, siempre con corte temporal prepartido.

    fixture requiere id, local_id, visitante_id, local, visitante, inicio y capturado_en.
    Los historiales contienen únicamente partidos FT anteriores y capturados
    antes del inicio del fixture objetivo. No se consulta API ni se infieren
    valores faltantes.
    """
    if not isinstance(fixture, Mapping):
        raise TypeError("fixture debe ser un mapping")
    kickoff = _parse_fecha(fixture.get("inicio"))
    if kickoff is None:
        raise ValueError("fixture.inicio debe ser una fecha ISO-8601 válida")
    corte = ahora.astimezone(timezone.utc) if ahora and ahora.tzinfo else (
        ahora.replace(tzinfo=timezone.utc) if ahora else datetime.now(timezone.utc)
    )
    partidos = historico.get("partidos", [])
    if not isinstance(partidos, list):
        partidos = []
    fixture_id = str(fixture.get("id")) if fixture.get("id") is not None else ""
    if corte > kickoff:
        raise ValueError("El dossier solo puede generarse antes del inicio del fixture")
    fixtures_players = datos_jugadores.get("fixtures", {})
    player_entry = fixtures_players.get(fixture_id, {}) if isinstance(fixtures_players, Mapping) else {}
    if not isinstance(player_entry, Mapping):
        player_entry = {}
    alineacion = player_entry.get("alineacion")
    if not isinstance(alineacion, Mapping):
        alineacion = {}
    bajas = player_entry.get("bajas")
    if not isinstance(bajas, Mapping):
        bajas = {}

    local_history = _historial_equipo(
        fixture.get("local_id"), kickoff, corte, partidos, max(1, int(partidos_por_equipo))
    )
    away_history = _historial_equipo(
        fixture.get("visitante_id"), kickoff, corte, partidos, max(1, int(partidos_por_equipo))
    )

    fixture_capture = _parse_fecha(fixture.get("capturado_en"))
    fixture_fields_valid = all(
        fixture.get(key) not in (None, "")
        for key in ("id", "local_id", "visitante_id", "local", "visitante")
    )
    equipos_evidence = (
        {
            "estado": "disponible",
            "fuente": "fixture_local",
            "capturado_en": _iso(fixture_capture),
            "dato": {
                "local_id": fixture.get("local_id"),
                "local": fixture.get("local"),
                "visitante_id": fixture.get("visitante_id"),
                "visitante": fixture.get("visitante"),
                "historial_local": local_history,
                "historial_visitante": away_history,
            },
        }
        if fixture_fields_valid and fixture_capture and fixture_capture <= kickoff and fixture_capture <= corte
        else {
            "estado": "invalido",
            "motivo": "Faltan identificadores/nombres o una captura del fixture anterior al inicio y al corte.",
        }
    )

    evidencias: dict[str, Any] = {
        "equipos": equipos_evidence,
        "alineaciones": _estado_fuente(
            {"estado": alineacion.get("estado"),
             "datos": alineacion.get("datos"),
             "alineacion_consultada_en": player_entry.get("alineacion_consultada_en")},
            "alineacion_consultada_en", "datos", kickoff, corte
        ),
        "bajas": _estado_fuente(
            {"estado": bajas.get("estado"),
             "datos": bajas.get("datos"),
             "bajas_consultadas_en": player_entry.get("bajas_consultadas_en")},
            "bajas_consultadas_en", "datos", kickoff, corte
        ),
        "jugadores": {
            "estado": "no_consultado",
            "motivo": "El rendimiento individual postpartido no se usa como contexto prepartido.",
        },
        "corners": {"estado": "disponible" if any(r["estadisticas"].get("corners") is not None for r in local_history + away_history) else "sin_datos",
                    "fuente": "datos/historico_resultados.json",
                    "capturado_en": _iso(max((_parse_fecha(r["capturado_en"]) for r in local_history + away_history), default=kickoff)),
                    "dato": {"local": local_history, "visitante": away_history}},
        "tarjetas": {"estado": "disponible" if any(r["estadisticas"].get("amarillas") is not None or r["estadisticas"].get("rojas") is not None for r in local_history + away_history) else "sin_datos",
                     "fuente": "datos/historico_resultados.json",
                     "capturado_en": _iso(max((_parse_fecha(r["capturado_en"]) for r in local_history + away_history), default=kickoff)),
                     "dato": {"local": local_history, "visitante": away_history}},
        "faltas": {"estado": "disponible" if any(r["estadisticas"].get("faltas") is not None for r in local_history + away_history) else "sin_datos",
                   "fuente": "datos/historico_resultados.json",
                   "capturado_en": _iso(max((_parse_fecha(r["capturado_en"]) for r in local_history + away_history), default=kickoff)),
                   "dato": {"local": local_history, "visitante": away_history}},
        "tiros": {"estado": "disponible" if any(r["estadisticas"].get("tiros_totales") is not None or r["estadisticas"].get("tiros_arco") is not None for r in local_history + away_history) else "sin_datos",
                  "fuente": "datos/historico_resultados.json",
                  "capturado_en": _iso(max((_parse_fecha(r["capturado_en"]) for r in local_history + away_history), default=kickoff)),
                  "dato": {"local": local_history, "visitante": away_history}},
        "arbitro": {"estado": "no_consultado", "motivo": "Adaptador de árbitro pendiente de validar."},
        "cuotas": {"estado": "no_consultado", "motivo": "Las cuotas requieren adaptador separado con proveedor y timestamp; no se leen aquí."},
    }
    # Evita marcar como disponible una sección cuando el historial está vacío.
    for section in ("corners", "tarjetas", "faltas", "tiros"):
        evidence = evidencias[section]
        if evidence["estado"] == "sin_datos":
            evidence.pop("fuente", None)
            evidence.pop("capturado_en", None)
            evidence.pop("dato", None)
            evidence["motivo"] = "No hay observaciones históricas prepartido para este mercado."

    dossier = construir_expediente({
        "id": fixture.get("id"),
        "local": fixture.get("local"),
        "visitante": fixture.get("visitante"),
        "competicion": fixture.get("competicion"),
        "inicio": fixture.get("inicio"),
    }, evidencias, ahora)
    dossier["modo"] = "sombra_solo_lectura"
    dossier["decision_automatica_habilitada"] = False
    dossier["fuentes_consultadas"] = [
        "datos/historico_resultados.json",
        "datos/datos_jugadores.json",
    ]
    dossier["advertencias"] = [
        "No se realizaron solicitudes API ni se ejecutaron colectores.",
        "No se leyeron cuotas ni se generaron predicciones.",
        "Las secciones de mercados contienen observaciones históricas, no probabilidades.",
        "Solo se incluyen registros capturados antes del inicio del fixture objetivo.",
    ]
    return dossier
