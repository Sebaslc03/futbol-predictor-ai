"""Orquestacion offline de puertas P2; nunca activa decisiones ni captura."""
from adaptador_reloj_p2 import reloj_p2
from auditoria_p2 import validar_auditoria_p2
from historial_p2 import evaluar_historial_p2
from validar_valores_p2 import validar_valores_p2


def evaluar_snapshot_p2(snapshot, antecedentes):
    auditoria = validar_auditoria_p2(snapshot)
    if not auditoria[0]:
        return {"eligible": False, "gate": "audit", "reason": auditoria[1]}
    calidad, motivo_reloj = reloj_p2(snapshot)
    if calidad == "invalid":
        return {"eligible": False, "gate": "clock", "reason": motivo_reloj}
    valores = validar_valores_p2(snapshot)
    if not valores[0]:
        return {"eligible": False, "gate": "values", "reason": valores[1]}
    historial = evaluar_historial_p2(snapshot, antecedentes)
    if not historial[0]:
        return {"eligible": False, "gate": "history", "reason": historial[1]}
    return {
        "eligible": True,
        "gate": "shadow_only",
        "reason": "all_offline_gates_passed",
        "timestamp_quality": calidad,
        "history_counts": historial[1],
    }
