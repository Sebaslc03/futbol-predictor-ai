"""Adaptador offline del reloj P2. No consulta ni persiste datos."""
from datetime import datetime, timezone


def instante(valor):
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        dt = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt.astimezone(timezone.utc)


def reloj_p2(snapshot):
    """Devuelve calidad temporal y motivo; no habilita decisiones."""
    if not isinstance(snapshot, dict):
        return "invalid", "snapshot_invalido"
    k = instante(snapshot.get("kickoff_at"))
    r = instante(snapshot.get("retrieved_at"))
    if k is None or r is None:
        return "invalid", "timestamp_invalido"
    raw = snapshot.get("observed_at")
    o = instante(raw) if raw is not None else None
    if raw is not None and o is None:
        return "invalid", "observacion_invalida"
    if o is not None and o > r:
        return "invalid", "observacion_posterior_recuperacion"
    if r >= k or (o is not None and o >= k):
        return "invalid", "no_prepartido"
    return ("provider_observed" if o is not None else "retrieval_only"), "prepartido"
