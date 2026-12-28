"""Validación temporal y de valores del contrato P2; sin E/S ni consultas."""
from datetime import datetime, timezone
from math import isfinite


def fecha(valor):
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        dt = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def validar(snapshot):
    if not isinstance(snapshot, dict):
        return False, "snapshot_invalido"
    k, r = fecha(snapshot.get("kickoff_at")), fecha(snapshot.get("retrieved_at"))
    if k is None or r is None:
        return False, "timestamp_invalido"
    o_raw = snapshot.get("observed_at")
    o = fecha(o_raw) if o_raw is not None else None
    if o_raw is not None and (o is None or o > r):
        return False, "observacion_invalida"
    if snapshot.get("timestamp_quality") != ("provider_observed" if o is not None else "retrieval_only"):
        return False, "calidad_temporal_invalida"
    if r >= k:
        return False, "captura_no_prepartido"
    estado = snapshot.get("status")
    if estado not in ("available", "partial", "empty", "not_queried", "error", "invalid"):
        return False, "estado_invalido"
    if estado != "available":
        return False, "estado_no_utilizable:" + estado
    valores = snapshot.get("values")
    if not isinstance(valores, dict):
        return False, "valores_incompletos"
    for lado in ("home", "away"):
        v = valores.get(lado)
        if type(v) not in (int, float) or v < 0 or (type(v) is float and not isfinite(v)):
            return False, "valores_incompletos"
    return True, "valido_prepartido"
