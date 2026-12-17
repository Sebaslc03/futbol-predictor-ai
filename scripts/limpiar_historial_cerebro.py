#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Limpieza única del historial pasado de targets del Cerebro; no toca datos oficiales."""
import json
from datetime import datetime, timezone
from pathlib import Path

data_path = Path("datos/cerebro_sombra.json")
backup_path = Path("respaldos/cerebro_targets_historial_2026-12-17.json")
if not data_path.exists() or not backup_path.exists():
    raise SystemExit("Falta el archivo del Cerebro o su respaldo; no se modifica nada.")

data = json.loads(data_path.read_text(encoding="utf-8"))
backup = json.loads(backup_path.read_text(encoding="utf-8"))
pronosticos = data.get("pronosticos") if isinstance(data.get("pronosticos"), list) else []
respaldo = backup.get("registros") if isinstance(backup.get("registros"), list) else []
if not respaldo:
    raise SystemExit("El respaldo de targets pasados está vacío; no se modifica nada.")

ahora = datetime.now(timezone.utc)
def fecha(valor):
    if not valor:
        return None
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None

pasados = [p for p in pronosticos if fecha(p.get("fecha")) is not None and fecha(p.get("fecha")) < ahora]
if len(pasados) != len(respaldo):
    raise SystemExit(
        f"El respaldo contiene {len(respaldo)} registros, pero ahora se detectan {len(pasados)} pasados. "
        "Se detiene para proteger los datos."
    )

futuros = [p for p in pronosticos if p not in pasados]
data["pronosticos"] = futuros
cerrados = [p for p in futuros if p.get("resultado") in (0, 1)]
pendientes = [p for p in futuros if p.get("resultado") is None]
data["resumen"] = {
    "estado": (data.get("resumen") or {}).get("estado", "MODO PRUEBA · SIN CONEXIÓN AL MOTOR OFICIAL"),
    "predicciones_capturadas": len(futuros),
    "pendientes": len(pendientes),
    "evaluadas": len(cerrados),
    "metricas_globales": {
        "evaluados": 0 if not cerrados else len(cerrados),
        "acierto_vortex_pct": None,
        "acierto_cerebro_pct": None,
        "brier_vortex": None,
        "brier_cerebro": None,
        "mejora_brier_pct": None,
    },
    "por_mercado": {},
}
data_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
print(f"LIMPIEZA OK: {len(pasados)} targets pasados retirados; {len(futuros)} targets futuros conservados.")
print(f"Respaldo verificado: {backup_path}")
