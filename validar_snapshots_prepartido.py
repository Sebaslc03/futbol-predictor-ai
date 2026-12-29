"""Validador offline de snapshots prospectivos; no consulta ni persiste datos."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

ESTADOS = {"available", "no_data", "not_consulted", "stale", "invalid"}
CAMPOS_OBLIGATORIOS = {
    "schema_version", "fixture_id", "fixture_kickoff_utc",
    "captured_at_utc", "source", "data_type", "status", "payload",
}


def _fecha_utc(value: Any) -> datetime | None:
    """Acepta ISO-8601 con zona explícita; rechaza fechas ingenuas."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _payload_utilizable(payload: Any) -> bool:
    """Solo acepta estructuras no vacías; evita bool/números como evidencia."""
    if isinstance(payload, Mapping):
        return bool(payload)
    if isinstance(payload, (list, tuple)):
        return len(payload) > 0
    return False


def validar_snapshot(snapshot: Any, fixture_id_objetivo: Any) -> tuple[bool, str]:
    """Devuelve (aceptado, motivo); solo 'available' puede alimentar contexto."""
    if not isinstance(snapshot, Mapping):
        return False, "snapshot_no_es_objeto"

    missing = CAMPOS_OBLIGATORIOS - set(snapshot)
    if missing:
        return False, "campos_obligatorios_ausentes:" + ",".join(sorted(missing))

    version = snapshot.get("schema_version")
    if type(version) is not int or version != 1:
        return False, "version_esquema_no_soportada"
    if fixture_id_objetivo is None or str(snapshot.get("fixture_id")) != str(fixture_id_objetivo):
        return False, "fixture_no_coincide"

    kickoff = _fecha_utc(snapshot.get("fixture_kickoff_utc"))
    captured = _fecha_utc(snapshot.get("captured_at_utc"))
    if kickoff is None or captured is None:
        return False, "timestamp_ausente_o_invalido_o_sin_zona"

    observed_raw = snapshot.get("source_observed_at_utc")
    if observed_raw not in (None, ""):
        observed = _fecha_utc(observed_raw)
        if observed is None:
            return False, "source_observed_at_utc_invalido"
        if observed > captured:
            return False, "fuente_observada_despues_de_captura"

    if captured >= kickoff:
        return False, "captura_igual_o_posterior_al_kickoff"

    source = snapshot.get("source")
    data_type = snapshot.get("data_type")
    if not isinstance(source, str) or not source.strip():
        return False, "fuente_ausente"
    if not isinstance(data_type, str) or not data_type.strip():
        return False, "tipo_dato_ausente"

    status = snapshot.get("status")
    if not isinstance(status, str) or status not in ESTADOS:
        return False, "estado_no_reconocido"
    if status != "available":
        return False, "estado_no_utilizable:" + status

    if not _payload_utilizable(snapshot.get("payload")):
        return False, "payload_vacio_o_no_estructurado"
    return True, "valido_prepartido"


def validar_lote(snapshots: Any, fixture_id_objetivo: Any) -> dict[str, Any]:
    """Audita un lote sin mutarlo y devuelve aceptados, rechazos y contadores."""
    if not isinstance(snapshots, list):
        raise TypeError("snapshots debe ser una lista")

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    reasons: dict[str, int] = {}
    for index, snapshot in enumerate(snapshots):
        ok, reason = validar_snapshot(snapshot, fixture_id_objetivo)
        reasons[reason] = reasons.get(reason, 0) + 1
        record = {"indice": index, "motivo": reason}
        if ok:
            accepted.append(dict(snapshot))
        else:
            rejected.append(record)

    return {
        "fixture_id": str(fixture_id_objetivo) if fixture_id_objetivo is not None else None,
        "total": len(snapshots),
        "validos_prepartido": len(accepted),
        "rechazados": len(rejected),
        "motivos": reasons,
        "snapshots_utilizables": accepted,
        "rechazos": rejected,
        "decision_automatica_habilitada": False,
    }
