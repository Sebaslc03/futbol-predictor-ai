"""Auditoria e idempotencia P2 offline; no persiste ni realiza consultas."""
import hashlib
import json
from adaptador_reloj_p2 import instante

FAMILIAS = {"corners", "yellows", "shots_on_target", "total_shots", "fouls"}
VENTANAS = {"T-168h", "T-72h", "T-24h", "T-12h", "T-6h", "T-1h"}
ESTADOS = {"available", "partial", "empty", "not_queried", "error", "invalid"}


def hash_payload(payload):
    try:
        serializado = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return None
    return "sha256:" + hashlib.sha256(serializado.encode("utf-8")).hexdigest()


def contenido_integridad(snapshot):
    """Sella todos los campos del snapshot excepto el propio hash."""
    if not isinstance(snapshot, dict):
        return None
    return {k: v for k, v in snapshot.items() if k != "payload_hash"}


def validar_auditoria_p2(snapshot):
    if not isinstance(snapshot, dict):
        return False, "snapshot_invalido"
    requeridos = ("schema_version", "fixture_id", "league_id", "season", "home_team_id",
                  "away_team_id", "kickoff_at", "family", "source", "retrieved_at",
                  "window", "status", "values", "timestamp_quality", "payload_hash",
                  "source_record_id", "observed_at", "request_id", "payload")
    if any(k not in snapshot for k in requeridos):
        return False, "campo_requerido_ausente"
    if type(snapshot["schema_version"]) is not int or snapshot["schema_version"] != 1:
        return False, "identificador_o_version_invalido"
    if (not isinstance(snapshot["family"], str) or
            not isinstance(snapshot["window"], str) or
            not isinstance(snapshot["status"], str) or
            not isinstance(snapshot["timestamp_quality"], str) or
            not isinstance(snapshot["payload_hash"], str)):
        return False, "tipo_campo_invalido"
    ids = ("fixture_id", "league_id", "season", "home_team_id", "away_team_id")
    if any(type(snapshot[k]) is not int or snapshot[k] <= 0 for k in ids):
        return False, "identificador_o_version_invalido"
    if snapshot["home_team_id"] == snapshot["away_team_id"] or snapshot["family"] not in FAMILIAS:
        return False, "entidad_o_familia_invalida"
    if not isinstance(snapshot["source"], str) or not snapshot["source"].strip():
        return False, "fuente_invalida"
    if not isinstance(snapshot["payload"], dict):
        return False, "payload_invalido"
    if snapshot["source_record_id"] is not None and (
        not isinstance(snapshot["source_record_id"], str) or not snapshot["source_record_id"].strip()
    ):
        return False, "registro_fuente_invalido"
    if not isinstance(snapshot["request_id"], str) or not snapshot["request_id"].strip():
        return False, "solicitud_invalida"
    if snapshot["window"] not in VENTANAS or snapshot["status"] not in ESTADOS:
        return False, "ventana_o_estado_invalido"
    # Primero se descartan estructuras imposibles; luego se comprueba el sello
    # antes de interpretar fechas y calidad temporal susceptibles de manipulación.
    if hash_payload(contenido_integridad(snapshot)) != snapshot["payload_hash"]:
        return False, "hash_payload_invalido"
    k, r = instante(snapshot["kickoff_at"]), instante(snapshot["retrieved_at"])
    raw = snapshot.get("observed_at")
    o = instante(raw) if raw is not None else None
    if not k or not r or (raw is not None and not o) or r >= k or (o and (o > r or o >= k)):
        return False, "reloj_invalido"
    calidad = "provider_observed" if o else "retrieval_only"
    if snapshot["timestamp_quality"] != calidad:
        return False, "calidad_temporal_inconsistente"
    return True, "snapshot_auditable"


def clave_idempotencia(snapshot):
    valido, motivo = validar_auditoria_p2(snapshot)
    if not valido:
        return None, motivo
    return "|".join(str(snapshot[k]) for k in ("fixture_id", "family", "window", "source", "payload_hash")), "clave_generada"
