"""Validación offline de valores técnicos del contrato P2."""
import math

ESTADOS = {"available", "partial", "empty", "not_queried", "error", "invalid"}


def numero_tecnico(valor):
    """Acepta cero; rechaza nulos, booleanos, negativos y no finitos."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return False
    return valor >= 0 and (not isinstance(valor, float) or math.isfinite(valor))


def validar_valores_p2(snapshot):
    """Devuelve (elegible, motivo), sin inferir valores ausentes."""
    if not isinstance(snapshot, dict):
        return False, "snapshot_invalido"
    estado = snapshot.get("status")
    if not isinstance(estado, str) or estado not in ESTADOS:
        return False, "estado_invalido"
    if estado != "available":
        return False, "estado_no_elegible:" + estado
    valores = snapshot.get("values")
    if not isinstance(valores, dict):
        return False, "valores_ausentes"
    for lado in ("home", "away"):
        if lado not in valores or valores[lado] is None:
            return False, "valor_ausente:" + lado
        if not numero_tecnico(valores[lado]):
            return False, "valor_invalido:" + lado
    return True, "valores_completos"
